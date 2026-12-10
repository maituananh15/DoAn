"""Choose retrieval size and thinking level without importing the RAG backend."""
import logging
import threading
from contextlib import nullcontext
import re
from dataclasses import dataclass, replace
from datetime import date

from context_select import diversify
from doc_names import document_name, name_sources
from benefit_facts import (contribution_fact, disability_pension_fact, pension_projection_results, pension_rate_fact, pension_shortfall_fact, survivor_fact, voluntary_maternity_fact,
                           withdraw_once_fact)
from bhyt_facts import (bhyt_forgot_card_fact, bhyt_multi_group_fact, bhyt_payer_fact, bhyt_rate_fact,
                        bhyt_self_referral_fact)
from conversation_memory import ConversationMemory
from maternity_facts import (father_leave_fact, infertility_fact, maternity_eligibility_fact, maternity_recovery_fact, miscarriage_fact,
                             mother_leave_fact, quit_before_birth_fact)
from participant_facts import (business_owner_with_contract_fact, commune_part_time_rate_fact, employer_any_size_fact,
                               evasion_fact,
                               unit_info_change_fact, unpaid_manager_rate_fact, voluntary_eligibility_fact,
                               voluntary_regimes_fact)
from query_rewriter import rewrite
from query_router import classify, expand_terms, glossary_suffix, names_topic
from question_text import asks_quantity, is_follow_up, merge_follow_up, states_quantity
from adaptive_prompt import reader_wording
from legal_calc.answer import GroundedAnswer, source_item
from legal_calc.extract import extract_turn
from refusal import REFUSAL_TEXT, is_refusal
from rephrase import is_rephrase_request, rephrase
from retirement_age import retirement_fact
from sickness_facts import sickness_rate_fact, sickness_recovery_fact
from social_pension_fact import social_pension_fact
from unemployment_fact import unemployment_fact

K_BY_KIND = {'lookup': 5, 'reasoning': 8, 'follow_up': 8}
THINKING_BY_KIND = {'lookup': 'minimal', 'reasoning': 'low', 'follow_up': 'low'}
RETRIEVE_TOP_K = 16
RETRY_MIN_SCORE = 0.5
RETRY_K = 10
RETRY_THINKING = 'medium'
# Câu hỏi tiếp: mang sang tối đa 2 đoạn khớp chắc với câu trước (DT007 mất "10 lần mức tham chiếu" khi hỏi tiếp).
CARRY_K = 2
CARRY_MIN_SCORE = 0.9
LOG = logging.getLogger('astrobot.adaptive')
CONTEXT_LOG = logging.getLogger('astrobot.context')
# Câu generation.py trả khi Gemini lỗi: không phải câu trả lời, không lưu vào hội thoại.
SYSTEM_ERROR_PREFIX = 'Xin lỗi, hệ thống đang gặp sự cố'
FACT_HEADER = '[DỮ KIỆN TÍNH SẴN THEO LUẬT]'
# 22/5.280 câu trả lời đã lưu (28–29/11) vẫn nhắc tên mục này dù lời nhắc cấm: "Theo dữ kiện tính sẵn, ...",
# "Như vậy, theo dữ kiện tính sẵn theo luật, ...", "... 57 tuổi theo dữ kiện tính sẵn.". Câu trả lời đã ghép trọn
# trước khi chuyển đi (complete_stream) nên bỏ cụm này bằng mã.
_LABEL = (r'\[?\s*(?:phần\s+|các\s+)?dữ kiện\s+(?:đã\s+)?tính sẵn(?:\s+theo luật)?\s*\]?'
          r'(?:\s+(?:trong ngữ cảnh|dựa trên [^,.;]{1,40}))?')
_LABEL_SENTENCE = re.compile(r'(?:^|(?<=[.!?]))\s*(?:căn cứ\s+)?theo\s+' + _LABEL + r'\s*[.!?]', re.I)
_LABEL_LEAD = re.compile(r'(?:căn cứ\s+)?theo\s+' + _LABEL + r'\s*,\s*', re.I)
_LABEL_TAIL = re.compile(r'\s*,?\s+theo\s+' + _LABEL + r'(?=\s*[.,;!?])', re.I)


