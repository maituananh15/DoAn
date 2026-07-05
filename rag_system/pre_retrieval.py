"""
pre_retrieval.py  —  Tầng Pre-retrieval cho RAG BHXH
═══════════════════════════════════════════════════════════════
Gồm 3 kỹ thuật xếp chồng theo thứ tự:

  [KT1] Query Normalization   — rule-based, chi phí = 0
        · Chuẩn hóa viết tắt, lỗi chính tả, đồng nghĩa pháp lý

  [KT2] HyDE                  — 1 lần gọi LLM
        · Tạo đoạn văn BHXH giả → embed → vector gần chunk thật hơn

  [KT3] Query Expansion       — 1 lần gọi LLM (optional)
        · Decompose câu hỏi phức tạp → retrieve nhiều góc độ song song

Cách dùng nhanh:
    from pre_retrieval import PreRetrieval
    pr = PreRetrieval(llm_client=client, embedder=model)
    result = pr.run("nghỉ sinh được mấy tháng?")
    # result.dense_vectors  → đưa vào Qdrant dense leg
    # result.normalized     → đưa vào Qdrant sparse (BM25) leg
    # result.sub_queries    → retrieve song song nếu expansion
"""

import re
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from sentence_transformers import SentenceTransformer

log = logging.getLogger(__name__)

# ─── CONFIG ──────────────────────────────────────────────────────────────────

# Có thể override khi khởi tạo PreRetrieval
DEFAULT_LLM_MODEL   = "gemini-2.5-flash-lite"   # hoặc bất kỳ model nào bạn dùng
HYDE_MAX_TOKENS     = 220
EXPANSION_MAX_TOKENS= 160
LLM_TEMPERATURE     = 0.2             # thấp để output ổn định
MAX_SUB_QUERIES     = 3               # số sub-questions tối đa


# ─── PROMPTS ─────────────────────────────────────────────────────────────────

HYDE_PROMPT = """\
Bạn là chuyên gia tư vấn pháp luật về Bảo hiểm xã hội Việt Nam.
Hãy viết một đoạn văn ngắn (4-6 câu) dưới dạng trích dẫn quy định pháp luật \
để trả lời cho câu hỏi sau.
Yêu cầu:
- Dùng ngôn ngữ văn bản pháp lý (Điều, Khoản, Nghị định, Luật...)
- KHÔNG giải thích, KHÔNG hỏi lại, chỉ viết nội dung quy định
- Nếu không chắc số điều/khoản cụ thể, hãy dùng cụm "theo quy định hiện hành"

Câu hỏi: {query}

Đoạn văn quy định:"""


EXPANSION_PROMPT = """\
Bạn là chuyên gia BHXH Việt Nam. Cho câu hỏi sau, hãy tạo ra đúng {n} câu hỏi con \
độc lập nhau, mỗi câu khai thác một khía cạnh khác nhau \
(điều kiện, mức hưởng, thời gian, thủ tục, đối tượng...).
Chỉ trả về {n} dòng, mỗi dòng 1 câu hỏi, không đánh số, không giải thích.

Câu hỏi gốc: {query}"""


# ─── KT1: QUERY NORMALIZATION ────────────────────────────────────────────────
# Từ điển đồng nghĩa: ánh xạ từ thông thường/viết tắt → thuật ngữ pháp lý
# Thêm entry mới vào đây khi phát hiện query người dùng không match

