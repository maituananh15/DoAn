import json
import re
import logging
import requests
import time
from http.server import (
    BaseHTTPRequestHandler,
    ThreadingHTTPServer,
)
import threading
from google import genai
from google.genai import types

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
from generation import Generator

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
generator = Generator(
    llm_client    = gemini_client,
    llm_model     = GEMINI_MODEL,
    use_cot       = True,
    use_fewshot   = False,
    use_selfcheck = False,
)

log.info("✅ Pipeline RAG sẵn sàng!")
LOCAL_RAG_SEMAPHORE = threading.Semaphore(2)

GREETING_PATTERNS = re.compile(
    r"""
    ^\s*
    (?:
        xin\s+chào
        | xin\s+chao
        | chào
        | chao
        | hello
        | hi
        | hey
        | alo
    )
    (?:\s+(?:bạn|ban|astrobot|emily))?
    \s*[.!?]*\s*
    $
    """,
    re.IGNORECASE | re.UNICODE | re.VERBOSE,
)


GREETING_RESPONSE = (
    "Xin chào! Tôi là Emily, trợ lý tư vấn Bảo hiểm xã hội. "
    "Bạn cần hỏi gì về bảo hiểm xã hội, tôi sẵn sàng hỗ trợ."
)


def is_greeting(text: str) -> bool:
    """
    Chỉ True khi TOÀN BỘ câu là lời chào.

    Ví dụ:
        "Xin chào"                     -> True
        "Chào bạn!"                    -> True
        "Hello Emily"                  -> True

        "Xin chào, cho tôi hỏi BHXH"    -> False
        "Chào, điều kiện hưởng hưu?"    -> False
    """

    if not text:
        return False

    return bool(
        GREETING_PATTERNS.fullmatch(
            text.strip()
        )
    )
GEMINI_MAX_RETRIES = 3
GEMINI_RETRY_BASE_DELAY = 2.0


def _is_retryable_gemini_error(exc: Exception) -> bool:
    """
    Chỉ retry các lỗi tạm thời.

    Không retry lỗi authentication/configuration như 400/401/403.
    """

    message = str(exc).lower()

    retryable_signals = (
        "429",
        "500",
        "502",
        "503",
        "504",
        "unavailable",
        "timeout",
        "timed out",
        "connection reset",
        "connection aborted",
        "connection error",
        "response ended prematurely",
        "server disconnected",
    )

    return any(
        signal in message
        for signal in retryable_signals
    )


def generate_with_retry(
    post_result,
    max_retries: int = GEMINI_MAX_RETRIES,
) -> str:
    """
    Đọc TOÀN BỘ Gemini stream trước khi gửi TTS.

    Nếu lỗi giữa stream:
        - bỏ partial response của attempt hiện tại
        - tạo stream mới
        - retry từ đầu

    Vì chưa gửi partial response sang TTS nên không bị đọc lặp.
    """

    last_error = None

    for attempt in range(
        1,
        max_retries + 1,
    ):

        try:

            if attempt > 1:
                log.info(
                    f"[GEMINI] Retry "
                    f"{attempt}/{max_retries}"
                )

            stream = generator.stream(
                post_result
            )

            parts = []

            for token in stream:

                if not token:
                    continue

                parts.append(token)

            answer = "".join(parts).strip()

            if not answer:
                raise RuntimeError(
                    "Gemini stream trả về nội dung rỗng"
                )

            if attempt > 1:
                log.info(
                    f"[GEMINI] Retry thành công "
                    f"ở attempt {attempt}"
                )

            return answer

        except Exception as exc:

            last_error = exc

            retryable = (
                _is_retryable_gemini_error(exc)
            )

            if (
                not retryable
                or attempt >= max_retries
            ):
                raise

            delay = (
                GEMINI_RETRY_BASE_DELAY
                * (2 ** (attempt - 1))
            )

            log.warning(
                f"[GEMINI] Stream lỗi "
                f"attempt={attempt}/{max_retries} | "
                f"{type(exc).__name__}: {exc} | "
                f"retry sau {delay:.1f}s"
            )

            time.sleep(delay)

    raise RuntimeError(
        f"Gemini thất bại sau "
        f"{max_retries} lần: {last_error}"
    )

GREETING_RESPONSE = (
    "Xin chào! Tôi là Emily, trợ lý tư vấn Bảo hiểm xã hội. "
    "Bạn cần hỏi gì về bảo hiểm xã hội, tôi sẵn sàng hỗ trợ."
)

