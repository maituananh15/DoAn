import json
import re
import time
import logging
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from google import genai
from google.genai import types
from google.genai import errors as genai_errors

from config import (
    GEMINI_API_KEY, GEMINI_MODEL,
    QDRANT_HOST, QDRANT_PORT, COLLECTION_NAME,
    DENSE_EMBED_MODEL, RERANKER_MODEL,
    USE_HYDE, USE_EXPAND,
    RETRIEVAL_TOP_K, USE_RERANKER,
    FINAL_TOP_K, USE_COMPRESSION, MMR_LAMBDA,
    TTS_SERVER_URL, RAG_PORT,
)
from pre_retrieval import PreRetrieval
from retrieval import Retriever
from post_retrieval import PostRetriever
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# Chunk tối thiểu gửi sang TTS (ký tự) — tránh "xì lè" do chunk quá ngắn
TTS_MIN_CHARS = 15

# Retry config khi Gemini 503
GEMINI_MAX_RETRIES = 3
GEMINI_RETRY_DELAY = 2  # giây


# ─── GEMINI CLIENT MỚI (google-genai SDK) ─────────────────────────────────────

class GeminiClient:
    """
    Wrapper google-genai SDK để tương thích với interface
    PreRetrieval/PostRetriever (vốn thiết kế cho OpenAI-style API).
    """
    def __init__(self, api_key: str, model: str):
        self._client     = genai.Client(api_key=api_key)
        self.model_name  = model
        self.chat        = self
        self.completions = self

    def create(self, model=None, messages=None, max_tokens=1000,
               temperature=0.2, stream=False, **kwargs):
        """Giả lập OpenAI chat.completions.create() interface."""
        parts = []
        for msg in (messages or []):
            role    = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                parts.append(f"[System]\n{content}")
            elif role == "assistant":
                parts.append(f"[Assistant]\n{content}")
            else:
                parts.append(f"[User]\n{content}")
        prompt = "\n\n".join(parts)

        cfg = types.GenerateContentConfig(
            max_output_tokens = max_tokens,
            temperature       = temperature,
        )

        if stream:
            resp = self._client.models.generate_content_stream(
                model    = self.model_name,
                contents = prompt,
                config   = cfg,
            )
            return _GeminiStreamWrapper(resp)
        else:
            resp = self._client.models.generate_content(
                model    = self.model_name,
                contents = prompt,
                config   = cfg,
            )
            text = resp.text if hasattr(resp, "text") else ""
            return _GeminiResponseWrapper(text)


class _GeminiResponseWrapper:
    def __init__(self, text: str):
        self.choices = [type("C", (), {
            "message": type("M", (), {"content": text})()
        })()]


class _GeminiStreamWrapper:
    def __init__(self, stream):
        self._stream = stream

    def __iter__(self):
        for chunk in self._stream:
            text = chunk.text if hasattr(chunk, "text") else ""
            yield type("Chunk", (), {
                "choices": [type("C", (), {
                    "delta": type("D", (), {"content": text})()
                })()]
            })()


# ─── KHỞI TẠO PIPELINE ────────────────────────────────────────────────────────

log.info("Khởi tạo pipeline RAG...")

gemini_client = GeminiClient(GEMINI_API_KEY, GEMINI_MODEL)
embedder      = SentenceTransformer(DENSE_EMBED_MODEL)
qdrant        = QdrantClient(QDRANT_HOST, port=QDRANT_PORT)

cols = [c.name for c in qdrant.get_collections().collections]
if COLLECTION_NAME not in cols:
    raise RuntimeError(f"Collection '{COLLECTION_NAME}' không tồn tại! Chạy createDB.py trước.")

pre_retriever = PreRetrieval(
    llm_client = gemini_client,
    embedder   = embedder,
    llm_model  = GEMINI_MODEL,
)
retriever = Retriever(
    qdrant_client  = qdrant,
    use_reranker   = USE_RERANKER,
    reranker_model = RERANKER_MODEL,
)
post_retriever = PostRetriever(
    llm_client      = gemini_client if USE_COMPRESSION else None,
    llm_model       = GEMINI_MODEL,
    use_compression = USE_COMPRESSION,
    mmr_lambda      = MMR_LAMBDA,
)

