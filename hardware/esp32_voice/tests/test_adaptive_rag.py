import sys
import ast
import io
import json
import unittest
from question_text import clean_question
from datetime import date
from http.server import BaseHTTPRequestHandler
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adaptive_rag import AdaptiveRAG, K_BY_KIND, drop_fact_label
from adaptive_prompt import ANSWER_INSTRUCTION, FEW_SHOT_EXAMPLES, SYSTEM_PROMPT, USER_TEMPLATE
from refusal import REFUSAL_TEXT


class FakePre:
    def run(self, *, query, use_hyde, use_expand):
        self.call = (query, use_hyde, use_expand)
        self.result = SimpleNamespace(query=query)
        return self.result


@dataclass
class FakeRetrievalResult:
    query: str
    n_returned: int
    chunks: list
    n_candidates: int = 48
    latency_ms: dict = field(default_factory=lambda: {'rerank_ms': 1})


class FakeRetriever:
    def __init__(self, n_returned=16):
        self.n_returned = n_returned

    def retrieve(self, *, pr_result, top_k):
        self.pr_result = pr_result
        self.top_k = top_k
        chunks = [SimpleNamespace(chunk_id=i, rerank_score=1 - i / 100,
                                  source_file='source-a' if i < 8 else 'source-b')
                  for i in range(self.n_returned)]
        self.result = FakeRetrievalResult(pr_result.query, self.n_returned, chunks)
        return self.result


@dataclass
class FakePostResult:
    chunks: list
    query: str
    context_string: str
    n_input: int
    n_filtered: int
    n_output: int
    token_estimate: int
    latency_ms: dict = field(default_factory=dict)


class FakePost:
    def __init__(self):
        self.final_top_k = None

    def process(self, *, ret_result, final_top_k):
        self.ret_result = ret_result
        self.final_top_k = final_top_k
        chunks = [SimpleNamespace(original=SimpleNamespace(
            source_file='source-a' if i < 8 else 'source-b', chunk_id=i,
        )) for i in range(min(final_top_k, ret_result.n_returned))]
        self.result = FakePostResult(
            chunks=chunks, query=ret_result.query, context_string='context',
            n_input=ret_result.n_returned, n_filtered=0,
            n_output=len(chunks), token_estimate=100,
            latency_ms={'filter_ms': 1},
        )
        return self.result


class FakeGenerator:
    def __init__(self, state, tokens=None):
        self.state = state
        self.tokens = tokens if tokens is not None else ['answer']
        self.calls = []

    def stream(self, post_result):
        self.calls.append((post_result, self.state['level']))
        yield from self.tokens


@contextmanager
def fake_thinking(state, level):
    previous = state['level']
    state['levels'].append(level)
    state['level'] = level
    try:
        yield
    finally:
        state['level'] = previous


