import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def chunk(text, reason=None):
    return NS(text=text, candidates=[NS(finish_reason=reason)])


class CompleteStreamTests(unittest.TestCase):
    def run_stream(self, responses):
        from complete_stream import CompleteModels
        class Models:
            def __init__(self): self.calls = []
            def generate_content_stream(self, **kwargs):
                self.calls.append(kwargs)
                return iter(responses.pop(0))
        models = Models()
        stream = CompleteModels(models).generate_content_stream(model='test', contents='question', config=NS(max_output_tokens=1024))
        return models, stream

    def test_one_call_with_minimal_thinking_and_bounded_output(self):
        models, stream = self.run_stream([[chunk('Lao động nữ nghỉ sáu tháng.', 'STOP')]])
        self.assertEqual([x.text for x in stream], ['Lao động nữ nghỉ sáu tháng.'])
        self.assertEqual(len(models.calls), 1)
        config = models.calls[0]['config']
        self.assertEqual(config.max_output_tokens, 4096)
        self.assertEqual(config.thinking_config['thinking_level'], 'minimal')

    def test_fixed_seed_for_repeatable_answers(self):
        from complete_stream import GEMINI_SEED
        models, stream = self.run_stream([[chunk('Ổn định.', 'STOP')]])
        list(stream)
        self.assertEqual(models.calls[0]['config'].seed, GEMINI_SEED)

    def test_thinking_level_follows_the_question_type(self):
        from complete_stream import use_thinking
        with use_thinking('low'):
            models, stream = self.run_stream([[chunk('Đã tính.', 'STOP')]])
            list(stream)
        self.assertEqual(models.calls[0]['config'].thinking_config['thinking_level'], 'low')

    def test_spoken_answer_rules_are_sent_with_the_question(self):
        from complete_stream import VOICE_RULE
        models, stream = self.run_stream([[chunk('Ngắn gọn.', 'STOP')]])
        list(stream)
        self.assertEqual(models.calls[0]['contents'], 'question' + VOICE_RULE)
        for rule in ('tên file', 'hỏi lại', '1900 9068', 'chữ số'):
            self.assertIn(rule, VOICE_RULE)
        # Người dùng 29/11: chỉ nói phần luật liên quan điều được hỏi, cuối hỏi lại hoặc hỏi muốn biết thêm gì không.
        self.assertNotIn('Nêu đủ mọi mức', VOICE_RULE)
        self.assertNotIn('ba đến tám câu', VOICE_RULE)
        self.assertIn('Chỉ trả lời điều người hỏi hỏi', VOICE_RULE)
        self.assertIn('muốn biết thêm gì không', VOICE_RULE)
        # "tối đa bốn câu" làm câu trả lời bỏ sót mốc (vd. chỉ nêu 70%, bỏ 60%, 50%, 40%).
        self.assertNotIn('tối đa bốn câu', VOICE_RULE)

    def test_spoken_rule_states_numbered_law_first_then_content(self):
        # Yêu cầu 28/11: "Theo khoản 5 Điều 33 Luật ... số 41/2024/QH15, [nội dung]. Như vậy, ...". Luật cũ ở cuối lời
        # nhắc ("kết luận trước", "câu cuối nêu căn cứ") đè mẫu này nên Gemini đưa căn cứ xuống cuối, không nêu nội dung.
        from complete_stream import VOICE_RULE
        self.assertIn('"Theo [điểm, khoản, Điều] [tên văn bản có số hiệu', VOICE_RULE)
        self.assertIn('Như vậy,', VOICE_RULE)
        # T013, H001: Gemini viết "Theo dữ kiện tính sẵn, ..." khi luật cuối không cấm nhắc tên mục này.
        self.assertIn('không nhắc cụm "dữ kiện tính sẵn"', VOICE_RULE)
        # RT005, RT011 (28/11): dữ kiện có "4,8 triệu đồng", "500.000 đồng/tháng" mà câu kết luận bỏ mất con số.
        self.assertIn('câu "Như vậy," phải nêu nguyên các kết quả trong dữ kiện', VOICE_RULE)
        for old in ('kết luận trước', 'Câu cuối nêu căn cứ', 'đọc qua loa', 'rườm rà', 'tối đa sáu câu', 'không quá 25 từ'):
            self.assertNotIn(old, VOICE_RULE)

    def test_bare_citation_is_spoken_without_a_second_paid_call(self):
        models, stream = self.run_stream([[chunk('Theo khoản 3 Điều 3.', 'STOP')]])
        self.assertEqual(''.join(item.text for item in stream), 'Theo khoản 3 Điều 3.')
        self.assertEqual(len(models.calls), 1)

    def test_truncated_answer_is_rejected_without_retry(self):
        models, stream = self.run_stream([[chunk('Khoản', 'MAX_TOKENS')]])
        with self.assertRaises(RuntimeError): list(stream)
        self.assertEqual(len(models.calls), 1)

    def test_max_tokens_retries_with_minimal(self):
        # Suy nghĩ "low/medium" ăn hết ngân sách token thì câu trả lời bị cắt: thử lại một lần với minimal.
        from complete_stream import use_thinking
        with use_thinking('medium'):
            models, stream = self.run_stream([[chunk('Khoản', 'MAX_TOKENS')], [chunk('Đủ 15 năm.', 'STOP')]])
            self.assertEqual(''.join(x.text for x in stream), 'Đủ 15 năm.')
        self.assertEqual([c['config'].thinking_config['thinking_level'] for c in models.calls], ['medium', 'minimal'])

    def test_max_tokens_on_minimal_raises(self):
        from complete_stream import use_thinking
        with use_thinking('low'):
            models, stream = self.run_stream([[chunk('Khoản', 'MAX_TOKENS')], [chunk('Điều', 'MAX_TOKENS')]])
            with self.assertRaises(RuntimeError): list(stream)
        self.assertEqual(len(models.calls), 2)

    def test_transient_error_is_retried_once_after_short_pause(self):
        from unittest.mock import patch
        def quota(): raise RuntimeError('429 RESOURCE_EXHAUSTED'); yield
        models, stream = self.run_stream([quota(), [chunk('Đã trả lời.', 'STOP')]])
        with patch('complete_stream.time.sleep') as sleep:
            self.assertEqual(''.join(item.text for item in stream), 'Đã trả lời.')
        self.assertEqual(len(models.calls), 2)
        sleep.assert_called_once_with(1.0)

    def test_overloaded_model_gets_a_third_try_after_longer_pause(self):
        # moi11 DG060: Gemini báo 503 "high demand" hai lần, Emily trả "hệ thống gặp sự cố" (7 lần trong 29/11).
        # 503 trả về ngay nên thử lần ba sau 3 giây vẫn kịp 40 giây robot chờ.
        from unittest.mock import call, patch
        def busy(): raise RuntimeError('503 UNAVAILABLE high demand'); yield
        models, stream = self.run_stream([busy(), busy(), [chunk('Đã trả lời.', 'STOP')]])
        with patch('complete_stream.time.sleep') as sleep:
            self.assertEqual(''.join(item.text for item in stream), 'Đã trả lời.')
        self.assertEqual(len(models.calls), 3)
        self.assertEqual(sleep.call_args_list, [call(1.0), call(3.0)])

    def test_overloaded_three_times_gives_up(self):
        from unittest.mock import patch
        def busy(): raise RuntimeError('503 UNAVAILABLE'); yield
        models, stream = self.run_stream([busy(), busy(), busy()])
        with patch('complete_stream.time.sleep'):
            with self.assertRaises(RuntimeError): list(stream)
        self.assertEqual(len(models.calls), 3)

    def test_timeout_twice_gives_up_after_two_calls(self):
        # Lượt treo đã chờ 15 giây mỗi lần: lần ba sẽ quá 40 giây robot chờ.
        from unittest.mock import patch
        def slow(): raise TimeoutError('The read operation timed out'); yield
        models, stream = self.run_stream([slow(), slow(), [chunk('unused', 'STOP')]])
        with patch('complete_stream.time.sleep'):
            with self.assertRaises(TimeoutError): list(stream)
        self.assertEqual(len(models.calls), 2)

    def test_daily_free_quota_is_not_retried(self):
        from unittest.mock import patch
        error = RuntimeError(
            '429 RESOURCE_EXHAUSTED generate_content_free_tier_requests '
            'Generate content requests per day limit exceeded '
            'quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier')

        def quota():
            raise error
            yield

        models, stream = self.run_stream([quota(), [chunk('unused', 'STOP')]])
        with patch('complete_stream.time.sleep') as sleep:
            with self.assertRaises(RuntimeError) as raised:
                list(stream)
        self.assertIs(raised.exception, error)
        self.assertEqual(len(models.calls), 1)
        sleep.assert_not_called()

    def test_invalid_request_is_not_retried(self):
        def invalid(): raise RuntimeError('400 INVALID_ARGUMENT'); yield
        models, stream = self.run_stream([invalid(), [chunk('Không được gọi.', 'STOP')]])
        with self.assertRaises(RuntimeError): list(stream)
        self.assertEqual(len(models.calls), 1)

    def test_disconnected_stream_does_not_emit_partial_answer(self):
        def broken():
            yield chunk('Dở dang')
            raise ConnectionError('disconnect')
        from complete_stream import CompleteModels
        stream = CompleteModels(NS(generate_content_stream=lambda **kwargs: broken())).generate_content_stream(config=NS(max_output_tokens=1024))
        received = []
        from unittest.mock import patch
        with patch('complete_stream.time.sleep'), self.assertRaises(ConnectionError):
            for item in stream: received.append(item)
        self.assertEqual(received, [])

    def test_stream_without_finish_reason_is_rejected(self):
        _, stream = self.run_stream([[chunk('Chưa biết đã xong chưa')]])
        with self.assertRaises(RuntimeError): list(stream)