def drop_fact_label(answer: str) -> str:
    """Bỏ cụm nhắc tên mục dữ kiện tính sẵn khỏi câu trả lời; viết hoa lại chữ đầu câu nếu cụm đứng đầu câu."""
    text = _LABEL_SENTENCE.sub('', answer)

    pieces, last = [], 0
    for match in _LABEL_LEAD.finditer(text):
        pieces.append(text[last:match.start()])
        before = text[:match.start()].rstrip()
        last = match.end()
        if not before or before[-1] in '.!?':
            # Cụm đứng đầu câu: viết hoa chữ kế tiếp.
            pieces.append(text[last:last + 1].upper())
            last += 1
    pieces.append(text[last:])
    text = ''.join(pieces)
    return _LABEL_TAIL.sub('', text).strip()


_SENTENCE_BREAK = re.compile(r'(?<=[.?!])\s+')


def add_missing_results(answer: str, results: list[tuple[str, str]]) -> str:
    """Chèn câu kết quả bắt buộc mà câu trả lời thiếu, đặt trước câu hỏi lại cuối (nếu có).

    results: (tỷ lệ như "57%", câu nói tỷ lệ đó). C17 (29/11) MOC01: Gemini lúc bỏ tỷ lệ hiện tại, lúc bỏ tỷ lệ khi
    nghỉ hưu dù dữ kiện có cả hai.
    """
    missing = [sentence for rate, sentence in results
               if not re.search(r'(?<![\d,])' + re.escape(rate[:-1]) + r'\s*%', answer)]
    if not missing:
        return answer
    # Chỉ kết thúc câu ở dấu câu có khoảng trắng sau nó, không ở dấu chấm trong 10.000.000.
    start = len(answer)
    if answer.rstrip().endswith('?'):
        start = max((m.end() for m in _SENTENCE_BREAK.finditer(answer.rstrip())), default=0)
    return ' '.join(part for part in (answer[:start].strip(), *missing, answer[start:].strip()) if part)


@dataclass
class Plan:
    kind: str
    queries: list[str]
    final_k: int
    thinking: str
    retried: bool = False


def clause_label(khoan: str) -> str:
    """Payload "khoan" là đầu khoản ("2. Tuổi nghỉ hưu ..."); nguồn chỉ cần "khoản 2"."""
    match = re.match(r'\s*(?:khoản\s+)?(\d+)\s*\.?(?:\s|$)', khoan, flags=re.IGNORECASE)
    return f'khoản {match.group(1)}' if match else ''


