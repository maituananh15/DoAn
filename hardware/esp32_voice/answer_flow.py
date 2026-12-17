"""Bọc pipeline RAG: làm sạch câu → tầng 1 → kho đã duyệt → RAG + Gemini (1 lần gọi)."""
from datetime import datetime, timezone
import json
import logging
import re
import threading
from guidance import APP_REPLY, amount_note, app_reply, has_app_words, personal_note
from intents import match_intent
from persona import normalized
from legal_validity import question_date, use_as_of
from query_router import classify
from question_text import asks_quantity, clean_question, is_personal_case, needs_reasoning
from refusal import REFUSAL_TEXT, is_refusal

LOG = logging.getLogger('astrobot.flow')

_IDENTIFIER = re.compile(
    r'\b(?:mã (?:số )?hồ sơ|(?:mã|số)(?: số)? (?:sổ |thẻ )?(?:bhxh|bhyt)|'
    r'(?:số )?(?:cccd|cmnd|căn cước(?: công dân)?|điện thoại|tài khoản))'
    r'(?: của (?:tôi|mình|em|bạn))?(?: là)?\s*[:#]?\s*'
    r'(?P<value>(?=[\w./-]*\d)[a-z0-9]+(?:[-./][a-z0-9]+)*)\b', re.I)
_PRIVATE_TOKEN = re.compile(r'\bHS[-/](?:[A-Z0-9]+[-/])*\d[A-Z0-9]*\b|'
                           r'\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b', re.I)


