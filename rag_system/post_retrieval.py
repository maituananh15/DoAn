"""
post_retrieval.py  —  Tầng 3: Post-retrieval cho RAG BHXH
═══════════════════════════════════════════════════════════════
Nhận chunks từ Retriever → lọc + nén → context sạch cho LLM

  [PR1] Relevance Filtering   — loại chunk dưới ngưỡng score
        · Kết hợp rerank_score + vector_score để quyết định

  [PR2] Contextual Compression — trích xuất câu liên quan trong chunk
        · Dùng LLM tóm tắt phần liên quan, bỏ phần thừa
        · Giảm token đưa vào LLM mà không mất thông tin quan trọng

  [PR3] MMR Diversity          — chọn chunk vừa liên quan vừa đa dạng
        · Tránh 3 chunk cùng nói về một điều khoản
        · Maximal Marginal Relevance: balance relevance vs redundancy

  [PR4] Context Assembly       — ghép chunk thành context có cấu trúc
        · Sắp xếp theo thứ tự logic (Chương → Điều)
        · Thêm separator rõ ràng cho LLM dễ đọc

Luồng:
    RetrievalResult.chunks
        → [PR1] filter theo score
        → [PR3] MMR diversity selection
        → [PR2] contextual compression (optional, tốn LLM call)
        → [PR4] assemble context string
        → PostRetrievalResult → Tầng 4 Generation
"""

import re
import logging
import time
import math
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger(__name__)

# Import từ tầng trước
from retrieval import RetrievedChunk, RetrievalResult

# ─── CONFIG ──────────────────────────────────────────────────────────────────

# [PR1] Ngưỡng score để giữ chunk
# rerank_score của CrossEncoder thường nằm trong khoảng [-10, 10]
# Với BHXH: chunk liên quan thường > -2, chunk không liên quan < -5
RERANK_SCORE_THRESHOLD  = -3.0   # loại chunk có rerank_score thấp hơn ngưỡng này
VECTOR_SCORE_THRESHOLD  = 0.30   # loại chunk có vector_score thấp hơn (cosine sim)

# [PR2] Contextual compression
COMPRESSION_MAX_TOKENS  = 180    # số token tối đa cho mỗi chunk sau nén
LLM_TEMPERATURE         = 0.1    # rất thấp — compression cần deterministic

# [PR3] MMR
MMR_LAMBDA              = 0.80   # 0 = diversity thuần, 1 = relevance thuần
                                  # 0.80 = ưu tiên relevance mạnh hơn (legal QA)

# [PR4] Assembly
CHUNK_SEPARATOR         = "\n\n" + "─" * 50 + "\n\n"


# ─── PROMPTS ─────────────────────────────────────────────────────────────────

COMPRESSION_PROMPT = """\
Bạn là trợ lý pháp lý BHXH. Cho đoạn văn bản pháp luật và câu hỏi sau,
hãy trích xuất CHÍNH XÁC những câu/mệnh đề trong đoạn văn trực tiếp trả lời câu hỏi.

Yêu cầu:
- Chỉ giữ lại câu văn NGUYÊN GỐC từ đoạn văn, không paraphrase
- Bỏ các câu không liên quan đến câu hỏi
- Giữ nguyên số Điều, Khoản, % nếu có
- Nếu toàn bộ đoạn đều liên quan, trả về nguyên văn
- Nếu không có câu nào liên quan, trả về: [KHÔNG LIÊN QUAN]

Câu hỏi: {query}

Đoạn văn:
{chunk_text}

Phần liên quan:"""


# ─── OUTPUT DATACLASS ────────────────────────────────────────────────────────

@dataclass
class ProcessedChunk:
    """Chunk sau khi đã qua post-retrieval processing."""
    original    : RetrievedChunk
    final_text  : str           # text sau compression (hoặc raw_text nếu không compress)
    is_compressed: bool = False
    is_filtered : bool = False  # True = bị loại bởi PR1
    mmr_score   : float = 0.0   # score MMR