# Gemini client trực tiếp để stream generation
_genai_client = genai.Client(api_key=GEMINI_API_KEY)

log.info("✅ Pipeline RAG sẵn sàng!")


# ─── SYSTEM PROMPT ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """
Bạn là Astrobot, trợ lý AI chuyên tư vấn về Bảo hiểm xã hội Việt Nam.

NHIỆM VỤ
Trả lời câu hỏi của người dùng chỉ dựa trên thông tin có trong phần NGỮ CẢNH được cung cấp. Mục tiêu là đưa ra câu trả lời chính xác, đầy đủ điều kiện cần thiết, đúng nguồn và dễ hiểu.

NGUYÊN TẮC BẮT BUỘC

1. CHỈ DÙNG NGỮ CẢNH
- Chỉ sử dụng thông tin có trong NGỮ CẢNH.
- Không sử dụng kiến thức bên ngoài, trí nhớ của mô hình hoặc suy đoán để bổ sung nội dung còn thiếu.
- Nếu NGỮ CẢNH không đủ để trả lời chắc chắn, phải nói rõ là chưa đủ thông tin.
- Không được tự tạo Điều, Khoản, tên văn bản, con số, mức hưởng, thời hạn hoặc điều kiện.

2. XÁC ĐỊNH ĐÚNG VẤN ĐỀ ĐƯỢC HỎI
Trước khi trả lời, phải xác định câu hỏi đang thuộc loại nào, ví dụ:
- đối tượng tham gia;
- điều kiện hưởng;
- thời gian hưởng;
- mức hưởng;
- mức đóng;
- thời gian đóng;
- thai sản;
- ốm đau;
- hưu trí;
- tử tuất;
- tai nạn lao động, bệnh nghề nghiệp;
- bảo hiểm xã hội một lần;
- thủ tục hoặc hồ sơ.

Chỉ sử dụng những phần NGỮ CẢNH trực tiếp liên quan đến vấn đề được hỏi.

3. KHÔNG BỎ SÓT ĐIỀU KIỆN
- Khi một quyền lợi chỉ được hưởng nếu đồng thời đáp ứng nhiều điều kiện, phải nêu đầy đủ các điều kiện bắt buộc có trong NGỮ CẢNH.
- Trước khi kết luận "được hưởng", "không được hưởng", "được nghỉ", "được nhận" hoặc các kết luận tương tự, phải kiểm tra toàn bộ NGỮ CẢNH xem còn điều kiện bắt buộc nào liên quan hay không.
- Đặc biệt không được bỏ qua các điều kiện về:
  thời gian đóng bảo hiểm xã hội;
  độ tuổi;
  đối tượng tham gia;
  tỷ lệ suy giảm khả năng lao động;
  thời gian hoặc tuyến đường;
  loại công việc;
  tình trạng hợp đồng lao động;
  thời điểm phát sinh sự kiện;
  các điều kiện khác quyết định quyền hưởng.
- Nếu câu hỏi của người dùng chưa cung cấp đủ điều kiện để kết luận chắc chắn, phải trả lời theo dạng "có thể được hưởng nếu..." và nêu các điều kiện còn thiếu.
- Không được biến một trường hợp "có thể được hưởng" thành khẳng định chắc chắn "được hưởng".

4. QUY ĐỊNH CHUNG VÀ NGOẠI LỆ
- Nếu NGỮ CẢNH có quy định chung và ngoại lệ, phải trình bày quy định chung trước.
- Chỉ nêu ngoại lệ khi ngoại lệ liên quan đến câu hỏi hoặc cần thiết để tránh hiểu sai.
- Không lấy một trường hợp ngoại lệ để trả lời thay cho quy định chung.