BHXH_SYNONYMS: dict[str, str] = {
    # ── Chế độ thai sản ──────────────────────────────────────────────────────
    "nghỉ sinh"                 : "chế độ thai sản",
    "nghỉ đẻ"                   : "chế độ thai sản",
    "nghỉ sanh"                 : "chế độ thai sản",
    "đi đẻ"                     : "chế độ thai sản",
    "sinh con"                  : "chế độ thai sản",
    "bầu bí"                    : "thai sản",
    "mang thai"                 : "thai sản",
    "bà bầu"                    : "lao động nữ mang thai",
    "trợ cấp sinh con"          : "trợ cấp thai sản",
    "tiền sinh con"             : "trợ cấp thai sản",
    "tiền thai sản"             : "trợ cấp thai sản",

    # ── Chế độ ốm đau ────────────────────────────────────────────────────────
    "nghỉ ốm"                   : "chế độ ốm đau",
    "nghỉ bệnh"                 : "chế độ ốm đau",
    "ốm được hưởng gì"          : "chế độ ốm đau",
    "nằm viện"                  : "điều trị nội trú",
    "nhập viện"                 : "điều trị nội trú",
    "khám bệnh"                 : "khám chữa bệnh",
    "viện phí"                  : "chi phí khám chữa bệnh",
    "tiền ốm"                   : "trợ cấp ốm đau",

    # ── Tai nạn lao động ─────────────────────────────────────────────────────
    "tnlđ"                      : "tai nạn lao động",
    "tai nạn nghề nghiệp"       : "tai nạn lao động bệnh nghề nghiệp",
    "bệnh nghề nghiệp"          : "tai nạn lao động bệnh nghề nghiệp",

    # ── Hưu trí ──────────────────────────────────────────────────────────────
    "về hưu"                    : "chế độ hưu trí",
    "nghỉ hưu"                  : "chế độ hưu trí",
    "lương hưu"                 : "mức lương hưu hàng tháng",
    "tuổi hưu"                  : "tuổi nghỉ hưu",
    "đủ tuổi hưu"               : "điều kiện hưởng chế độ hưu trí",
    "hưu sớm"                   : "nghỉ hưu trước tuổi",

    # ── Thất nghiệp ──────────────────────────────────────────────────────────
    "mất việc"                  : "chế độ thất nghiệp",
    "thất nghiệp"               : "chế độ bảo hiểm thất nghiệp",
    "bị sa thải"                : "chấm dứt hợp đồng lao động",
    "nghỉ việc"                 : "chấm dứt hợp đồng lao động",
    "tiền thất nghiệp"          : "trợ cấp thất nghiệp",

    # ── Tử tuất ──────────────────────────────────────────────────────────────
    "tiền tử tuất"              : "trợ cấp tử tuất",
    "chết"                      : "từ trần",
    "qua đời"                   : "từ trần",
    "mai táng phí"              : "trợ cấp mai táng",

    # ── Mức đóng ─────────────────────────────────────────────────────────────
    "đóng bhxh"                 : "mức đóng bảo hiểm xã hội",
    "đóng bhyt"                 : "mức đóng bảo hiểm y tế",
    "đóng bhtn"                 : "mức đóng bảo hiểm thất nghiệp",
    "phí bhxh"                  : "mức đóng bảo hiểm xã hội",
    "tiền đóng bảo hiểm"        : "mức đóng bảo hiểm xã hội",

    # ── Viết tắt phổ biến ────────────────────────────────────────────────────
    "bhxh"                      : "bảo hiểm xã hội",
    "bhyt"                      : "bảo hiểm y tế",
    "bhtn"                      : "bảo hiểm thất nghiệp",
    "bhxhvn"                    : "bảo hiểm xã hội việt nam",
    "nld"                       : "người lao động",
    "nsdld"                     : "người sử dụng lao động",
    "hđlđ"                      : "hợp đồng lao động",
    "hdld"                      : "hợp đồng lao động",
    "lcs"                       : "lương cơ sở",
    "tltt"                      : "tiền lương tháng đóng bảo hiểm",
    "ncsksk"                    : "nghỉ chăm sóc sức khỏe",

    # ── Đối tượng ────────────────────────────────────────────────────────────
    "lao động nữ"               : "lao động nữ",
    "công nhân"                 : "người lao động",
    "nhân viên"                 : "người lao động",
    "người làm việc"            : "người lao động",
    "chủ doanh nghiệp"          : "người sử dụng lao động",
    "công ty"                   : "người sử dụng lao động",
    "doanh nghiệp"              : "người sử dụng lao động",
}

