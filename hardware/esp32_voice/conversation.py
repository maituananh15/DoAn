"""Conversation state machine; the thread calling tick owns all transitions."""
import struct
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock

from persona import GREETING
from functools import partial

from speaker_level import EMILY_PEAK, prepare_audio


REPEAT = 'M\u00ecnh nghe ch\u01b0a r\u00f5, b\u1ea1n n\u00f3i l\u1ea1i gi\u00fap m\u00ecnh nh\u00e9.'
GOODBYE = 'C\u1ea3m \u01a1n b\u1ea1n. Khi c\u1ea7n, c\u1ee9 g\u1ecdi Hi Emily nh\u00e9.'
TIMEOUT = ('Xin l\u1ed7i, m\u00ecnh ch\u01b0a l\u1ea5y \u0111\u01b0\u1ee3c th\u00f4ng tin l\u00fac n\u00e0y. '
           'B\u1ea1n h\u1ecfi l\u1ea1i sau nh\u00e9.')
ERROR = 'Xin l\u1ed7i, h\u1ec7 th\u1ed1ng \u0111ang g\u1eb7p s\u1ef1 c\u1ed1. B\u1ea1n th\u1eed l\u1ea1i sau nh\u00e9.'
# Lần thứ hai liền nhau không nghe ra câu hỏi (thường chỉ là tiếng nền): báo rồi tắt phiên, không hỏi lại mãi.
NOT_HEARD = ('M\u00ecnh ch\u01b0a nghe \u0111\u01b0\u1ee3c c\u00e2u h\u1ecfi. '
             'Khi c\u1ea7n, c\u1ee9 g\u1ecdi Hi Emily nh\u00e9.')

FRAME_BYTES = 320 * 2
# R3 (29/11): nghe + hỏi RAG + đọc mọi đoạn đo thật đã sát 20 giây; quá hạn thì bỏ câu trả lời đúng.
# Câu đệm vẫn phát ở giây thứ 5 nên người nghe biết robot đang tìm.
AI_TIMEOUT_S = 40
# Lý do ghi vào nhật ký lượt hỏng của trang quản trị.
TIMEOUT_REASON = f'Quá {AI_TIMEOUT_S} giây chưa có câu trả lời'
ERROR_REASON = 'Dịch vụ trả lời bị lỗi'
# Giới hạn audioBegin của firmware Emily: 60 giây PCM 24000 Hz, 16 bit.
MAX_SAY_BYTES = 24000 * 2 * 60
# Đọc xong một đoạn mà đoạn sau chưa có sau chừng này giây (TTS treo): thôi trả lời, nghe tiếp.
CHUNK_GAP_S = 20
BYTES_PER_SECOND = 16000 * 2
# Dưới 0,2 giây tiếng nói (10 khung 20 ms) là tiếng động ngắn, không phải câu hỏi: bỏ qua, nghe tiếp.
MIN_VOICED_FRAMES = 10


class _TurnExecutor(ThreadPoolExecutor):
    """Cho lượt kế chạy khi một yêu cầu cũ còn treo. Báo bận ngay khi cả hai chỗ đều đang dùng."""

    def __init__(self):
        super().__init__(max_workers=2)
        self._slots = BoundedSemaphore(2)

    def submit(self, fn, /, *args, **kwargs):
        if not self._slots.acquire(blocking=False):
            raise RuntimeError('Cả hai lượt xử lý giọng nói đều đang bận.')
        try:
            future = super().submit(fn, *args, **kwargs)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _: self._slots.release())
        return future


