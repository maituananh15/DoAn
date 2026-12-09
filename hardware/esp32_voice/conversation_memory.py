"""Thread-safe, short-lived conversation history grouped by session."""
import threading
import time
from collections import deque


class ConversationMemory:
    def __init__(self, window_s: float = 1800, max_turns: int = 3, clock=time.monotonic):
        self.window_s = window_s
        self.max_turns = max_turns
        self.clock = clock
        self._sessions = {}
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

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def get(self, session: str) -> list[tuple[str, str]]:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            return [(question, answer) for _, question, answer
                    in self._sessions.get(session, ())]

    def add(self, session: str, question: str, answer: str) -> None:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            turns = self._sessions.setdefault(session, deque(maxlen=self.max_turns))
            turns.append((now, question, answer))

    def replace(self, session: str, turns: list[tuple[str, str]]) -> None:
        """Thay lịch sử của phiên bằng lịch sử do client gửi (web lưu trong cơ sở dữ liệu)."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
            kept = deque(((now, question, answer) for question, answer in turns), maxlen=self.max_turns)
            if kept:
                self._sessions[session] = kept
            else:
                self._sessions.pop(session, None)
