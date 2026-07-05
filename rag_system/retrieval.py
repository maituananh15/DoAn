"""
retrieval.py  —  Tầng 2: Retrieval cho RAG BHXH
═══════════════════════════════════════════════════════════════
Kết hợp 4 kỹ thuật:

  [RT1] Hybrid Search      — BM25 sparse + Dense vector qua RRF fusion
        · Qdrant prefetch API: 2 legs song song, merge bằng RRF built-in

  [RT2] Multi-query        — Retrieve song song cho từng sub-query (từ KT3)
        · Mỗi sub-query chạy hybrid search riêng → merge + dedup toàn bộ

  [RT3] Re-ranking         — CrossEncoder score lại candidates
        · BAAI/bge-reranker-v2-m3: đa ngôn ngữ, hỗ trợ tiếng Việt tốt

  [RT4] Metadata filtering — Filter theo Chương/Điều/nguồn file trước search
        · Giảm search space, tăng precision cho query cụ thể

Luồng đầy đủ:
    PreRetrievalResult
        → [RT2] multi-query hybrid search (RT1 × N queries)
        → candidates (top K×2)
        → [RT3] re-rank
        → top K chunks → Post-retrieval / LLM

Cách dùng:
    from retrieval import Retriever
    from pre_retrieval import PreRetrieval

    retriever = Retriever(qdrant_client=client)
    pr_result = PreRetrieval(...).run("nghỉ sinh được mấy tháng?")
    chunks = retriever.retrieve(pr_result, top_k=5)
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from qdrant_client import QdrantClient
from qdrant_client.models import (
    SparseVector,
    Prefetch,
    FusionQuery,
    Fusion,
    Filter,
    FieldCondition,
    MatchValue,
)
from sentence_transformers import CrossEncoder

# Import từ tầng trước
from pre_retrieval import PreRetrievalResult

log = logging.getLogger(__name__)

# ─── CONFIG ──────────────────────────────────────────────────────────────────

COLLECTION_NAME   = "BHXH"
DEFAULT_TOP_K     = 5         # số chunk trả về cuối cùng sau rerank
CANDIDATE_MULT    = 2         # lấy top_k × MULT candidates trước khi rerank
                              # VD: top_k=5 → lấy 20 candidates → rerank → top 5

# Re-ranker: BAAI/bge-reranker-v2-m3 hỗ trợ tiếng Việt tốt nhất hiện tại
# Thay bằng "cross-encoder/ms-marco-MiniLM-L-6-v2" nếu không cần đa ngôn ngữ
RERANKER_MODEL    = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# Fastembed BM25 để encode sparse query (cần cùng model với lúc index)
try:
    from fastembed import SparseTextEmbedding
    _sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25")
    SPARSE_AVAILABLE = True
except ImportError:
    SPARSE_AVAILABLE = False
    log.warning("fastembed không có — chỉ dùng dense search (không có BM25 leg)")


# ─── OUTPUT DATACLASS ────────────────────────────────────────────────────────

@dataclass
class RetrievedChunk:
    """Một chunk được retrieve, kèm score và metadata."""
    chunk_id    : str
    text        : str           # enriched text — cho LLM đọc
    raw_text    : str           # nội dung thuần
    source_file : str
    chuong      : str
    dieu        : str
    chunk_type  : str           # "legal" | "table"
    vector_score: float         # score từ Qdrant (RRF)
    rerank_score: float = 0.0  # score từ CrossEncoder (sau rerank)


@dataclass
class RetrievalResult:
    """Kết quả trả về từ toàn bộ tầng Retrieval."""
    chunks          : list[RetrievedChunk]
    query           : str
    n_candidates    : int               # số candidates trước rerank
    n_returned      : int               # số chunk trả về sau rerank
    latency_ms      : dict = field(default_factory=dict)

    def to_context_string(self, separator: str = "\n\n---\n\n") -> str:
        """
        Ghép tất cả chunk thành context string để đưa vào LLM prompt.
        Dùng enriched text (có header nguồn) để LLM biết ngữ cảnh.
        """
        return separator.join(c.text for c in self.chunks)

    def sources(self) -> list[dict]:
        """Trích xuất danh sách nguồn để hiển thị citation."""
        seen = set()
        result = []
        for c in self.chunks:
            key = (c.source_file, c.dieu)
            if key not in seen:
                seen.add(key)
                result.append({
                    "file"  : c.source_file,
                    "chuong": c.chuong,
                    "dieu"  : c.dieu,
                })
        return result


# ─── SPARSE ENCODER HELPER ───────────────────────────────────────────────────

def _encode_sparse(text: str) -> Optional[SparseVector]:
    """
    Encode text thành BM25 sparse vector.
    Trả về None nếu fastembed không có (graceful fallback).
    """
    if not SPARSE_AVAILABLE:
        return None
    try:
        result = list(_sparse_model.embed([text]))[0]
        return SparseVector(
            indices=result.indices.tolist(),
            values=result.values.tolist(),
        )
    except Exception as e:
        log.warning(f"Sparse encode lỗi: {e}")
        return None


# ─── RT1: HYBRID SEARCH (1 query) ────────────────────────────────────────────

def _hybrid_search_single(
    client      : QdrantClient,
    dense_vector: list[float],
    sparse_query: str,
    top_k       : int,
    qdrant_filter: Optional[Filter] = None,
) -> list[RetrievedChunk]:
    """
    [RT1] Hybrid search cho 1 query:
      - Sparse leg: BM25 (term frequency, exact match từ khóa pháp lý)
      - Dense leg : MiniLM semantic embedding
      - Fusion    : RRF built-in của Qdrant (không tự viết RRF)

    Qdrant Prefetch API:
      prefetch=[sparse_leg, dense_leg] → query={fusion: rrf} → top_k
    """
    sparse_vec = _encode_sparse(sparse_query)

    # Build prefetch legs
    prefetch_legs = []

    # Dense leg — luôn có
    prefetch_legs.append(
        Prefetch(
            using  = "dense",
            query  = dense_vector,
            limit  = top_k * 2,
            filter = qdrant_filter,
        )
    )

    # Sparse leg — chỉ thêm nếu fastembed có
    if sparse_vec is not None:
        prefetch_legs.append(
            Prefetch(
                using  = "sparse",
                query  = sparse_vec,
                limit  = top_k * 2,
                filter = qdrant_filter,
            )
        )

    try:
        results = client.query_points(
            collection_name = COLLECTION_NAME,
            prefetch        = prefetch_legs,
            query           = FusionQuery(fusion=Fusion.RRF),   # RRF built-in
            limit           = top_k,
            with_payload    = True,
        )
        points = results.points
    except Exception as e:
        log.error(f"Qdrant hybrid search lỗi: {e}")
        return []

    chunks = []
    for p in points:
        payload = p.payload or {}
        chunks.append(RetrievedChunk(
            chunk_id     = str(p.id),
            text         = payload.get("text", ""),
            raw_text     = payload.get("raw_text", ""),
            source_file  = payload.get("source_file", ""),
            chuong       = payload.get("chuong", ""),
            dieu         = payload.get("dieu", ""),
            chunk_type   = payload.get("chunk_type", "legal"),
            vector_score = p.score,
        ))
    return chunks


# ─── RT2: MULTI-QUERY RETRIEVAL ──────────────────────────────────────────────

def _multi_query_retrieve(
    client        : QdrantClient,
    dense_vectors : list[list[float]],
    sub_queries   : list[str],
    candidates_k  : int,
    qdrant_filter : Optional[Filter] = None,
) -> list[RetrievedChunk]:
    """
    [RT2] Retrieve song song cho từng sub-query, merge + dedup theo chunk_id.

    Mỗi sub-query có dense_vector riêng (từ PreRetrievalResult.dense_vectors).
    Dedup strategy: giữ chunk có vector_score cao nhất nếu bị trùng.
    """
    seen: dict[str, RetrievedChunk] = {}

    for i, sq in enumerate(sub_queries):
        # Lấy dense vector tương ứng (nếu không đủ thì dùng vector đầu tiên)
        vec = dense_vectors[i] if i < len(dense_vectors) else dense_vectors[0]

        results = _hybrid_search_single(
            client        = client,
            dense_vector  = vec,
            sparse_query  = sq,
            top_k         = candidates_k,
            qdrant_filter = qdrant_filter,
        )

        for chunk in results:
            if chunk.chunk_id not in seen:
                seen[chunk.chunk_id] = chunk
            else:
                # Giữ score cao hơn
                if chunk.vector_score > seen[chunk.chunk_id].vector_score:
                    seen[chunk.chunk_id] = chunk

        log.debug(f"  Sub-query [{i+1}] '{sq[:50]}' → {len(results)} results")

    merged = sorted(seen.values(), key=lambda x: x.vector_score, reverse=True)
    log.info(f"[RT2] Multi-query: {len(sub_queries)} queries → {len(merged)} unique candidates")
    return merged


# ─── RT3: RE-RANKING ─────────────────────────────────────────────────────────

class Reranker:
    """
    [RT3] CrossEncoder re-ranker.

    Tại sao cần rerank sau hybrid search?
    - Bi-encoder (MiniLM) tính vector query và vector doc RIÊNG LẼ → nhanh nhưng kém chính xác
    - CrossEncoder nhìn (query, doc) CÙNG LÚC → chậm hơn nhưng score chính xác hơn nhiều
    - Chiến lược: hybrid search lấy top 20 candidates (nhanh), rerank chọn top 5 (chính xác)

    Model BAAI/bge-reranker-v2-m3:
    - Đa ngôn ngữ, hỗ trợ tiếng Việt
    - Nhỏ hơn bge-reranker-large, đủ dùng cho production
    """

    def __init__(self, model_name: str = RERANKER_MODEL):
        log.info(f"Đang tải re-ranker: {model_name}...")
        self.model = CrossEncoder(model_name)
        log.info("Re-ranker sẵn sàng.")

    def rerank(
        self,
        query     : str,
        candidates: list[RetrievedChunk],
        top_k     : int,
    ) -> list[RetrievedChunk]:
        """
        Score lại candidates, trả về top_k chunk theo rerank_score.
        Dùng raw_text để score — không nhiễu metadata header.
        """
        if not candidates:
            return []

        MAX_CHARS = 300
        pairs = [(query, c.raw_text[:MAX_CHARS]) for c in candidates]
        scores = self.model.predict(pairs, batch_size=16, show_progress_bar=False)

        for chunk, score in zip(candidates, scores):
            chunk.rerank_score = float(score)

        reranked = sorted(candidates, key=lambda x: x.rerank_score, reverse=True)
        log.info(
            f"[RT3] Rerank: {len(candidates)} → {top_k} | "
            f"top score: {reranked[0].rerank_score:.4f}"
        )
        return reranked[:top_k]


# ─── RT4: METADATA FILTER BUILDER ────────────────────────────────────────────

def build_filter(
    source_file : Optional[str] = None,
    chuong      : Optional[str] = None,
    dieu        : Optional[str] = None,
    chunk_type  : Optional[str] = None,
) -> Optional[Filter]:
    """
    [RT4] Xây dựng Qdrant metadata filter để thu hẹp search space.

    Ví dụ dùng:
      # Chỉ search trong Chương II
      f = build_filter(chuong="Chương II")

      # Chỉ search chunk dạng bảng biểu
      f = build_filter(chunk_type="table")

      # Kết hợp: file cụ thể + chương cụ thể
      f = build_filter(source_file="luat_bhxh_2014.docx", chuong="Chương III")
    """
    conditions = []

    if source_file:
        conditions.append(FieldCondition(key="source_file", match=MatchValue(value=source_file)))
    if chuong:
        conditions.append(FieldCondition(key="chuong", match=MatchValue(value=chuong)))
    if dieu:
        conditions.append(FieldCondition(key="dieu", match=MatchValue(value=dieu)))
    if chunk_type:
        conditions.append(FieldCondition(key="chunk_type", match=MatchValue(value=chunk_type)))

    if not conditions:
        return None

    return Filter(must=conditions)


# ─── MAIN RETRIEVER CLASS ────────────────────────────────────────────────────

class Retriever:
    """
    Tầng 2 — Retrieval pipeline hoàn chỉnh.

    Ví dụ:
        from qdrant_client import QdrantClient
        from sentence_transformers import SentenceTransformer
        from pre_retrieval import PreRetrieval
        from retrieval import Retriever

        # Init một lần
        client    = QdrantClient("localhost", port=6333)
        embedder  = SentenceTransformer("all-MiniLM-L6-v2")
        retriever = Retriever(qdrant_client=client, use_reranker=True)
        pr        = PreRetrieval(llm_client=openai_client, embedder=embedder)

        # Mỗi query
        pr_result = pr.run("nghỉ sinh được mấy tháng?", use_hyde=True)
        result    = retriever.retrieve(pr_result, top_k=5)

        context   = result.to_context_string()  # → đưa vào LLM
        sources   = result.sources()             # → hiển thị citation
    """

    def __init__(
        self,
        qdrant_client : QdrantClient,
        use_reranker  : bool = True,
        reranker_model: str  = RERANKER_MODEL,
        candidate_mult: int  = CANDIDATE_MULT,
    ):
        self.client         = qdrant_client
        self.candidate_mult = candidate_mult
        self.reranker       = Reranker(reranker_model) if use_reranker else None

        if not use_reranker:
            log.warning("Re-ranker tắt — chất lượng ranking có thể thấp hơn")

    def retrieve(
        self,
        pr_result    : PreRetrievalResult,
        top_k        : int = DEFAULT_TOP_K,
        source_filter: Optional[str] = None,   # lọc theo file nguồn
        chuong_filter: Optional[str] = None,   # lọc theo chương
        dieu_filter  : Optional[str] = None,   # lọc theo điều
        type_filter  : Optional[str] = None,   # "legal" | "table"
    ) -> RetrievalResult:
        """
        Chạy toàn bộ pipeline Retrieval.

        Args:
            pr_result    : Output từ PreRetrieval.run()
            top_k        : Số chunk trả về cuối cùng
            *_filter     : Optional metadata filter [RT4]

        Returns:
            RetrievalResult với .chunks, .to_context_string(), .sources()
        """
        timings: dict[str, int] = {}
        candidates_k = top_k * self.candidate_mult

        # ── [RT4] Build metadata filter ──────────────────────────────────────
        qdrant_filter = build_filter(
            source_file = source_filter,
            chuong      = chuong_filter,
            dieu        = dieu_filter,
            chunk_type  = type_filter,
        )
        if qdrant_filter:
            log.info(f"[RT4] Filter: source={source_filter}, chuong={chuong_filter}, "
                     f"dieu={dieu_filter}, type={type_filter}")

        # ── [RT1+RT2] Multi-query Hybrid Search ──────────────────────────────
        t0 = time.perf_counter()
        candidates = _multi_query_retrieve(
            client        = self.client,
            dense_vectors = pr_result.dense_vectors,
            sub_queries   = pr_result.sub_queries,
            candidates_k  = candidates_k,
            qdrant_filter = qdrant_filter,
        )
        timings["search_ms"] = round((time.perf_counter() - t0) * 1000)
        log.info(
            f"[RT1+RT2] Hybrid search done: {len(candidates)} candidates "
            f"({timings['search_ms']}ms)"
        )

        n_candidates = len(candidates)

        # ── [RT3] Re-ranking ─────────────────────────────────────────────────
        t0 = time.perf_counter()
        if self.reranker and candidates:
            final_chunks = self.reranker.rerank(
                query      = pr_result.normalized,
                candidates = candidates,
                top_k      = top_k,
            )
        else:
            # Không rerank → lấy top_k theo vector_score
            final_chunks = candidates[:top_k]

        timings["rerank_ms"] = round((time.perf_counter() - t0) * 1000)

        total_ms = sum(timings.values())
        log.info(
            f"Retrieval done | {n_candidates} → {len(final_chunks)} chunks | "
            f"total={total_ms}ms "
            f"(search={timings['search_ms']}ms, rerank={timings['rerank_ms']}ms)"
        )

        return RetrievalResult(
            chunks       = final_chunks,
            query        = pr_result.original_query,
            n_candidates = n_candidates,
            n_returned   = len(final_chunks),
            latency_ms   = timings,
        )


# ─── QUICK DEBUG HELPER ───────────────────────────────────────────────────────

def print_retrieval_result(result: RetrievalResult):
    """In kết quả retrieval dạng dễ đọc để debug."""
    print(f"\n{'='*60}")
    print(f"Query   : {result.query}")
    print(f"Results : {result.n_returned}/{result.n_candidates} candidates")
    print(f"Latency : search={result.latency_ms.get('search_ms')}ms | "
          f"rerank={result.latency_ms.get('rerank_ms')}ms")
    print(f"{'='*60}")
    for i, c in enumerate(result.chunks, 1):
        print(f"\n[{i}] {c.dieu} | {c.source_file}")
        print(f"    vector_score={c.vector_score:.4f} | rerank_score={c.rerank_score:.4f}")
        print(f"    {c.raw_text[:200]}...")
    print(f"\nSources: {result.sources()}")


# ─── QUICK TEST ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    # Uncomment để test thật với Qdrant + OpenAI:
    #
    # from openai import OpenAI
    # from sentence_transformers import SentenceTransformer
    # from pre_retrieval import PreRetrieval
    #
    # llm      = OpenAI(api_key="YOUR_KEY")
    # embedder = SentenceTransformer("all-MiniLM-L6-v2")
    # client   = QdrantClient("localhost", port=6333)
    #
    # pr        = PreRetrieval(llm_client=llm, embedder=embedder)
    # retriever = Retriever(qdrant_client=client, use_reranker=True)
    #
    # test_queries = [
    #     "nghỉ sinh được mấy tháng?",
    #     "điều kiện hưởng chế độ hưu trí",
    #     "mức đóng BHXH của người lao động",
    # ]
    #
    # for q in test_queries:
    #     pr_result = pr.run(q, use_hyde=True, use_expand=False)
    #     result    = retriever.retrieve(pr_result, top_k=5)
    #     print_retrieval_result(result)

    print("retrieval.py loaded OK — uncomment test block để chạy thật.")