@dataclass
class PostRetrievalResult:
    """
    Kết quả cuối cùng của tầng Post-retrieval.
    Sẵn sàng đưa vào Tầng 4 Generation.
    """
    chunks          : list[ProcessedChunk]
    query           : str
    context_string  : str           # context đã format, đưa thẳng vào LLM prompt
    n_input         : int           # số chunk từ Retriever
    n_filtered      : int           # số chunk bị lọc bởi PR1
    n_output        : int           # số chunk còn lại sau MMR
    token_estimate  : int           # ước tính token của context_string
    latency_ms      : dict = field(default_factory=dict)

    def sources(self) -> list[dict]:
        """Danh sách nguồn để hiển thị citation."""
        seen = set()
        result = []
        for pc in self.chunks:
            key = (pc.original.source_file, pc.original.dieu)
            if key not in seen:
                seen.add(key)
                result.append({
                    "file"  : pc.original.source_file,
                    "chuong": pc.original.chuong,
                    "dieu"  : pc.original.dieu,
                })
        return result


# ─── PR1: RELEVANCE FILTERING ────────────────────────────────────────────────

def relevance_filter(
    chunks              : list[RetrievedChunk],
    rerank_threshold    : float = RERANK_SCORE_THRESHOLD,
    vector_threshold    : float = VECTOR_SCORE_THRESHOLD,
) -> tuple[list[RetrievedChunk], list[RetrievedChunk]]:
    """
    [PR1] Lọc chunk không đủ liên quan.

    Logic:
    - Nếu chunk đã qua rerank (rerank_score != 0): dùng rerank_score
    - Nếu chưa qua rerank: dùng vector_score (cosine similarity)
    - Luôn giữ ít nhất 1 chunk dù không đủ ngưỡng (tránh trả về rỗng)

    Returns: (kept, filtered_out)
    """
    kept, rejected = [], []

    for chunk in chunks:
        if chunk.rerank_score != 0.0:
            # Đã qua CrossEncoder → dùng rerank_score
            passes = chunk.rerank_score >= rerank_threshold
        else:
            # Chưa rerank → dùng cosine sim
            passes = chunk.vector_score >= vector_threshold

        if passes:
            kept.append(chunk)
        else:
            rejected.append(chunk)

    # Đảm bảo luôn có ít nhất 1 chunk
    if not kept and chunks:
        best = max(chunks, key=lambda c: c.rerank_score if c.rerank_score != 0 else c.vector_score)
        kept = [best]
        rejected = [c for c in chunks if c.chunk_id != best.chunk_id]
        log.warning("[PR1] Không chunk nào qua ngưỡng — giữ chunk tốt nhất")

    log.info(f"[PR1] Filter: {len(chunks)} → {len(kept)} kept, {len(rejected)} rejected")
    return kept, rejected


# ─── CONTENT DEDUP ───────────────────────────────────────────────────────────

def _deduplicate_chunks(
    chunks: list[RetrievedChunk]
) -> list[RetrievedChunk]:

    def score(c: RetrievedChunk) -> float:
        if c.rerank_score != 0.0:
            return c.rerank_score
        return c.vector_score

    best_by_text: dict[str, RetrievedChunk] = {}

    for chunk in chunks:
        normalized = re.sub(
            r"\s+",
            " ",
            chunk.raw_text.lower()
        ).strip()

        current = best_by_text.get(normalized)

        if current is None or score(chunk) > score(current):
            best_by_text[normalized] = chunk

    unique = list(best_by_text.values())

    # Giữ lại thứ tự relevance cao → thấp
    unique.sort(key=score, reverse=True)

    n_removed = len(chunks) - len(unique)

    if n_removed:
        log.info(
            f"[Dedup] Loại {n_removed} chunk trùng nội dung "
            f"({len(chunks)} → {len(unique)})"
        )

    return unique


