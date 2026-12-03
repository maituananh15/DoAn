#!/usr/bin/env python3
"""Bộ chạy thử: embedding CPU, reranker GPU FP16 hoặc CPU khi thiếu CUDA."""
import os
import json
import sys
import threading
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'rag_system'))
import torch
import rag
import generation
import retrieval
import post_retrieval
import adaptive_prompt
import scope_fix
from adaptive_rag import AdaptiveRAG
from conversation_memory import ConversationMemory
from persona import GREETING
from backend_guard import choose_profile, guard_retrieve, qdrant_ping
from answer_bank import AnswerBank
from answer_flow import QuestionLog, wrap_answerer
from legal_validity import current_as_of, validity_conditions
generation.SYSTEM_PROMPT = adaptive_prompt.SYSTEM_PROMPT.replace('Astrobot', 'Emily')
generation.FEW_SHOT_EXAMPLES = adaptive_prompt.FEW_SHOT_EXAMPLES
generation.GENERATION_PROMPT_TEMPLATE = adaptive_prompt.USER_TEMPLATE
generation.COT_SUFFIX = adaptive_prompt.cot_suffix(generation.COT_SUFFIX)
generation.GENERATION_TEMPERATURE = 0.0
rag.generator.use_fewshot = True
rag.GREETING_RESPONSE = GREETING
from complete_stream import CompleteClient, use_thinking
from google import genai
from key_fallback import (KeyFallbackClient, MinuteRetryClient, backup_clients_from_env, fallback_chain,
                          paid_client_from_env)
# Bọc client riêng cấu hình robot, không sửa source backend.
rag.GEMINI_MAX_RETRIES = 1
primary = CompleteClient(rag.gemini_client._client)
# Khóa trả phí mua qua bên bán lại (vd. shopaikey) cần base URL riêng; để trống = Google trực tiếp.
PAID_BASE_URL = os.getenv('GEMINI_PAID_BASE_URL', '').strip()
paid = paid_client_from_env(lambda key: CompleteClient(genai.Client(
    api_key=key,
    http_options=genai.types.HttpOptions(base_url=PAID_BASE_URL) if PAID_BASE_URL else None)))
# Khóa miễn phí dự phòng (GEMINI_API_KEY_2, _3...) gọi thẳng Google, dùng trước khóa trả phí.
backups = backup_clients_from_env(lambda key: CompleteClient(genai.Client(api_key=key)))
rag.gemini_client._client = MinuteRetryClient(KeyFallbackClient(primary, fallback_chain(backups, paid)))
rag.log.info('Khóa Gemini miễn phí dự phòng: %d', len(backups))
rag.log.info('Khóa Gemini dự phòng trả phí: %s%s', 'CÓ' if paid else 'KHÔNG',
             f' qua {PAID_BASE_URL}' if paid and PAID_BASE_URL else '')
rag.embedder.to('cpu')
if rag.retriever.reranker is None:
    raise RuntimeError('Cấu hình thử yêu cầu bật reranker')
reranker = rag.retriever.reranker.model
if torch.cuda.is_available():
    reranker.model.half().to('cuda:0')
else:
    torch.set_num_threads(4)
    reranker.model.float().to('cpu')
    rag.log.warning('CUDA chưa khả dụng; bản thử Emily dùng CPU và có thể trả lời chậm hơn.')
reranker.model.eval()
# Laptop chỉ CPU: ít ứng viên, bỏ mở rộng Điều + rerank lần hai. GPU: cấu hình đầy đủ.
profile = choose_profile(torch.cuda.is_available(), os.getenv('ASTROBOT_PROFILE', ''))
rag.RETRIEVAL_TOP_K = profile['top_k']
rag.retriever.candidate_mult = profile['candidate_mult']
rag.retriever.candidate_mult = 3
retrieval.USE_ARTICLE_EXPANSION = profile['article_expansion']
# Rerank từng cặp, giới hạn đoạn dùng chấm điểm; context gốc vẫn được giữ.
reranker.max_length = profile['rerank_max_length']
rag.log.info('Profile %s: top_k=%s, candidates=%s, article_expansion=%s, rerank_max_length=%s',
             profile['name'], profile['top_k'], profile['top_k'] * profile['candidate_mult'],
             profile['article_expansion'], profile['rerank_max_length'])
# /api/chat: làm sạch câu → câu xã giao → kho đã duyệt → mức suy nghĩ theo loại câu → RAG + Gemini.
VOICE_DIR = Path(__file__).resolve().parent
bank = AnswerBank(VOICE_DIR / 'kho' / 'answers.json',
                  embed=lambda texts: rag.embedder.encode(texts, normalize_embeddings=True).tolist())
