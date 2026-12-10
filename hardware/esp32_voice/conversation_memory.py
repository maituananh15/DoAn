"""Thread-safe, short-lived conversation history grouped by session."""
import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(eq=False, frozen=True)
class CalcTurn:
    sources: tuple


class ConversationMemory:
    def __init__(self, window_s: float = 1800, max_turns: int = 3, clock=time.monotonic):
        self.window_s = window_s
        self.max_turns = max_turns
        self.clock = clock
        self._sessions = {}
        # Mỗi yêu cầu giữ một dấu riêng, kể cả khi phiên chưa có lượt hoàn tất.
        self._active = {}
        self._lock = threading.Lock()
        self._next_sweep = None

    def _prune(self, session, now):
        turns = self._sessions.get(session)
        if turns is not None:
            while turns and now - turns[0][0] > self.window_s:
                turns.popleft()
            if not turns:
                self._sessions.pop(session, None)

    def _sweep(self, now):
        # Phiên cũ không ai hỏi lại vẫn phải bị dọn; quét toàn bộ tối đa mỗi phút một lần.
        if self._next_sweep is not None and now < self._next_sweep:
            return
        self._next_sweep = now + min(60.0, self.window_s)
        for session in list(self._sessions):
            self._prune(session, now)
        for session, (_, started) in list(self._active.items()):
            if now - started > self.window_s:
                self._active.pop(session)

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def get(self, session: str) -> list[tuple[str, str]]:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            return [row[1:3] for row in self._sessions.get(session, ())]

    def add(self, session: str, question: str, answer: str) -> None:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            turns = self._sessions.setdefault(session, deque(maxlen=self.max_turns))
            self._active.pop(session, None)
            turns.append((now, question, answer, None, ()))

    def _profile(self, turns):
        profile = turns[-1][3] if turns else None
        if profile:
            recent = {row[1] for row in turns}
            if any(ev.utterance not in recent for ev in profile.evidence.values()):
                return None
        return profile

    def calc_pending(self, session):
        with self._lock:
            self._prune(session, self.clock())
            profile = self._profile(self._sessions.get(session))
            return bool(profile and profile.question)

    def begin_calc(self, session):
        """Chụp lịch sử và hồ sơ cùng lúc. Chỉ lượt mới nhất được ghi trả."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            turns = self._sessions.get(session, ())
            token = CalcTurn(turns[-1][4] if turns else ())
            self._active[session] = (token, now)
            return token, [row[1:3] for row in turns], self._profile(turns)

    def finish_calc(self, session, token, question, answer, profile, sources=()):
        with self._lock:
            active = self._active.get(session)
            if not active or active[0] is not token:
                return
            self._active.pop(session)
            now = self.clock()
            if now - active[1] > self.window_s:
                return
            self._prune(session, now)
            if answer:
                turns = self._sessions.setdefault(session, deque(maxlen=self.max_turns))
                turns.append((now, question, answer, profile, tuple(dict(item) for item in sources)))
            elif self._sessions.get(session) and profile is None:
                turns = self._sessions[session]
                turns[-1] = (*turns[-1][:3], None, ())

    def replace(self, session: str, turns: list[tuple[str, str]]) -> None:
        """Thay lịch sử của phiên bằng lịch sử do client gửi (web lưu trong cơ sở dữ liệu)."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            kept = deque(((now, question, answer, None, ()) for question, answer in turns), maxlen=self.max_turns)
            existing = self._sessions.get(session, ())
            has_calc = session in self._active or any(row[3] is not None for row in existing)
            if has_calc and kept and [row[1:3] for row in kept] == [row[1:3] for row in existing]:
                return
            self._active.pop(session, None)
            if kept:
                self._sessions[session] = kept
            else:
                self._sessions.pop(session, None)