# Lỗi chính tả / không dấu phổ biến → dạng có dấu chuẩn
TYPO_MAP: dict[str, str] = {
    "bao hiem xa hoi"           : "bảo hiểm xã hội",
    "bao hiem y te"             : "bảo hiểm y tế",
    "bao hiem that nghiep"      : "bảo hiểm thất nghiệp",
    "che do thai san"           : "chế độ thai sản",
    "che do om dau"             : "chế độ ốm đau",
    "che do huu tri"            : "chế độ hưu trí",
    "luong co so"               : "lương cơ sở",
    "nghi om"                   : "nghỉ ốm",
    "nghi sinh"                 : "nghỉ sinh",
    "nghi huu"                  : "nghỉ hưu",
    "tai nan lao dong"          : "tai nạn lao động",
    "hop dong lao dong"         : "hợp đồng lao động",
    "nguoi lao dong"            : "người lao động",
    "dieu kien huong"           : "điều kiện hưởng",
    "muc huong"                 : "mức hưởng",
    "tro cap"                   : "trợ cấp",
}


def normalize_query(query: str) -> str:
    """
    [KT1] Chuẩn hóa query theo 3 bước:
      1. Lowercase + xóa khoảng trắng thừa
      2. Sửa lỗi chính tả / không dấu (TYPO_MAP)
      3. Map viết tắt / đồng nghĩa → thuật ngữ pháp lý (BHXH_SYNONYMS)

    Duyệt từ entry dài nhất → ngắn nhất để tránh partial-match.
    """
    q = query.strip().lower()
    q = re.sub(r"\s+", " ", q)

    # Bước 2: typo correction (không dấu → có dấu)
    for wrong, correct in sorted(TYPO_MAP.items(), key=lambda x: -len(x[0])):
        q = q.replace(wrong, correct)

    # Bước 3: synonym map
    for src, tgt in sorted(BHXH_SYNONYMS.items(), key=lambda x: -len(x[0])):
        q = q.replace(src, tgt)

    return q


# ─── OUTPUT DATACLASS ────────────────────────────────────────────────────────

@dataclass
class PreRetrievalResult:
    """
    Kết quả trả về từ pipeline pre-retrieval.
    Tất cả thông tin cần thiết để thực hiện hybrid search.
    """
    original_query  : str                      # query thô của người dùng
    normalized      : str                      # sau KT1 — dùng cho BM25 sparse leg
    dense_vectors   : list[list[float]]        # list vector — dùng cho dense leg
    sub_queries     : list[str]                # list queries để retrieve song song
    hypothetical_doc: Optional[str] = None    # doc giả HyDE — giữ để debug
    latency_ms      : dict = field(default_factory=dict)  # profiling thời gian

    @property
    def primary_vector(self) -> list[float]:
        """Vector chính (HyDE hoặc query vector) để single-query search."""
        return self.dense_vectors[0]


# ─── MAIN CLASS ──────────────────────────────────────────────────────────────

