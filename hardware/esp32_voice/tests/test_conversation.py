from contextlib import contextmanager
import struct
import sys
import threading
import unittest
import unittest.mock
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_client import AIUnavailable
from persona import GREETING
from conversation import AI_TIMEOUT_S


REPEAT = 'M\u00ecnh nghe ch\u01b0a r\u00f5, b\u1ea1n n\u00f3i l\u1ea1i gi\u00fap m\u00ecnh nh\u00e9.'
GOODBYE = 'C\u1ea3m \u01a1n b\u1ea1n. Khi c\u1ea7n, c\u1ee9 g\u1ecdi Hi Emily nh\u00e9.'
TIMEOUT = ('Xin l\u1ed7i, m\u00ecnh ch\u01b0a l\u1ea5y \u0111\u01b0\u1ee3c th\u00f4ng tin l\u00fac n\u00e0y. '
           'B\u1ea1n h\u1ecfi l\u1ea1i sau nh\u00e9.')
ERROR = 'Xin l\u1ed7i, h\u1ec7 th\u1ed1ng \u0111ang g\u1eb7p s\u1ef1 c\u1ed1. B\u1ea1n th\u1eed l\u1ea1i sau nh\u00e9.'
NOT_HEARD = 'M\u00ecnh ch\u01b0a nghe \u0111\u01b0\u1ee3c c\u00e2u h\u1ecfi. Khi c\u1ea7n, c\u1ee9 g\u1ecdi Hi Emily nh\u00e9.'


def same(data):
    return data


def pcm(value, frames=1):
    # Sóng vuông ±value: RMS bằng value, không có DC (bộ nhận tiếng nói bỏ DC của từng khung).
    return struct.pack('<hh', value, -value) * (160 * frames)


def drifting(dc, ac, frames):
    """Tiếng nền mic robot đo 01/12: lệch DC lớn (~600) nhưng phần dao động nhỏ (~80)."""
    return struct.pack('<hh', dc + ac, dc - ac) * (160 * frames)


def spoken(text):
    return text.encode('utf-16le')


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Executor:
    """Hold running jobs without blocking, then complete them in any order."""

    def __init__(self):
        self.hold = False
        self.pending = []

    def submit(self, fn, *args):
        future = Future()
        future.set_running_or_notify_cancel()
        job = (future, fn, args)
        if self.hold:
            self.pending.append(job)
        else:
            self.execute(job)
        return future

    def execute(self, job):
        future, fn, args = job
        try:
            future.set_result(fn(*args))
        except Exception as exc:
            future.set_exception(exc)

    def finish(self, index=0):
        self.execute(self.pending.pop(index))


class AI:
    def __init__(self):
        self.detected = True
        self.confirmed = []
        self.transcribed = []
        self.chats = []
        self.tts_texts = []
        self.filler_calls = 0
        self.filler_pcm = pcm(42)
        self.transcript = {'text': 'Hoi BHXH', 'needs_repeat': False}
        self.reply = {'question': 'Hoi BHXH', 'answer': 'Phan mot. Phan hai.',
                      'chunks': ['Phan mot.', 'Phan hai.'],
                      'sources': [{'id': 'luat-1'}]}
        self.errors = {}
        self.budgets = []

    def fail(self, operation):
        if operation in self.errors:
            raise self.errors[operation]

    def confirm_wake(self, data):
        self.confirmed.append(data)
        self.fail('confirm')
        return self.detected

    def transcribe(self, data):
        self.transcribed.append(data)
        self.fail('transcribe')
        return self.transcript

    @contextmanager
    def until(self, seconds):
        self.budgets.append(seconds)
        yield

    def chat(self, text):
        self.chats.append(text)
        self.fail('chat')
        return self.reply

    def tts(self, text):
        self.tts_texts.append(text)
        self.fail('tts')
        self.fail(text)
        return spoken(text)

    def filler(self):
        self.filler_calls += 1
        self.fail('filler')
        return self.filler_pcm


class Wake:
    def __init__(self):
        self.detected = False
        self.received = []
        self.resets = 0

    def accept(self, data):
        self.received.append(data)
        return self.detected

    def reset(self):
        self.resets += 1
        self.detected = False