TTS_ABBREVIATIONS = {
    # Bảo hiểm
    "BHXH": "bảo hiểm xã hội",
    "BHYT": "bảo hiểm y tế",
    "BHTN": "bảo hiểm thất nghiệp",

    # Người lao động
    "NLĐ": "người lao động",
    "NLD": "người lao động",

    "NSDLĐ": "người sử dụng lao động",
    "NSDLD": "người sử dụng lao động",

    "HĐLĐ": "hợp đồng lao động",
    "HDLD": "hợp đồng lao động",

    # Tai nạn / bệnh nghề nghiệp
    "TNLĐ": "tai nạn lao động",
    "TNLD": "tai nạn lao động",

    "BNN": "bệnh nghề nghiệp",

    # Văn bản pháp luật
    "NĐ": "nghị định",
    "ND": "nghị định",

    "TTLT": "thông tư liên tịch",
    "TT": "thông tư",

    "QĐ": "quyết định",
    "QD": "quyết định",

    # Bộ/ngành
    "BLĐTBXH": "Bộ Lao động Thương binh và Xã hội",
    "BLDTBXH": "Bộ Lao động Thương binh và Xã hội",

    "BQP": "Bộ Quốc phòng",
    "BCA": "Bộ Công an",

    "BYT": "Bộ Y tế",

    # Cơ quan
    "UBND": "Ủy ban nhân dân",
}


# Nếu gặp chữ viết tắt chưa có trong dictionary
# thì đánh vần từng chữ cho TTS.
TTS_LETTER_NAMES = {
    "A": "a",
    "B": "bê",
    "C": "xê",
    "D": "dê",
    "Đ": "đê",
    "E": "e",
    "F": "ép",
    "G": "giê",
    "H": "hát",
    "I": "i",
    "J": "giây",
    "K": "ca",
    "L": "e-lờ",
    "M": "em",
    "N": "en",
    "O": "o",
    "P": "pê",
    "Q": "quy",
    "R": "e-rờ",
    "S": "ét",
    "T": "tê",
    "U": "u",
    "V": "vê",
    "W": "vê kép",
    "X": "ích",
    "Y": "i",
    "Z": "dét",

}


def _expand_tts_abbreviations(text: str) -> str:
    """
    Chuyển từ viết tắt thành dạng TTS đọc tự nhiên.

    Ưu tiên:
    1. Từ viết tắt đã biết → đọc theo nghĩa.
    2. Từ viết tắt chưa biết → đánh vần.
    """

    # ── 1. Các abbreviation đã biết ──────────────────────
    # Sort dài trước để tránh TT match trước TTLT...
    for abbr in sorted(
        TTS_ABBREVIATIONS,
        key=len,
        reverse=True
    ):
        replacement = TTS_ABBREVIATIONS[abbr]

        text = re.sub(
            rf"(?<!\w){re.escape(abbr)}(?!\w)",
            replacement,
            text,
            flags=re.IGNORECASE,
        )

    # ── 2. Acronym chưa biết → đánh vần ──────────────────
    # Ví dụ: BLD → bê e-lờ dê
    #
    # Chỉ áp dụng cho chuỗi 2-8 ký tự IN HOA
    # để tránh đụng vào từ bình thường.
    def spell_unknown(match):
        acronym = match.group(0)

        letters = []

        for ch in acronym:
            if ch in TTS_LETTER_NAMES:
                letters.append(
                    TTS_LETTER_NAMES[ch]
                )
            else:
                letters.append(ch)

        return " ".join(letters)

    text = re.sub(
        r"(?<!\w)[A-ZĐ]{2,8}(?!\w)",
        spell_unknown,
        text,
    )

    return text


def clean_for_tts(text: str) -> str:
    """
    Làm sạch text trước khi gửi sang TTS.
    """

    # 1. Xử lý abbreviation TRƯỚC
    text = _expand_tts_abbreviations(text)

    # 2. Xóa markdown
    text = re.sub(
        r'\*+|#+|_+|~+|`+',
        '',
        text
    )

    # Xóa markdown link nhưng giữ text bên trong
    text = re.sub(
        r'\[([^\]]+)\]\([^)]+\)',
        r'\1',
        text
    )

    # 3. Làm sạch khoảng trắng
    text = re.sub(
        r'\s+',
        ' ',
        text
    )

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

