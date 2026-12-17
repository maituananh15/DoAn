"""Chuyển khóa Gemini khi hết hạn mức: khóa chính → các khóa miễn phí dự phòng → khóa trả phí."""
from datetime import datetime, timedelta
import logging
import os
import re
import threading
import time
from zoneinfo import ZoneInfo

from complete_stream import check_request_time, is_quota_exhausted

LOG = logging.getLogger('astrobot.gemini')
PACIFIC = ZoneInfo('America/Los_Angeles')
# Khóa báo hết lượt ngày bị bỏ qua tối đa 1 giờ rồi thử lại (29/11: khóa bị chặn tới nửa đêm Pacific vẫn còn lượt).
DAY_RECHECK_S = 3600
MINUTE_BLOCK_S = 60


class KeyFallbackClient:
    def __init__(self, primary, paid=None, clock=time.time, name='khóa chính'):
        self.primary = primary
        self.name = name
        self.paid = paid
        self.clock = clock
        self._blocked_until = 0.0
        self._lock = threading.Lock()
        self.models = _KeyFallbackModels(self)

    def __getattr__(self, name):
        return getattr(self.primary, name)

    def _call(self, invoke):
        check_request_time()
        with self._lock:
            blocked = self.paid is not None and self.clock() < self._blocked_until
        if blocked:
            return invoke(self.paid)
        try:
            return invoke(self.primary)
        except Exception as exc:
            quota = is_quota_exhausted(exc)
            if quota is None or self.paid is None:
                raise
            if quota == 'minute':
                with self._lock:
                    self._blocked_until = max(self._blocked_until, self.clock() + MINUTE_BLOCK_S)
            if quota == 'day':
                with self._lock:
                    now = datetime.fromtimestamp(self.clock(), PACIFIC)
                    # Advance the local calendar day so DST resets at midnight too.
                    midnight = (now + timedelta(days=1)).replace(
                        hour=0, minute=0, second=0, microsecond=0)
                    self._blocked_until = min(midnight.timestamp(), self.clock() + DAY_RECHECK_S)
            LOG.warning('Gemini quota exhausted (%s) on %s; using next fallback key', quota, self.name)
            check_request_time()
            return invoke(self.paid)


class _KeyFallbackModels:
    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        return getattr(self.client.primary.models, name)

    def generate_content(self, **kwargs):
        return self.client._call(lambda client: client.models.generate_content(**kwargs))

    def generate_content_stream(self, **kwargs):
        chunks = self.client._call(
            lambda client: list(client.models.generate_content_stream(**kwargs)))
        yield from chunks


MAX_MINUTE_WAIT_S = 30


def _minute_wait(exc) -> float:
    # Gemini ghi sẵn "Please retry in 21.08s" hoặc retryDelay '21s'; chờ thêm 1 giây cho chắc.
    match = re.search(r'retry in (\d+(?:\.\d+)?)s|retrydelay\W+(\d+(?:\.\d+)?)s', str(exc), re.IGNORECASE)
    seconds = float(match.group(1) or match.group(2)) if match else MINUTE_BLOCK_S / 2
    return min(seconds + 1, MAX_MINUTE_WAIT_S)


class MinuteRetryClient:
    """Ngoài cùng chuỗi khóa: mọi khóa đều chạm giới hạn mỗi phút thì chờ theo Gemini rồi thử lại cả chuỗi.

    Hồi quy moi8 (29/11): khóa cuối chuỗi bị 429 mỗi phút nên người dùng nhận "hệ thống gặp sự cố",
    trong khi chỉ cần chờ khoảng 20 giây.
    """

    def __init__(self, client, sleep=time.sleep, attempts=3):
        self.client = client
        self.sleep = sleep
        self.attempts = attempts
        self.models = _MinuteRetryModels(self)

    def __getattr__(self, name):
        return getattr(self.client, name)

    def _call(self, invoke):
        for attempt in range(1, self.attempts + 1):
            check_request_time()
            try:
                return invoke(self.client)
            except Exception as exc:
                if attempt == self.attempts or is_quota_exhausted(exc) != 'minute':
                    raise
                wait = _minute_wait(exc)
                check_request_time(wait)
                LOG.warning('Mọi khóa Gemini chạm giới hạn mỗi phút; chờ %.0f giây rồi thử lại', wait)
                self.sleep(wait)


class _MinuteRetryModels:
    def __init__(self, client):
        self.client = client

    def __getattr__(self, name):
        return getattr(self.client.client.models, name)

    def generate_content(self, **kwargs):
        return self.client._call(lambda client: client.models.generate_content(**kwargs))

    def generate_content_stream(self, **kwargs):
        yield from self.client._call(lambda client: list(client.models.generate_content_stream(**kwargs)))


def paid_client_from_env(make_client) -> object | None:
    key = os.getenv('GEMINI_API_KEY_PAID', '').strip()
    return make_client(key) if key else None


BACKUP_KEY_NAMES = tuple(f'GEMINI_API_KEY_{n}' for n in range(2, 21))


def backup_clients_from_env(make_client) -> list:
    """Khóa miễn phí dự phòng GEMINI_API_KEY_2..20, theo thứ tự; bỏ qua dòng trống."""
    keys = (os.getenv(name, '').strip() for name in BACKUP_KEY_NAMES)
    return [make_client(key) for key in keys if key]


def fallback_chain(backups, paid, clock=time.time):
    """Ghép các khóa dự phòng thành một client: hết lượt khóa này thì sang khóa sau, cuối cùng là paid."""
    chain = paid
    for index in range(len(backups), 0, -1):
        chain = KeyFallbackClient(backups[index - 1], chain, clock=clock, name=f'khóa dự phòng {index}')
    return chain
