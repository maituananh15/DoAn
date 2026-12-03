"""Diễn giải lại câu trả lời trước khi người hỏi chưa hiểu."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

from tests.test_query_rewriter import fake_llm


@contextmanager
def no_thinking(level):
    yield


class RephraseTests(unittest.TestCase):
    def test_detects_rephrase(self):
        from rephrase import is_rephrase_request
        for text in ('giải thích dễ hiểu hơn được không', 'ủa vậy là sao', 'tóm lại là sao',
                     'nói dễ hiểu hơn được không', 'ủa vậy là sao, tôi không hiểu'):
            self.assertTrue(is_rephrase_request(text), text)

    def test_not_rephrase_for_real_question(self):
        from rephrase import is_rephrase_request
        for text in ('ví dụ tôi đóng 10 năm thì được bao nhiêu', 'Mức đóng bảo hiểm xã hội tự nguyện?',
                     'đóng bảo hiểm cả chục năm mà giờ muốn rút cũng không cho là sao vậy trời',
                     'không hiểu sao công ty không đóng bảo hiểm cho tôi',
                     'Chốt sổ là sao', 'Báo giảm là sao', 'Tờ rời nghĩa là gì', 'Truy thu nghĩa là gì',
                     'Không hiểu sao công ty không chốt sổ cho tôi'):
            self.assertFalse(is_rephrase_request(text), text)

    def test_rephrase_falls_back_on_error(self):
        from rephrase import rephrase
        llm = fake_llm(error=RuntimeError('quota'))
        self.assertEqual(rephrase('nói dễ hiểu hơn', 'Nghỉ 6 tháng.', llm, no_thinking), 'Nghỉ 6 tháng.')
        self.assertEqual(rephrase('nói dễ hiểu hơn', 'Nghỉ 6 tháng.', None, no_thinking), 'Nghỉ 6 tháng.')
        self.assertEqual(rephrase('nói dễ hiểu hơn', 'Nghỉ 6 tháng.', fake_llm('  '), no_thinking), 'Nghỉ 6 tháng.')

    def test_rephrase_keeps_law_first_style_without_lists(self):
        # DT019: bản diễn giải ra danh sách đánh số, căn cứ để trong ngoặc ở cuối, mất mẫu "Theo ... Như vậy, ...".
        from rephrase import rephrase
        llm = fake_llm('Theo khoản 1 Điều 40 Luật Bảo hiểm xã hội số 41/2024/QH15, ... Như vậy, ...')
        rephrase('tóm lại là sao', 'Theo khoản 1 Điều 40 ...', llm, no_thinking)
        kwargs = llm.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs['temperature'], 0)
        system = kwargs['messages'][0]['content']
        self.assertIn('Theo [điểm, khoản, Điều] [tên văn bản có số hiệu]', system)
        self.assertIn('Như vậy, ', system)
        self.assertIn('không dùng danh sách, gạch đầu dòng, đánh số hay định dạng markdown', system)

    def test_rephrase_uses_last_answer_and_no_retrieval(self):
        from conversation_memory import ConversationMemory
        from tests.test_adaptive_rag import AdaptiveRAGTests
        case = AdaptiveRAGTests('test_retriever_gets_top_k_16')
        case.setUp()
        engine = case.engine
        engine.memory = ConversationMemory()
        engine.memory.add('web-1-2', 'Lao động nữ sinh con được nghỉ bao lâu?', 'Được nghỉ 6 tháng (Điều 139).')
        engine.llm = fake_llm('Nói đơn giản: mẹ được nghỉ 6 tháng khi sinh con.')
        engine.retriever.retrieve = Mock()
        answer = engine.answer('nói dễ hiểu hơn được không', 'web-1-2')
        self.assertEqual(answer, 'Nói đơn giản: mẹ được nghỉ 6 tháng khi sinh con.')
        engine.retriever.retrieve.assert_not_called()
        self.assertEqual(case.generator.calls, [])
        sent = str(engine.llm.chat.completions.create.call_args)
        self.assertIn('Được nghỉ 6 tháng (Điều 139).', sent)
        self.assertIn('giữ nguyên số liệu và căn cứ', sent)
        self.assertEqual(engine.memory.get('web-1-2')[-1],
                         ('Lao động nữ sinh con được nghỉ bao lâu?', answer))
        self.assertEqual(engine.last_plan.kind, 'rephrase')
        # Không có lịch sử thì không có gì để diễn giải: đi đường thường.
        engine.retriever.retrieve = Mock(wraps=case.retriever.__class__().retrieve)
        engine.answer('nói dễ hiểu hơn được không', 'khac')
        engine.retriever.retrieve.assert_called()


if __name__ == '__main__':
    unittest.main()
