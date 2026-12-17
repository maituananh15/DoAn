"""Thread-safe, short-lived conversation history grouped by session."""
import hashlib
import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryEntry:
    at: float
    topic: str
    answer: str
    utterance: str
    profile: object = None
    sources: tuple = ()


@dataclass(eq=False, frozen=True)
class CalcTurn:
    sources: tuple
    rule: object = None
    utterances: tuple = ()
    deadline_ns: int | None = None

    def expired(self):
        return self.deadline_ns is not None and time.time_ns() >= self.deadline_ns


class ConversationMemory:
    def __init__(self, window_s: float = 1800, max_turns: int = 3, clock=time.monotonic):
        self.window_s = window_s
        self.max_turns = max_turns
        self.clock = clock
        self._sessions = {}
        # Mỗi yêu cầu giữ một dấu riêng, kể cả khi phiên chưa có lượt hoàn tất.
        self._active = {}
        self._voice_deadlines = {}
        self._lock = threading.Lock()
        self._next_sweep = None

    def _prune(self, session, now):
        turns = self._sessions.get(session)
        if turns is not None:
            while turns and now - turns[0].at > self.window_s:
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
        wall_ns = time.time_ns()
        self._voice_deadlines = {s: value for s, value in self._voice_deadlines.items()
                                 if value[0] > wall_ns and now - value[1] <= self.window_s}

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def get(self, session: str, *, user_words=False) -> list[tuple[str, str]]:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            return [(row.utterance if user_words else row.topic, row.answer) for row in self._sessions.get(session, ())]

    def add(self, session: str, question: str, answer: str, *, turn_deadline_ns=None) -> None:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            if self._accept_deadline(session, turn_deadline_ns, now):
                self._active.pop(session, None)
                turns = self._sessions.setdefault(session, deque(maxlen=self.max_turns))
                turns.append(MemoryEntry(now, question, answer, question))

    def _accept_deadline(self, session, deadline_ns, now):
        if deadline_ns is None:
            return True
        # Các lượt cùng phiên robot có cùng ngân sách. Hạn chót cho biết thứ tự gửi
        # kể cả khi một yêu cầu cũ đến sau khi yêu cầu mới đã ghi xong.
        last = self._voice_deadlines.get(session)
        if deadline_ns <= time.time_ns() or (last and deadline_ns <= last[0]):
            return False
        self._voice_deadlines[session] = (deadline_ns, now)
        return True

    def _profile(self, turns):
        profile = turns[-1].profile if turns else None
        if profile:
            recent = {row.utterance for row in turns}
            if any(ev.utterance not in recent for ev in profile.evidence.values()):
                return None
        return profile

    def calc_pending(self, session):
        with self._lock:
            self._prune(session, self.clock())
            profile = self._profile(self._sessions.get(session))
            return bool(profile and profile.question)

    def begin_calc(self, session, *, turn_deadline_ns=None):
        """Chụp lịch sử và hồ sơ cùng lúc. Chỉ lượt mới nhất được ghi trả."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            turns = self._sessions.get(session, ())
            profile = self._profile(turns)
            rule = profile if getattr(profile, 'rule_only', False) else None
            token = CalcTurn(turns[-1].sources if turns else (), rule, tuple(row.utterance for row in turns), turn_deadline_ns)
            if self._accept_deadline(session, turn_deadline_ns, now):
                self._active[session] = (token, now)
            return token, [(row.topic, row.answer) for row in turns], None if rule else profile

    def current_calc(self, session, token, prior):
        with self._lock:
            now = self.clock()
            self._prune(session, now)
            active = self._active.get(session)
            return bool(active and active[0] is token and not token.expired() and now - active[1] <= self.window_s
                        and self._profile(self._sessions.get(session)) is (token.rule or prior))

    def cancel_calc(self, session, token):
        """Hủy lượt lỗi, giữ nguyên hồ sơ trước và thời điểm hết hạn."""
        with self._lock:
            active = self._active.get(session)
            if active and active[0] is token:
                self._active.pop(session)

    def finish_calc(self, session, token, question, answer, profile, sources=(), *, utterance=None):
        with self._lock:
            active = self._active.get(session)
            if not active or active[0] is not token:
                return
            self._active.pop(session)
            now = self.clock()
            if token.expired() or now - active[1] > self.window_s:
                return
            self._prune(session, now)
            if answer is not None:
                turns = self._sessions.setdefault(session, deque(maxlen=self.max_turns))
                turns.append(MemoryEntry(now, question, answer, utterance or question, profile, tuple(dict(item) for item in sources)))
            elif self._sessions.get(session) and profile is None:
                turns = self._sessions[session]
                old = turns[-1]
                turns[-1] = MemoryEntry(old.at, old.topic, old.answer, old.utterance)

    def replace(self, session: str, turns: list[tuple[str, str]], *, answer_hashes=None) -> None:
        """Thay lịch sử của phiên bằng lịch sử do client gửi (web lưu trong cơ sở dữ liệu)."""
        with self._lock:
            now = self.clock()
            self._sweep(now)
            self._prune(session, now)
            kept = turns[-self.max_turns:]
            existing = self._sessions.get(session, ())
            has_calc = session in self._active or any(row.profile is not None for row in existing)
            if has_calc and kept and len(kept) == len(existing):
                if all(q == row.utterance and answer == row.answer for (q, answer), row in zip(kept, existing)):
                    return
                if isinstance(answer_hashes, list) and len(answer_hashes) == len(turns):
                    digest = answer_hashes[-len(kept):]
                    if all(q == row.utterance and row.answer.startswith(answer)
                           and hashlib.sha256(row.answer.encode()).hexdigest() == signature
                           for (q, answer), row, signature in zip(kept, existing, digest)):
                        return
            self._active.pop(session, None)
            if kept:
                self._sessions[session] = deque((MemoryEntry(now, q, a, q) for q, a in kept), maxlen=self.max_turns)
            else:
                self._sessions.pop(session, None)