class ConversationTests(unittest.TestCase):
    def setUp(self):
        from conversation import Conversation
        self.clock = Clock()
        self.ai = AI()
        self.wake = Wake()
        self.history = []
        self.executor = Executor()
        self.conversation = Conversation(
            self.ai, self.wake, self.history, clock=self.clock,
            executor=self.executor, level=same)
        self.assertEqual(self.conversation.actions(),
                         [('state', 'idle'), ('mic', True)])

    def tick(self, seconds=0):
        self.clock.advance(seconds)
        self.conversation.tick()
        return self.conversation.actions()

    def feed(self, data, seconds=0.02):
        self.clock.advance(seconds)
        self.conversation.feed(data)
        self.conversation.tick()
        return self.conversation.actions()

    def say(self, actions, expected):
        sayings = [a for a in actions if a[0] == 'say']
        self.assertEqual(len(sayings), 1, actions)
        self.assertEqual(sayings[0][2], expected)
        return sayings[0][1]

    def done(self, turn):
        self.conversation.speech_done(turn)
        return self.tick()

    def greet(self):
        self.wake.detected = True
        actions = self.feed(pcm(1000))
        turn = self.say(actions, spoken(GREETING))
        self.assertEqual(actions[:2], [('mic', False), ('state', 'speaking')])
        return turn

    def listen(self):
        turn = self.greet()
        self.assertEqual(self.done(turn), [('mic', True), ('state', 'listening')])
        return turn

    def question(self):
        self.feed(pcm(1000, 100), 2)
        return self.feed(pcm(0, 50), 1)

    def slow_question(self):
        self.listen()
        self.executor.hold = True
        self.assertEqual(self.question(), [('mic', False), ('state', 'thinking')])
        self.executor.hold = False

    def answer(self):
        actions = self.question()
        self.assertEqual(actions[:2], [('mic', False), ('state', 'thinking')])
        # Câu trả lời phát từng đoạn: đoạn đầu ngay, đoạn sau khi robot báo đọc xong đoạn trước.
        first = self.say(actions, spoken('Phan mot.'))
        return self.say(self.done(first), spoken('Phan hai.'))

    def test_wake_then_greet_then_listen(self):
        turn = self.listen()
        self.assertEqual(turn, 1)
        self.assertEqual(self.ai.confirmed, [pcm(1000)])
        self.assertEqual(self.history, [])
        self.assertEqual(self.conversation.actions(), [])

    def test_question_answer_history(self):
        self.listen()
        before = datetime.now().astimezone()
        turn = self.answer()
        after = datetime.now().astimezone()
        self.assertEqual(turn, 3)  # lời chào, đoạn một, đoạn hai
        self.assertEqual(self.ai.chats, ['Hoi BHXH'])
        self.assertEqual(self.ai.transcribed, [pcm(1000, 100) + pcm(0, 50)])
        record = dict(self.history[0])
        timestamp = datetime.fromisoformat(record.pop('time'))
        self.assertLessEqual(before, timestamp)
        self.assertLessEqual(timestamp, after)
        self.assertEqual(record, {
            'device_id': 'emily-01', 'question': 'Hoi BHXH',
            'answer': 'Phan mot. Phan hai.', 'sources': [{'id': 'luat-1'}],
            'session_start': True, 'duration_ms': 0})
        self.assertEqual(self.done(turn), [('mic', True), ('state', 'listening')])

    def test_history_records_wait_until_answer_starts(self):
        self.slow_question()
        filler = next(a[1] for a in self.tick(5) if a[0] == 'say')
        self.executor.finish()
        self.tick(2)
        self.done(filler)
        self.assertEqual(self.history[0]['duration_ms'], 7000)

    def recording_failures(self):
        class History(list):
            def __init__(self):
                super().__init__()
                self.failures = []

            def failed(self, entry):
                self.failures.append(entry)

        self.history = self.conversation.history = History()
        return self.history.failures

    def test_ai_error_is_reported_with_question(self):
        failures = self.recording_failures()
        self.listen()
        self.ai.errors['chat'] = AIUnavailable('offline')
        self.say(self.question(), spoken(ERROR))
        self.assertEqual(failures, [{'device_id': 'emily-01', 'question': 'Hoi BHXH', 'reason': 'Dịch vụ trả lời bị lỗi'}])
        self.assertEqual(self.history, [])

    def test_speech_recognition_error_is_reported_without_question(self):
        failures = self.recording_failures()
        self.listen()
        self.ai.errors['transcribe'] = AIUnavailable('offline')
        self.say(self.question(), spoken(ERROR))
        self.assertEqual([f['question'] for f in failures], [''])

    def test_timeout_is_reported_once(self):
        failures = self.recording_failures()
        self.slow_question()
        self.tick(AI_TIMEOUT_S)
        self.executor.finish()
        self.tick(1)
        self.assertEqual([f['reason'] for f in failures], [f'Quá {AI_TIMEOUT_S} giây chưa có câu trả lời'])

    def test_no_speech_20s_goodbye(self):
        self.listen()
        self.assertEqual(self.tick(19.99), [])
        turn = self.say(self.tick(0.01), spoken(GOODBYE))
        self.assertEqual(self.done(turn), [('state', 'idle'), ('mic', True)])
        self.assertEqual(self.wake.resets, 1)
        self.assertEqual(self.history, [])

    def test_follow_up_10s(self):
        self.listen()
        self.done(self.answer())
        self.tick(8)
        self.done(self.answer())
        self.assertEqual([r['session_start'] for r in self.history], [True, False])
        self.assertEqual(len(self.ai.confirmed), 1)
        self.assertEqual(self.tick(9.99), [])
        turn = self.say(self.tick(0.01), spoken(GOODBYE))
        self.done(turn)
        self.listen()
        self.answer()
        self.assertTrue(self.history[-1]['session_start'])

    def test_filler_after_5s_once(self):
        self.slow_question()
        self.assertEqual(self.tick(4.99), [])
        filler = self.say(self.tick(0.01), self.ai.filler_pcm)
        self.assertEqual(self.tick(1), [])
        self.executor.finish()
        self.assertEqual(self.tick(1), [])
        self.assertEqual(self.history, [])
        answer = self.say(self.done(filler), spoken('Phan mot.'))
        self.assertGreater(answer, filler)
        self.assertEqual(self.ai.filler_calls, 1)
        self.assertEqual(len(self.history), 1)
        self.done(answer)

    def test_filler_error_keeps_answer(self):
        self.slow_question()
        self.ai.errors['filler'] = AIUnavailable('offline')
        actions = self.tick(5)
        self.assertFalse(any(a[0] == 'say' for a in actions), actions)
        self.assertEqual(self.ai.filler_calls, 1)
        self.executor.finish()
        self.say(self.tick(1), spoken('Phan mot.'))
        self.assertEqual(len(self.history), 1)

    def test_goodbye_tts_failure_goes_idle(self):
        self.listen()
        self.ai.errors[GOODBYE] = AIUnavailable('offline')
        resets = self.wake.resets
        actions = self.tick(20)
        self.assertIn(('state', 'idle'), actions)
        self.assertFalse(any(a[0] == 'say' for a in actions), actions)
        self.assertEqual(self.wake.resets, resets + 1)
        self.assertEqual(self.tick(30), [])

    def test_filler_done_keeps_mic_off_until_answer(self):
        self.slow_question()
        filler = self.say(self.tick(5), self.ai.filler_pcm)
        self.assertEqual(self.done(filler), [('state', 'thinking')])
        self.assertEqual(self.tick(1), [])
        self.executor.finish()
        self.say(self.tick(), spoken('Phan mot.'))
        self.assertEqual(self.ai.filler_calls, 1)

    def test_missing_filler_is_not_retried(self):
        self.ai.filler_pcm = None
        self.slow_question()
        self.assertEqual(self.tick(5), [])
        self.assertEqual(self.tick(5), [])
        self.assertEqual(self.ai.filler_calls, 1)

    def test_ai_timeout_leaves_room_for_rag_and_tts(self):
        # R3 (29/11): đo thật, nghe 1,7 giây + hỏi 6–9 giây + đọc 6–9 giây đã sát 20 giây; quá hạn thì robot bỏ câu
        # trả lời đúng và chỉ nói xin lỗi. Câu đệm vẫn phát ở giây thứ 5.
        self.assertEqual(AI_TIMEOUT_S, 40)
        self.slow_question()
        filler = self.say(self.tick(5), self.ai.filler_pcm)
        self.assertEqual(self.tick(20), [])
        self.executor.finish()
        self.assertEqual(self.tick(), [])
        self.say(self.done(filler), spoken('Phan mot.'))
        self.assertEqual(len(self.history), 1)
        self.assertNotIn(TIMEOUT, self.ai.tts_texts)

    def test_answer_audio_kept_within_robot_limit(self):
        # Firmware từ chối và ngắt kết nối khi một lần phát quá 60 giây (24000 Hz, 16 bit). Câu trả lời phát từng
        # đoạn nên mỗi lần phát được cắt theo giới hạn, các đoạn sau vẫn được đọc.
        import conversation
        self.assertEqual(conversation.MAX_SAY_BYTES, 24000 * 2 * 60)
        limit = len(spoken('Phan mot.')) - 2
        with unittest.mock.patch.object(conversation, 'MAX_SAY_BYTES', limit):
            self.listen()
            first = self.say(self.question(), spoken('Phan mot.')[:limit])
            self.say(self.done(first), spoken('Phan hai.')[:limit])
        self.assertEqual(self.history[-1]['answer'], 'Phan mot. Phan hai.')

    def test_late_answer_dropped(self):
        self.slow_question()
        filler = self.say(self.tick(5), self.ai.filler_pcm)
        actions = self.tick(AI_TIMEOUT_S - 5)
        self.assertIn(('cancel', filler), actions)
        timeout = self.say(actions, spoken(TIMEOUT))
        self.assertEqual(self.done(filler), [])
        self.assertEqual(self.done(timeout), [('mic', True), ('state', 'listening')])
        self.executor.finish()
        self.assertEqual(self.tick(5), [])
        self.assertEqual(self.history, [])
        self.say(self.tick(5), spoken(GOODBYE))

    def test_late_answer_cannot_replace_new_question(self):
        self.slow_question()
        self.done(self.say(self.tick(AI_TIMEOUT_S), spoken(TIMEOUT)))
        self.answer()
        self.assertEqual(len(self.history), 1)
        self.executor.finish()
        self.assertEqual(self.tick(), [])
        self.assertEqual(len(self.history), 1)

    def test_stale_job_stops_before_chat_and_tts(self):
        # Hết giờ thì tác vụ cũ thôi gọi chat/TTS, nhả worker cho câu hỏi kế tiếp.
        self.slow_question()
        self.done(self.say(self.tick(AI_TIMEOUT_S), spoken(TIMEOUT)))
        chats, tts = list(self.ai.chats), list(self.ai.tts_texts)
        self.executor.finish()
        self.assertEqual(self.ai.chats, chats)
        self.assertEqual(self.ai.tts_texts, tts)

    def test_answer_runs_within_robot_deadline(self):
        self.slow_question()
        self.executor.finish()
        self.assertEqual(self.ai.budgets, [AI_TIMEOUT_S])

    def test_answer_completed_before_deadline_survives_delayed_tick(self):
        self.slow_question()
        self.clock.advance(AI_TIMEOUT_S - 1)
        self.executor.finish()
        self.say(self.tick(2), spoken('Phan mot.'))
        self.assertEqual(len(self.history), 1)
        self.assertNotIn(TIMEOUT, self.ai.tts_texts)

    def test_answer_completed_after_deadline_is_dropped_before_next_tick(self):
        self.slow_question()
        self.clock.advance(AI_TIMEOUT_S + 1)
        self.executor.finish()
        self.say(self.tick(), spoken(TIMEOUT))
        self.assertEqual(self.history, [])

    def test_late_filler_dropped(self):
        self.slow_question()
        self.executor.hold = True
        self.assertEqual(self.tick(5), [])
        self.executor.hold = False
        self.executor.finish(0)
        self.say(self.tick(), spoken('Phan mot.'))
        self.executor.finish(0)
        self.assertEqual(self.tick(), [])

    def test_no_wake_while_speaking(self):
        greeting = self.greet()
        received = list(self.wake.received)
        self.assertEqual(self.feed(pcm(2000, 100), 2), [])
        self.assertEqual(self.wake.received, received)
        self.assertEqual(self.ai.transcribed, [])
        self.done(greeting)
        self.assertEqual(self.tick(1), [])
        self.assertEqual(self.ai.transcribed, [])

    def test_ai_error_speaks_error(self):
        for stage in ('transcribe', 'chat', 'Phan mot.'):
            for error in (AIUnavailable('offline'), ValueError('invalid')):
                with self.subTest(stage=stage, error=type(error)):
                    self.setUp()
                    self.listen()
                    self.ai.errors[stage] = error
                    turn = self.say(self.question(), spoken(ERROR))
                    self.assertEqual(self.history, [])
                    self.assertEqual(self.done(turn), [('mic', True), ('state', 'listening')])
                    self.assertEqual(self.tick(9.99), [])
                    self.say(self.tick(0.01), spoken(GOODBYE))

    def test_error_tts_failure_returns_to_listening(self):
        self.listen()
        self.ai.errors['tts'] = AIUnavailable('offline')
        actions = self.question()
        self.assertFalse(any(a[0] == 'say' for a in actions))
        self.assertEqual(actions[-2:], [('mic', True), ('state', 'listening')])
        self.assertEqual(self.history, [])
        self.ai.errors.clear()
        self.say(self.tick(10), spoken(GOODBYE))

    def test_wake_rejected_by_confirm(self):
        for error in (None, AIUnavailable('offline'), ValueError('invalid')):
            with self.subTest(error=error):
                self.setUp()
                self.ai.detected = False
                if error:
                    self.ai.errors['confirm'] = error
                self.wake.detected = True
                self.assertEqual(self.feed(pcm(1000)), [])
                self.assertEqual(self.wake.resets, 1)
                self.assertEqual(self.ai.tts_texts, [])
                self.assertEqual(self.history, [])
                self.ai.errors.clear()
                self.ai.detected = True
                self.listen()

    def test_unclear_asks_repeat(self):
        for transcript in ({'text': 'Hoi', 'needs_repeat': True},
                           {'text': '   ', 'needs_repeat': False}):
            with self.subTest(transcript=transcript):
                self.setUp()
                self.listen()
                self.ai.transcript = transcript
                turn = self.say(self.question(), spoken(REPEAT))
                self.assertEqual(self.ai.chats, [])
                self.assertEqual(self.history, [])
                self.done(turn)
                self.assertEqual(self.tick(19.99), [])
                self.say(self.tick(0.01), spoken(GOODBYE))

    def test_second_unclear_question_ends_session(self):
        # Không ai nói (chỉ tiếng nền) thì robot không hỏi lại mãi: lần thứ hai báo rồi tắt phiên.
        self.listen()
        self.ai.transcript = {'text': '', 'needs_repeat': True}
        self.done(self.say(self.question(), spoken(REPEAT)))
        turn = self.say(self.question(), spoken(NOT_HEARD))
        self.assertEqual(self.done(turn), [('state', 'idle'), ('mic', True)])
        self.assertEqual(self.wake.resets, 1)
        self.assertEqual(self.ai.chats, [])
        self.assertEqual(self.history, [])

    def test_clear_question_resets_unclear_count(self):
        self.listen()
        self.ai.transcript = {'text': '', 'needs_repeat': True}
        self.done(self.say(self.question(), spoken(REPEAT)))
        self.ai.transcript = {'text': 'Hoi BHXH', 'needs_repeat': False}
        self.assertEqual(self.done(self.answer()), [('mic', True), ('state', 'listening')])
        self.ai.transcript = {'text': '', 'needs_repeat': True}
        self.say(self.question(), spoken(REPEAT))

    def test_new_session_resets_unclear_count(self):
        self.listen()
        self.ai.transcript = {'text': '', 'needs_repeat': True}
        self.done(self.say(self.question(), spoken(REPEAT)))
        self.done(self.say(self.question(), spoken(NOT_HEARD)))
        self.listen()
        self.say(self.question(), spoken(REPEAT))

    def test_stale_speech_done_ignored(self):
        greeting = self.listen()
        answer = self.answer()
        self.assertEqual(self.done(greeting), [])
        self.assertEqual(self.done(answer + 100), [])
        self.assertEqual(self.done(answer), [('mic', True), ('state', 'listening')])
        self.tick(9)
        self.assertEqual(self.done(answer), [])
        self.say(self.tick(1), spoken(GOODBYE))

    def test_wake_buffer_retains_only_last_two_seconds(self):
        self.feed(pcm(1, 75), 1.5)
        self.feed(pcm(2, 75), 1.5)
        self.wake.detected = True
        self.feed(pcm(3, 25), 0.5)
        self.assertEqual(self.ai.confirmed, [pcm(2, 75) + pcm(3, 25)])

    def test_pending_confirmation_is_not_submitted_twice(self):
        self.executor.hold = True
        self.wake.detected = True
        self.assertEqual(self.feed(pcm(1000)), [])
        self.assertEqual(self.feed(pcm(1000)), [])
        self.assertEqual(len(self.executor.pending), 1)
        self.executor.hold = False
        self.executor.finish()
        self.assertEqual(self.conversation.actions(), [])
        self.say(self.tick(), spoken(GREETING))

    def test_only_tick_changes_state(self):
        self.wake.detected = True
        self.conversation.feed(pcm(1000))
        self.assertEqual(self.conversation.actions(), [])
        turn = self.say(self.tick(), spoken(GREETING))
        self.conversation.speech_done(turn)
        self.assertEqual(self.conversation.actions(), [])
        self.assertEqual(self.tick(), [('mic', True), ('state', 'listening')])

    def test_vad_requires_strict_rms_threshold(self):
        self.listen()
        self.feed(pcm(500, 100), 2)
        self.assertEqual(self.tick(1), [])
        self.assertEqual(self.ai.transcribed, [])
        self.feed(pcm(501, 10), 0.2)
        self.say(self.tick(1), spoken('Phan mot.'))

    def test_mic_dc_offset_is_not_speech(self):
        self.listen()
        for _ in range(19):
            self.feed(drifting(800, 80, 50), 1)
        self.assertEqual(self.ai.transcribed, [])
        self.say(self.tick(1), spoken(GOODBYE))

    def test_short_noise_burst_is_not_a_question(self):
        # Log 01/12: vài khung tiếng nền vượt ngưỡng rồi im 1 giây bị gửi đi nhận dạng, robot hỏi lại vô cớ.
        self.listen()
        self.feed(pcm(2000, 3), 0.06)
        self.assertEqual(self.feed(pcm(0, 50), 1), [])
        self.assertEqual(self.tick(1), [])
        self.assertEqual(self.ai.transcribed, [])
        self.feed(pcm(1000, 100), 2)
        self.say(self.feed(pcm(0, 50), 1), spoken('Phan mot.'))
        self.assertEqual(self.ai.transcribed, [pcm(1000, 100) + pcm(0, 50)])

    def test_short_noise_burst_still_ends_with_goodbye(self):
        self.listen()
        self.feed(pcm(2000, 3), 10)
        self.feed(pcm(0, 50), 1)
        self.assertEqual(self.tick(8.99), [])
        self.say(self.tick(0.01), spoken(GOODBYE))

    def test_split_pcm_frames_preserve_samples(self):
        self.listen()
        voice = pcm(-1000, 10)
        for fragment in (voice[:1], voice[1:317], voice[317:]):
            self.feed(fragment, 0)
        self.say(self.feed(pcm(0, 50), 1), spoken('Phan mot.'))
        self.assertEqual(self.ai.transcribed, [voice + pcm(0, 50)])

    def test_short_silence_does_not_end_question(self):
        self.listen()
        self.feed(pcm(1000, 10), 0.2)
        self.assertEqual(self.feed(pcm(0, 49), 0.98), [])
        self.feed(pcm(1000))
        self.assertEqual(self.tick(0.99), [])
        self.say(self.tick(0.01), spoken('Phan mot.'))

    def test_long_speech_is_cut_at_fifteen_seconds(self):
        self.listen()
        self.assertEqual(self.feed(pcm(1000, 749), 14.98), [])
        self.say(self.feed(pcm(1000)), spoken('Phan mot.'))
        self.assertEqual(len(self.ai.transcribed[0]), 16000 * 2 * 15)

    def test_two_stalled_turns_do_not_accumulate_queued_audio(self):
        from conversation import Conversation
        ai, clock = AI(), Clock()
        entered = [threading.Event(), threading.Event()]
        release = threading.Event()
        calls = []

        def chat(text):
            slot = len(calls)
            calls.append(text)
            entered[slot].set()
            release.wait(4)
            return ai.reply

        ai.chat = chat
        conv = Conversation(ai, self.wake, [], clock=clock)
        try:
            for current in entered:
                conv._start_answer()
                self.assertTrue(current.wait(1))
                clock.advance(AI_TIMEOUT_S)
                conv._check_time(clock())
            for _ in range(4):
                conv._start_answer()
                conv.tick()
                self.assertEqual(conv._prompt_after, 'error')
            self.assertEqual(len(ai.transcribed), 2)
            release.set()
            conv._executor.shutdown(wait=True)
            conv.tick()
            self.assertEqual(conv.history, [])
            self.assertNotIn('Phan mot.', ai.tts_texts)
        finally:
            release.set()
            conv._executor.shutdown(wait=True)
            conv._audio_executor.shutdown(wait=True)

    def test_default_workers_do_not_block_filler_or_timeout(self):
        from conversation import Conversation
        entered = threading.Event()
        release = threading.Event()
        original = self.ai.chat

        def slow_chat(text):
            if not entered.is_set():
                entered.set()
                if not release.wait(3):
                    raise AIUnavailable('test wait expired')
            return original(text)

        self.ai.chat = slow_chat
        self.conversation = Conversation(self.ai, self.wake, self.history, clock=self.clock, level=same)
        self.conversation.actions()
        self.addCleanup(release.set)
        self.wake.detected = True
        self.conversation.feed(pcm(1000))

        def wait_say(expected):
            for _ in range(200):
                self.conversation.tick()
                actions = self.conversation.actions()
                if any(a[0] == 'say' for a in actions):
                    return self.say(actions, expected)
                threading.Event().wait(0.005)
            self.fail('worker did not produce speech')

        greeting = wait_say(spoken(GREETING))
        self.done(greeting)
        self.question()
        self.assertTrue(entered.wait(1))
        self.clock.advance(5)
        filler = wait_say(self.ai.filler_pcm)
        self.clock.advance(AI_TIMEOUT_S - 5)
        timeout = wait_say(spoken(TIMEOUT))
        self.assertGreater(timeout, filler)
        self.done(timeout)
        self.assertEqual(self.history, [])
        self.ai.reply = {'answer': 'Lượt sau.', 'chunks': ['Lượt sau.']}
        actions = self.question()
        if any(action[0] == 'say' for action in actions):
            self.say(actions, spoken('Lượt sau.'))
        else:
            wait_say(spoken('Lượt sau.'))
        self.assertFalse(release.is_set())
        release.set()
        self.conversation._executor.shutdown(wait=True)
        self.conversation._audio_executor.shutdown(wait=True)
        self.tick()
        self.assertEqual([row['answer'] for row in self.history], ['Lượt sau.'])
        self.assertEqual(self.ai.tts_texts.count('Lượt sau.'), 1)

    # Robot phát đoạn đầu ngay, các đoạn sau tạo trong lúc đang nói (29/11: chờ 8–10 giây mới nói).

    def test_answer_is_spoken_chunk_by_chunk(self):
        self.listen()
        first = self.say(self.question(), spoken('Phan mot.'))
        self.assertEqual(len(self.history), 1)
        second = self.say(self.done(first), spoken('Phan hai.'))
        self.assertEqual(self.done(second), [('mic', True), ('state', 'listening')])
        self.assertEqual(len(self.history), 1)

    def test_mic_stays_off_between_chunks(self):
        self.listen()
        first = self.say(self.question(), spoken('Phan mot.'))
        actions = self.done(first)
        self.assertNotIn(('mic', True), actions)
        self.assertNotIn(('state', 'listening'), actions)

    def test_later_chunk_failure_ends_answer_without_error_message(self):
        self.ai.errors['Phan hai.'] = AIUnavailable('TTS lỗi')
        self.listen()
        first = self.say(self.question(), spoken('Phan mot.'))
        self.assertEqual(self.done(first), [('mic', True), ('state', 'listening')])
        self.assertNotIn(ERROR, self.ai.tts_texts)

    def test_long_answer_is_not_cut_by_the_ai_deadline(self):
        # Hạn 40 giây là cho tới khi robot bắt đầu nói; đoạn sau xong muộn vẫn được đọc.
        original = self.ai.tts
        def slow_tts(text):
            if text == 'Phan hai.':
                self.clock.advance(AI_TIMEOUT_S + 5)
            return original(text)
        self.ai.tts = slow_tts
        self.listen()
        first = self.say(self.question(), spoken('Phan mot.'))
        self.say(self.done(first), spoken('Phan hai.'))
        self.assertNotIn(TIMEOUT, self.ai.tts_texts)

    def test_no_filler_once_answer_started(self):
        self.listen()
        self.say(self.question(), spoken('Phan mot.'))
        self.assertEqual(self.tick(6), [])
        self.assertEqual(self.ai.filler_calls, 0)

    def test_finished_chunk_waits_silently_for_the_next(self):
        # Robot đọc xong đoạn đầu khi đoạn sau chưa tạo xong: im, mic vẫn tắt, có đoạn sau là phát.
        from conversation import Conversation
        gate = threading.Event()
        original = self.ai.tts

        def gated_tts(text):
            if text == 'Phan hai.' and not gate.wait(3):
                raise AIUnavailable('test wait expired')
            return original(text)

        self.ai.tts = gated_tts
        self.conversation = Conversation(self.ai, self.wake, self.history, clock=self.clock, level=same)
        self.conversation.actions()
        self.addCleanup(gate.set)

        def wait_say(expected):
            for _ in range(200):
                self.conversation.tick()
                actions = self.conversation.actions()
                if any(a[0] == 'say' for a in actions):
                    return self.say(actions, expected)
                threading.Event().wait(0.005)
            self.fail('worker did not produce speech')

        self.wake.detected = True
        self.conversation.feed(pcm(1000))
        self.done(wait_say(spoken(GREETING)))
        self.question()
        first = wait_say(spoken('Phan mot.'))
        actions = self.done(first)
        self.assertNotIn(('mic', True), actions)
        self.assertFalse(any(a[0] == 'say' for a in actions))
        gate.set()
        self.done(wait_say(spoken('Phan hai.')))
        self.assertEqual(len(self.history), 1)


    def test_stalled_next_chunk_ends_the_answer(self):
        # Rà soát 29/11: TTS treo giữa câu trả lời thì robot im, mic tắt tới 70 giây. Giờ tự thôi và nghe tiếp.
        from conversation import Conversation, CHUNK_GAP_S
        gate = threading.Event()
        original = self.ai.tts

        def gated_tts(text):
            if text == 'Phan hai.':
                gate.wait(3)
            return original(text)

        self.ai.tts = gated_tts
        self.conversation = Conversation(self.ai, self.wake, self.history, clock=self.clock, level=same)
        self.conversation.actions()
        self.addCleanup(gate.set)

        def wait_say(expected):
            for _ in range(200):
                self.conversation.tick()
                actions = self.conversation.actions()
                if any(a[0] == 'say' for a in actions):
                    return self.say(actions, expected)
                threading.Event().wait(0.005)
            self.fail('worker did not produce speech')

        self.wake.detected = True
        self.conversation.feed(pcm(1000))
        self.done(wait_say(spoken(GREETING)))
        self.question()
        self.done(wait_say(spoken('Phan mot.')))
        self.assertEqual(self.tick(CHUNK_GAP_S - 1), [])
        self.assertEqual(self.tick(2), [('mic', True), ('state', 'listening')])
        gate.set()
        for _ in range(50):
            self.conversation.tick()
            self.assertFalse(any(a[0] == 'say' for a in self.conversation.actions()))
            threading.Event().wait(0.005)
        self.assertEqual(len(self.history), 1)