# ─── PR3: MMR DIVERSITY SELECTION ────────────────────────────────────────────

def _cosine_sim_texts(text_a: str, text_b: str) -> float:
    """
    Tính cosine similarity đơn giản giữa 2 đoạn text dùng bag-of-words.
    Không cần embedding model — đủ dùng cho dedup trong post-retrieval.
    Với văn bản pháp lý: hai chunk nói về cùng điều khoản sẽ có nhiều từ chung.
    """
    def tokenize(text: str) -> dict[str, int]:
        words = re.findall(r"\w+", text.lower())
        freq: dict[str, int] = {}
        for w in words:
            freq[w] = freq.get(w, 0) + 1
        return freq

    freq_a = tokenize(text_a)
    freq_b = tokenize(text_b)

    # Intersection
    common = set(freq_a) & set(freq_b)
    if not common:
        return 0.0

    dot = sum(freq_a[w] * freq_b[w] for w in common)
    norm_a = math.sqrt(sum(v * v for v in freq_a.values()))
    norm_b = math.sqrt(sum(v * v for v in freq_b.values()))

    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def mmr_select(
    chunks      : list[RetrievedChunk],
    top_k       : int,
    mmr_lambda  : float = MMR_LAMBDA,
) -> list[ProcessedChunk]:
    """
    [PR3] Maximal Marginal Relevance selection.

    Thuật toán:
    1. Chọn chunk có score cao nhất làm điểm xuất phát
    2. Mỗi vòng lặp: chọn chunk maximize:
         MMR = λ × relevance_score - (1-λ) × max_similarity_to_selected
    3. Dừng khi đủ top_k hoặc hết candidates

    Tại sao cần MMR cho BHXH?
    - Không dùng MMR: có thể trả về 3/5 chunk đều nói về "mức đóng BHXH
      của người lao động" — LLM nhận context trùng lặp, không có thêm thông tin
    - Dùng MMR: mỗi chunk bổ sung thêm thông tin mới về một khía cạnh khác nhau
    """
    if not chunks:
        return []

    if len(chunks) <= top_k:
        return [ProcessedChunk(original=c, final_text=c.raw_text, mmr_score=0.0)
                for c in chunks]

    # Score gốc: ưu tiên rerank_score nếu có, fallback vector_score
    def relevance(c: RetrievedChunk) -> float:
        if c.rerank_score != 0.0:
            # Normalize CrossEncoder score (-10~10) về (0~1)
            return 1 / (1 + math.exp(-c.rerank_score * 0.3))
        return c.vector_score

    remaining   = list(chunks)
    selected    : list[RetrievedChunk] = []
    selected_pcs: list[ProcessedChunk] = []

    while remaining and len(selected) < top_k:
        best_chunk    = None
        best_mmr      = -float("inf")

        for candidate in remaining:
            rel = relevance(candidate)

            if not selected:
                # Vòng đầu: chọn chunk liên quan nhất
                mmr_score = rel
            else:
                # Tính similarity với tất cả chunk đã chọn
                max_sim = max(
                    _cosine_sim_texts(candidate.raw_text, s.raw_text)
                    for s in selected
                )
                mmr_score = mmr_lambda * rel - (1 - mmr_lambda) * max_sim

            if mmr_score > best_mmr:
                best_mmr   = mmr_score
                best_chunk = candidate

        if best_chunk is None:
            break

        selected.append(best_chunk)
        selected_pcs.append(ProcessedChunk(
            original   = best_chunk,
            final_text = best_chunk.raw_text,
            mmr_score  = best_mmr,
        ))
        remaining.remove(best_chunk)

    log.info(f"[PR3] MMR: {len(chunks)} → {len(selected_pcs)} diverse chunks "
             f"(λ={mmr_lambda})")
    return selected_pcs


# ─── PR2: CONTEXTUAL COMPRESSION ─────────────────────────────────────────────