def process_web_query(query_raw: str) -> str:
    query_raw = query_raw.strip()

    if is_greeting(query_raw):
        return GREETING_RESPONSE

    log.info(f"[WEB] Query: '{query_raw}'")

    # T1
    pr_result = pre_retriever.run(
        query=query_raw,
        use_hyde=USE_HYDE,
        use_expand=USE_EXPAND,
    )

    # T2
    ret_result = retriever.retrieve(
        pr_result=pr_result,
        top_k=RETRIEVAL_TOP_K,
    )

    if ret_result.n_returned == 0:
        return "Xin lỗi, tôi không tìm thấy thông tin liên quan."

    # T3
    post_result = post_retriever.process(
        ret_result=ret_result,
        final_top_k=FINAL_TOP_K,
    )

    print("\n========== WEB CONTEXT ==========")
    print(post_result.context_string)
    print("=================================\n")

    # T4 - GIỮ STREAM NHƯ RAG GỐC
    log.info("[WEB-T4] Generation...")

    full_answer = ""

    for token in generator.stream(post_result):
        if not token:
            continue

        full_answer += token

        # để nhìn thấy RAG đang sinh thật
        print(token, end="", flush=True)

    print()

    full_answer = full_answer.strip()

    log.info(
        f"[WEB-T4] Hoàn tất | {len(full_answer)} chars"
    )
    log.info(
        f"[WEB-T4] Answer: {full_answer}"
    )

    return full_answer
# ─── HTTP HANDLER ─────────────────────────────────────────────────────────────

class RAGHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        # ==================================================
        # WEB API - trả JSON text
        # ==================================================
        if self.path == "/api/chat":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(
                    self.rfile.read(length).decode("utf-8")
                )

                query_raw = body.get("text", "").strip()
                user_id = body.get("user_id", "")

                if not query_raw:
                    self._send_json(
                        {"success": False, "error": "Thiếu text"},
                        status=400
                    )
                    return

                answer = process_web_query(query_raw)

                self._send_json({
                    "success": True,
                    "answer": answer,
                    "sources": [],
                    "user_id": user_id,
                })

                return

            except Exception as e:
                log.exception("Lỗi /api/chat")

                self._send_json({
                    "success": False,
                    "error": str(e)
                }, status=500)

                return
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

            # Chỉ giới hạn phần inference local.
            # Không khóa Gemini/TTS phía sau.
            with LOCAL_RAG_SEMAPHORE:

                # ── T1 ──────────────────────────────────────────────
                log.info(
                    "[T1] Pre-retrieval..."
                )

                pr_result = pre_retriever.run(
                    query=query_raw,
                    use_hyde=USE_HYDE,
                    use_expand=USE_EXPAND,
                )


                # ── T2 ──────────────────────────────────────────────
                log.info(
                    "[T2] Retrieval..."
                )

                ret_result = retriever.retrieve(
                    pr_result=pr_result,
                    top_k=RETRIEVAL_TOP_K,
                )

                log.info(
                    f"     "
                    f"{ret_result.n_candidates} candidates "
                    f"→ {ret_result.n_returned} chunks"
                )


                if ret_result.n_returned == 0:

                    self._send_fallback(
                        "Xin lỗi, tôi không tìm thấy "
                        "thông tin liên quan."
                    )

                    return


                # ── T3 ──────────────────────────────────────────────
                log.info(
                    "[T3] Post-retrieval..."
                )

                post_result = post_retriever.process(
                    ret_result=ret_result,
                    final_top_k=FINAL_TOP_K,
                )
            print("\n========== CONTEXT SAU RERANK ==========")
            print(post_result.context_string)
            print("========================================\n")
            log.info(f"     {post_result.n_input} → {post_result.n_output} chunks "
                     f"(~{post_result.token_estimate} tokens)")

            # ── Tầng 4: Generation ────────────────────────────────────────

            log.info(
                "[T4] Generation..."
            )
            self.send_response(200)
            self.send_header(
                "Content-type",
                "application/octet-stream"
            )
            self.send_header(
                "Transfer-Encoding",
                "chunked"
            )
            self.end_headers()

            stream = generator.stream(
                post_result
            )
            buffer = ""
            full_answer = ""
            for token in stream:
                if not token:
                    continue
                buffer += token
                cut_pos = _find_cut_pos(
                    buffer
                )
                if cut_pos == -1:
                    continue
                sentence = clean_for_tts(
                    buffer[:cut_pos + 1]
                )
                buffer = (
                    buffer[cut_pos + 1:]
                    .strip()
                )
                if len(sentence) < TTS_MIN_CHARS:
                    continue
                full_answer += (
                    sentence
                    + " "
                )
                log.info(
                    f"     → TTS: "
                    f"'{sentence[:70]}'"
                )
                self._forward_to_tts(
                    sentence
                )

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

    def _send_json(
        self,
        data: dict,
        status: int = 200
    ):
        body = json.dumps(
            data,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Content-Length",
            str(len(body))
        )

        self.send_header(
            "Access-Control-Allow-Origin",
            "*"
        )

        self.end_headers()

        self.wfile.write(body)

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
    httpd = ThreadingHTTPServer(
        ('', RAG_PORT),
        RAGHandler,
    )

    httpd.daemon_threads = True
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("\n🛑 RAG Server dừng.")
        httpd.server_close()