class AdaptiveRAGTests(unittest.TestCase):
    def setUp(self):
        self.state = {'level': None, 'levels': []}
        self.pre = FakePre()
        self.retriever = FakeRetriever()
        self.post = FakePost()
        self.generator = FakeGenerator(self.state)
        self.engine = AdaptiveRAG(
            self.pre, self.retriever, self.post, self.generator,
            lambda **kwargs: 'assembled',
            lambda level: fake_thinking(self.state, level),
        )

    def test_lookup_uses_k5_and_minimal(self):
        question = 'Lao động nữ sinh con được nghỉ thai sản bao nhiêu tháng?'
        self.engine.answer(question)
        self.assertEqual(self.post.final_top_k, 2 * K_BY_KIND['lookup'])
        self.assertEqual(len(self.generator.calls), 1)
        result, thinking = self.generator.calls[0]
        self.assertEqual(len(result.chunks), K_BY_KIND['lookup'])
        self.assertEqual(thinking, 'minimal')
        self.assertEqual(self.pre.call, (question, False, False))
        self.assertEqual(self.engine.last_plan.kind, 'lookup')
        self.assertEqual(self.engine.last_plan.queries, [question])
        self.assertIsNone(self.state['level'])

    def test_internal_word_context_does_not_reach_the_listener(self):
        # Thử giọng 30/11: robot đọc "Ngữ cảnh chưa nêu mức đóng bảo hiểm y tế" — người nghe không biết "ngữ cảnh" là gì.
        self.generator.tokens = ['Bạn đóng 8%. Ngữ cảnh chưa nêu mức đóng bảo hiểm y tế. ',
                                 'Phần này trong ngữ cảnh không có. Theo NGỮ CẢNH, mức này áp dụng chung.']
        answer = self.engine.answer('Lương 12 triệu đóng bảo hiểm thế nào?')
        self.assertNotIn('ngữ cảnh', answer.lower())
        self.assertIn('Tài liệu mình có chưa nêu mức đóng bảo hiểm y tế.', answer)
        self.assertIn('trong tài liệu mình có không có', answer)

    def test_reasoning_uses_k8_and_low(self):
        question = 'Tôi là nữ 56 tuổi, đã đóng 16 năm, có được lương hưu không?'
        self.engine.answer(question, session='test')
        self.assertEqual(self.post.final_top_k, 2 * K_BY_KIND['reasoning'])
        self.assertEqual(len(self.generator.calls), 1)
        result, thinking = self.generator.calls[0]
        self.assertEqual(len(result.chunks), K_BY_KIND['reasoning'])
        self.assertEqual(thinking, 'low')
        self.assertEqual(self.engine.last_plan.kind, 'reasoning')
        self.assertIsNone(self.state['level'])

    def test_post_gets_double_k_and_context_rebuilt(self):
        self.engine.assemble_context = Mock(return_value='rebuilt context')
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        result, _ = self.generator.calls[0]
        self.assertEqual(self.post.final_top_k, 10)
        self.assertEqual(len(result.chunks), 5)
        self.assertEqual(result.n_output, 5)
        self.assertEqual(result.chunks,
                         self.post.result.chunks[:3] + self.post.result.chunks[8:])
        self.assertEqual(result.context_string, 'rebuilt context')
        self.engine.assemble_context.assert_called_once_with(
            chunks=result.chunks, query=self.post.result.query,
        )
        self.assertIsNot(result, self.post.result)
        self.assertEqual(self.post.result.context_string, 'context')
        self.assertEqual(self.post.result.n_output, 10)
        self.assertEqual(len(self.post.result.chunks), 10)
        for name in ('query', 'n_input', 'n_filtered', 'token_estimate', 'latency_ms'):
            self.assertEqual(getattr(result, name), getattr(self.post.result, name))

    def test_context_names_documents_with_number(self):
        # Người dùng muốn "theo Luật ... số 41/2024/QH15, ..." chứ không chỉ "Điều 33": ngữ cảnh phải có tên văn bản.
        self.engine.assemble_context = Mock(return_value='Nguồn: Luật-41-2024-QH15.docx | Chương III | Điều 33\nNội dung')
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        result, _ = self.generator.calls[0]
        self.assertIn('Nguồn: Luật Bảo hiểm xã hội số 41/2024/QH15 | Chương III | Điều 33', result.context_string)

    def test_retirement_fact_is_put_before_context(self):
        self.engine.answer('Tuổi nghỉ hưu năm 2026 là bao nhiêu?')
        result, _ = self.generator.calls[0]
        self.assertIn('đủ 61 tuổi 6 tháng với lao động nam', result.context_string)
        self.assertTrue(result.context_string.endswith('assembled'))

    def test_no_fact_for_other_questions(self):
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        result, _ = self.generator.calls[0]
        self.assertEqual(result.context_string, 'assembled')

    def test_unemployment_fact_added_to_context(self):
        self.engine.answer('Tôi đóng bảo hiểm thất nghiệp 24 tháng thì được hưởng mấy tháng?')
        result, _ = self.generator.calls[0]
        self.assertTrue(result.context_string.startswith('[DỮ KIỆN TÍNH SẴN THEO LUẬT]'))
        self.assertIn('được hưởng 3 tháng', result.context_string)

    def test_health_and_maternity_facts_added_to_context(self):
        # Chẩn đoán 28/11: Gemini không nối mã nhóm Điều 12 Luật BHYT với người hỏi, lấy nhầm mức bệnh dài ngày...
        cases = {
            'Người hưởng lương hưu khám chữa bệnh BHYT đúng quy định được thanh toán bao nhiêu phần trăm?': '95%',
            'Em vừa mua thẻ hộ gia đình rồi được hưởng thất nghiệp thì bhyt chuyển sang nhóm nào?': 'điểm d khoản 2 Điều 12',
            'Tiền ốm đau thông thường mỗi ngày tính theo tỷ lệ nào và chia bao nhiêu ngày?': '24 ngày',
            'dưỡng sức sau ốm đau được mấy ngày': 'lần nghỉ việc hưởng chế độ ốm đau cuối cùng',
            'Em đủ điều kiện nghỉ dưỡng sức sau sinh, có được tách 5 ngày thành hai đợt rời nhau không?': 'liên tục',
            'Vợ tôi sắp sinh mổ thì tôi được nghỉ mấy ngày': '07 ngày làm việc',
            'Thai bị lưu ở tuần 32 thì hưởng như sinh con không': 'như trường hợp lao động nữ sinh con',
            'Em nghỉ hẳn cty trước sinh có được hưởng thai sản không?': 'khoản 4 Điều 50',
            'Người hoạt động không chuyên trách cấp xã đóng bao nhiêu phần trăm?': 'điểm k khoản 1 Điều 2',
            'Tôi vừa là chủ hộ kinh doanh vừa có hợp đồng lao động thì đóng theo diện nào?': 'theo thứ tự đến trước',
            'bhxh tự nguyện có những chế độ gì?': 'khoản 3 Điều 4',
            'Đơn vị tôi chuyển địa bàn sang quận khác cần lập thủ tục gì?': 'TK3-TS',
            'tôi làm tự do, bán hàng ở chợ thì có đóng bảo hiểm xã hội được không': 'điểm a khoản 4 Điều 2',
            'Em là sinh viên đi làm thêm có hợp đồng thì bhyt đóng ở trường hay ở công ty?': 'điểm a khoản 5 Điều 13',
        }
        for question, expected in cases.items():
            self.generator.calls.clear()
            self.engine.answer(question)
            result, _ = self.generator.calls[0]
            self.assertTrue(result.context_string.startswith('[DỮ KIỆN TÍNH SẴN THEO LUẬT]'), question)
            self.assertIn(expected, result.context_string, question)

    def test_social_pension_fact_wins_over_retirement_age(self):
        # "76 tuổi không có lương hưu" có chữ "lương hưu" và "tuổi" nhưng hỏi trợ cấp hưu trí xã hội.
        self.engine.answer('bà ngoại tôi 76 tuổi không có lương hưu thì nhà nước có trợ cấp gì không')
        result, _ = self.generator.calls[0]
        self.assertIn('500.000 đồng/tháng', result.context_string)
        self.assertNotIn('Điều 169', result.context_string)

    def test_several_facts_combined(self):
        # 60 tuổi đóng 14 năm: cần cả tuổi nghỉ hưu năm nay lẫn cách đóng cho đủ 15 năm.
        self.engine.answer('tôi đã 60 tuổi rồi mà mới đóng được 14 năm thôi thì có cách nào để được nghỉ hưu có lương hưu không')
        result, _ = self.generator.calls[0]
        self.assertIn('còn thiếu 1 năm', result.context_string)
        self.assertIn('Điều 169', result.context_string)
        self.assertEqual(result.context_string.count('[DỮ KIỆN TÍNH SẴN THEO LUẬT]'), 1)

    def test_glossary_terms_do_not_feed_fact_parsers(self):
        # RT003: thuật ngữ thêm vào có chữ "đóng" làm "nghỉ việc 2 tháng" thành "đóng BHTN 2 tháng".
        self.engine.answer('Tôi nghỉ việc 2 tháng rồi mà cty cũ chưa chốt sổ, không có tờ rời để làm thất nghiệp thì phải làm sao')
        result, _ = self.generator.calls[0]
        self.assertNotIn('đóng bảo hiểm thất nghiệp 2 tháng', result.context_string)

    def test_follow_up_fact_uses_rewritten_question(self):
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('robot', 'Tuổi nghỉ hưu của lao động nữ năm 2030 là bao nhiêu?', 'Đủ 58 tuổi 4 tháng.')
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Tuổi nghỉ hưu của lao động nam năm 2030 là bao nhiêu?",'
                                   ' "truy_van":["tuổi nghỉ hưu nam"]}')
        self.engine.answer('Còn lao động nam thì sao?', session='robot')
        result, _ = self.generator.calls[0]
        self.assertIn('năm 2030', result.context_string)
        self.assertIn('đủ 62 tuổi với lao động nam', result.context_string)

    def test_local_inference_runs_under_lock_and_gemini_outside(self):
        held = []

        class RecordingLock:
            def __enter__(self_inner):
                held.append(True)

            def __exit__(self_inner, *exc):
                held.pop()

        seen = {}
        original_retrieve = self.retriever.retrieve

        def retrieve(*, pr_result, top_k):
            seen['retrieve'] = bool(held)
            return original_retrieve(pr_result=pr_result, top_k=top_k)

        self.retriever.retrieve = retrieve
        original_stream = self.generator.stream

        def stream(post_result):
            seen['generate'] = bool(held)
            yield from original_stream(post_result)

        self.generator.stream = stream
        engine = AdaptiveRAG(self.pre, self.retriever, self.post, self.generator,
                             lambda **kwargs: 'assembled', lambda level: fake_thinking(self.state, level),
                             local_lock=RecordingLock())
        ''.join(engine.answer('Tuổi nghỉ hưu năm 2026 là bao nhiêu?', 'robot'))
        self.assertEqual(seen, {'retrieve': True, 'generate': False})

    def test_retrieve_top_k_comes_from_profile(self):
        engine = AdaptiveRAG(self.pre, self.retriever, self.post, self.generator,
                             lambda **kwargs: 'assembled', lambda level: fake_thinking(self.state, level),
                             retrieve_top_k=8)
        ''.join(engine.answer('Tuổi nghỉ hưu năm 2026 là bao nhiêu?', 'robot'))
        self.assertEqual(self.retriever.top_k, 8)

    def test_sources_list_documents_used_for_the_answer(self):
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        sources = self.engine.sources()
        self.assertEqual(sorted({s['van_ban'] for s in sources}), ['source-a', 'source-b'])
        self.assertTrue(all(set(s) == {'van_ban', 'dieu', 'khoan'} for s in sources))

    def test_source_clause_is_short_label(self):
        from adaptive_rag import clause_label
        self.assertEqual(clause_label('2. Tuổi nghỉ hưu của người lao động ...'), 'khoản 2')
        self.assertEqual(clause_label('2.\xa0Cục Tổ chức cán bộ có trách nhiệm'), 'khoản 2')
        self.assertEqual(clause_label('Khoản 3'), 'khoản 3')
        self.assertEqual(clause_label(''), '')
        self.assertEqual(clause_label('a) Người lao động'), '')

    def test_sources_are_per_thread_and_reset(self):
        import threading
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        other = []
        thread = threading.Thread(target=lambda: other.append(self.engine.sources()))
        thread.start()
        thread.join()
        self.assertEqual(other, [[]])
        self.engine.reset_sources()
        self.assertEqual(self.engine.sources(), [])

    def test_retriever_gets_top_k_16(self):
        self.engine.answer('Mức đóng bảo hiểm xã hội tự nguyện?')
        self.assertEqual(self.retriever.top_k, 16)
        self.assertIs(self.retriever.pr_result, self.pre.result)
        self.assertEqual(self.post.ret_result, self.retriever.result)

    def test_lookup_does_not_call_llm_rewriter(self):
        self.engine.llm = Mock()
        self.engine.plan('nghỉ đẻ', 'robot')
        self.assertEqual(self.engine.last_plan.queries, ['nghỉ đẻ (chế độ thai sản)'])
        self.engine.llm.chat.completions.create.assert_not_called()

    def test_follow_up_uses_history_and_rewriter(self):
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('robot', 'Lao động nữ nghỉ thai sản?', 'Sáu tháng.')
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Lao động nam nghỉ khi vợ sinh?", "truy_van":["thai sản nam"]}')
        plan = self.engine.plan('Còn lao động nam thì sao?', 'robot')
        self.assertEqual(plan.kind, 'follow_up')
        self.assertEqual((plan.final_k, plan.thinking), (8, 'low'))
        self.assertEqual(plan.queries, ['Lao động nam nghỉ khi vợ sinh?', 'thai sản nam'])
        self.assertIn('Lao động nữ nghỉ thai sản?', str(self.engine.llm.chat.completions.create.call_args))
        self.assertEqual(self.engine.plan('Còn lao động nam thì sao?', 'other').kind, 'lookup')

    def test_long_follow_up_keeps_previous_topic_when_rewriter_fails(self):
        # Hồi quy moi9 NT005: viết lại quá hạn, câu "vậy nếu ..." 13 từ bị coi là câu tự đủ nghĩa nên tìm mất chủ đề.
        from conversation_memory import ConversationMemory
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'tôi tự nghỉ ngang không báo trước thì có được lãnh thất nghiệp không',
                               'Không được.')
        self.engine.llm = None
        plan = self.engine.plan('vậy nếu nghỉ đúng luật thì phải đóng bao lâu mới được lãnh', 'web-1-2')
        self.assertIn('thất nghiệp', plan.queries[0])

    def test_follow_up_without_topic_keeps_previous_topic_when_rewriter_fails(self):
        # Hồi quy moi10 DT006: Gemini quá tải, viết lại quá hạn; câu không nêu chủ đề bị tìm một mình nên từ chối.
        from conversation_memory import ConversationMemory
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'Mức trợ cấp thất nghiệp hằng tháng bằng bao nhiêu phần trăm tiền lương?',
                               '60%.')
        self.engine.llm = None
        plan = self.engine.plan('ý tôi là được nhận tối đa trong bao nhiêu tháng chứ không phải hỏi phần trăm',
                                'web-1-2')
        self.assertIn('thất nghiệp', plan.queries[0])

    def test_complete_question_with_history_stands_alone_when_rewriter_fails(self):
        from conversation_memory import ConversationMemory
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'Đóng bao lâu thì có lương hưu?', 'Đủ 15 năm.')
        self.engine.llm = None
        plan = self.engine.plan('Thai sản được nghỉ mấy tháng?', 'web-1-2')
        self.assertNotIn('lương hưu', plan.queries[0])

    def test_lookup_with_history_is_rewritten(self):
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'Đóng bao lâu thì có lương hưu?', 'Đủ 15 năm.')
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Đóng bao lâu thì có lương hưu khi đã 60 tuổi?",'
                                   ' "truy_van":["điều kiện hưởng lương hưu"]}')
        plan = self.engine.plan('nhưng mà tôi đã 60 tuổi rồi mà mới đóng được 14 năm thôi thì có cách nào để '
                                'được lương hưu không', 'web-1-2')
        self.assertEqual(plan.kind, 'reasoning')
        plan = self.engine.plan('Thai sản được nghỉ mấy tháng?', 'web-1-2')
        self.assertEqual((plan.kind, plan.final_k, plan.thinking), ('follow_up', 8, 'low'))
        self.assertEqual(self.engine.llm.chat.completions.create.call_count, 2)

    def test_rewritten_query_keeps_glossary_terms_of_original(self):
        # RT003: Gemini viết lại "cty cũ chưa chốt sổ" thành "chậm chốt sổ BHXH", mất thuật ngữ luật.
        from tests.test_query_rewriter import fake_llm
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Công ty cũ chưa chốt sổ thì phải làm gì?",'
                                   ' "truy_van":["chậm chốt sổ BHXH"]}')
        plan = self.engine.plan('Tôi nghỉ việc 2 tháng rồi mà cty cũ chưa chốt sổ, không có tờ rời để làm '
                                'thất nghiệp thì phải làm sao', 'robot')
        self.assertEqual(plan.kind, 'reasoning')
        self.assertIn('hoàn thành thủ tục xác nhận thời gian đóng', plan.queries[0])
        self.assertEqual(plan.queries[1], 'chậm chốt sổ BHXH')

    def test_new_topic_with_history_keeps_rewriter_output(self):
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'Đóng bao lâu thì có lương hưu?', 'Đủ 15 năm.')
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Mức đóng bảo hiểm y tế hộ gia đình là bao nhiêu?",'
                                   ' "truy_van":["mức đóng bảo hiểm y tế hộ gia đình"]}')
        plan = self.engine.plan('Mức đóng bảo hiểm y tế hộ gia đình là bao nhiêu?', 'web-1-2')
        self.assertEqual(plan.queries, ['Mức đóng bảo hiểm y tế hộ gia đình là bao nhiêu?',
                                        'mức đóng bảo hiểm y tế hộ gia đình'])
        self.assertNotIn('lương hưu', ' '.join(plan.queries))

    def test_new_topic_with_history_falls_back_to_own_terms_when_rewrite_fails(self):
        # Rà soát cuối: Gemini viết lại lỗi thì câu chủ đề mới không được ghép với câu cũ.
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('web-1-2', 'Đóng bao lâu thì có lương hưu?', 'Đủ 15 năm.')
        self.engine.llm = fake_llm(error=RuntimeError('quota'))
        plan = self.engine.plan('Đi đẻ thai sản được nghỉ mấy tháng?', 'web-1-2')
        self.assertEqual(plan.queries, ['Đi đẻ thai sản được nghỉ mấy tháng? (chế độ thai sản)'])
        plan = self.engine.plan('Còn lao động nam thì sao?', 'web-1-2')
        self.assertIn('lương hưu', plan.queries[0])

    def test_multi_query_merges_by_chunk_id_keeping_best_score(self):
        a = SimpleNamespace(chunk_id='a', rerank_score=.2)
        b = SimpleNamespace(chunk_id='b', rerank_score=.7)
        better_a = SimpleNamespace(chunk_id='a', rerank_score=.9)
        c = SimpleNamespace(chunk_id='c', rerank_score=.5)
        first = FakeRetrievalResult('q1', 2, [a, b])
        self.retriever.retrieve = Mock(side_effect=[first, FakeRetrievalResult('q2', 2, [better_a, c]),
                                                   FakeRetrievalResult('q3', 1, [a])])
        result = self.engine._retrieve(['q1', 'q2', 'q3', 'ignored'], 5)
        calls = self.retriever.retrieve.call_args_list
        self.assertEqual([call.kwargs['top_k'] for call in calls], [16, 8, 8])
        self.assertEqual([call.kwargs['pr_result'].query for call in calls], ['q1', 'q2', 'q3'])
        self.assertEqual(self.post.ret_result.chunks, [better_a, b, c])
        self.assertEqual(self.post.ret_result.n_returned, 3)
        self.assertEqual(self.post.ret_result.latency_ms, first.latency_ms)
        self.assertEqual(first.chunks, [a, b])
        self.assertEqual(result.query, 'q1')
        self.assertEqual(result.context_string, 'assembled')

    def test_logs_each_final_context_chunk(self):
        # 28/11: cần biết khoản nào thực sự gửi Gemini để phân biệt lỗi tìm tài liệu với lỗi Gemini chọn sai.
        original = SimpleNamespace(chunk_id='a', rerank_score=.9, source_file='Luật-41-2024-QH15.docx',
                                   dieu='Điều 45. Trợ cấp ốm đau', raw_text='không dùng')
        sent = SimpleNamespace(original=original, final_text='1. Mức hưởng trợ cấp ốm đau bằng 75% ...')
        self.retriever.retrieve = Mock(return_value=FakeRetrievalResult('q1', 1, [original]))
        self.post.process = Mock(return_value=FakePostResult(
            chunks=[sent], query='q1', context_string='context', n_input=1, n_filtered=0, n_output=1,
            token_estimate=10))
        with self.assertLogs('astrobot.context', 'INFO') as logs:
            self.engine._retrieve(['q1'], 5)
        line = next(message for message in logs.output if '[CTX]' in message)
        for part in ('Luật Bảo hiểm xã hội số 41/2024/QH15', 'Điều 45', '1. Mức hưởng trợ cấp ốm đau bằng 75%'):
            self.assertIn(part, line)

    def _carry_setup(self, previous_scores):
        """Lượt trước hỏi mức trợ cấp mai táng; lượt này hỏi tiếp "gia đình có được nhận khoản này không"."""
        from conversation_memory import ConversationMemory
        from tests.test_query_rewriter import fake_llm
        previous = 'Trợ cấp mai táng bằng bao nhiêu lần mức tham chiếu?'
        self.engine.memory = ConversationMemory()
        self.engine.memory.add('robot', previous, 'Bằng 10 lần mức tham chiếu.')
        self.engine.llm = fake_llm('{"cau_hoi_doc_lap":"Bố đang hưởng lương hưu qua đời thì gia đình có được trợ cấp '
                                   'mai táng không?", "truy_van":["người được nhận trợ cấp mai táng"]}')
        carried = [SimpleNamespace(chunk_id=f'p{i}', rerank_score=score, source_file='Luật-41-2024-QH15.docx')
                   for i, score in enumerate(previous_scores)]
        current = [SimpleNamespace(chunk_id=i, rerank_score=1 - i / 100, source_file=f'source-{i}')
                   for i in range(16)]
        self.retriever.retrieve = Mock(side_effect=lambda *, pr_result, top_k: FakeRetrievalResult(
            pr_result.query, 0, carried if pr_result.query == previous else current))

        def process(*, ret_result, final_top_k):
            sent = [SimpleNamespace(original=chunk, final_text=str(chunk.chunk_id))
                    for chunk in ret_result.chunks[:final_top_k]]
            return FakePostResult(chunks=sent, query=ret_result.query, context_string='context', n_input=len(sent),
                                  n_filtered=0, n_output=len(sent), token_estimate=10)
        self.post.process = process
        return previous

    def test_follow_up_keeps_best_chunks_of_previous_question(self):
        # DT007: hỏi tiếp "có được nhận khoản này không" chỉ tìm ra khoản 1 Điều 109 (ai được nhận), mất khoản 2
        # (10 lần mức tham chiếu) mà lượt trước đã tìm được; Gemini không thấy lịch sử nên trả lời thiếu số tiền.
        previous = self._carry_setup([0.998, 0.95, 0.5])
        self.engine.answer('vậy bố tôi đang hưởng lương hưu thì mất, gia đình có được nhận khoản này không',
                           session='robot')
        queried = [call.kwargs['pr_result'].query for call in self.retriever.retrieve.call_args_list]
        self.assertIn(previous, queried)
        result, _ = self.generator.calls[0]
        ids = [chunk.original.chunk_id for chunk in result.chunks]
        self.assertEqual(ids[-2:], ['p0', 'p1'])
        self.assertNotIn('p2', ids)
        self.assertEqual(len(ids), K_BY_KIND['follow_up'] + 2)

    def test_previous_chunks_below_threshold_are_not_carried(self):
        self._carry_setup([0.6, 0.4])
        self.engine.answer('vậy bố tôi đang hưởng lương hưu thì mất, gia đình có được nhận khoản này không',
                           session='robot')
        result, _ = self.generator.calls[0]
        self.assertFalse(any(str(chunk.original.chunk_id).startswith('p') for chunk in result.chunks))

    def test_standalone_question_answered_in_askers_words(self):
        # C16 MOC01: câu viết lại "tính đến năm 2026 thì tỷ lệ bao nhiêu" đổi nghĩa "sau này lương hưu được bao nhiêu";
        # câu viết lại chỉ để tìm luật, Gemini trả lời đúng lời người hỏi.
        from adaptive_rag import Plan
        self.engine.plan = Mock(return_value=Plan('reasoning', ['câu viết lại', 'q2'], 8, 'low'))
        self.engine.answer('câu người hỏi', session='moi')
        self.assertEqual(self.generator.calls[0][0].query, 'câu người hỏi')
        self.assertEqual(self.pre.call[0], 'q2')

    def test_follow_up_keeps_askers_own_words_beside_rewrite(self):
        # Thử giọng 30/11: câu thứ hai trong phiên "người lao động đóng bảo hiểm bao nhiêu" bị viết lại thành
        # "mức đóng bảo hiểm xã hội..."; Gemini chỉ trả lời 8%, bỏ bảo hiểm y tế và thất nghiệp có trong dữ kiện.
        from adaptive_rag import Plan
        self.engine.memory.add('phien', 'câu trước', 'đáp trước')
        self.engine.plan = Mock(return_value=Plan('follow_up', ['câu viết lại'], 8, 'low'))
        asked = 'lương 12 triệu thì người lao động đóng bảo hiểm bao nhiêu mỗi tháng'
        self.engine.answer(asked, session='phien')
        query = self.generator.calls[0][0].query
        self.assertTrue(query.startswith(asked), query)
        self.assertIn('câu viết lại', query)

    MOC01 = 'chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì sau này lương hưu được bao nhiêu phần trăm'

    def _answer_moc01(self, tokens):
        # C17 (29/11): người dùng chốt phải có cả 49% và 57%; Gemini lúc bỏ tỷ lệ này, lúc bỏ tỷ lệ kia.
        self.generator.tokens = tokens
        self.engine.today = lambda: date(2026, 11, 29)
        return self.engine.answer(clean_question(self.MOC01, date(2026, 11, 29)), session='moc01')

    def test_missing_retirement_rate_added_before_closing_question(self):
        answer = self._answer_moc01(['Như vậy, lao động nam đóng 22 năm thì tỷ lệ lương hưu là 49%. ',
                                     'Bạn có muốn biết thêm gì không?'])
        self.assertIn('57%', answer)
        self.assertIn('năm 2030', answer)
        self.assertEqual(answer.count('49%'), 1)
        self.assertLess(answer.index('49%'), answer.index('57%'))
        self.assertTrue(answer.endswith('Bạn có muốn biết thêm gì không?'))
        self.assertEqual(self.engine.memory.get('moc01')[-1][1], answer)

    def test_missing_current_rate_added(self):
        answer = self._answer_moc01(['Như vậy, nếu đóng tiếp đến năm 2030, khoảng 26 năm, tỷ lệ là 57%.'])
        self.assertIn('49%', answer)
        self.assertEqual(answer.count('57%'), 1)

    def test_both_rates_present_answer_unchanged(self):
        text = 'Như vậy, đóng 22 năm thì tỷ lệ là 49%. Nếu đóng tiếp đến năm 2030 thì tỷ lệ là 57%.'
        self.assertEqual(self._answer_moc01([text]), text)

    def test_follow_up_keeps_rewritten_question(self):
        # Gemini không thấy lịch sử: "còn nữ thì sao" phải đi bằng câu viết lại đủ nghĩa.
        from adaptive_rag import Plan
        self.engine.memory.add('cu', 'Nam đóng 20 năm được bao nhiêu phần trăm?', 'Như vậy, 45%.')
        self.engine.plan = Mock(return_value=Plan('follow_up', ['Nữ đóng 20 năm được bao nhiêu phần trăm?'], 8, 'low'))
        self.engine.answer('còn nữ thì sao', session='cu')
        self.assertEqual(self.generator.calls[0][0].query, 'Nữ đóng 20 năm được bao nhiêu phần trăm?')

    def test_no_carry_without_history(self):
        self.engine.answer('Trợ cấp mai táng bằng bao nhiêu lần mức tham chiếu?', session='new')
        self.assertEqual(len(self.generator.calls[0][0].chunks), K_BY_KIND['lookup'])

    def test_multi_query_empty_primary_still_uses_secondary(self):
        self.retriever.retrieve = Mock(side_effect=[FakeRetrievalResult('q1', 0, []),
            FakeRetrievalResult('q2', 1, [SimpleNamespace(chunk_id='a', rerank_score=.9)])])
        result = self.engine._retrieve(['q1', 'q2'], 5)
        self.assertEqual(result.query, 'q1')
        self.assertEqual(result.n_output, 1)

    def test_multi_query_no_candidates_skips_generation(self):
        from adaptive_rag import Plan
        self.engine.plan = Mock(return_value=Plan('reasoning', ['q1', 'q2', 'q3'], 8, 'low'))
        self.retriever.n_returned = 0
        self.assertEqual(self.engine.answer('hỏi'), REFUSAL_TEXT)
        self.assertEqual(self.generator.calls, [])

    def test_memory_updated_only_for_non_refusal(self):
        from conversation_memory import ConversationMemory
        self.engine.memory = ConversationMemory()
        self.engine.answer('nghỉ đẻ', 'robot')
        self.assertEqual(self.engine.memory.get('robot'), [('nghỉ đẻ (chế độ thai sản)', 'answer')])
        for answer in (REFUSAL_TEXT, 'Không có thông tin về việc đó.'):
            self.generator.tokens = [answer]
            self.engine.answer('Mức đóng?', 'robot')
        self.assertEqual(len(self.engine.memory.get('robot')), 1)

    def test_system_error_answer_not_saved_to_memory(self):
        from conversation_memory import ConversationMemory
        self.engine.memory = ConversationMemory()
        self.generator.tokens = ['Xin lỗi, hệ thống đang gặp sự cố khi tạo câu trả lời. '
                                 'Vui lòng thử lại sau.']
        self.engine.answer('nghỉ đẻ', 'robot')
        self.assertEqual(self.engine.memory.get('robot'), [])

    def test_no_candidates_returns_refusal_without_llm(self):
        self.retriever.n_returned = 0
        self.assertEqual(self.engine.answer('Mức đóng bảo hiểm?'), REFUSAL_TEXT)
        self.assertEqual(self.generator.calls, [])
        self.assertIsNone(self.post.final_top_k)
        self.assertEqual(self.state['levels'], [])

    def test_retry_when_refused_with_high_score(self):
        question = 'Mức đóng bảo hiểm xã hội tự nguyện?'
        for score, wrapped in ((.9, True), (.5, False)):
            with self.subTest(score=score, wrapped=wrapped):
                self.setUp()
                chunks = [SimpleNamespace(source_file=f'source-{i}',
                                          rerank_score=.1 if i == 0 else score)
                          for i in range(12)]
                if wrapped:
                    chunks = [SimpleNamespace(original=chunk) for chunk in chunks]
                self.post.process = Mock(return_value=FakePostResult(
                    chunks, question, 'context', 16, 0, 12, 100))
                original_stream = self.generator.stream

                def stream(result):
                    self.generator.tokens = ([REFUSAL_TEXT] if not self.generator.calls
                                             else [' Đáp án ', 'cuối. '])
                    yield from original_stream(result)

                self.generator.stream = stream
                with self.assertLogs('astrobot.adaptive', level='INFO') as logs:
                    answer = self.engine.answer(question, 'alice')
                self.assertEqual(answer, 'Đáp án cuối.')
                self.assertEqual(len(self.generator.calls), 2)
                self.assertEqual([call.kwargs['final_top_k'] for call in
                                  self.post.process.call_args_list], [10, 20])
                self.assertEqual([level for _, level in self.generator.calls],
                                 ['minimal', 'medium'])
                self.assertEqual([len(result.chunks) for result, _ in
                                  self.generator.calls], [5, 10])
                self.assertIs(self.engine.last_plan.retried, True)
                self.assertEqual(self.engine.memory.get('alice'),
                                 [(question, 'Đáp án cuối.')])
                self.assertEqual(len(logs.output), 1)
                self.assertIn('lookup', logs.output[0])
                self.assertIn(str(score), logs.output[0])
                self.assertIsNone(self.state['level'])

    def test_no_retry_when_scores_low(self):
        for scores in ((.2,), (.499,), ()):
            with self.subTest(scores=scores):
                self.setUp()
                chunks = [SimpleNamespace(original=SimpleNamespace(
                    source_file='source-a', rerank_score=score)) for score in scores]
                self.post.process = Mock(return_value=FakePostResult(
                    chunks, 'Thời tiết?', 'context', 16, 0, len(chunks), 100))
                self.generator.tokens = [REFUSAL_TEXT]
                with patch('adaptive_rag.rewrite') as rewriter:
                    self.assertEqual(self.engine.answer('Thời tiết?'), REFUSAL_TEXT)
                self.assertEqual(len(self.generator.calls), 1)
                self.assertEqual(self.post.process.call_count, 1)
                rewriter.assert_not_called()
                self.assertEqual(self.engine.memory.get('robot'), [])
                self.assertIs(getattr(self.engine.last_plan, 'retried', None), False)

    def test_retry_only_once(self):
        for question, kind in (
            ('Tôi là nữ 56 tuổi, đã đóng 16 năm, có được lương hưu không?', 'reasoning'),
            ('Còn lao động nam thì sao?', 'follow_up'),
        ):
            with self.subTest(kind=kind):
                self.setUp()
                self.engine.memory.add('robot', 'Lao động nữ nghỉ thai sản?', 'Sáu tháng.')
                history = self.engine.memory.get('robot')
                chunks = [SimpleNamespace(original=SimpleNamespace(
                    source_file='source-a', rerank_score=.9))]
                self.post.process = Mock(return_value=FakePostResult(
                    chunks, 'q1', 'context', 16, 0, 1, 100))
                self.generator.tokens = [REFUSAL_TEXT]
                self.retriever.retrieve = Mock(wraps=self.retriever.retrieve)
                with patch('adaptive_rag.rewrite', return_value=['q1', 'q2']) as rewriter:
                    self.assertEqual(self.engine.answer(question), REFUSAL_TEXT)
                self.assertEqual(len(self.generator.calls), 2)
                self.assertEqual(self.engine.last_plan.kind, kind)
                self.assertIs(self.engine.last_plan.retried, True)
                rewriter.assert_called_once_with(
                    question, history, self.engine.llm, self.engine.thinking_ctx, fallback=None)
                from query_router import glossary_suffix
                first = 'q1' + glossary_suffix(question)
                self.assertEqual([call.kwargs['pr_result'].query for call in
                                  self.retriever.retrieve.call_args_list],
                                 [first, 'q2', 'Lao động nữ nghỉ thai sản?'] * 2)
                self.assertEqual(self.engine.memory.get('robot'), history)

    def test_lookup_retry_rewrites_query(self):
        # Không có lịch sử: câu tra cứu đi đường nhanh, chỉ viết lại khi phải thử lại.
        # (Có lịch sử thì câu đã được viết lại ngay từ đầu: test_lookup_with_history_is_rewritten.)
        question = 'Mức đóng bảo hiểm xã hội tự nguyện?'
        history = []
        chunks = [SimpleNamespace(rerank_score=.9, source_file='source-a')]
        self.post.process = Mock(return_value=FakePostResult(
            chunks, question, 'context', 16, 0, 1, 100))
        self.generator.stream = Mock(side_effect=[[REFUSAL_TEXT], ['Đáp án cuối.']])
        self.retriever.retrieve = Mock(wraps=self.retriever.retrieve)
        with patch('adaptive_rag.rewrite', return_value=['q1', 'q2']) as rewriter:
            answer = self.engine.answer(question, 'alice')
        rewriter.assert_called_once_with(
            question, history, self.engine.llm, self.engine.thinking_ctx)
        self.assertEqual(answer, 'Đáp án cuối.')
        self.assertEqual([call.kwargs['pr_result'].query for call in
                          self.retriever.retrieve.call_args_list], [question, 'q1', 'q2'])
        self.assertEqual(self.engine.memory.get('alice'), history + [('q1', 'Đáp án cuối.')])
        self.assertEqual(self.engine.memory.get('robot'), [])

    def _vague_then(self, second, question):
        chunks = [SimpleNamespace(rerank_score=.9, source_file='source-a')]
        self.post.process = Mock(return_value=FakePostResult(
            chunks, question, 'context', 16, 0, 1, 100))
        vague = ('Người lao động có thể hưởng lương hưu khi có thời gian đóng bảo hiểm xã hội tối thiểu '
                 'theo quy định của pháp luật. Căn cứ khoản 1 Điều 7 của Nghị định 159/2025/NĐ-CP.')
        self.generator.stream = Mock(side_effect=[[vague], [second]])
        return vague

    def test_retry_when_quantity_question_gets_no_number(self):
        # Lỗi web 27/11: hỏi "bao nhiêu năm" nhưng trả lời "theo quy định của pháp luật", không nêu số.
        question = 'Cần phải đóng bảo hiểm xã hội bao nhiêu năm để được hưởng lương hưu'
        self._vague_then('Cần đóng từ đủ 15 năm. Căn cứ khoản 1 Điều 64 Luật Bảo hiểm xã hội 2024.', question)
        with patch('adaptive_rag.rewrite', return_value=['q1', 'q2']) as rewriter:
            answer = self.engine.answer(question, 'alice')
        rewriter.assert_called_once()
        self.assertTrue(answer.startswith('Cần đóng từ đủ 15 năm'))
        self.assertEqual(self.generator.stream.call_count, 2)
        self.assertIs(self.engine.last_plan.retried, True)
        self.assertEqual(self.engine.last_plan.thinking, 'medium')

    def test_quantity_retry_that_refuses_keeps_first_answer(self):
        question = 'Cần phải đóng bảo hiểm xã hội bao nhiêu năm để được hưởng lương hưu'
        vague = self._vague_then(REFUSAL_TEXT, question)
        with patch('adaptive_rag.rewrite', return_value=['q1']):
            self.assertEqual(self.engine.answer(question, 'alice'), vague)

    def test_no_retry_when_quantity_answer_has_number(self):
        question = 'Lao động nữ sinh con được nghỉ thai sản bao nhiêu tháng?'
        chunks = [SimpleNamespace(rerank_score=.9, source_file='source-a')]
        self.post.process = Mock(return_value=FakePostResult(
            chunks, question, 'context', 16, 0, 1, 100))
        self.generator.tokens = ['Được nghỉ 6 tháng. Căn cứ Điều 53 Luật Bảo hiểm xã hội 2024.']
        with patch('adaptive_rag.rewrite') as rewriter:
            self.engine.answer(question)
        rewriter.assert_not_called()
        self.assertEqual(len(self.generator.calls), 1)

    def test_prompt_requires_concrete_number(self):
        self.assertIn('không được trả lời chung chung', SYSTEM_PROMPT)

    def test_answer_is_joined_and_stripped(self):
        self.generator.tokens = [' Lao ', 'động']
        self.assertEqual(self.engine.answer('Mức đóng bảo hiểm?'), 'Lao động')

    def test_prompt_has_no_markdown_examples(self):
        self.assertEqual([item['role'] for item in FEW_SHOT_EXAMPLES],
                         ['user', 'assistant', 'user', 'assistant', 'user', 'assistant'])
        for item in FEW_SHOT_EXAMPLES:
            self.assertNotIn('**', item['content'])
            self.assertNotIn('#', item['content'])
            self.assertNotIn('•', item['content'])
            self.assertFalse(any(line.lstrip().startswith('>')
                                 for line in item['content'].splitlines()))

    def test_prompt_keeps_exact_refusal_text(self):
        self.assertIn(REFUSAL_TEXT, SYSTEM_PROMPT)

    def test_prompt_has_multi_part_rule(self):
        self.assertIn('Câu hỏi có nhiều ý: trả lời lần lượt từng ý, mỗi ý nêu quy định rồi kết luận; '
                      'ý nào tài liệu chưa có thì nói rõ.', SYSTEM_PROMPT)

    def test_prompt_states_law_then_content(self):
        # Người dùng 28/11: phải nói "theo Luật ... số .../..., người lao động ..." chứ không chỉ nêu tên văn bản.
        self.assertIn('"Theo [điểm, khoản, Điều] [tên văn bản có số hiệu như trong dòng Nguồn của NGỮ CẢNH], '
                      '[nội dung quy định]"', SYSTEM_PROMPT)
        self.assertIn('Không được chỉ nêu tên văn bản hoặc Điều, Khoản mà không nói rõ nội dung', SYSTEM_PROMPT)
        self.assertIn('"Như vậy,"', SYSTEM_PROMPT)
        self.assertNotIn('Luật Bảo hiểm xã hội 2014', SYSTEM_PROMPT)
        self.assertNotIn('từ hai đến sáu câu', SYSTEM_PROMPT)

    def test_prompt_handles_missing_facts_by_cases_and_question_back(self):
        self.assertIn('chia từng trường hợp "nếu ... thì ..."', SYSTEM_PROMPT)
        self.assertIn('1900 9068', SYSTEM_PROMPT)
        self.assertIn('kết thúc bằng một câu hỏi lại ngắn', SYSTEM_PROMPT)
        # Thử 28/11: người hỏi đã nói "đóng 12 năm" mà Emily vẫn hỏi "đóng được bao nhiêu năm".
        self.assertIn('Chỉ hỏi lại điều người hỏi chưa nói', SYSTEM_PROMPT)

    def test_prompt_answers_only_what_is_asked(self):
        # Người dùng 29/11: bỏ phần luật không liên quan; không nói điều người ta không hỏi; cuối câu hỏi lại dữ kiện
        # còn thiếu hoặc hỏi muốn biết thêm gì không.
        for old in ('ba đến tám câu', 'nêu đủ mọi mức'):
            self.assertNotIn(old, SYSTEM_PROMPT)
        self.assertIn('Chỉ trả lời điều người hỏi hỏi', SYSTEM_PROMPT)
        self.assertIn('Luôn kết thúc bằng đúng một câu hỏi', SYSTEM_PROMPT)
        self.assertIn('muốn biết thêm gì không', SYSTEM_PROMPT)
        self.assertIn('câu hỏi lại', ANSWER_INSTRUCTION)

    def test_examples_end_with_one_question(self):
        for item in FEW_SHOT_EXAMPLES[1::2]:
            self.assertTrue(item['content'].endswith('?'))
            self.assertEqual(item['content'].count('?'), 1)
        self.assertNotIn('sinh đôi', FEW_SHOT_EXAMPLES[1]['content'])

    def test_example_for_missing_facts_gives_cases_and_asks_back(self):
        answer = FEW_SHOT_EXAMPLES[5]['content']
        self.assertTrue(answer.startswith('Theo điểm a khoản 1 Điều 64 Luật Bảo hiểm xã hội số 41/2024/QH15,'))
        self.assertIn('15 năm', answer)
        self.assertIn('Như vậy,', answer)
        self.assertTrue(answer.endswith('?'))
        self.assertNotIn('đóng được bao nhiêu năm', answer)

    def test_user_message_ends_with_answer_pattern(self):
        # Thử 28/11: Gemini Flash Lite bỏ qua mẫu nằm trong lời nhắc hệ thống dài; nhắc lại ở cuối tin người dùng,
        # sau cả đoạn tự kiểm tra (COT) mà generation.py nối vào mọi câu.
        from adaptive_prompt import cot_suffix
        message = USER_TEMPLATE.format(context='NGỮ CẢNH X', query='CÂU Y', today='10/12/2026') + cot_suffix('\nTỰ KIỂM TRA')
        self.assertIn('NGỮ CẢNH X', message)
        self.assertTrue(message.endswith('TỰ KIỂM TRA\n\n' + ANSWER_INSTRUCTION))
        self.assertEqual(message.count(ANSWER_INSTRUCTION), 1)
        self.assertIn('Theo [điểm, khoản, Điều] [tên văn bản có số hiệu', ANSWER_INSTRUCTION)
        self.assertIn('Như vậy,', ANSWER_INSTRUCTION)
        self.assertIn('chữ số', ANSWER_INSTRUCTION)
        self.assertIn('"Cụ thể, ..."', ANSWER_INSTRUCTION)
        # Tầng C5 29/11: giới hạn 130 từ làm Gemini bỏ ý chính (đúng 34 → 30/34), không đưa lại.
        self.assertNotIn('không quá 130 từ', ANSWER_INSTRUCTION)
        for item in FEW_SHOT_EXAMPLES[0::2]:
            self.assertTrue(item['content'].endswith(ANSWER_INSTRUCTION))
        source = (Path(__file__).resolve().parents[1] / 'rag_hybrid.py').read_text(encoding='utf-8')
        self.assertIn('generation.GENERATION_PROMPT_TEMPLATE = adaptive_prompt.USER_TEMPLATE', source)
        self.assertIn('generation.COT_SUFFIX = adaptive_prompt.cot_suffix(generation.COT_SUFFIX)', source)

    def test_prompt_does_not_say_answer_is_read_aloud(self):
        # Câu trả lời dài hơn (28/11) thì "sẽ được đọc thành tiếng" làm Gemini viết "Điều sáu mươi tư", "năm hai nghìn...".
        self.assertNotIn('đọc thành tiếng', SYSTEM_PROMPT)

    def test_prompt_hides_fact_section_name(self):
        # Thử 28/11: Gemini viết "Theo dữ kiện tính sẵn theo luật, ..." thay vì nêu điều luật.
        self.assertIn('không nhắc tên mục này hay cụm "dữ kiện tính sẵn"', SYSTEM_PROMPT)

    def test_examples_answer_with_numbered_law_first(self):
        for index, number in ((1, 'Bộ luật Lao động số 45/2019/QH14'), (3, 'Luật Bảo hiểm xã hội số 41/2024/QH15')):
            answer = FEW_SHOT_EXAMPLES[index]['content']
            self.assertTrue(answer.startswith('Theo khoản'), answer)
            self.assertIn(number, answer)
            self.assertIn('Như vậy,', answer)
            self.assertIn('Nguồn: ' + number, FEW_SHOT_EXAMPLES[index - 1]['content'])
            self.assertNotIn('.docx', FEW_SHOT_EXAMPLES[index - 1]['content'])

    def test_prompt_keeps_digits_for_numbers(self):
        # Robot tự đọc số (speech_text); Gemini viết số bằng chữ hay sai ("ba mươi mươi phần trăm").
        self.assertIn('Viết mọi con số bằng chữ số', SYSTEM_PROMPT)
        self.assertNotIn('Viết phần trăm bằng chữ', SYSTEM_PROMPT)
        self.assertIn('không tự đổi số thành chữ (robot có bộ đọc số riêng)', SYSTEM_PROMPT)
        # Đo 28/11: thêm ví dụ số viết bằng chữ vào lời nhắc làm 10 câu (S005, S013, H010, DT023...) trả lời thiếu ý
        # mà không giảm số câu viết số bằng chữ; giữ cách viết cũ.
        self.assertNotIn('"bảy mươi tuổi"', SYSTEM_PROMPT)
        self.assertIn('6 tháng', FEW_SHOT_EXAMPLES[1]['content'])
        self.assertIn('khoản 3 Điều 2', FEW_SHOT_EXAMPLES[3]['content'])