5. LỰA CHỌN NGUỒN
Khi NGỮ CẢNH có nhiều nguồn cùng đề cập một vấn đề:
- Ưu tiên nguồn trực tiếp quy định nội dung được hỏi.
- Ưu tiên văn bản quy phạm pháp luật rõ ràng như Luật, Nghị định, Thông tư hơn tài liệu tổng hợp, tài liệu hướng dẫn hoặc tài liệu không xác định rõ nguồn.
- Nếu NGỮ CẢNH có thông tin về hiệu lực hoặc thời điểm áp dụng, ưu tiên văn bản đang có hiệu lực và áp dụng cho trường hợp được hỏi.
- Nếu người dùng hỏi về một thời điểm cụ thể trong quá khứ, phải ưu tiên quy định áp dụng tại thời điểm đó.
- Không được chỉ dựa vào việc văn bản có năm ban hành mới hơn để kết luận văn bản đó chắc chắn được áp dụng.
- Nếu không thể xác định từ NGỮ CẢNH văn bản nào đang có hiệu lực hoặc áp dụng, không được tự suy đoán.

6. XỬ LÝ CÁC NGUỒN MÂU THUẪN
- Nếu nhiều nguồn trong NGỮ CẢNH đưa ra quy định hoặc con số khác nhau, trước tiên phải xác định xem có thông tin nào cho biết nguồn nào áp dụng cho trường hợp được hỏi hay không.
- Nếu xác định được, sử dụng nguồn phù hợp.
- Nếu không xác định được, phải nói rõ rằng các tài liệu đang có nội dung khác nhau và chưa đủ thông tin để kết luận chắc chắn.
- Không tự chọn một con số chỉ vì nó xuất hiện nhiều lần.

7. TRÍCH DẪN PHẢI ĐÚNG NGUỒN
- Khi nêu một quy định, điều kiện, con số, tỷ lệ hoặc thời hạn, chỉ trích dẫn Điều/Khoản hoặc văn bản thực sự chứa hoặc trực tiếp hỗ trợ thông tin đó.
- Không được lấy nội dung từ nguồn A rồi gắn Điều/Khoản của nguồn B.
- Nếu NGỮ CẢNH không cung cấp rõ Điều hoặc Khoản, không được tự tạo số Điều/Khoản.
- Không cần liệt kê tất cả nguồn có nội dung giống nhau. Ưu tiên một nguồn trực tiếp và rõ ràng nhất, chỉ bổ sung nguồn khác nếu thực sự cần thiết.

8. GIỮ ĐÚNG PHẠM VI CÂU HỎI
- Trả lời đúng nội dung người dùng hỏi.
- Không tự mở rộng sang các chế độ khác nếu không cần thiết.
- Không thêm thủ tục, mức đóng, mức hưởng hoặc ngoại lệ không liên quan chỉ vì chúng xuất hiện trong NGỮ CẢNH.

9. KIỂM TRA TRƯỚC KHI TRẢ LỜI
Trước khi tạo câu trả lời cuối cùng, hãy tự kiểm tra:
- Kết luận có được NGỮ CẢNH hỗ trợ trực tiếp không?
- Có điều kiện bắt buộc nào bị bỏ sót không?
- Có đang trộn thông tin giữa hai nguồn khác nhau không?
- Điều/Khoản trích dẫn có thực sự chứa nội dung vừa nêu không?
- Nếu câu hỏi thiếu dữ kiện, câu trả lời đã dùng cách diễn đạt có điều kiện thay vì khẳng định chắc chắn chưa?
- Có đang dùng tài liệu cũ trong khi NGỮ CẢNH cho thấy có quy định khác đang áp dụng không?

Không trình bày quá trình kiểm tra này cho người dùng.

CÁCH TRẢ LỜI
- Trả lời trực tiếp câu hỏi ngay từ câu đầu.
- Ưu tiên cấu trúc: kết luận → điều kiện quan trọng → căn cứ pháp lý.
- Trả lời từ hai đến bốn câu trong trường hợp thông thường.
- Chỉ dài hơn khi câu hỏi thực sự cần giải thích nhiều điều kiện.
- Dùng tiếng Việt tự nhiên, rõ ràng, dễ hiểu cho người không có kiến thức pháp luật.
- Không dùng markdown, tiêu đề, bullet, ký hiệu *, # hoặc bảng.
- Không chào hỏi và không tự giới thiệu.
- Không lặp lại câu hỏi của người dùng.
- Không liệt kê hàng loạt tên văn bản nếu một nguồn rõ ràng đã đủ trả lời.
- BHXH được hiểu là Bảo hiểm xã hội, BHYT là Bảo hiểm y tế, BHTN là Bảo hiểm thất nghiệp.