class CompleteClientTests(unittest.TestCase):
    def test_proxy_keeps_original_client_alive_and_delegates(self):
        import gc
        import weakref
        from complete_stream import CompleteClient
        class Client:
            models = object()
            marker = 'original'
        client = Client()
        reference = weakref.ref(client)
        wrapped = CompleteClient(client)
        del client
        gc.collect()
        self.assertIsNotNone(reference())
        self.assertEqual(wrapped.marker, 'original')
        self.assertIs(wrapped.models.models, reference().models)

class RequestDeadlineTests(unittest.TestCase):
    def test_hung_gemini_call_is_retried_within_robot_wait(self):
        # Hồi quy moi9 DT051: một lượt Gemini treo 60 giây (bình thường 1-2 giây, p99 8 giây), quá 40 giây robot chờ.
        # Lượt treo phải bị cắt và gọi lại khi robot còn ít nhất nửa thời gian chờ.
        from complete_stream import TIMEOUT_MS, RETRY_PAUSE_S
        from conversation import AI_TIMEOUT_S
        self.assertLessEqual(TIMEOUT_MS / 1000 + RETRY_PAUSE_S, AI_TIMEOUT_S / 2)

    def test_nonstream_and_stream_both_disable_hidden_retries_and_set_timeout(self):
        from complete_stream import CompleteModels, TIMEOUT_MS
        from unittest.mock import Mock
        models=Mock()
        models.generate_content.return_value=NS(text='ok')
        models.generate_content_stream.return_value=iter([chunk('Hoàn tất','STOP')])
        proxy=CompleteModels(models)
        config=NS(max_output_tokens=10)
        proxy.generate_content(config=config)
        list(proxy.generate_content_stream(config=config))
        for call in (models.generate_content.call_args,models.generate_content_stream.call_args):
            options=call.kwargs['config'].http_options
            self.assertEqual(options['timeout'],TIMEOUT_MS)
            self.assertEqual(options['retry_options']['attempts'],1)
        self.assertFalse(hasattr(config,'http_options'))