question_log = QuestionLog(VOICE_DIR / '.runtime' / 'nhat_ky_cau_hoi.jsonl')
memory = ConversationMemory()
engine = AdaptiveRAG(rag.pre_retriever, rag.retriever, rag.post_retriever, rag.generator,
                     post_retrieval.assemble_context, use_thinking,
                     memory=memory, llm=rag.gemini_client)
rag.process_web_query = wrap_answerer(engine.answer, bank=bank, log=question_log.append, memory=memory)


class AdaptiveHandler(rag.RAGHandler):
    def do_POST(self):
        if self.path == '/api/retrieve':
            from retrieve_api import retrieve_payload
            try:
                length = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(length).decode('utf-8'))
                text = body.get('text') if isinstance(body, dict) else None
                if not isinstance(text, str) or not text.strip():
                    self._send_json({'success': False, 'error': 'Thiếu text'}, status=400)
                    return
                with rag.LOCAL_RAG_SEMAPHORE:
                    payload = retrieve_payload(engine, text)
                self._send_json(payload)
            except Exception as exc:
                rag.log.exception('Lỗi /api/retrieve')
                self._send_json({'success': False, 'error': str(exc)}, status=500)
            return
        if self.path != '/api/chat':
            return super().do_POST()
        try:
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length).decode('utf-8'))
            text = body.get('text', '').strip()
            user_id = body.get('user_id', '')
            if not text:
                self._send_json({'success': False, 'error': 'Thiếu text'}, status=400)
                return
            # Web gửi user_id, không gửi session: mỗi người dùng web có bộ nhớ hội thoại riêng.
            session = body.get('session') or (f'web-{user_id}' if user_id else 'robot')
            if not isinstance(session, str) or not session.strip():
                session = 'robot'
            # Web gửi kèm lịch sử của đúng cuộc trò chuyện đang mở; sai kiểu thì bỏ qua.
            history = body.get('history')
            if isinstance(history, list) and all(
                    isinstance(turn, list) and len(turn) == 2 and all(isinstance(part, str) for part in turn)
                    for turn in history):
                memory.replace(session, [tuple(turn) for turn in history])
            answer = rag.process_web_query(text, session)
            self._send_json({'success': True, 'answer': answer, 'sources': [], 'user_id': user_id})
        except Exception as exc:
            rag.log.exception('Lỗi /api/chat')
            self._send_json({'success': False, 'error': str(exc)}, status=500)


# Lọc theo hiệu lực: chỉ lấy văn bản còn hiệu lực vào ngày được hỏi, bỏ dự thảo.
# Bật bằng ASTROBOT_VALIDITY_FILTER=1 sau khi đã chạy tag_validity.py --apply và index luật mới.
if os.getenv('ASTROBOT_VALIDITY_FILTER', '0') == '1':
    from qdrant_client.models import FieldCondition, Filter, MatchValue, Range
    original_build_filter = retrieval.build_filter

    def build_filter_with_validity(**kwargs):
        base = original_build_filter(**kwargs)
        rules = validity_conditions(current_as_of())
        must = list(base.must or []) if base else []
        must += [FieldCondition(key=key, range=Range(**{op: value})) for key, op, value in rules['must']]
        must_not = [FieldCondition(key=key, match=MatchValue(value=value)) for key, value in rules['must_not']]
        return Filter(must=must, must_not=must_not)

    retrieval.build_filter = build_filter_with_validity
    rag.log.info('Lọc hiệu lực văn bản: BẬT')
# Bộ trừ điểm "lịch sử"/"chủ đề" của post_retrieval quá rộng, đè cả Điều 64, Điều 50, Điều 70 Luật 41.
scope_fix.apply(post_retrieval)
# Qdrant tắt phải báo lỗi CSDL, không phải "không tìm thấy thông tin".
rag.retriever.retrieve = guard_retrieve(rag.retriever.retrieve,
                                        lambda: qdrant_ping(rag.retriever.client))
original_predict = reranker.predict
def bounded_predict(*args, **kwargs):
    kwargs['batch_size'] = 1
    return original_predict(*args, **kwargs)
reranker.predict = bounded_predict
torch.cuda.empty_cache()
rag.LOCAL_RAG_SEMAPHORE = threading.Semaphore(1)
rag.log.info('Hybrid: embedding=%s, reranker=%s/%s, Gemini=%s',
             rag.embedder.device, next(reranker.model.parameters()).device,
             next(reranker.model.parameters()).dtype, rag.GEMINI_MODEL)
server = rag.ThreadingHTTPServer(('127.0.0.1', rag.RAG_PORT), AdaptiveHandler)
server.daemon_threads = True
try:
    server.serve_forever()
finally:
    server.server_close()