if __name__ == '__main__':
    unittest.main()


class SpeakerLevelTests(unittest.TestCase):
    def test_default_level_keeps_speaker_peak_without_flat_clipping(self):
        # Firmware cắt cứng ở ±6000 để giữ loa nhỏ; TTS đỉnh gần 32767 phải được co trước, không bị xén thành sóng vuông.
        import math
        from conversation import Conversation
        loud = b''.join(struct.pack('<h', int(27000 * math.sin(i * 2 * math.pi * 220 / 24000)))
                        for i in range(24000))
        ai = AI()
        ai.tts = lambda text: loud
        wake = Wake()
        wake.detected = True
        conversation = Conversation(ai, wake, [], clock=Clock(), executor=Executor())
        conversation.actions()
        conversation.feed(pcm(1000))
        conversation.tick()
        sayings = [a for a in conversation.actions() if a[0] == 'say']
        self.assertEqual(len(sayings), 1)
        samples = struct.unpack(f'<{len(sayings[0][2]) // 2}h', sayings[0][2])
        self.assertLessEqual(max(abs(v) for v in samples), 6000)
        run = longest = 0
        for v in samples:
            run = run + 1 if abs(v) >= 5999 else 0
            longest = max(longest, run)
        self.assertLessEqual(longest, 4)  # bị xén thì đỉnh phẳng hàng chục mẫu liền
        self.assertGreater(max(abs(v) for v in samples), 5000)