class RewrittenFactsTests(unittest.TestCase):
    """C9 (29/11): câu viết lại để tìm luật làm rơi con số người hỏi nêu ("bình quân lương 10 triệu" mất, "lương tôi
    đóng 8 triệu" thành "đóng mức 8 triệu"); dữ kiện chỉ tính từ câu viết lại nên không có số tiền."""

    def setUp(self):
        self.engine = AdaptiveRAG(None, None, None, None, None, None, today=lambda: date(2026, 11, 29))
        self.post = FakePostResult(chunks=[], query='q', context_string='context', n_input=0, n_filtered=0,
                                   n_output=0, token_estimate=0)

    def _context(self, rewritten, question):
        # answer_flow chuẩn hoá câu gốc (clean_question) trước khi vào AdaptiveRAG.
        cleaned = clean_question(question, date(2026, 11, 29))
        return self.engine._add_facts(self.post, [rewritten, cleaned]).context_string

    def test_rewrite_cannot_supply_personal_contributions_absent_from_original(self):
        context = self._context('Tôi đóng BHTN 20 năm thì được trợ cấp thất nghiệp mấy tháng?',
                                'Tôi mới đóng BHXH 20 năm, được trợ cấp thất nghiệp mấy tháng?')
        self.assertNotIn('đóng bảo hiểm thất nghiệp 240 tháng', context)

    def test_salary_dropped_by_rewrite(self):
        context = self._context(
            'Nữ sinh năm 1971 (55 tuổi năm 2026), đóng bảo hiểm xã hội 25 năm, suy giảm khả năng lao động 61%, nghỉ hưu '
            'trước tuổi thì tỷ lệ hưởng lương hưu là bao nhiêu phần trăm?',
            'Tôi là nữ đúng 55 tuổi năm 2026, đóng BHXH 25 năm, suy giảm 61%, bình quân lương 10 triệu, nghỉ hưu trước '
            'tuổi được bao nhiêu phần trăm?')
        self.assertIn('6.100.000 đồng', context)
        self.assertEqual(context.count('Theo khoản 1 Điều 65'), 1)

    def test_salary_reworded_by_rewrite(self):
        context = self._context(
            'Lao động nam đóng bảo hiểm xã hội mức 8 triệu đồng có vợ sinh thường con thứ hai vào ngày 30/06/2026 thì '
            'được nghỉ mấy ngày và chế độ thai sản được bao nhiêu tiền?',
            'Vợ tôi sinh thường con thứ hai ngày 30/6/2026, lương tôi đóng 8 triệu, tôi được nghỉ mấy ngày, được bao '
            'nhiêu tiền?')
        self.assertIn('1.666.667 đồng', context)

    def test_original_question_wins_over_rewrite(self):
        # C14 M6-11a: câu viết lại bỏ chữ "chỉ" trong "chỉ đóng BHXH tự nguyện", ra dữ kiện tính tiền ốm đau (dài hơn)
        # đè dữ kiện đúng "tự nguyện không có chế độ ốm đau" của câu gốc.
        context = self._context('Người lao động nghỉ ốm đau 5 ngày, lương 8 triệu đồng được hưởng trợ cấp ốm đau bao nhiêu '
                                'tiền?',
                                'Tôi chỉ đóng BHXH tự nguyện, nghỉ ốm 5 ngày, lương 8 triệu, được bao nhiêu tiền ốm đau?')
        self.assertIn('không có chế độ ốm đau', context)
        self.assertNotIn('1.250.000', context)

    def test_follow_up_keeps_rewritten_topic(self):
        # Câu hỏi tiếp ngắn không tự có dữ kiện: vẫn dùng dữ kiện của câu viết lại.
        context = self._context('Lao động nữ đóng bảo hiểm xã hội 20 năm thì tỷ lệ lương hưu là bao nhiêu phần trăm?',
                                'còn nữ thì sao')
        self.assertIn('55%', context)


