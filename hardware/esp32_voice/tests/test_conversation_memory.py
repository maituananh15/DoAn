import unittest

from conversation_memory import ConversationMemory


class ConversationMemoryTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.memory = ConversationMemory(window_s=120, clock=lambda: self.now)

    def test_returns_recent_turns_in_order(self):
        self.memory.add('robot', 'câu cũ', 'đáp cũ')
        self.now = 100
        self.memory.add('robot', 'câu mới', 'đáp mới')
        self.assertEqual(self.memory.get('robot'), [('câu cũ', 'đáp cũ'), ('câu mới', 'đáp mới')])
        self.now = 121
        self.assertEqual(self.memory.get('robot'), [('câu mới', 'đáp mới')])

    def test_keeps_only_max_turns(self):
        for i in range(5):
            self.memory.add('robot', str(i), str(i))
        self.assertEqual(self.memory.get('robot'), [('2', '2'), ('3', '3'), ('4', '4')])

    def test_memory_expires_after_window(self):
        self.memory.add('robot', 'câu hỏi', 'trả lời')
        self.now = 121
        self.assertEqual(self.memory.get('robot'), [])

    def test_sessions_are_isolated(self):
        self.memory.add('alice', 'câu A', 'đáp A')
        self.memory.add('bob', 'câu B', 'đáp B')
        self.assertEqual(self.memory.get('alice'), [('câu A', 'đáp A')])
        self.assertEqual(self.memory.get('bob'), [('câu B', 'đáp B')])
        self.assertEqual(self.memory.get('robot'), [])

    def test_get_returns_a_copy(self):
        self.memory.add('robot', 'hỏi', 'đáp')
        self.memory.get('robot').clear()
        self.assertEqual(self.memory.get('robot'), [('hỏi', 'đáp')])

    def test_replace_keeps_last_three(self):
        self.memory.add('web-1-2', 'cũ', 'cũ')
        self.memory.replace('web-1-2', [(str(i), 'đáp ' + str(i)) for i in range(5)])
        self.assertEqual(self.memory.get('web-1-2'), [('2', 'đáp 2'), ('3', 'đáp 3'), ('4', 'đáp 4')])
        self.memory.replace('web-1-2', [])
        self.assertEqual(self.memory.get('web-1-2'), [])

    def test_window_is_30_minutes(self):
        memory = ConversationMemory(clock=lambda: self.now)
        memory.add('robot-a', 'hỏi', 'đáp')
        self.now = 29 * 60
        self.assertEqual(memory.get('robot-a'), [('hỏi', 'đáp')])
        self.now = 31 * 60
        self.assertEqual(memory.get('robot-a'), [])


class GlobalPruneTests(unittest.TestCase):
    def test_expired_sessions_are_dropped_when_others_are_used(self):
        now = [0.0]
        memory = ConversationMemory(window_s=1800, clock=lambda: now[0])
        for index in range(100):
            memory.add(f'cu-{index}', 'Hỏi', 'Đáp')
        now[0] = 1801.0
        memory.add('moi', 'Hỏi', 'Đáp')
        self.assertEqual(memory.session_count(), 1)

    def test_live_sessions_survive_the_sweep(self):
        now = [0.0]
        memory = ConversationMemory(window_s=1800, clock=lambda: now[0])
        memory.add('cu', 'Hỏi', 'Đáp')
        now[0] = 1000.0
        memory.add('con-song', 'Hỏi', 'Đáp')
        now[0] = 1801.0
        memory.get('khac')
        self.assertEqual(memory.session_count(), 1)
        self.assertEqual(memory.get('con-song'), [('Hỏi', 'Đáp')])
