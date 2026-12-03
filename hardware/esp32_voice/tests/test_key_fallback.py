import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from complete_stream import is_quota_exhausted
from key_fallback import KeyFallbackClient, backup_clients_from_env, fallback_chain, paid_client_from_env


DAILY_QUOTA = (
    '429 RESOURCE_EXHAUSTED Quota exceeded for metric: '
    'generativelanguage.googleapis.com/generate_content_free_tier_requests, '
    'limit: 500 Generate content requests per day limit exceeded '
    'quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier'
)
MINUTE_QUOTA = (
    '429 RESOURCE_EXHAUSTED Quota exceeded for metric: '
    'generativelanguage.googleapis.com/generate_content_free_tier_requests '
    'quotaId: GenerateRequestsPerMinutePerProjectPerModel-FreeTier'
)
METHODS = ('generate_content', 'generate_content_stream')
PACIFIC = ZoneInfo('America/Los_Angeles')


class FakeModels:
    def __init__(self, label, errors=()):
        self.label = label
        self.errors = list(errors)
        self.calls = []

    def generate_content(self, **kwargs):
        return self._respond('generate_content', kwargs)

    def generate_content_stream(self, **kwargs):
        yield self._respond('generate_content_stream', kwargs)

    def _respond(self, method, kwargs):
        self.calls.append((method, kwargs))
        if self.errors:
            raise self.errors.pop(0)
        return self.label


class KeyFallbackTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 27, 12, tzinfo=PACIFIC).timestamp()
        self.request = {'model': 'test', 'contents': 'question', 'config': object()}

    def clients(self, errors=(), paid=True):
        primary = NS(models=FakeModels('free', errors), marker='primary')
        secondary = NS(models=FakeModels('paid')) if paid else None
        wrapped = KeyFallbackClient(primary, secondary, clock=lambda: self.now)
        return primary, secondary, wrapped

    def call(self, wrapped, method):
        result = getattr(wrapped.models, method)(**self.request)
        return list(result) if method == 'generate_content_stream' else result

    def expected(self, label, method):
        return [label] if method == 'generate_content_stream' else label

    def test_uses_free_key_first(self):
        for method in METHODS:
            with self.subTest(method=method):
                primary, paid, wrapped = self.clients()
                self.assertEqual(self.call(wrapped, method), self.expected('free', method))
                self.assertEqual(primary.models.calls, [(method, self.request)])
                self.assertEqual(paid.models.calls, [])
                self.assertEqual(wrapped.marker, 'primary')

    def test_switches_to_paid_on_daily_free_quota(self):
        for method in METHODS:
            with self.subTest(method=method):
                primary, paid, wrapped = self.clients([RuntimeError(DAILY_QUOTA)])
                with self.assertLogs('astrobot.gemini', level='WARNING') as logs:
                    self.assertEqual(self.call(wrapped, method), self.expected('paid', method))
                self.assertEqual(primary.models.calls, [(method, self.request)])
                self.assertEqual(paid.models.calls, [(method, self.request)])
                self.assertEqual(len(logs.output), 1)
                self.assertNotIn(DAILY_QUOTA, logs.output[0])

    def test_daily_block_rechecks_after_an_hour_or_pacific_midnight(self):
        # 29/11: khóa 3–7 bị chặn "hết ngày" tới nửa đêm Pacific nhưng thử lại vẫn chạy; chặn tối đa 1 giờ rồi thử lại.
        for method in METHODS:
            for start, minutes in (((2026, 11, 27, 0, 30), 60), ((2026, 3, 8, 23, 30), 30), ((2026, 11, 1, 10, 0), 60)):
                with self.subTest(method=method, start=start):
                    self.now = datetime(*start, tzinfo=PACIFIC).timestamp()
                    until = self.now + minutes * 60
                    primary, paid, wrapped = self.clients([RuntimeError(DAILY_QUOTA)])
                    self.assertEqual(self.call(wrapped, method), self.expected('paid', method))
                    self.now = until - 0.001
                    other_method = METHODS[1 - METHODS.index(method)]
                    self.assertEqual(self.call(wrapped, other_method),
                                     self.expected('paid', other_method))
                    self.assertEqual(len(primary.models.calls), 1)
                    self.assertEqual(len(paid.models.calls), 2)
                    self.now = until
                    self.assertEqual(self.call(wrapped, method), self.expected('free', method))
                    self.assertEqual(len(primary.models.calls), 2)
                    self.assertEqual(len(paid.models.calls), 2)

    def test_log_names_the_key(self):
        primary = NS(models=FakeModels('free', [RuntimeError(DAILY_QUOTA)]))
        wrapped = KeyFallbackClient(primary, NS(models=FakeModels('paid')), clock=lambda: self.now, name='khóa 3')
        with self.assertLogs('astrobot.gemini', level='WARNING') as logs:
            wrapped.models.generate_content(**self.request)
        self.assertIn('khóa 3', logs.output[0])
        self.assertIn('day', logs.output[0])

    def test_minute_quota_skips_key_for_a_minute(self):
        for method in METHODS:
            with self.subTest(method=method):
                self.now = 1000.0
                primary, paid, wrapped = self.clients([RuntimeError(MINUTE_QUOTA)])
                self.assertEqual(self.call(wrapped, method), self.expected('paid', method))
                self.now = 1059.9
                self.assertEqual(self.call(wrapped, method), self.expected('paid', method))
                self.now = 1060.0
                self.assertEqual(self.call(wrapped, method), self.expected('free', method))
                self.assertEqual(len(primary.models.calls), 2)
                self.assertEqual(len(paid.models.calls), 2)

    def test_no_paid_key_reraises(self):
        for method in METHODS:
            for message in (DAILY_QUOTA, MINUTE_QUOTA):
                with self.subTest(method=method, message=message):
                    error = RuntimeError(message)
                    primary, _, wrapped = self.clients([error], paid=False)
                    with self.assertRaises(RuntimeError) as raised:
                        self.call(wrapped, method)
                    self.assertIs(raised.exception, error)
                    self.assertEqual(len(primary.models.calls), 1)
                    self.assertEqual(self.call(wrapped, method), self.expected('free', method))

    def test_other_errors_do_not_switch(self):
        for method in METHODS:
            for message in ('400 INVALID_ARGUMENT', '429 RESOURCE_EXHAUSTED',
                            '503 UNAVAILABLE'):
                with self.subTest(method=method, message=message):
                    error = RuntimeError(message)
                    primary, paid, wrapped = self.clients([error])
                    with self.assertRaises(RuntimeError) as raised:
                        self.call(wrapped, method)
                    self.assertIs(raised.exception, error)
                    self.assertEqual(len(primary.models.calls), 1)
                    self.assertEqual(paid.models.calls, [])

    def test_paid_error_is_propagated_without_retry(self):
        for method in METHODS:
            with self.subTest(method=method):
                primary, paid, wrapped = self.clients([RuntimeError(DAILY_QUOTA)])
                error = RuntimeError('503 UNAVAILABLE')
                paid.models.errors.append(error)
                with self.assertRaises(RuntimeError) as raised:
                    self.call(wrapped, method)
                self.assertIs(raised.exception, error)
                self.assertEqual(len(primary.models.calls), 1)
                self.assertEqual(len(paid.models.calls), 1)

    def test_stream_buffers_primary_before_switching(self):
        primary, paid, wrapped = self.clients()

        def partial(**kwargs):
            primary.models.calls.append(('generate_content_stream', kwargs))
            yield 'partial free answer'
            raise RuntimeError(DAILY_QUOTA)

        primary.models.generate_content_stream = partial
        self.assertEqual(self.call(wrapped, 'generate_content_stream'), ['paid'])
        self.assertEqual(len(primary.models.calls), 1)
        self.assertEqual(len(paid.models.calls), 1)

    def test_paid_client_from_env(self):
        for value in ('', '  ', '  test-paid-key  '):
            with self.subTest(value=value), patch.dict(
                    os.environ, {'GEMINI_API_KEY_PAID': value}):
                make_client = Mock()
                result = paid_client_from_env(make_client)
                if value.strip():
                    make_client.assert_called_once_with('test-paid-key')
                    self.assertIs(result, make_client.return_value)
                else:
                    self.assertIsNone(result)
                    make_client.assert_not_called()
        with patch.dict(os.environ, {}, clear=True):
            make_client = Mock()
            self.assertIsNone(paid_client_from_env(make_client))
            make_client.assert_not_called()

    def test_backup_free_keys_from_env_in_order(self):
        env = {'GEMINI_API_KEY_2': ' key-two ', 'GEMINI_API_KEY_3': '', 'GEMINI_API_KEY_4': 'key-four'}
        with patch.dict(os.environ, env, clear=True):
            made = backup_clients_from_env(lambda key: f'client:{key}')
        self.assertEqual(made, ['client:key-two', 'client:key-four'])
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(backup_clients_from_env(lambda key: key), [])

    def test_backup_keys_go_up_to_twenty_in_numeric_order(self):
        # 28/11: người dùng có 10 tài khoản miễn phí; trước chỉ đọc tới GEMINI_API_KEY_9.
        env = {'GEMINI_API_KEY_10': 'k10', 'GEMINI_API_KEY_9': 'k9', 'GEMINI_API_KEY_20': 'k20',
               'GEMINI_API_KEY_21': 'k21'}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(backup_clients_from_env(lambda key: key), ['k9', 'k10', 'k20'])

    def test_chain_tries_each_free_key_before_paid(self):
        primary = NS(models=FakeModels('free', [RuntimeError(DAILY_QUOTA)]))
        second = NS(models=FakeModels('free2', [RuntimeError(DAILY_QUOTA)]))
        third = NS(models=FakeModels('free3'))
        paid = NS(models=FakeModels('paid'))
        clock = lambda: self.now
        chain = fallback_chain([second, third], paid, clock=clock)
        wrapped = KeyFallbackClient(primary, chain, clock=clock)
        self.assertEqual(wrapped.models.generate_content(**self.request), 'free3')
        # Khóa đã hết lượt ngày không bị gọi lại; đi thẳng tới khóa còn lượt.
        self.assertEqual(wrapped.models.generate_content(**self.request), 'free3')
        self.assertEqual((len(primary.models.calls), len(second.models.calls), len(third.models.calls)), (1, 1, 2))
        self.assertEqual(paid.models.calls, [])

    def test_chain_without_backups_is_paid_only(self):
        paid = object()
        self.assertIs(fallback_chain([], paid), paid)
        self.assertIsNone(fallback_chain([], None))

    def test_quota_classification(self):
        cases = (
            (DAILY_QUOTA, 'day'),
            (MINUTE_QUOTA, 'minute'),
            ('RESOURCE_EXHAUSTED FreeTier PerDay', 'day'),
            ('429 free_tier per day', 'day'),
            ('429 FreeTier PerMinute', 'minute'),
            ('RESOURCE_EXHAUSTED free_tier', 'minute'),
            ('429 RESOURCE_EXHAUSTED per day', None),
            ('400 free_tier per day', None),
            ('500 INTERNAL', None),
        )
        for message, expected in cases:
            with self.subTest(message=message):
                self.assertEqual(is_quota_exhausted(RuntimeError(message)), expected)