class PreRetrieval:
    """
    Pipeline Pre-retrieval kết hợp KT1 + KT2 + KT3.

    Ví dụ:
        from openai import OpenAI
        from sentence_transformers import SentenceTransformer

        llm = OpenAI(api_key="...")
        emb = SentenceTransformer("all-MiniLM-L6-v2")
        pr  = PreRetrieval(llm_client=llm, embedder=emb)

        result = pr.run(
            query      = "nghỉ sinh được mấy tháng?",
            use_hyde   = True,
            use_expand = True,
        )
    """

    def __init__(
        self,
        llm_client,                             # OpenAI client (hoặc tương đương)
        embedder: SentenceTransformer,
        llm_model: str = DEFAULT_LLM_MODEL,
        n_sub_queries: int = MAX_SUB_QUERIES,
    ):
        self.llm        = llm_client
        self.embedder   = embedder
        self.llm_model  = llm_model
        self.n_sub      = n_sub_queries

    # ── KT2: HyDE ────────────────────────────────────────────────────────────

    def _hyde(self, normalized_query: str) -> tuple[list[float], str]:
        """
        Tạo hypothetical document → embed → trả về (vector, doc_text).
        Temperature thấp (0.2) để LLM bám sát domain BHXH, không sáng tạo.
        """
        t0 = time.perf_counter()
        try:
            resp = self.llm.chat.completions.create(
                model       = self.llm_model,
                messages    = [{"role": "user",
                                "content": HYDE_PROMPT.format(query=normalized_query)}],
                max_tokens  = HYDE_MAX_TOKENS,
                temperature = LLM_TEMPERATURE,
            )
            hypo_doc = resp.choices[0].message.content.strip()
        except Exception as e:
            log.warning(f"HyDE LLM call thất bại: {e} — fallback sang embed query gốc")
            hypo_doc = normalized_query   # graceful fallback

        vector = self.embedder.encode(hypo_doc, normalize_embeddings=True).tolist()
        elapsed = round((time.perf_counter() - t0) * 1000)
        log.debug(f"HyDE: {elapsed}ms | doc={hypo_doc[:80]!r}...")
        return vector, hypo_doc

    # ── KT3: Query Expansion ─────────────────────────────────────────────────

    def _expand(self, normalized_query: str) -> list[str]:
        """
        Sinh N sub-questions → trả về [query_gốc, sub1, sub2, ...].
        Nếu LLM fail → trả về [query_gốc] (chỉ 1 query, không crash).
        """
        t0 = time.perf_counter()
        try:
            resp = self.llm.chat.completions.create(
                model       = self.llm_model,
                messages    = [{"role": "user",
                                "content": EXPANSION_PROMPT.format(
                                    query=normalized_query, n=self.n_sub)}],
                max_tokens  = EXPANSION_MAX_TOKENS,
                temperature = LLM_TEMPERATURE,
            )
            raw = resp.choices[0].message.content.strip()
            sub_qs = [
                line.strip()
                for line in raw.split("\n")
                if line.strip() and line.strip() != normalized_query
            ][: self.n_sub]
        except Exception as e:
            log.warning(f"Query expansion LLM call thất bại: {e} — dùng query gốc")
            sub_qs = []

        elapsed = round((time.perf_counter() - t0) * 1000)
        log.debug(f"Expansion: {elapsed}ms | {len(sub_qs)} sub-questions")
        return [normalized_query] + sub_qs

    # ── PIPELINE CHÍNH ───────────────────────────────────────────────────────

    def run(
        self,
        query      : str,
        use_hyde   : bool = True,
        use_expand : bool = False,   # tắt mặc định — bật khi query phức tạp
    ) -> PreRetrievalResult:
        """
        Chạy pipeline đầy đủ. Trả về PreRetrievalResult.

        Luồng:
          query_thô
            → [KT1] normalize         → normalized_query
            → [KT2] HyDE (optional)   → primary_vector (vector chính cho dense search)
            → [KT3] expand (optional) → sub_queries + thêm vector cho mỗi sub-query
        """
        timings: dict[str, int] = {}

        # ── KT1: Normalize ───────────────────────────────────────────────────
        t0 = time.perf_counter()
        normalized = normalize_query(query)
        timings["normalize_ms"] = round((time.perf_counter() - t0) * 1000)
        log.info(f"[KT1] normalize: {query!r} → {normalized!r}")

        # ── KT2: HyDE ────────────────────────────────────────────────────────
        hypo_doc = None
        if use_hyde:
            t0 = time.perf_counter()
            primary_vector, hypo_doc = self._hyde(normalized)
            timings["hyde_ms"] = round((time.perf_counter() - t0) * 1000)
            log.info(f"[KT2] HyDE done ({timings['hyde_ms']}ms)")
            log.debug(f"       hypo_doc: {hypo_doc[:120]!r}...")
        else:
            # Không dùng HyDE → embed query đã normalize thẳng
            primary_vector = self.embedder.encode(
                normalized, normalize_embeddings=True
            ).tolist()
            timings["hyde_ms"] = 0

        dense_vectors = [primary_vector]
        sub_queries   = [normalized]

        # ── KT3: Query Expansion ─────────────────────────────────────────────
        if use_expand:
            t0 = time.perf_counter()
            sub_queries = self._expand(normalized)
            timings["expand_ms"] = round((time.perf_counter() - t0) * 1000)
            log.info(
                f"[KT3] expansion done ({timings['expand_ms']}ms) "
                f"| {len(sub_queries)} queries"
            )

            # Embed từng sub-query để có vector riêng cho dense search
            for sq in sub_queries[1:]:   # bỏ query gốc (đã có primary_vector)
                vec = self.embedder.encode(sq, normalize_embeddings=True).tolist()
                dense_vectors.append(vec)
        else:
            timings["expand_ms"] = 0

        total_ms = sum(timings.values())
        log.info(
            f"Pre-retrieval done | total={total_ms}ms "
            f"(norm={timings['normalize_ms']}ms, "
            f"hyde={timings['hyde_ms']}ms, "
            f"expand={timings['expand_ms']}ms)"
        )

        return PreRetrievalResult(
            original_query   = query,
            normalized       = normalized,
            dense_vectors    = dense_vectors,
            sub_queries      = sub_queries,
            hypothetical_doc = hypo_doc,
            latency_ms       = timings,
        )