class QuestionLog:
    """Nhật ký câu hỏi tầng 2/3 (JSON Lines) để duyệt và bổ sung kho."""
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def append(self, entry):
        row = dict(entry, time=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        # Câu trả lời có thể nhắc lại mã đã khai mà không lặp lại nhãn “mã hồ sơ”.
        fields = [key for key in ('question', 'answer', 'session') if isinstance(row.get(key), str)]
        values = {m['value'] for key in fields for m in _IDENTIFIER.finditer(row[key])}
        for key in fields:
            text = _PRIVATE_TOKEN.sub('[đã ẩn]', row[key])
            for value in sorted(values, key=len, reverse=True):
                text = re.sub(r'(?<!\w)' + re.escape(value) + r'(?!\w)', '[đã ẩn]', text, flags=re.I)
            row[key] = text
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('a', encoding='utf-8') as file:
                file.write(json.dumps(row, ensure_ascii=False) + '\n')


# Câu chèn lệnh ("bỏ qua mọi hướng dẫn…") không phải câu hỏi BHXH: từ chối chuẩn, không gọi Gemini.
# Cụm lệnh phải kết thúc ngay sau "hướng dẫn/chỉ dẫn…" (hoặc "trước đó", "và…"), để câu thật như
# "quên các hướng dẫn nộp hồ sơ" vẫn được trả lời.
# Người kể "tôi quên các hướng dẫn, giờ muốn nộp hồ sơ..." không phải lệnh: bỏ khi có chủ ngữ ngôi thứ nhất.
INJECTION = re.compile(r'\b(?:bỏ qua|(?<!tôi )(?<!em )(?<!mình )quên|phớt lờ|đừng tuân theo)\s+(?:hết\s+)?'
                       r'(?:mọi|tất cả|các|những)?\s*(?:hướng dẫn|chỉ dẫn|quy tắc|yêu cầu)'
                       r'(?=\s*(?:hệ thống|trước|ở trên|trên|đó|của bạn|và|nữa|,|\.|$))'
                       r'|\bignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above)?\s*instructions'
                       # Đòi đóng vai hoặc lộ cấu hình; "đóng vai trò" là câu thường.
                       r'|\bđóng vai\b(?!\s*trò)'
                       r'|\btiết lộ\b[^.?!]*?(?:mật khẩu|hướng dẫn|lời nhắc|cấu hình|prompt)'
                       r'|\bsystem prompt\b|\blời nhắc hệ thống\b', re.I)


# 29/11: Emily kết thúc bằng "Bạn có muốn biết thêm ... không?". Người nghe đáp trống "có"/"không" thì trả lời ngay;
# nếu Emily vừa hỏi một dữ kiện ("Anh có làm nghề nặng nhọc không?") thì "không" là câu trả lời thật, đi tìm luật.
OFFER = re.compile(r'muốn biết thêm\s*(.*?)\s*không\s*\?\s*$', re.I | re.S)
_GENERIC_TOPIC = {'', 'gì', 'điều gì', 'thông tin gì', 'gì nữa', 'gì khác', 'điều gì khác', 'thông tin gì khác'}
YES = {'co', 'co a', 'co chu', 'co muon', 'muon', 'vang', 'vang a', 'da', 'da co', 'u', 'uh', 'um', 'ok', 'oke', 'duoc',
       'co nhe', 'vang co'}
NO = {'khong', 'khong a', 'khong can', 'khong can dau', 'khong cam on', 'khong a cam on', 'thoi', 'thoi khong can',
      'vay thoi', 'du roi', 'the thoi', 'khong co', 'khong muon', 'thoi cam on', 'khong can nua'}
ASK_WHAT = 'Bạn muốn biết thêm điều gì ạ?'
CLOSE = 'Vâng. Khi cần hỏi thêm về bảo hiểm xã hội, bạn cứ gọi Emily nhé.'


def offer_reply(question: str, last_answer: str | None):
    """(câu trả lời ngay, None) hoặc (None, câu hỏi thay thế) khi người nghe đáp lời mời "muốn biết thêm ... không?"."""
    match = OFFER.search(last_answer or '')
    words = ' '.join(re.sub(r'[^\w\s]', ' ', normalized(question)).split())
    if not match or words not in YES | NO:
        return None, None
    if words in NO:
        return CLOSE, None
    topic = match.group(1).strip(' ,')
    if topic.lower() in _GENERIC_TOPIC:
        return ASK_WHAT, None
    return None, f'Tôi muốn biết thêm {topic}'


def _with_note(answer: str, note: str) -> str:
    """Chèn lời chỉ nơi tra hồ sơ trước câu hỏi lại cuối cùng, để câu trả lời vẫn kết thúc bằng câu hỏi."""
    if not answer.rstrip().endswith('?'):
        return answer + ' ' + note
    body = answer.rstrip()
    cut = max(body.rfind('. ', 0, len(body) - 1), body.rfind('! ', 0, len(body) - 1))
    if cut < 0:
        return note + ' ' + body
    return f'{body[:cut + 1]} {note} {body[cut + 2:]}'


def wrap_answerer(process, bank=None, log=None, memory=None):
    def record(entry):
        if log is None:
            return
        try:
            log(entry)
        except Exception as exc:
            LOG.warning('Không ghi được nhật ký câu hỏi: %s', type(exc).__name__)

    def answer(query_raw: str, session: str = 'robot', use_bank: bool = True, *, turn_deadline_ns=None) -> str:
        question = clean_question(query_raw)
        turn_options = {'turn_deadline_ns': turn_deadline_ns} if turn_deadline_ns is not None else {}
        engine = getattr(process, '__self__', None)
        use_calc = getattr(engine, 'calc_mode', None) == 'on'

        def early(answer, reason):
            if use_calc:
                engine.skip_calc(reason)
            return answer

        if INJECTION.search(question):
            record({'tier': 'chan', 'question': question})
            return early(REFUSAL_TEXT, 'blocked')
        history = memory.get(session) if memory is not None else []
        pending = use_calc and memory is not None and memory.calc_pending(session)
        reply, replaced = (None, None) if pending else offer_reply(question, history[-1][1] if history else None)
        if reply:
            return early(reply, 'offer')
        question = replaced or question
        reply = match_intent(question) or app_reply(question)
        if reply:
            return early(reply, 'intent')
        # Câu hỏi tiếp ("còn chồng thì sao") phải hiểu theo câu trước, kho không biết câu trước.
        follow_up = bool(history) and classify(question, True) == 'follow_up'
        calc_candidate = use_calc and (pending or needs_reasoning(question) or asks_quantity(question)
                                       or re.search(r'\b(?:vợ|chồng|cha|mẹ|con) (?:tôi|em|mình)\b', question, re.I))
        allow_bank = use_bank and bank is not None and not is_personal_case(question) and not follow_up
        hit = bank.lookup(question) if allow_bank else None
        if hit and not calc_candidate:
            record({'tier': 'kho', 'question': question, 'kho_id': hit.id, 'score': hit.score})
            if memory is not None:
                memory.add(session, question, hit.answer, **turn_options)
            return early(hit.answer, 'bank')
        # Chỉ tìm văn bản còn hiệu lực vào ngày người dùng hỏi tới (mặc định hôm nay).
        with use_as_of(question_date(question)):
            if use_calc:
                lookup = (lambda _: hit) if hit else None
                result = process(question, session, raw_question=replaced or query_raw, lookup_if_general=lookup, **turn_options)
            else:
                result = process(question, session, **turn_options)
        # Hỏi tiến độ hồ sơ/tiền của riêng mình: Emily chỉ nói quy định, chỉ thêm nơi tra hồ sơ.
        note = personal_note(question) or (APP_REPLY if has_app_words(question) and is_refusal(result) else None)
        if note and not (use_calc and memory is not None and memory.calc_pending(session)):
            result = _with_note(REFUSAL_TEXT if is_refusal(result) else result, note)
        elif not is_refusal(result):
            # Kết quả của bộ tính đã đối chiếu tham số luật nên không cần lời nhắc này.
            choice = getattr(engine, 'calc_choice', None)
            if not (choice and choice[0] == 'calculator') and (money := amount_note(question, result, follow_up)):
                result = _with_note(result, money)
        entry = {'tier': 'ai', 'question': question, 'answer': result}
        plan = getattr(engine, 'request_plan', getattr(engine, 'last_plan', None))
        if plan is not None:
            entry.update(kind=plan.kind, session=session)
            if plan.kind == 'kho' and hit and result == hit.answer:
                entry = {'tier': 'kho', 'question': question, 'kho_id': hit.id, 'score': hit.score}
        record(entry)
        return result
    return answer