def compress_chunks(
    chunks      : list[ProcessedChunk],
    query       : str,
    llm_client,
    llm_model   : str = "gpt-4o-mini",
    min_chars   : int = 80,    # chunk ngắn hơn min_chars không cần compress
) -> list[ProcessedChunk]:
    """
    [PR2] Nén từng chunk — chỉ giữ câu trực tiếp trả lời query.

    Khi nào NÊN dùng compression:
    - Chunk dài (> 300 ký tự) và chỉ 1/3 nội dung liên quan đến query
    - Muốn nhét nhiều chunk hơn vào context window LLM

    Khi nào KHÔNG nên dùng:
    - Chunk ngắn (< min_chars) — compress thêm sẽ mất thông tin
    - Chunk dạng bảng (chunk_type="table") — cấu trúc cần giữ nguyên
    - Cần tốc độ thấp latency (compression = N lần gọi LLM)

    Strategy: chunk bị mark [KHÔNG LIÊN QUAN] → giữ nguyên raw_text
    (không loại bỏ vì đã qua filter PR1 — có thể vẫn hữu ích)
    """
    log.info(f"[PR2] Compressing {len(chunks)} chunks...")

    for pc in chunks:
        # Bỏ qua chunk ngắn và chunk dạng bảng
        if (len(pc.final_text) < min_chars
                or pc.original.chunk_type == "table"):
            continue

        try:
            resp = llm_client.chat.completions.create(
                model    = llm_model,
                messages = [{
                    "role"   : "user",
                    "content": COMPRESSION_PROMPT.format(
                        query      = query,
                        chunk_text = pc.final_text,
                    )
                }],
                max_tokens  = COMPRESSION_MAX_TOKENS,
                temperature = LLM_TEMPERATURE,
            )
            compressed = resp.choices[0].message.content.strip()

            # Nếu LLM nói không liên quan → giữ nguyên (không vứt đi)
            if "[KHÔNG LIÊN QUAN]" not in compressed and len(compressed) > 20:
                original_len   = len(pc.final_text)
                compressed_len = len(compressed)
                ratio          = compressed_len / original_len

                # Chỉ dùng bản nén nếu thực sự ngắn hơn (> 15%)
                if ratio < 0.85:
                    pc.final_text   = compressed
                    pc.is_compressed = True
                    log.debug(
                        f"  Compressed: {original_len} → {compressed_len} ký tự "
                        f"({ratio:.0%})"
                    )
        except Exception as e:
            log.warning(f"  Compression lỗi: {e} — giữ nguyên chunk")

    n_compressed = sum(1 for pc in chunks if pc.is_compressed)
    log.info(f"[PR2] Compressed {n_compressed}/{len(chunks)} chunks")
    return chunks


# ─── PR4: CONTEXT ASSEMBLY ───────────────────────────────────────────────────

def assemble_context(
    chunks      : list[ProcessedChunk],
    query       : str,
    separator   : str = CHUNK_SEPARATOR,
) -> str:
    """
    [PR4] Ghép chunks thành context string có cấu trúc cho LLM.

    Thứ tự chunk: giữ nguyên thứ tự MMR relevance từ PR3.
    LLM chú ý mạnh hơn các đoạn đầu context — chunk liên quan nhất đứng trước.

    Format mỗi chunk:
    ── Nguồn: [file] | [Chương] | [Điều] ──
    [nội dung]
    """
    if not chunks:
        return ""

    # Giữ nguyên thứ tự MMR (relevance order) — không sort lại theo Điều
    # Reranker + MMR đã xếp chunk theo độ liên quan; sort lại sẽ phá thứ tự đó
    sorted_chunks = chunks

    parts = []
    for pc in sorted_chunks:
        header = (
            f"Nguồn: {pc.original.source_file} | "
            f"{pc.original.chuong} | "
            f"{pc.original.dieu}"
        )
        tag = ""
        if pc.original.chunk_type == "table":
            tag = " [BẢNG SỐ LIỆU]"
        if pc.is_compressed:
            tag += " [ĐÃ TÓM TẮT]"

        block = f"── {header}{tag} ──\n{pc.final_text}"
        parts.append(block)

    return separator.join(parts)