class FactLabelTests(unittest.TestCase):
    """22/5.280 câu trả lời đã lưu nhắc tên mục dữ kiện dù lời nhắc cấm; câu lấy nguyên từ kết quả đo (28–29/11)."""

    def test_leading_label(self):
        cases = {
            'Theo [DỮ KIỆN TÍNH SẴN THEO LUẬT], người lao động đóng 8% tiền lương.':
                'Người lao động đóng 8% tiền lương.',
            'Như trên. Theo dữ kiện tính sẵn trong ngữ cảnh, mức trợ cấp một ngày bằng trợ cấp tháng chia 24.':
                'Như trên. Mức trợ cấp một ngày bằng trợ cấp tháng chia 24.',
            'Theo phần dữ kiện tính sẵn, đóng 20 năm thì lao động nữ có tỷ lệ lương hưu 55%.':
                'Đóng 20 năm thì lao động nữ có tỷ lệ lương hưu 55%.',
        }
        for answer, expected in cases.items():
            with self.subTest(answer=answer):
                self.assertEqual(drop_fact_label(answer), expected)

    def test_label_after_conclusion_word(self):
        cases = {
            'Như vậy, theo dữ kiện tính sẵn dựa trên lộ trình này, tuổi nghỉ hưu của lao động nữ là 57 tuổi.':
                'Như vậy, tuổi nghỉ hưu của lao động nữ là 57 tuổi.',
            'Như vậy, theo dữ kiện tính sẵn theo luật, tuổi nghỉ hưu của lao động nam là 61 tuổi 6 tháng.':
                'Như vậy, tuổi nghỉ hưu của lao động nam là 61 tuổi 6 tháng.',
            'Mức này áp dụng với lao động nam; ngoài ra, theo dữ kiện tính sẵn, tuổi nghỉ hưu là 61 tuổi 6 tháng.':
                'Mức này áp dụng với lao động nam; ngoài ra, tuổi nghỉ hưu là 61 tuổi 6 tháng.',
        }
        for answer, expected in cases.items():
            with self.subTest(answer=answer):
                self.assertEqual(drop_fact_label(answer), expected)

    def test_trailing_label_and_label_sentence(self):
        self.assertEqual(drop_fact_label('Tuổi nghỉ hưu là đủ 57 tuổi theo dữ kiện tính sẵn. Do đó, bạn cần chờ.'),
                         'Tuổi nghỉ hưu là đủ 57 tuổi. Do đó, bạn cần chờ.')
        self.assertEqual(drop_fact_label('Đóng 1% bảo hiểm thất nghiệp. Căn cứ theo dữ kiện tính sẵn theo luật.'),
                         'Đóng 1% bảo hiểm thất nghiệp.')

    def test_generate_cleans_answer(self):
        state = {'level': None, 'levels': []}
        generator = FakeGenerator(state, tokens=['Như vậy, theo dữ kiện tính sẵn, ', 'tuổi nghỉ hưu là 57 tuổi.'])
        engine = AdaptiveRAG(None, None, None, generator, None, lambda level: fake_thinking(state, level))
        self.assertEqual(engine._generate(None, 'minimal'), 'Như vậy, tuổi nghỉ hưu là 57 tuổi.')

    def test_answer_without_label_unchanged(self):
        answer = 'Theo khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, tỷ lệ là 45%. Như vậy, bạn được 45%.'
        self.assertEqual(drop_fact_label(answer), answer)


class AdaptiveHandlerTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[3]
        # Load only handler classes: importing rag_hybrid starts models and a server.
        from conversation_memory import ConversationMemory
        self.memory = ConversationMemory()
        self.engine = SimpleNamespace(reset_sources=Mock(), sources=Mock(return_value=[]))
        namespace = {'BaseHTTPRequestHandler': BaseHTTPRequestHandler, 'json': json, 'memory': self.memory,
                     'engine': self.engine}
        for path, name in ((root / 'rag_system/rag.py', 'RAGHandler'),
                           (root / 'hardware/esp32_voice/rag_hybrid.py', 'AdaptiveHandler')):
            tree = ast.parse(path.read_text())
            node = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == name)
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
            if name == 'RAGHandler':
                self.rag = SimpleNamespace(RAGHandler=namespace[name],
                                           process_web_query=Mock(return_value='Đáp án.'), log=Mock())
                namespace['rag'] = self.rag
        self.handler_type = namespace['AdaptiveHandler']

    def request(self, payload, path='/api/chat'):
        handler = object.__new__(self.handler_type)
        raw = json.dumps(payload).encode()
        handler.path = path
        handler.headers = {'Content-Length': str(len(raw))}
        handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
        handler.send_response, handler.send_header, handler.end_headers = Mock(), Mock(), Mock()
        handler.do_POST()
        return handler

    def test_chat_preserves_json_keys_and_session_without_cors(self):
        handler = self.request({'text': ' Hỏi? ', 'session': 'alice', 'user_id': 'user-1'})
        self.rag.process_web_query.assert_called_once_with('Hỏi?', 'alice', use_bank=True)
        self.assertEqual(json.loads(handler.wfile.getvalue()),
                         {'success': True, 'answer': 'Đáp án.', 'sources': [], 'user_id': 'user-1'})
        handler.send_response.assert_called_once_with(200)
        # Chỉ web (phía máy chủ) và pc_ai gọi cổng này; không trang nào được đọc từ trình duyệt.
        self.assertNotIn('Access-Control-Allow-Origin',
                         [call.args[0] for call in handler.send_header.call_args_list])

    def test_expired_robot_answer_does_not_enter_history(self):
        from answer_flow import wrap_answerer
        from pc_ai import PCAI
        from contextlib import nullcontext
        engine = AdaptiveRAG(FakePre(), FakeRetriever(), FakePost(), Mock(), lambda **kw: 'Luật',
                             lambda level: nullcontext(), memory=self.memory)
        now = [1_000_000_000]

        def finish_late(_):
            now[0] = 4_000_000_000
            yield 'Đã có câu trả lời.'

        engine.generator.stream.side_effect = finish_late
        self.rag.process_web_query.side_effect = wrap_answerer(engine.answer, memory=self.memory)
        service = PCAI(None, 'giọng thử')
        question = 'Thời gian đóng BHTN được tính thế nào?'

        def post(url, *, json, timeout):
            handler = self.request(json)
            from json import loads
            payload = loads(handler.wfile.getvalue())
            response = Mock(status_code=200)
            response.json.return_value = payload
            return response

        with patch('pc_ai.requests.post', side_effect=post), patch('time.time_ns', side_effect=lambda: now[0]):
            service.chat(question, turn_deadline_ns=3_000_000_000)
        self.assertEqual(self.memory.get('robot-' + service.session), [])

    def test_invalid_sessions_default_to_robot(self):
        for session in (None, '', '   ', 42, [], {}):
            with self.subTest(session=session):
                self.request({'text': 'Hỏi?', 'session': session})
                self.rag.process_web_query.assert_called_with('Hỏi?', 'robot', use_bank=True)
        self.request({'text': 'Hỏi?'})
        self.rag.process_web_query.assert_called_with('Hỏi?', 'robot', use_bank=True)

    def test_empty_text_and_backend_failure_preserve_errors(self):
        handler = self.request({'text': ' '})
        handler.send_response.assert_called_once_with(400)
        self.assertEqual(json.loads(handler.wfile.getvalue()), {'success': False, 'error': 'Thiếu text'})
        self.rag.process_web_query.assert_not_called()
        self.rag.process_web_query.side_effect = RuntimeError('backend failed')
        handler = self.request({'text': 'Hỏi?'})
        handler.send_response.assert_called_once_with(500)
        self.assertEqual(json.loads(handler.wfile.getvalue()), {'success': False, 'error': 'backend failed'})

    def test_handler_seeds_memory_from_history(self):
        history = [['Đóng bao lâu thì có lương hưu?', 'Đủ 15 năm.'], ['Nữ bao nhiêu tuổi?', '57 tuổi.']]
        handler = self.request({'text': 'cụ thể là sao', 'session': 'web-1-9', 'history': history})
        handler.send_response.assert_called_once_with(200)
        self.assertEqual(self.memory.get('web-1-9'), [tuple(turn) for turn in history])
        self.rag.process_web_query.assert_called_once_with('cụ thể là sao', 'web-1-9', use_bank=True)

    def test_handler_rejects_bad_history_shape(self):
        self.memory.add('web-1-9', 'giữ', 'nguyên')
        for history in ('chuỗi', [['một phần tử']], [[1, 2]], [None], {'a': 'b'}):
            with self.subTest(history=history):
                handler = self.request({'text': 'Hỏi?', 'session': 'web-1-9', 'history': history})
                handler.send_response.assert_called_once_with(200)
                self.assertEqual(self.memory.get('web-1-9'), [('giữ', 'nguyên')])

    def test_other_paths_delegate_to_parent(self):
        with patch.object(self.rag.RAGHandler, 'do_POST') as parent:
            self.request({'text': 'Hỏi?'}, '/robot')
        parent.assert_called_once_with()