class AdaptiveRAG:
    def __init__(self, pre, retriever, post, generator, assemble_context, thinking_ctx,
                 memory: ConversationMemory = None, llm=None, today=date.today,
                 local_lock=None, retrieve_top_k: int = RETRIEVE_TOP_K, calc_mode='legacy'):
        self.pre = pre
        self.retriever = retriever
        self.post = post
        self.generator = generator
        self.assemble_context = assemble_context
        self.thinking_ctx = thinking_ctx
        self.memory = memory if memory is not None else ConversationMemory()
        self.llm = llm
        self.today = today
        if calc_mode not in ('legacy', 'off', 'on'):
            raise ValueError('LEGAL_CALC_MODE phải là legacy, off hoặc on')
        self.calc_mode = calc_mode
        # Embedding, BM25 và reranker dùng chung một tokenizer/GPU: chỉ một luồng chạy cùng lúc.
        # Gọi Gemini nằm ngoài khóa để người hỏi sau không phải chờ câu trả lời của người trước.
        self.local_lock = local_lock if local_lock is not None else nullcontext()
        self.retrieve_top_k = retrieve_top_k
        # Nguồn của câu trả lời gần nhất, riêng từng luồng (mỗi yêu cầu HTTP một luồng).
        self._local = threading.local()
        self.secondary_top_k = max(1, retrieve_top_k // 2)

    @property
    def last_plan(self):
        return getattr(self._local, 'plan', None)

    @last_plan.setter
    def last_plan(self, plan):
        self._local.plan = plan

    def plan(self, question: str, session: str, *, history=None, extracted=None) -> Plan:
        if history is None:
            history = self.memory.get(session)
        kind = classify(question, bool(history))
        # Đang trò chuyện thì câu nào cũng có thể dựa vào câu trước ("nữ thì sao", "thế còn tự nguyện"):
        # luôn viết lại thành câu độc lập; câu tra cứu khi đó đi đường hỏi tiếp (k=8, thinking low).
        # Câu không nêu chủ đề bảo hiểm ("ý tôi là được tối đa mấy tháng") phải dựa vào câu trước kể cả khi viết lại
        # lỗi (moi10 DT006: Gemini quá tải, câu bị tìm một mình nên từ chối).
        standalone = kind == 'lookup'
        if history and standalone:
            kind = 'follow_up'
        # Câu tự đủ nghĩa: viết lại lỗi thì dùng chính câu đó, không ghép với chủ đề cũ.
        if extracted and extracted.queries:
            queries = list(extracted.queries)
            if extracted.status in ('none', 'extract_error', 'no_authority', 'out_of_scope'):
                # Câu viết lại có thể bỏ cả diện hưởng lẫn số liệu. Dùng nguyên văn để tìm căn cứ.
                original = merge_follow_up(history[-1][0], question) if history and is_follow_up(question) else question
                queries = list(dict.fromkeys([original, *queries]))[:3]
        elif kind == 'lookup':
            queries = [expand_terms(question)]
        else:
            queries = rewrite(question, history, None if extracted else self.llm, self.thinking_ctx,
                              fallback=[expand_terms(question)] if standalone and names_topic(question) else None)
        # Câu viết lại thường mất thuật ngữ luật của từ đời thường ("chưa chốt sổ"); gắn lại vào câu đầu.
        suffix = glossary_suffix(question)
        if kind != 'lookup' and suffix and queries and not queries[0].endswith(suffix):
            queries = [queries[0] + suffix] + queries[1:]
        self.last_plan = Plan(kind, queries, K_BY_KIND[kind], THINKING_BY_KIND[kind])
        return self.last_plan

    def _carried(self, previous: str, template):
        """Các đoạn khớp chắc nhất với câu hỏi lượt trước, đã qua bước hậu xử lý."""
        pr_result = self.pre.run(query=previous, use_hyde=False, use_expand=False)
        found = self.retriever.retrieve(pr_result=pr_result, top_k=self.secondary_top_k).chunks
        best = sorted((chunk for chunk in found if chunk.rerank_score >= CARRY_MIN_SCORE),
                      key=lambda chunk: chunk.rerank_score, reverse=True)[:CARRY_K]
        if not best:
            return []
        carried = replace(template, chunks=best, n_returned=len(best), query=previous)
        return self.post.process(ret_result=carried, final_top_k=len(best)).chunks

    def _retrieve(self, queries: list[str], final_k: int, carry_from: str | None = None):
        with self.local_lock:
            return self._retrieve_locked(queries, final_k, carry_from)

    def _retrieve_locked(self, queries: list[str], final_k: int, carry_from: str | None):
        first_result = None
        merged = {}
        for index, query in enumerate(queries[:3]):
            pr_result = self.pre.run(query=query, use_hyde=False, use_expand=False)
            ret_result = self.retriever.retrieve(
                pr_result=pr_result, top_k=self.retrieve_top_k if index == 0 else self.secondary_top_k,
            )
            if first_result is None:
                first_result = ret_result
            for chunk in ret_result.chunks:
                previous = merged.get(chunk.chunk_id)
                if previous is None or chunk.rerank_score > previous.rerank_score:
                    merged[chunk.chunk_id] = chunk
        if not merged:
            return None
        chunks = sorted(merged.values(), key=lambda chunk: chunk.rerank_score, reverse=True)
        ret_result = replace(first_result, chunks=chunks, n_returned=len(chunks), query=queries[0])
        result = self.post.process(ret_result=ret_result, final_top_k=final_k * 2)
        chunks = diversify(result.chunks, final_k, queries[0])
        if carry_from:
            have = {getattr(getattr(chunk, 'original', chunk), 'chunk_id', None) for chunk in chunks}
            chunks = chunks + [chunk for chunk in self._carried(carry_from, ret_result)
                               if getattr(getattr(chunk, 'original', chunk), 'chunk_id', None) not in have]
        # Ghi các đoạn thực sự gửi Gemini (văn bản | Điều | đầu đoạn) để biết lỗi do tìm tài liệu hay do Gemini chọn sai.
        # Logger riêng: không lẫn vào log "astrobot.adaptive" mà test thử lại đang đếm.
        for index, chunk in enumerate(chunks, 1):
            original = getattr(chunk, 'original', chunk)
            head = ' '.join((getattr(chunk, 'final_text', '') or getattr(original, 'raw_text', '') or '').split())
            CONTEXT_LOG.info('[CTX] %d. %s | %s | %.3f | %s', index,
                             document_name(getattr(original, 'source_file', '') or ''),
                             (getattr(original, 'dieu', '') or '')[:70], getattr(original, 'rerank_score', 0.0),
                             head[:160])
        return replace(
            result, chunks=chunks, n_output=len(chunks),
            context_string=name_sources(self.assemble_context(chunks=chunks, query=result.query)),
        )

    def _add_facts(self, post_result, texts: list[str]):
        """Đưa dữ kiện tính sẵn (trợ cấp hưu trí xã hội, tuổi nghỉ hưu, trợ cấp thất nghiệp) lên đầu ngữ cảnh."""
        if post_result is None:
            return None
        for index, text in enumerate(texts):
            facts = {key: fact for key, fact in self._fact_slots(text) if fact}
            if not facts:
                continue
            # C9 (29/11): câu viết lại làm rơi hoặc đổi chi tiết người hỏi nêu ("bình quân lương 10 triệu" mất; C14:
            # "chỉ đóng tự nguyện" thành "tham gia tự nguyện"). Cùng một loại dữ kiện mà câu gốc cũng tính được thì
            # dùng bản của câu gốc: lời người hỏi là nguồn đúng. Chủ đề vẫn theo câu đầu có dữ kiện để câu hỏi tiếp ngắn
            # ("còn nữ thì sao") giữ dữ kiện của câu viết lại.
            for later in texts[index + 1:]:
                for key, fact in self._fact_slots(later):
                    if fact and key in facts:
                        facts[key] = fact
            joined = '\n'.join(facts.values())
            return replace(post_result,
                           context_string=f'{FACT_HEADER}\n{joined}\n\n{post_result.context_string}')
        return post_result

    @staticmethod
    def _askers_words(post_result, question: str, history):
        """Câu không có lịch sử: Gemini trả lời đúng lời người hỏi; câu viết lại chỉ dùng để tìm luật.

        C16 (29/11) MOC01: "sau này lương hưu được bao nhiêu phần trăm" viết lại thành "tính đến năm 2026 thì tỷ lệ
        bao nhiêu" nên Gemini bỏ tỷ lệ lúc nghỉ hưu dù dữ kiện có. Câu hỏi tiếp vẫn dùng câu viết lại vì Gemini không
        thấy lịch sử.
        """
        if post_result is None:
            return post_result
        if history:
            # Câu viết lại có thể hẹp hơn lời người hỏi (thử giọng 30/11: "đóng bảo hiểm" thành "đóng bảo hiểm xã hội",
            # mất bảo hiểm y tế và thất nghiệp). Lời người hỏi đứng trước; câu viết lại chỉ để hiểu ngữ cảnh.
            # Câu cụt ("còn nữ thì sao") chỉ đi bằng câu viết lại; câu tự nêu chủ đề thì kèm nguyên văn.
            if names_topic(question) and question.strip() != post_result.query.strip():
                return replace(post_result, query=f'{question.strip()}\n(Hiểu theo hội thoại trước: {post_result.query})')
            return post_result
        return replace(post_result, query=question)

    def _facts(self, text: str) -> list[str]:
        return [fact for _, fact in self._fact_slots(text) if fact]

    def _fact_slots(self, text: str) -> list[tuple[object, str | None]]:
        """Từng dữ kiện kèm khoá (loại dữ kiện) để so cùng loại giữa câu viết lại và câu gốc."""
        # Hưu trí xã hội đứng riêng: "76 tuổi không có lương hưu" cũng khớp chủ đề tuổi nghỉ hưu nhưng không hỏi chuyện đó.
        social = social_pension_fact(text)
        if social:
            return [('social', social)]
        today = self.today()
        found = (retirement_fact(text, today), pension_shortfall_fact(text), pension_rate_fact(text, today),
                 disability_pension_fact(text, today), withdraw_once_fact(text),
                 contribution_fact(text), survivor_fact(text), voluntary_maternity_fact(text), unemployment_fact(text, today),
                 bhyt_rate_fact(text), bhyt_self_referral_fact(text), bhyt_payer_fact(text), bhyt_multi_group_fact(text),
                 bhyt_forgot_card_fact(text),
                 sickness_rate_fact(text), sickness_recovery_fact(text),
                 maternity_recovery_fact(text), father_leave_fact(text), mother_leave_fact(text), miscarriage_fact(text),
                 quit_before_birth_fact(text), maternity_eligibility_fact(text), infertility_fact(text),
                 commune_part_time_rate_fact(text),
                 unpaid_manager_rate_fact(text), employer_any_size_fact(text),
                 business_owner_with_contract_fact(text), voluntary_regimes_fact(text), unit_info_change_fact(text),
                 voluntary_eligibility_fact(text), evasion_fact(text))
        return list(enumerate(found))

    def _generate(self, post_result, thinking: str) -> str:
        with self.thinking_ctx(thinking):
            return drop_fact_label(''.join(token for token in self.generator.stream(post_result) if token).strip())

    def reset_sources(self):
        self._local.sources = []

    def sources(self) -> list[dict]:
        return list(getattr(self._local, 'sources', []))

    def _remember_sources(self, post_result, citations=()):
        items = [source_item(citation) for citation in citations]
        for chunk in (post_result.chunks if post_result else ()):
            original = getattr(chunk, 'original', chunk)
            item = {'van_ban': document_name(getattr(original, 'source_file', '') or ''),
                    'dieu': getattr(original, 'dieu', '') or '',
                    'khoan': clause_label(getattr(original, 'khoan', '') or '')}
            items.append(item)
        seen, sources = set(), []
        for item in items:
            article = re.match(r'Điều\s+\d+\w*', item['dieu'], re.I) if citations else None
            paragraph = re.search(r'khoản\s+\d+', item['khoan'], re.I) if citations else None
            key = (item['van_ban'], article[0] if article else item['dieu'],
                   paragraph[0] if paragraph else item['khoan'])
            if item['van_ban'] and key not in seen:
                seen.add(key)
                sources.append(item)
        self._local.sources = sources

    def answer(self, question: str, session: str = 'robot', *, raw_question=None, lookup_if_general=None) -> str:
        self.reset_sources()
        original = raw_question or question
        token = prior = extracted = None
        if self.calc_mode == 'on':
            token, history, prior = self.memory.begin_calc(session)
        else:
            history = self.memory.get(session)

        def remember(answer, topic, profile=None):
            if token is not None:
                self.memory.finish_calc(session, token, original, answer, profile, self.sources())
            elif answer:
                self.memory.add(session, topic, answer)

        if history and is_rephrase_request(question):
            # Nói lại câu trước cho dễ hiểu: không tìm kiếm lại; giữ câu hỏi cũ làm chủ đề hội thoại.
            topic, last_answer = history[-1]
            self.last_plan = Plan('rephrase', [topic], 0, 'minimal')
            if prior:
                answer = last_answer
                self._local.sources = [dict(item) for item in token.sources]
            else:
                answer = reader_wording(rephrase(question, last_answer, self.llm, self.thinking_ctx))
            remember(answer, topic, prior)
            return answer
        if self.calc_mode == 'on':
            extracted = extract_turn(original, self.llm, previous=prior, today=self.today(), history=history)
            LOG.info('legal_calc status=%s op=%s slot=%s', extracted.status,
                     extracted.state.bai_toan if extracted.state else '-',
                     extracted.state.missing_key if extracted.state and extracted.state.missing_key else '-')
            if extracted.status == 'need_input':
                self.last_plan = Plan('follow_up', list(extracted.queries), 0, 'minimal')
                if extracted.result.sources:
                    self._remember_sources(None, extracted.result.sources)
                remember(extracted.question, question, extracted.state)
                return extracted.question
            if extracted.status == 'none' and lookup_if_general:
                hit = lookup_if_general(question)
                if hit:
                    self.last_plan = Plan('kho', [question], 0, 'minimal')
                    remember(hit.answer, question)
                    return hit.answer
        plan = self.plan(question, session, history=history, extracted=extracted)
        # Dữ kiện đọc từ câu viết lại nhưng bỏ phần thuật ngữ gắn thêm: "(…thời gian đóng…)" làm "nghỉ việc 2 tháng"
        # thành "đóng 2 tháng" (RT003).
        first, suffix = plan.queries[0], glossary_suffix(question)
        fact_texts = [first[:-len(suffix)] if suffix and first.endswith(suffix) else first, question]
        # Gemini không thấy lịch sử: câu hỏi tiếp cần đoạn luật lượt trước đã dùng ("khoản này", "mức đó").
        previous = history[-1][0] if history and plan.kind != 'lookup' else None
        def retrieve(texts):
            found = self._retrieve(plan.queries, plan.final_k, previous)
            if self.calc_mode == 'legacy':
                found = self._add_facts(found, texts)
            if found and extracted and history and is_follow_up(original):
                return replace(found, query=merge_follow_up(history[-1][0], original))
            return self._askers_words(found, question, history)

        post_result = retrieve(fact_texts)
        if (extracted and extracted.status in ('ok', 'ineligible') and extracted.result.sources
                and (extracted.result.values or extracted.result.reason)):
            grounded = GroundedAnswer(extracted)
            answer = grounded.render()
            if post_result is not None:
                context = grounded.context(post_result.context_string)
                try:
                    answer = grounded.checked(self._generate(replace(post_result, context_string=context), plan.thinking))
                except Exception as exc:
                    LOG.warning('Diễn giải lỗi (%s), dùng kết quả đã đối chiếu', type(exc).__name__)
            self._remember_sources(post_result, grounded.sources)
            remember(answer, question, extracted.state)
            return answer
        if post_result is None:
            remember(None, question, prior if extracted and extracted.status == 'extract_error' else None)
            return REFUSAL_TEXT
        answer = self._generate(post_result, plan.thinking)
        used = post_result
        # Hỏi "bao nhiêu" mà trả lời không có con số (chỉ "theo quy định") cũng là chưa trả lời.
        vague = asks_quantity(question) and not is_refusal(answer) and not states_quantity(answer)
        if is_refusal(answer) or vague:
            highest_score = max(
                (getattr(getattr(chunk, 'original', chunk), 'rerank_score', 0)
                 for chunk in post_result.chunks), default=0,
            )
            if highest_score >= RETRY_MIN_SCORE:
                LOG.info('Retrying kind=%s highest_score=%s%s', plan.kind, highest_score,
                         ' (thiếu con số)' if vague else '')
                plan.retried = True
                plan.final_k = RETRY_K
                plan.thinking = RETRY_THINKING
                if plan.kind == 'lookup' and not extracted:
                    plan.queries = rewrite(
                        question, self.memory.get(session), self.llm, self.thinking_ctx,
                    )
                post_result = retrieve([plan.queries[0], question])
                retry_answer = (REFUSAL_TEXT if post_result is None else
                                self._generate(post_result, plan.thinking))
                # Lần thử lại từ chối thì giữ câu đầu (còn có căn cứ) thay vì đổi sang từ chối.
                if not (vague and is_refusal(retry_answer)):
                    answer = retry_answer
                    used = post_result
        answer = reader_wording(answer)
        if not is_refusal(answer) and not answer.startswith(SYSTEM_ERROR_PREFIX):
            if self.calc_mode == 'legacy':
                answer = add_missing_results(answer, pension_projection_results(question, self.today()))
            if used is not None:
                self._remember_sources(used)
            remember(answer, plan.queries[0], extracted.state if extracted and extracted.status == 'extract_error' else None)
        else:
            remember(None, question)
        return answer