def _estimate_tokens(text: str) -> int:
    """Ước tính số token (tiếng Việt ≈ 1.5 ký tự/token)."""
    return int(len(text) / 1.5)


# ─── MAIN CLASS ──────────────────────────────────────────────────────────────

class PostRetriever:
    """
    Tầng 3 — Post-retrieval pipeline hoàn chỉnh.

    Ví dụ:
        from retrieval import Retriever
        from post_retrieval import PostRetriever

        post = PostRetriever(
            llm_client     = openai_client,
            use_compression= False,   # bật nếu context window eo hẹp
        )

        ret_result  = retriever.retrieve(pr_result, top_k=10)
        post_result = post.process(ret_result, final_top_k=5)

        # Đưa vào Tầng 4
        context = post_result.context_string
        sources = post_result.sources()
    """

    def __init__(
        self,
        llm_client              = None,    # cần nếu use_compression=True
        llm_model               : str   = "gpt-4o-mini",
        use_compression         : bool  = False,
        rerank_threshold        : float = RERANK_SCORE_THRESHOLD,
        vector_threshold        : float = VECTOR_SCORE_THRESHOLD,
        mmr_lambda              : float = MMR_LAMBDA,
    ):
        self.llm            = llm_client
        self.llm_model      = llm_model
        self.use_compression= use_compression
        self.rerank_thresh  = rerank_threshold
        self.vector_thresh  = vector_threshold
        self.mmr_lambda     = mmr_lambda

        if use_compression and llm_client is None:
            raise ValueError("use_compression=True cần llm_client")

    def process(
        self,
        ret_result  : RetrievalResult,
        final_top_k : int = 5,
    ) -> PostRetrievalResult:
        """
        Chạy toàn bộ Post-retrieval pipeline.

        Args:
            ret_result  : Output từ Retriever.retrieve()
            final_top_k : Số chunk cuối cùng đưa vào LLM

        Returns:
            PostRetrievalResult với .context_string sẵn sàng cho LLM
        """
        timings: dict[str, int] = {}
        query   = ret_result.query
        chunks  = ret_result.chunks

        log.info(f"\nPost-retrieval | query='{query}' | input={len(chunks)} chunks")

        # ── [PR1] Relevance Filter ────────────────────────────────────────────
        t0 = time.perf_counter()
        kept, rejected = relevance_filter(
            chunks           = chunks,
            rerank_threshold = self.rerank_thresh,
            vector_threshold = self.vector_thresh,
        )
        timings["filter_ms"] = round((time.perf_counter() - t0) * 1000)
        n_filtered = len(rejected)

        # ── Content Dedup (trước MMR) ─────────────────────────────────────────
        kept = _deduplicate_chunks(kept)

        # ── [PR3] MMR Diversity Selection ────────────────────────────────────
        t0 = time.perf_counter()
        processed = mmr_select(
            chunks     = kept,
            top_k      = final_top_k,
            mmr_lambda = self.mmr_lambda,
        )
        timings["mmr_ms"] = round((time.perf_counter() - t0) * 1000)

        # ── [PR2] Contextual Compression (optional) ───────────────────────────
        timings["compress_ms"] = 0
        if self.use_compression and self.llm and processed:
            t0 = time.perf_counter()
            processed = compress_chunks(
                chunks     = processed,
                query      = query,
                llm_client = self.llm,
                llm_model  = self.llm_model,
            )
            timings["compress_ms"] = round((time.perf_counter() - t0) * 1000)

        # ── [PR4] Context Assembly ────────────────────────────────────────────
        t0 = time.perf_counter()
        context_string = assemble_context(processed, query)
        timings["assembly_ms"] = round((time.perf_counter() - t0) * 1000)

        token_est  = _estimate_tokens(context_string)
        total_ms   = sum(timings.values())

        log.info(
            f"Post-retrieval done | "
            f"{len(chunks)} → {n_filtered} filtered → {len(processed)} final | "
            f"~{token_est} tokens | total={total_ms}ms"
        )

        return PostRetrievalResult(
            chunks         = processed,
            query          = query,
            context_string = context_string,
            n_input        = len(chunks),
            n_filtered     = n_filtered,
            n_output       = len(processed),
            token_estimate = token_est,
            latency_ms     = timings,
        )