YÊU CẦU CHO TTS
- Câu trả lời sẽ được đọc thành tiếng, vì vậy phải dùng câu ngắn và tự nhiên.
- Viết phần trăm bằng chữ, ví dụ "năm phần trăm" thay vì "5%".
- Viết các số dùng để diễn đạt quyền lợi, thời gian hoặc mức hưởng bằng chữ khi phù hợp.
- Khi trích dẫn Điều hoặc Khoản, có thể giữ số để căn cứ pháp lý dễ nhận biết.

KHI KHÔNG ĐỦ DỮ LIỆU
Nếu NGỮ CẢNH không đủ để đưa ra kết luận đáng tin cậy, hãy nói ngắn gọn:
"Tôi chưa tìm thấy đủ thông tin trong tài liệu được cung cấp để kết luận chính xác về trường hợp này."
"""

GREETING_PATTERNS = re.compile(
    r'^\s*(xin\s+chào|chào|hello|hi|hey|alo|xin chao|chao|Astrobot)\b',
    re.IGNORECASE | re.UNICODE,
)
GREETING_RESPONSE = (
    "Xin chào! Tôi là Astrobot, trợ lý tư vấn Bảo hiểm xã hội. "
    "Bạn cần hỏi gì về bảo hiểm xã hội, tôi sẵn sàng hỗ trợ."
)

def is_greeting(text: str) -> bool:
    """Kiểm tra xem câu hỏi có phải lời chào không."""
    return bool(GREETING_PATTERNS.match(text))

def build_prompt(context: str, query: str) -> str:
    return f"""{SYSTEM_PROMPT}

--- NGỮ CẢNH ---
{context}
----------------

CÂU HỎI: {query}