class Conversation:
    def __init__(self, ai, wake, history, device_id='emily-01',
                 clock=time.monotonic, executor=None, speech_rms=500, level=partial(prepare_audio, peak=EMILY_PEAK)):
        self.ai = ai
        self.wake = wake
        self.history = history
        self.device_id = device_id
        self.clock = clock
        self.speech_rms = speech_rms
        # Loa robot nhỏ, firmware cắt cứng ở ±EMILY_PEAK: co cả câu xuống trước khi gửi để khỏi bị xén gây rè.
        self.level = level
        self._unclear = 0
        self._executor = executor if executor is not None else _TurnExecutor()
        # Lời nhắc và thông báo hết giờ có worker riêng.
        self._audio_executor = executor if executor is not None else ThreadPoolExecutor(max_workers=1)
        self._inputs = Queue()
        self._results = Queue()
        self._lock = Lock()
        self._actions = [('state', 'idle'), ('mic', True)]
        self._state = 'idle'
        self._mic = True
        self._epoch = 0
        self._serial = 0
        self._turn = 0
        self._playing = None
        self._wake_job = None
        self._prompt_job = None
        self._ai_job = None
        self._ai_future = None
        # Câu đã nghe được của lượt đang xử lý, để ghi lại nếu lượt này hỏng.
        self._question = ''
        # Các đoạn câu trả lời đã đọc xong, chờ phát: (sau khi phát, âm thanh, bản ghi lịch sử).
        self._parts = deque()
        # Đã phát đoạn đầu: hết hạn 40 giây và không phát câu đệm nữa.
        self._streaming = False
        # Lúc robot đọc xong một đoạn và bắt đầu chờ đoạn sau.
        self._gap_since = None
        self._wake_audio = bytearray()
        self._frames = bytearray()
        self._utterance = bytearray()
        self._session_start = True

    def feed(self, pcm16k: bytes):
        """Queue mic audio for tick; audio received while muted is discarded."""
        with self._lock:
            if self._mic and self._state in ('idle', 'listening') and pcm16k:
                self._inputs.put(('audio', self._epoch, self.clock(), bytes(pcm16k)))

    def speech_done(self, turn: int):
        self._inputs.put(('done', turn))

    def actions(self) -> list[tuple]:
        with self._lock:
            actions, self._actions = self._actions, []
        return actions

    def tick(self):
        while True:
            try:
                event = self._inputs.get_nowait()
            except Empty:
                break
            if event[0] == 'done':
                self._speech_done(event[1])
            elif event[1] == self._epoch:
                self._receive(event[3], event[2])
        self._drain_results()
        self._check_time(self.clock())
        self._drain_results()

    def _drain_results(self):
        while True:
            try:
                kind, job, result, error, completed_at = self._results.get_nowait()
            except Empty:
                break
            self._result(kind, job, result, error, completed_at)

    def _emit(self, action):
        with self._lock:
            self._actions.append(action)

    def _state_changed(self, state):
        with self._lock:
            if self._state != state:
                self._state = state
                self._epoch += 1
                self._actions.append(('state', state))

    def _mic_changed(self, enabled):
        with self._lock:
            if self._mic != enabled:
                self._mic = enabled
                self._actions.append(('mic', enabled))

    def _new_job(self):
        self._serial += 1
        return self._serial

    def _submit(self, executor, kind, job, fn, *args):
        results = self._results
        clock = self.clock

        def finished(future):
            try:
                value = future.result()
            except Exception as exc:
                results.put((kind, job, None, exc, clock()))
            else:
                results.put((kind, job, value, None, clock()))

        try:
            future = executor.submit(fn, *args)
        except Exception as exc:
            results.put((kind, job, None, exc, clock()))
            return None
        future.add_done_callback(finished)
        return future

    def _receive(self, pcm, at):
        if self._state == 'idle':
            self._wake_audio.extend(pcm)
            del self._wake_audio[:-2 * BYTES_PER_SECOND]
            if self._wake_job is None and self.wake.accept(pcm):
                self._wake_job = self._new_job()
                self._submit(self._executor, 'wake', self._wake_job,
                             self.ai.confirm_wake, bytes(self._wake_audio))
        elif self._state == 'listening':
            self._frames.extend(pcm)
            consumed = 0
            while len(self._frames) - consumed >= FRAME_BYTES:
                frame = self._frames[consumed:consumed + FRAME_BYTES]
                consumed += FRAME_BYTES
                frame_end = at - (len(self._frames) - consumed) / BYTES_PER_SECOND
                samples = struct.unpack('<320h', frame)
                # Bỏ DC của khung: mic robot có dao động tần số rất thấp ~600, lớn hơn ngưỡng dù không ai nói.
                mean = sum(samples) / 320
                voiced = sum((s - mean) ** 2 for s in samples) > 320 * self.speech_rms ** 2
                if voiced:
                    self._voiced_frames += 1
                    if self._speech_started is None:
                        self._speech_started = frame_end - 0.02
                    self._last_voice = frame_end
                    self._silent_frames = 0
                elif self._speech_started is not None:
                    self._silent_frames += 1
                if self._speech_started is not None:
                    self._utterance.extend(frame)
                    if (self._silent_frames >= 50 or
                            len(self._utterance) >= 15 * BYTES_PER_SECOND):
                        if self._end_utterance():
                            break
            del self._frames[:consumed]

    def _listen(self, seconds):
        self._frames.clear()
        self._utterance.clear()
        self._speech_started = None
        self._last_voice = None
        self._silent_frames = 0
        self._voiced_frames = 0
        self._listen_until = self.clock() + seconds
        self._mic_changed(True)
        self._state_changed('listening')

    def _say(self, pcm, after):
        self._mic_changed(False)
        self._state_changed('speaking')
        self._turn += 1
        self._playing = (self._turn, after)
        self._emit(('say', self._turn, self.level(pcm) if pcm else pcm))

    def _prompt(self, text, after):
        self._mic_changed(False)
        self._state_changed('speaking')
        self._prompt_job = self._new_job()
        self._prompt_after = after
        self._submit(self._audio_executor, 'prompt', self._prompt_job, self.ai.tts, text)

    def _speech_done(self, turn):
        if self._playing is None or turn != self._playing[0]:
            return
        _, after = self._playing
        self._playing = None
        if after in ('goodbye', 'not_heard'):
            self._go_idle()
        elif after == 'filler':
            if self._parts:
                self._deliver_answer()
            else:
                self._state_changed('thinking')
        elif after == 'more':
            if self._parts:
                self._deliver_answer()
            elif self._ai_job is None:
                # Đoạn sau lỗi: dừng sau đoạn vừa đọc, nghe câu hỏi tiếp.
                self._listen(10)
            else:
                # Đoạn sau đang tạo; giữ mic tắt, phát ngay khi có.
                self._gap_since = self.clock()
        else:
            self._listen(20 if after in ('greeting', 'repeat') else 10)

    def _go_idle(self):
        self._wake_audio.clear()
        self.wake.reset()
        self._state_changed('idle')
        self._mic_changed(True)

    def _end_utterance(self):
        """Gửi câu vừa nghe đi trả lời; tiếng động quá ngắn thì bỏ và nghe tiếp. Trả True nếu đã gửi."""
        if self._voiced_frames >= MIN_VOICED_FRAMES:
            self._start_answer()
            return True
        self._utterance.clear()
        self._speech_started = None
        self._last_voice = None
        self._silent_frames = 0
        self._voiced_frames = 0
        return False

    def _start_answer(self):
        pcm = bytes(self._utterance)
        self._utterance.clear()
        self._mic_changed(False)
        self._state_changed('thinking')
        self._thinking_since = self.clock()
        self._question = ''
        self._filler_requested = False
        self._parts.clear()
        self._streaming = False
        self._gap_since = None
        self._ai_job = job = self._new_job()
        self._ai_future = self._submit(self._executor, 'answer', job, self._answer, pcm, job,
                                       self._unclear >= 1, self._thinking_since)

    def _answer(self, pcm, job, give_up=False, since=None):
        # Đến đoạn đầu tiên, mọi lần gọi HTTP chỉ chờ trong phần còn lại của AI_TIMEOUT_S; tác vụ đã bị
        # hủy (hết giờ, người dùng ngắt) dừng ngay sau bước đang chạy để nhả worker cho câu kế tiếp.
        budget = AI_TIMEOUT_S - (self.clock() - since) if since is not None else AI_TIMEOUT_S
        with self.ai.until(max(0.0, budget)):
            transcript = self.ai.transcribe(pcm)
            if job != self._ai_job:
                return None
            text = transcript.get('text', '').strip()
            if transcript.get('needs_repeat') or not text:
                if give_up:
                    return ('not_heard', self.ai.tts(NOT_HEARD), None)
                return ('repeat', self.ai.tts(REPEAT), None)
            self._question = text
            reply = self.ai.chat(text)
            if job != self._ai_job:
                return None
            chunks = reply.get('chunks') or [reply['answer']]
            record = {'question': reply.get('question', text),
                      'answer': reply['answer'], 'sources': reply.get('sources', [])}
            first = self.ai.tts(chunks[0])[:MAX_SAY_BYTES]
        if len(chunks) == 1:
            return ('answer', first, record)
        # Phát dần: đọc xong đoạn nào gửi đoạn đó, đoạn sau tạo trong lúc robot đang nói.
        # Mỗi đoạn là một lần phát; firmware giới hạn 60 giây cho mỗi lần.
        self._results.put(('part', job, ('more', first, record), None, self.clock()))
        for chunk in chunks[1:-1]:
            if job != self._ai_job:
                return None
            self._results.put(('part', job, ('more', self.ai.tts(chunk)[:MAX_SAY_BYTES], None),
                               None, self.clock()))
        if job != self._ai_job:
            return None
        return ('answer', self.ai.tts(chunks[-1])[:MAX_SAY_BYTES], None)

    def _deliver_answer(self):
        after, pcm, record = self._parts.popleft()
        self._gap_since = None
        self._unclear = self._unclear + 1 if after == 'repeat' else 0
        if record is not None:
            self.history.append({**record, 'device_id': self.device_id,
                                 'time': datetime.now().astimezone().isoformat(),
                                 'session_start': self._session_start,
                                 'duration_ms': round((self.clock() - self._thinking_since) * 1000)})
            self._session_start = False
        self._say(pcm, after)

    def _turn_failed(self, reason, prompt, after):
        report = getattr(self.history, 'failed', None)
        if report is not None:
            report({'device_id': self.device_id, 'question': self._question, 'reason': reason})
        self._cancel_ai()
        self._prompt(prompt, after)

    def _cancel_ai(self):
        # Invalidate before cancelling: cancellation itself can enqueue a result.
        self._ai_job = None
        if self._ai_future is not None:
            self._ai_future.cancel()
            self._ai_future = None
        self._parts.clear()
        self._streaming = False
        self._gap_since = None
        if self._playing is not None:
            self._emit(('cancel', self._playing[0]))
            self._playing = None

    def _check_time(self, now):
        if self._ai_job is not None and not self._streaming:
            elapsed = now - self._thinking_since
            if elapsed >= AI_TIMEOUT_S - 1e-9:
                self._turn_failed(TIMEOUT_REASON, TIMEOUT, 'timeout')
            elif elapsed >= 5 - 1e-9 and not self._filler_requested:
                self._filler_requested = True
                self._submit(self._audio_executor, 'filler', self._ai_job, self.ai.filler)
        elif (self._ai_job is not None and self._playing is None and self._gap_since is not None
              and now - self._gap_since >= CHUNK_GAP_S - 1e-9):
            self._cancel_ai()
            self._listen(10)
        elif self._state == 'listening':
            if self._speech_started is None:
                if now >= self._listen_until - 1e-9:
                    self._prompt(GOODBYE, 'goodbye')
            elif (now - self._last_voice >= 1 - 1e-9 or
                  now - self._speech_started >= 15 - 1e-9):
                self._end_utterance()

    def _result(self, kind, job, result, error, completed_at):
        if kind == 'wake' and job == self._wake_job:
            self._wake_job = None
            self._wake_audio.clear()
            if error is None and result:
                self._session_start = True
                self._unclear = 0
                self._prompt(GREETING, 'greeting')
            else:
                self.wake.reset()
        elif kind == 'prompt' and job == self._prompt_job:
            self._prompt_job = None
            if error is None:
                self._say(result, self._prompt_after)
            elif self._prompt_after == 'goodbye':
                # Không đọc được câu chào kết: vẫn kết thúc phiên, không lặp.
                self._go_idle()
            elif self._prompt_after == 'error':
                self._listen(10)
            else:
                self._prompt(ERROR, 'error')
        elif kind == 'filler' and error is not None and job == self._ai_job:
            # Câu đệm chỉ là phụ: lỗi thì bỏ qua, câu trả lời vẫn chạy tiếp.
            pass
        elif kind in ('answer', 'part', 'filler') and job == self._ai_job:
            # Judge the worker's finish time, even if tick itself was delayed.
            if not self._streaming and completed_at - self._thinking_since >= AI_TIMEOUT_S - 1e-9:
                self._turn_failed(TIMEOUT_REASON, TIMEOUT, 'timeout')
            elif error is not None and self._streaming:
                # Robot đang đọc câu trả lời: không chen câu báo lỗi, dừng sau đoạn đang đọc.
                self._ai_job = self._ai_future = None
                if self._playing is None:
                    self._listen(10)
            elif error is not None:
                self._turn_failed(ERROR_REASON, ERROR, 'error')
            elif kind == 'filler':
                if result is not None and not self._streaming:
                    self._say(result, 'filler')
            elif result is not None:
                if kind == 'answer':
                    self._ai_job = None
                    self._ai_future = None
                self._streaming = True
                self._parts.append(result)
                if self._playing is None:
                    self._deliver_answer()