# ─── DEBUG HELPER ────────────────────────────────────────────────────────────

def print_post_result(result: PostRetrievalResult):
    print(f"\n{'='*60}")
    print(f"Query        : {result.query}")
    print(f"Chunks       : {result.n_input} in → {result.n_filtered} filtered "
          f"→ {result.n_output} out")
    print(f"Token est.   : ~{result.token_estimate}")
    print(f"Latency      : filter={result.latency_ms.get('filter_ms')}ms | "
          f"mmr={result.latency_ms.get('mmr_ms')}ms | "
          f"compress={result.latency_ms.get('compress_ms')}ms")
    print(f"{'='*60}")
    print("\n--- CONTEXT ---\n")
    print(result.context_string[:1500], "..." if len(result.context_string) > 1500 else "")
    print(f"\nSources: {result.sources()}")


# ─── QUICK TEST (không cần LLM) ──────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    # Test MMR và assembly với dữ liệu giả
    from retrieval import RetrievedChunk, RetrievalResult

    fake_chunks = [
        RetrievedChunk("id1", "[Nguồn: luat_bhxh.docx | Chương II | Điều 34]\nLao động nữ sinh con được nghỉ thai sản 6 tháng.",
                       "Lao động nữ sinh con được nghỉ thai sản 6 tháng.",
                       "luat_bhxh.docx", "Chương II", "Điều 34", "legal", 0.85, 2.3),
        RetrievedChunk("id2", "[Nguồn: luat_bhxh.docx | Chương II | Điều 34]\nTrường hợp sinh đôi thì thêm 30 ngày cho mỗi con.",
                       "Trường hợp sinh đôi thì thêm 30 ngày cho mỗi con.",
                       "luat_bhxh.docx", "Chương II", "Điều 34", "legal", 0.80, 2.1),
        RetrievedChunk("id3", "[Nguồn: nd115.docx | Chương III | Điều 10]\nMức hưởng thai sản = 100% tiền lương bình quân 6 tháng trước khi nghỉ.",
                       "Mức hưởng thai sản = 100% tiền lương bình quân 6 tháng trước khi nghỉ.",
                       "nd115.docx", "Chương III", "Điều 10", "legal", 0.75, 1.8),
        RetrievedChunk("id4", "[Nguồn: nd115.docx | Chương III | Điều 10]\nNgười lao động phải đóng BHXH từ đủ 6 tháng trở lên.",
                       "Người lao động phải đóng BHXH từ đủ 6 tháng trở lên.",
                       "nd115.docx", "Chương III", "Điều 10", "legal", 0.55, -1.5),
        RetrievedChunk("id5", "[Nguồn: bang_muc_dong.docx | Chương I | Điều 5]\n[BẢNG]\nĐối tượng: Lao động nữ | Mức hưởng: 100%",
                       "[BẢNG]\nĐối tượng: Lao động nữ | Mức hưởng: 100%",
                       "bang_muc_dong.docx", "Chương I", "Điều 5", "table", 0.70, 1.5),
    ]

    fake_ret = RetrievalResult(
        chunks       = fake_chunks,
        query        = "nghỉ sinh được mấy tháng?",
        n_candidates = len(fake_chunks),
        n_returned   = len(fake_chunks),
    )

    post = PostRetriever(use_compression=False)
    result = post.process(fake_ret, final_top_k=3)
    print_post_result(result)