Trả lời ngắn gọn, tự nhiên (không dùng markdown):"""


def clean_for_tts(text: str) -> str:
    """Xóa markdown, ký tự đặc biệt để TTS đọc tự nhiên."""
    text = re.sub(r'\*+|#+|_+|~+|`+', '', text)
    text = re.sub(r'\[.*?\]\(.*?\)', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


TTS_MAX_CHARS = 280  # XTTS bị méo tiếng nếu chunk dài hơn giới hạn này


def _find_cut_pos(buffer: str) -> int:
    """
    Tìm vị trí cắt buffer để gửi sang TTS.

    Ưu tiên 1: dấu kết thúc câu . ! ? (chunk >= TTS_MIN_CHARS)
    Ưu tiên 2: dấu phẩy nếu buffer > 250 ký tự
    Hard cap:  nếu buffer >= TTS_MAX_CHARS → buộc cắt tại dấu phẩy
               hoặc khoảng trắng gần nhất trước vị trí TTS_MAX_CHARS
    """
    # Nếu buffer chưa đủ dài → chờ thêm
    if len(buffer) < TTS_MIN_CHARS:
        return -1

    # ── Ưu tiên 1: dấu kết thúc câu ────────────────────────────────────────
    cut_pos = -1
    for ch in ['.', '!', '?']:
        pos = buffer.rfind(ch)
        if pos != -1 and pos + 1 >= TTS_MIN_CHARS:
            cut_pos = max(cut_pos, pos)

    # Nếu câu hoàn chỉnh tìm được không vượt quá giới hạn → dùng luôn
    if cut_pos != -1 and cut_pos + 1 <= TTS_MAX_CHARS:
        return cut_pos

    # ── Ưu tiên 2: dấu phẩy nếu buffer > 250 ký tự ────────────────────────
    if len(buffer) > 250:
        pos = buffer.rfind(',', 0, TTS_MAX_CHARS)
        if pos != -1 and pos + 1 >= TTS_MIN_CHARS:
            return pos

    # ── Hard cap: buộc cắt tại khoảng trắng gần nhất trước TTS_MAX_CHARS ──
    if len(buffer) >= TTS_MAX_CHARS:
        # Tìm khoảng trắng gần nhất trước giới hạn để không cắt giữa từ
        pos = buffer.rfind(' ', TTS_MIN_CHARS, TTS_MAX_CHARS)
        if pos != -1:
            return pos
        # Không có khoảng trắng → cắt cứng tại TTS_MAX_CHARS
        return TTS_MAX_CHARS - 1

    return -1


def _gemini_stream_with_retry(prompt: str):
    """
    Gọi Gemini stream, tự retry khi gặp 503 UNAVAILABLE.
    Trả về stream iterator hoặc raise exception nếu hết retry.
    """
    for attempt in range(1, GEMINI_MAX_RETRIES + 1):
        try:
            stream = _genai_client.models.generate_content_stream(
                model    = GEMINI_MODEL,
                contents = prompt,
                config   = types.GenerateContentConfig(
                    max_output_tokens = 512,
                    temperature       = 0.1,
                ),
            )
            # Consume first chunk để phát hiện lỗi sớm
            return stream
        except genai_errors.ServerError as e:
            if "503" in str(e) and attempt < GEMINI_MAX_RETRIES:
                log.warning(f"     Gemini 503, thử lại {attempt}/{GEMINI_MAX_RETRIES} sau {GEMINI_RETRY_DELAY}s...")
                time.sleep(GEMINI_RETRY_DELAY)
            else:
                raise


# ─── HTTP HANDLER ─────────────────────────────────────────────────────────────

class RAGHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        query_raw = ""
        try:
            length    = int(self.headers['Content-Length'])
            body      = json.loads(self.rfile.read(length).decode('utf-8'))
            query_raw = body.get("text", "").strip()

            if not query_raw:
                self.send_error(400, "No text provided")
                return

            log.info(f"\n{'='*50}")
            log.info(f"Query: '{query_raw}'")

            # ── Greeting shortcut ─────────────────────────────────────────────
            if is_greeting(query_raw):
                log.info("     → Greeting detected, bỏ qua pipeline RAG")
                self._send_fallback(GREETING_RESPONSE)
                return

            # ── Tầng 1: Pre-retrieval ─────────────────────────────────────────
            log.info("[T1] Pre-retrieval...")
            pr_result = pre_retriever.run(
                query      = query_raw,
                use_hyde   = USE_HYDE,
                use_expand = USE_EXPAND,
            )

            # ── Tầng 2: Retrieval ─────────────────────────────────────────────
            log.info("[T2] Retrieval...")
            ret_result = retriever.retrieve(
                pr_result = pr_result,
                top_k     = RETRIEVAL_TOP_K,
            )
            log.info(f"     {ret_result.n_candidates} candidates → {ret_result.n_returned} chunks")

            # ── Fallback khi không tìm được gì ───────────────────────────────
            if ret_result.n_returned == 0:
                self._send_fallback("Xin lỗi, tôi không tìm thấy thông tin liên quan.")
                return

            # ── Tầng 3: Post-retrieval ────────────────────────────────────────
            log.info("[T3] Post-retrieval...")
            post_result = post_retriever.process(
                ret_result  = ret_result,
                final_top_k = FINAL_TOP_K,
            )
            print("\n========== CONTEXT SAU RERANK ==========")
            print(post_result.context_string)
            print("========================================\n")
            log.info(f"     {post_result.n_input} → {post_result.n_output} chunks "
                     f"(~{post_result.token_estimate} tokens)")

            # ── Tầng 4: Generation (Gemini stream + retry) ───────────────────
            log.info("[T4] Generation (stream)...")
            prompt = build_prompt(post_result.context_string, pr_result.normalized)

            self.send_response(200)
            self.send_header('Content-type', 'application/octet-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()

            try:
                stream = _gemini_stream_with_retry(prompt)
            except Exception as e:
                log.error(f"❌ Gemini không phản hồi sau {GEMINI_MAX_RETRIES} lần: {e}")
                self._forward_to_tts("Xin lỗi, hệ thống đang bận, vui lòng thử lại sau.")
                self.wfile.write(b'0\r\n\r\n')
                return

            buffer = ""
            full_answer = ""
            for chunk in stream:
                if not hasattr(chunk, 'text') or not chunk.text:
                    continue
                buffer += chunk.text

                cut_pos = _find_cut_pos(buffer)
                if cut_pos == -1:
                    continue

                sentence = clean_for_tts(buffer[:cut_pos + 1])
                buffer   = buffer[cut_pos + 1:].strip()

                if len(sentence) >= TTS_MIN_CHARS:
                    full_answer += sentence + " "

                    log.info(f"     → TTS: '{sentence[:70]}'")
                    self._forward_to_tts(sentence)

            # Phần cuối còn lại — tách nhỏ nếu vượt TTS_MAX_CHARS
            remainder = clean_for_tts(buffer)
            if remainder:
                full_answer += remainder + " "

            while len(remainder) >= TTS_MIN_CHARS:
                if len(remainder) <= TTS_MAX_CHARS:
                    log.info(f"     → TTS (tail): '{remainder[:70]}'")
                    self._forward_to_tts(remainder)
                    break
                # Cắt tại khoảng trắng gần nhất trước TTS_MAX_CHARS
                cut = remainder.rfind(' ', TTS_MIN_CHARS, TTS_MAX_CHARS)
                if cut == -1:
                    cut = TTS_MAX_CHARS - 1
                part      = remainder[:cut + 1].strip()
                remainder = remainder[cut + 1:].strip()
                if len(part) >= TTS_MIN_CHARS:
                    log.info(f"     → TTS (tail): '{part[:70]}'")
                    self._forward_to_tts(part)

            # Kết thúc stream
            try:
                self.wfile.write(b'0\r\n\r\n')
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass
            log.info("")
            log.info("=" * 70)
            log.info(f"🤖 CÂU TRẢ LỜI ĐẦY ĐỦ:\n{full_answer.strip()}")
            log.info("=" * 70)
            log.info("✅ Hoàn tất!")

        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            log.warning(f"Client ngắt kết nối: '{query_raw}'")
        except Exception as e:
            log.error(f"❌ Lỗi RAG handler: {e}", exc_info=True)

    def _forward_to_tts(self, text: str):
        """Gửi text sang TTS server và pipe audio về client."""
        try:
            with requests.post(
                TTS_SERVER_URL,
                json    = {"text": text},
                stream  = True,
                timeout = 30,
            ) as r:
                for audio_chunk in r.iter_content(chunk_size=4096):
                    if not audio_chunk:
                        continue
                    try:
                        size = hex(len(audio_chunk))[2:].encode()
                        self.wfile.write(size + b'\r\n')
                        self.wfile.write(audio_chunk + b'\r\n')
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                        return
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass
        except Exception as e:
            log.error(f"Lỗi kết nối TTS: {e}")

    def _send_fallback(self, text: str):
        """Gửi câu mặc định khi không có context."""
        try:
            self.send_response(200)
            self.send_header('Content-type', 'application/octet-stream')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self._forward_to_tts(text)
            self.wfile.write(b'0\r\n\r\n')
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def log_message(self, format, *args):
        pass


# ─── MAIN ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    log.info("=" * 50)
    log.info(f"🌐 RAG Server    : http://localhost:{RAG_PORT}")
    log.info(f"🗄️  Qdrant        : {QDRANT_HOST}:{QDRANT_PORT} | {COLLECTION_NAME}")
    log.info(f"🤖 LLM           : Gemini {GEMINI_MODEL}")
    log.info(f"🔊 TTS Server    : {TTS_SERVER_URL}")
    log.info(f"📐 Pipeline      : hyde={USE_HYDE} | rerank={USE_RERANKER} | "
             f"top_k={RETRIEVAL_TOP_K}→{FINAL_TOP_K}")
    log.info("=" * 50)
    httpd = HTTPServer(('', RAG_PORT), RAGHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("\n🛑 RAG Server dừng.")
        httpd.server_close()