class MinuteRetryTests(unittest.TestCase):
    """Hồi quy moi8 (S027, H016): khóa cuối chuỗi chạm 15 lượt/phút thì phải chờ theo Gemini rồi thử lại."""

    MINUTE = ("429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, "
              "quotaId: GenerateRequestsPerMinutePerProjectPerModel-FreeTier. Please retry in 21.08s.")
    DAY = "429 RESOURCE_EXHAUSTED. quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier"

    def _client(self, errors):
        calls = []

        def stream(**kwargs):
            calls.append(kwargs)
            if errors:
                raise RuntimeError(errors.pop(0))
            yield 'ok'

        def content(**kwargs):
            calls.append(kwargs)
            if errors:
                raise RuntimeError(errors.pop(0))
            return 'ok'
        return NS(models=NS(generate_content_stream=stream, generate_content=content)), calls

    def test_waits_suggested_delay_then_succeeds(self):
        from key_fallback import MinuteRetryClient
        inner, calls = self._client([self.MINUTE])
        sleeps = []
        client = MinuteRetryClient(inner, sleep=sleeps.append)
        self.assertEqual(list(client.models.generate_content_stream(model='m')), ['ok'])
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 21)
        self.assertLessEqual(sleeps[0], 30)
        self.assertEqual(client.models.generate_content(model='m'), 'ok')

    def test_day_quota_not_retried(self):
        from key_fallback import MinuteRetryClient
        inner, calls = self._client([self.DAY])
        client = MinuteRetryClient(inner, sleep=lambda s: None)
        with self.assertRaises(RuntimeError):
            list(client.models.generate_content_stream(model='m'))
        self.assertEqual(len(calls), 1)

    def test_gives_up_after_attempts(self):
        from key_fallback import MinuteRetryClient
        inner, calls = self._client([self.MINUTE] * 5)
        client = MinuteRetryClient(inner, sleep=lambda s: None, attempts=3)
        with self.assertRaises(RuntimeError):
            list(client.models.generate_content_stream(model='m'))
        self.assertEqual(len(calls), 3)