# ─── HELPER: tích hợp với Qdrant hybrid search ───────────────────────────────

def build_qdrant_queries(result: PreRetrievalResult) -> list[dict]:
    """
    Chuyển PreRetrievalResult → list payload sẵn sàng gửi vào hybrid_search().

    Mỗi item trong list tương ứng 1 lần gọi Qdrant:
    {
        "dense_vector"  : list[float],   # dense leg
        "sparse_query"  : str,           # BM25 sparse leg — dùng sub-query text
    }

    Caller merge kết quả bằng RRF sau đó.
    """
    queries = []
    for i, sq in enumerate(result.sub_queries):
        vec = result.dense_vectors[i] if i < len(result.dense_vectors) else result.primary_vector
        queries.append({
            "dense_vector" : vec,
            "sparse_query" : sq,       # dùng normalized text cho BM25
        })
    return queries


# ─── QUICK TEST ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(message)s")

    # Test KT1 độc lập (không cần LLM hay embedder)
    test_queries = [
        "nghỉ sinh được mấy tháng?",
        "đóng BHXH bao nhiêu phần trăm?",
        "bao hiem xa hoi la gi",
        "tai nan lao dong duoc huong gi",
        "tuổi hưu của lao động nữ là bao nhiêu?",
        "tiền thai sản tính như thế nào?",
        "nld bị sa thải có được hưởng bhtn không?",
    ]

    print("=" * 60)
    print("KT1 — Query Normalization Test")
    print("=" * 60)
    for q in test_queries:
        normalized = normalize_query(q)
        changed = " ✓" if normalized != q.strip().lower() else " (không đổi)"
        print(f"IN : {q}")
        print(f"OUT: {normalized}{changed}")
        print()

    # Để test KT2 + KT3 cần có LLM client và embedder thật:
    # from openai import OpenAI
    # from sentence_transformers import SentenceTransformer
    #
    # llm = OpenAI(api_key="YOUR_KEY")
    # emb = SentenceTransformer("all-MiniLM-L6-v2")
    # pr  = PreRetrieval(llm_client=llm, embedder=emb)
    #
    # result = pr.run(
    #     query      = "điều kiện và mức hưởng thai sản khi sinh con thứ 3",
    #     use_hyde   = True,
    #     use_expand = True,
    # )
    # print(f"normalized     : {result.normalized}")
    # print(f"hypothetical   : {result.hypothetical_doc}")
    # print(f"sub_queries    : {result.sub_queries}")
    # print(f"n_dense_vectors: {len(result.dense_vectors)}")
    # print(f"latency        : {result.latency_ms}")