class ListenablePromptTests(unittest.TestCase):
    """Người dùng 29/11: Emily chủ yếu NÓI cho người nghe; câu ngắn, một ý, không ngoặc."""

    def test_examples_are_easy_to_listen(self):
        from adaptive_prompt import FEW_SHOT_EXAMPLES
        from eval_moc import MAX_SENTENCE_WORDS, longest_sentence
        for example in FEW_SHOT_EXAMPLES:
            if example['role'] == 'assistant':
                with self.subTest(answer=example['content'][:60]):
                    self.assertLessEqual(longest_sentence(example['content']), MAX_SENTENCE_WORDS)
                    self.assertNotIn(';', example['content'])

    def test_concise_rule_keeps_full_answer_to_the_question(self):
        # Hồi quy moi8: DT007 hỏi "có được nhận không" mà không nói mức; H020 hỏi "trốn đóng thì sao" chỉ nêu một hậu quả.
        from adaptive_prompt import SYSTEM_PROMPT
        from complete_stream import VOICE_RULE
        for text in (SYSTEM_PROMPT, VOICE_RULE):
            with self.subTest(text=text[:40]):
                self.assertIn('nêu luôn mức được nhận', text)
                self.assertIn('nêu đủ các hậu quả', text)

    def test_short_sentences_keep_citation_and_every_level(self):
        # Hồi quy moi9: câu ngắn làm Gemini bỏ "Điều 3" (GQ027), bỏ Điều trong "Theo Thông tư số 12/2025" (GQ002),
        # bỏ mức 60%, 50%, 40% (T016).
        from adaptive_prompt import ANSWER_INSTRUCTION, SYSTEM_PROMPT
        from complete_stream import VOICE_RULE
        for text in (ANSWER_INSTRUCTION, SYSTEM_PROMPT, VOICE_RULE):
            with self.subTest(text=text[:40]):
                self.assertIn('không bớt nội dung', text)
                self.assertIn('giữ đủ điểm, khoản, Điều và số hiệu văn bản', text)
                self.assertIn('nêu đủ từng mức, từng điều kiện', text)

    def test_facts_must_agree_with_applicable_law(self):
        from adaptive_prompt import SYSTEM_PROMPT, USER_TEMPLATE, ANSWER_INSTRUCTION
        from complete_stream import CompleteModels
        from tests.test_complete_stream import chunk
        engine = AdaptiveRAG(None, None, None, None, None, None)
        questions = json.loads((Path(__file__).resolve().parents[1] / 'eval/bo_de_m6_2026_11_29.json').read_text())
        query = next(row['question'] for row in questions if row['id'] == 'M6-07a')
        post = FakePostResult([], query, 'Nguồn: Luật Dân số số 113/2025/QH15 | Điều 29', 0, 0, 0, 0)
        context = engine._add_facts(post, [clean_question(query)]).context_string
        self.assertIn('chưa áp dụng mức 10 ngày', context)
        self.assertIn('05 ngày làm việc', context)
        request = SYSTEM_PROMPT + USER_TEMPLATE.format(today='10/12/2026', query=query, context=context) + ANSWER_INSTRUCTION
        wire = Mock()
        wire.generate_content_stream.return_value = [chunk('Đủ.', 'STOP')]
        list(CompleteModels(wire).generate_content_stream(contents=request, config=SimpleNamespace()))
        sent = wire.generate_content_stream.call_args.kwargs['contents']
        self.assertIn('văn bản có hiệu lực tại thời điểm', sent)
        self.assertNotIn('cho kết quả khác thì theo dữ kiện', sent)
        self.assertNotIn('cho kết quả khác dữ kiện, theo dữ kiện', sent)
        self.assertIn('1.666.667 đồng', sent)

    def test_rules_mention_listeners(self):
        from adaptive_prompt import ANSWER_INSTRUCTION, SYSTEM_PROMPT
        from complete_stream import VOICE_RULE
        for text in (ANSWER_INSTRUCTION, SYSTEM_PROMPT, VOICE_RULE):
            with self.subTest(text=text[:40]):
                self.assertIn('người nghe', text)
                self.assertIn('một ý', text)


if __name__ == '__main__':
    unittest.main()
