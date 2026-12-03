"""
retrieval.py — Tầng 2: Retrieval cho RAG BHXH
═══════════════════════════════════════════════════════

Pipeline:

[RT1] Hybrid Search
      Dense + BM25 Sparse
      → Qdrant RRF Fusion

[RT2] Multi-query Retrieval
      Retrieve từng sub-query
      → merge + dedup theo chunk_id

[RT3] CrossEncoder Re-ranking
      BAAI/bge-reranker-v2-m3

[RT4] Metadata Filtering
      source_file / chuong / dieu / chunk_type

[RT4.5] Same-article Expansion
      Nếu top result thuộc Điều X
      → lấy thêm các chunk cùng Điều X
      → rerank lại toàn bộ expanded candidates

[RT3.5] Content Dedup before top-k
      Sau expanded rerank:
      → loại chunk trùng raw_text
      → SAU ĐÓ mới lấy top_k

Flow:

query
→ hybrid retrieval
→ initial rerank
→ article expansion
→ expanded rerank ALL
→ content dedup
→ truncate top_k
→ RetrievalResult
"""

import re
import logging
import time
import config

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

from pre_retrieval import PreRetrievalResult


log = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

COLLECTION_NAME = config.COLLECTION_NAME

DEFAULT_TOP_K = 5

# Số candidates trước rerank
CANDIDATE_MULT = 4


# ─────────────────────────────────────────────────────────────────────────────
# SAME ARTICLE EXPANSION
# ─────────────────────────────────────────────────────────────────────────────

USE_ARTICLE_EXPANSION = True

# Chỉ lấy một số article đầu làm seed
ARTICLE_EXPANSION_SEEDS = 3

# Số chunk tối đa lấy trong mỗi Điều
MAX_SIBLINGS_PER_ARTICLE = 15


# ─────────────────────────────────────────────────────────────────────────────
# RERANKER
# ─────────────────────────────────────────────────────────────────────────────

RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"


# ═══════════════════════════════════════════════════════════════════════════════
# SPARSE MODEL
# ═══════════════════════════════════════════════════════════════════════════════

try:

    from fastembed import SparseTextEmbedding

    _sparse_model = SparseTextEmbedding(
        model_name="Qdrant/bm25"
    )

    SPARSE_AVAILABLE = True

except ImportError:

    SPARSE_AVAILABLE = False

    log.warning(
        "fastembed không có — chỉ dùng dense search "
        "(không có BM25 leg)"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# DATACLASSES
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class RetrievedChunk:
    """
    Một chunk sau Retrieval.
    """

    chunk_id: str

    # text enriched — thường có metadata/header
    text: str

    # raw text — dùng rerank
    raw_text: str

    source_file: str
    chuong: str
    dieu: str
    khoan: str

    chunk_type: str

    # Qdrant RRF score
    vector_score: float

    # CrossEncoder score
    rerank_score: float = 0.0


@dataclass
class RetrievalResult:
    """
    Output của Retrieval.
    """

    chunks: list[RetrievedChunk]

    query: str

    n_candidates: int
    n_returned: int

    latency_ms: dict = field(
        default_factory=dict
    )

    def to_context_string(
        self,
        separator: str = "\n\n---\n\n"
    ) -> str:

        return separator.join(
            c.text
            for c in self.chunks
        )

    def sources(self) -> list[dict]:

        seen = set()
        result = []

        for chunk in self.chunks:

            key = (
                chunk.source_file,
                chunk.dieu,
            )

            if key in seen:
                continue

            seen.add(key)

            result.append({
                "file": chunk.source_file,
                "chuong": chunk.chuong,
                "dieu": chunk.dieu,
                "khoan": chunk.khoan,
            })

        return result


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _point_to_chunk(
    point
) -> RetrievedChunk:
    """
    Convert Qdrant point → RetrievedChunk.
    """
    payload = point.payload or {}
    return RetrievedChunk(
        chunk_id=str(
            point.id
        ),
        text=payload.get(
            "text",
            ""
        ),
        raw_text=payload.get(
            "raw_text",
            ""
        ),
        source_file=payload.get(
            "source_file",
            ""
        ),
        chuong=payload.get(
            "chuong",
            ""
        ),
        dieu=payload.get(
            "dieu",
            ""
        ),
        khoan=payload.get(
            "khoan",
            ""
        ),
        chunk_type=payload.get(
            "chunk_type",
            "legal"
        ),
        vector_score=0.0,
        rerank_score=0.0,
    )

def _normalize_content(
    text: str
) -> str:
    """
    Normalize nhẹ chỉ dùng cho content dedup.
    """

    text = text.lower()

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


def _dedup_reranked_content(
    chunks: list[RetrievedChunk]
) -> list[RetrievedChunk]:
    """
    Dedup theo raw_text SAU rerank.

    Nếu nhiều chunk có cùng nội dung:
        giữ chunk có rerank_score cao nhất.

    Quan trọng:
        hàm này phải chạy TRƯỚC truncate top_k.
    """

    if not chunks:
        return []

    best_by_text: dict[
        str,
        RetrievedChunk
    ] = {}

    for chunk in chunks:

        normalized = (
            _normalize_content(
                chunk.raw_text
            )
        )

        current = (
            best_by_text.get(
                normalized
            )
        )

        if current is None:

            best_by_text[
                normalized
            ] = chunk

            continue

        if (
            chunk.rerank_score
            > current.rerank_score
        ):

            best_by_text[
                normalized
            ] = chunk

    unique = list(
        best_by_text.values()
    )

    unique.sort(
        key=lambda c:
        c.rerank_score,
        reverse=True
    )

    removed = (
        len(chunks)
        - len(unique)
    )

    if removed:

        log.info(
            f"[RT3-DEDUP] "
            f"{len(chunks)} → "
            f"{len(unique)} unique chunks "
            f"({removed} duplicates removed)"
        )

    return unique


# ═══════════════════════════════════════════════════════════════════════════════
# SPARSE ENCODER
# ═══════════════════════════════════════════════════════════════════════════════

def _encode_sparse(
    text: str
) -> Optional[SparseVector]:
    """
    Encode BM25 sparse vector.
    """

    if not SPARSE_AVAILABLE:
        return None

    try:

        result = list(
            _sparse_model.embed(
                [text]
            )
        )[0]

        return SparseVector(

            indices=(
                result.indices.tolist()
            ),

            values=(
                result.values.tolist()
            ),
        )

    except Exception as exc:

        log.warning(
            f"Sparse encode lỗi: "
            f"{exc}"
        )

        return None


# ═══════════════════════════════════════════════════════════════════════════════
# RT1 — HYBRID SEARCH
# ═══════════════════════════════════════════════════════════════════════════════

def _hybrid_search_single(
    client: QdrantClient,
    dense_vector: list[float],
    sparse_query: str,
    top_k: int,
    qdrant_filter: Optional[Filter] = None,
) -> list[RetrievedChunk]:
    """
    Dense + Sparse BM25
    → RRF Fusion.
    """

    sparse_vector = (
        _encode_sparse(
            sparse_query
        )
    )

    prefetch_legs = []


    # Dense leg
    prefetch_legs.append(

        Prefetch(

            using="dense",

            query=dense_vector,

            limit=top_k * 2,

            filter=qdrant_filter,
        )
    )


    # Sparse leg
    if sparse_vector is not None:

        prefetch_legs.append(

            Prefetch(

                using="sparse",

                query=sparse_vector,

                limit=top_k * 2,

                filter=qdrant_filter,
            )
        )


    try:

        result = client.query_points(

            collection_name=(
                COLLECTION_NAME
            ),

            prefetch=(
                prefetch_legs
            ),

            query=FusionQuery(
                fusion=Fusion.RRF
            ),

            limit=top_k,

            with_payload=True,
        )

        points = result.points

    except Exception as exc:

        log.error(
            f"Qdrant hybrid search lỗi: "
            f"{exc}"
        )

        return []


    chunks = []

    for point in points:

        payload = (
            point.payload or {}
        )

        chunks.append(

            RetrievedChunk(

                chunk_id=str(
                    point.id
                ),

                text=payload.get(
                    "text",
                    ""
                ),

                raw_text=payload.get(
                    "raw_text",
                    ""
                ),

                source_file=payload.get(
                    "source_file",
                    ""
                ),

                chuong=payload.get(
                    "chuong",
                    ""
                ),

                dieu=payload.get(
                    "dieu",
                    ""
                ),
                khoan=payload.get(
                    "khoan",
                    ""
                ),
                chunk_type=payload.get(
                    "chunk_type",
                    "legal"
                ),

                vector_score=(
                    float(point.score)
                    if point.score is not None
                    else 0.0
                ),

                rerank_score=0.0,
            )
        )

    return chunks


# ═══════════════════════════════════════════════════════════════════════════════
# RT2 — MULTI QUERY
# ═══════════════════════════════════════════════════════════════════════════════

def _multi_query_retrieve(
    client: QdrantClient,
    dense_vectors: list[list[float]],
    sub_queries: list[str],
    candidates_k: int,
    qdrant_filter: Optional[Filter] = None,
) -> list[RetrievedChunk]:
    """
    Retrieve từng sub-query.

    Merge theo chunk_id.

    Nếu trùng chunk_id:
        giữ vector_score cao hơn.
    """

    seen: dict[
        str,
        RetrievedChunk
    ] = {}


    for index, sub_query in enumerate(
        sub_queries
    ):

        if (
            index
            < len(dense_vectors)
        ):

            vector = (
                dense_vectors[index]
            )

        else:

            vector = (
                dense_vectors[0]
            )


        results = (
            _hybrid_search_single(

                client=client,

                dense_vector=vector,

                sparse_query=sub_query,

                top_k=candidates_k,

                qdrant_filter=(
                    qdrant_filter
                ),
            )
        )


        for chunk in results:

            existing = (
                seen.get(
                    chunk.chunk_id
                )
            )

            if existing is None:

                seen[
                    chunk.chunk_id
                ] = chunk

            elif (
                chunk.vector_score
                > existing.vector_score
            ):

                seen[
                    chunk.chunk_id
                ] = chunk


        log.debug(
            f"Sub-query [{index + 1}] "
            f"'{sub_query[:50]}' "
            f"→ {len(results)} results"
        )


    merged = sorted(

        seen.values(),

        key=lambda c:
        c.vector_score,

        reverse=True
    )


    log.info(
        f"[RT2] Multi-query: "
        f"{len(sub_queries)} queries "
        f"→ {len(merged)} "
        f"unique candidates"
    )


    return merged


# ═══════════════════════════════════════════════════════════════════════════════
# RT3 — RERANK
# ═══════════════════════════════════════════════════════════════════════════════

class Reranker:

    def __init__(
        self,
        model_name: str = RERANKER_MODEL
    ):

        log.info(
            f"Đang tải re-ranker: "
            f"{model_name}..."
        )

        self.model = CrossEncoder(
            model_name
        )

        log.info(
            "Re-ranker sẵn sàng."
        )


    def rerank(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: Optional[int] = None,
    ) -> list[RetrievedChunk]:
        """
        Score lại candidates bằng CrossEncoder.

        top_k=None:
            trả về toàn bộ candidates
            theo rerank_score giảm dần.

        top_k=N:
            trả top N.
        """

        if not candidates:
            return []


        pairs = [

            (
                query,
                chunk.raw_text
            )

            for chunk
            in candidates
        ]


        scores = (
            self.model.predict(

                pairs,

                batch_size=16,

                show_progress_bar=False
            )
        )


        for (
            chunk,
            score
        ) in zip(
            candidates,
            scores
        ):

            chunk.rerank_score = (
                float(score)
            )


        reranked = sorted(

            candidates,

            key=lambda c:
            c.rerank_score,

            reverse=True
        )


        if top_k is None:

            log.info(
                f"[RT3] Rerank: "
                f"{len(candidates)} "
                f"→ all | "
                f"top score: "
                f"{reranked[0].rerank_score:.4f}"
            )

            return reranked


        log.info(
            f"[RT3] Rerank: "
            f"{len(candidates)} "
            f"→ {top_k} | "
            f"top score: "
            f"{reranked[0].rerank_score:.4f}"
        )


        return reranked[:top_k]


# ═══════════════════════════════════════════════════════════════════════════════
# RT4 — FILTER BUILDER
# ═══════════════════════════════════════════════════════════════════════════════

def build_filter(
    source_file: Optional[str] = None,
    chuong: Optional[str] = None,
    dieu: Optional[str] = None,
    khoan: Optional[str] = None,
    chunk_type: Optional[str] = None,
) -> Optional[Filter]:
    """
    Metadata filter.
    """

    conditions = []


    if source_file:

        conditions.append(

            FieldCondition(

                key="source_file",

                match=MatchValue(
                    value=source_file
                )
            )
        )


    if chuong:

        conditions.append(

            FieldCondition(

                key="chuong",

                match=MatchValue(
                    value=chuong
                )
            )
        )


    if dieu:

        conditions.append(

            FieldCondition(

                key="dieu",

                match=MatchValue(
                    value=dieu
                )
            )
        )

    if khoan:

        conditions.append(

            FieldCondition(

                key="khoan",

                match=MatchValue(
                    value=khoan
                )
            )
        )
    if chunk_type:

        conditions.append(

            FieldCondition(

                key="chunk_type",

                match=MatchValue(
                    value=chunk_type
                )
            )
        )


    if not conditions:
        return None


    return Filter(
        must=conditions
    )


# ═══════════════════════════════════════════════════════════════════════════════
# RT4.5 — SAME ARTICLE EXPANSION
# ═══════════════════════════════════════════════════════════════════════════════

def expand_same_article(
    client: QdrantClient,
    seed_chunks: list[RetrievedChunk],
    max_seed_articles: int = ARTICLE_EXPANSION_SEEDS,
    max_siblings_per_article: int = MAX_SIBLINGS_PER_ARTICLE,
) -> list[RetrievedChunk]:
    """
    Lấy thêm chunk cùng:
        source_file
        +
        dieu

    Ví dụ:

        hit Khoản 3 Điều 31

    → lấy:
        Khoản 1
        Khoản 2
        Khoản 3
        Khoản 4
        ...

    của cùng Điều 31.
    """

    if not seed_chunks:
        return []


    articles = []

    seen_articles = set()


    # Chỉ top chunks làm seed
    for chunk in seed_chunks:

        source_file = (
            chunk.source_file.strip()
        )

        dieu = (
            chunk.dieu.strip()
        )


        if (
            not source_file
            or not dieu
        ):
            continue


        if (
            source_file.lower()
            .startswith(
                "chưa xác định"
            )
        ):
            continue


        if (
            dieu.lower()
            .startswith(
                "chưa xác định"
            )
        ):
            continue


        key = (
            source_file,
            dieu
        )


        if key in seen_articles:
            continue


        seen_articles.add(
            key
        )

        articles.append(
            key
        )


        if (
            len(articles)
            >= max_seed_articles
        ):
            break


    if not articles:
        return []


    siblings: dict[
        str,
        RetrievedChunk
    ] = {}


    for (
        source_file,
        dieu
    ) in articles:


        article_filter = Filter(

            must=[

                FieldCondition(

                    key="source_file",

                    match=MatchValue(
                        value=source_file
                    ),
                ),

                FieldCondition(

                    key="dieu",

                    match=MatchValue(
                        value=dieu
                    ),
                ),
            ]
        )


        try:

            points, _ = (
                client.scroll(

                    collection_name=(
                        COLLECTION_NAME
                    ),

                    scroll_filter=(
                        article_filter
                    ),

                    limit=(
                        max_siblings_per_article
                    ),

                    with_payload=True,

                    with_vectors=False,
                )
            )


        except Exception as exc:

            log.warning(
                f"[RT4-EXPAND] "
                f"Lỗi lấy siblings | "
                f"file='{source_file}' | "
                f"dieu='{dieu}' | "
                f"{exc}"
            )

            continue


        for point in points:

            chunk = (
                _point_to_chunk(
                    point
                )
            )

            siblings[
                chunk.chunk_id
            ] = chunk


        log.info(
            f"[RT4-EXPAND] "
            f"{source_file} | "
            f"{dieu} "
            f"→ {len(points)} "
            f"chunks cùng Điều"
        )


    return list(
        siblings.values()
    )


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN RETRIEVER
# ═══════════════════════════════════════════════════════════════════════════════

class Retriever:

    def __init__(
        self,
        qdrant_client: QdrantClient,
        use_reranker: bool = True,
        reranker_model: str = RERANKER_MODEL,
        candidate_mult: int = CANDIDATE_MULT,
    ):

        self.client = (
            qdrant_client
        )

        self.candidate_mult = (
            candidate_mult
        )

        self.reranker = (

            Reranker(
                reranker_model
            )

            if use_reranker

            else None
        )


        if not use_reranker:

            log.warning(
                "Re-ranker tắt — "
                "chất lượng ranking "
                "có thể thấp hơn"
            )


    def retrieve(
        self,
        pr_result: PreRetrievalResult,
        top_k: int = DEFAULT_TOP_K,
        source_filter: Optional[str] = None,
        chuong_filter: Optional[str] = None,
        dieu_filter: Optional[str] = None,
        khoan_filter: Optional[str] = None,
        type_filter: Optional[str] = None,
    ) -> RetrievalResult:
        """
        Retrieval pipeline hoàn chỉnh.
        """

        timings = {}


        # ─────────────────────────────────────
        # Candidate count
        # ─────────────────────────────────────

        candidates_k = (
            top_k
            * self.candidate_mult
        )


        log.info(
            f"[DEBUG] "
            f"top_k={top_k} | "
            f"candidate_mult="
            f"{self.candidate_mult} | "
            f"candidates_k="
            f"{candidates_k}"
        )


        # ─────────────────────────────────────
        # Metadata filter
        # ─────────────────────────────────────

        qdrant_filter = build_filter(

            source_file=(
                source_filter
            ),

            chuong=(
                chuong_filter
            ),

            dieu=(
                dieu_filter
            ),
            khoan=(
                khoan_filter
            ),
            chunk_type=(
                type_filter
            ),
        )


        if qdrant_filter:

            log.info(
                f"[RT4] Filter | "
                f"source={source_filter} | "
                f"chuong={chuong_filter} | "
                f"dieu={dieu_filter} | "
                f"khoan={khoan_filter} | "
                f"type={type_filter}"
            )


        # ═════════════════════════════════════
        # RT1 + RT2
        # HYBRID SEARCH
        # ═════════════════════════════════════

        t0 = (
            time.perf_counter()
        )


        candidates = (
            _multi_query_retrieve(

                client=(
                    self.client
                ),

                dense_vectors=(
                    pr_result.dense_vectors
                ),

                sub_queries=(
                    pr_result.sub_queries
                ),

                candidates_k=(
                    candidates_k
                ),

                qdrant_filter=(
                    qdrant_filter
                ),
            )
        )


        timings[
            "search_ms"
        ] = round(

            (
                time.perf_counter()
                - t0
            )

            * 1000
        )


        log.info(
            f"[RT1+RT2] "
            f"Hybrid search done: "
            f"{len(candidates)} candidates "
            f"({timings['search_ms']}ms)"
        )


        n_candidates = (
            len(candidates)
        )


        # ═════════════════════════════════════
        # RT3 INITIAL RERANK
        # ═════════════════════════════════════

        t0 = (
            time.perf_counter()
        )


        if (
            self.reranker
            and candidates
        ):

            initial_chunks = (
                self.reranker.rerank(

                    query=(
                        pr_result.normalized
                    ),

                    candidates=(
                        candidates
                    ),

                    # Initial top-k
                    # chỉ dùng làm seeds
                    top_k=top_k,
                )
            )

        else:

            initial_chunks = (
                candidates[:top_k]
            )


        timings[
            "rerank_ms"
        ] = round(

            (
                time.perf_counter()
                - t0
            )

            * 1000
        )


        # Defaults
        timings[
            "article_expand_ms"
        ] = 0

        timings[
            "rerank_expanded_ms"
        ] = 0

        timings[
            "expanded_dedup_ms"
        ] = 0


        final_chunks = (
            initial_chunks
        )


        # ═════════════════════════════════════
        # RT4.5 ARTICLE EXPANSION
        # ═════════════════════════════════════

        if (
            USE_ARTICLE_EXPANSION
            and initial_chunks
        ):

            t0 = (
                time.perf_counter()
            )


            siblings = (
                expand_same_article(

                    client=(
                        self.client
                    ),

                    seed_chunks=(
                        initial_chunks
                    ),

                    max_seed_articles=(
                        ARTICLE_EXPANSION_SEEDS
                    ),

                    max_siblings_per_article=(
                        MAX_SIBLINGS_PER_ARTICLE
                    ),
                )
            )


            timings[
                "article_expand_ms"
            ] = round(

                (
                    time.perf_counter()
                    - t0
                )

                * 1000
            )


            # ─────────────────────────────
            # Merge initial + siblings
            # ─────────────────────────────

            expanded_by_id: dict[
                str,
                RetrievedChunk
            ] = {}


            for chunk in initial_chunks:

                expanded_by_id[
                    chunk.chunk_id
                ] = chunk


            for chunk in siblings:

                if (
                    chunk.chunk_id
                    not in expanded_by_id
                ):

                    expanded_by_id[
                        chunk.chunk_id
                    ] = chunk


            expanded_candidates = list(
                expanded_by_id.values()
            )


            n_added = (

                len(
                    expanded_candidates
                )

                -

                len(
                    initial_chunks
                )
            )


            log.info(
                f"[RT4-EXPAND] "
                f"{len(initial_chunks)} "
                f"seed chunks + "
                f"{n_added} sibling chunks "
                f"→ "
                f"{len(expanded_candidates)} "
                f"candidates"
            )


            # ═════════════════════════════
            # RERANK EXPANDED POOL
            # ═════════════════════════════

            if (
                self.reranker
                and expanded_candidates
                and n_added > 0
            ):

                t0 = (
                    time.perf_counter()
                )


                # QUAN TRỌNG:
                # KHÔNG truncate ở đây.
                #
                # Rerank ALL expanded candidates.
                reranked_expanded = (
                    self.reranker.rerank(

                        query=(
                            pr_result.normalized
                        ),

                        candidates=(
                            expanded_candidates
                        ),

                        top_k=None,
                    )
                )


                timings[
                    "rerank_expanded_ms"
                ] = round(

                    (
                        time.perf_counter()
                        - t0
                    )

                    * 1000
                )


                # ═════════════════════════
                # DEDUP BEFORE TOP-K
                # ═════════════════════════

                t0 = (
                    time.perf_counter()
                )


                unique_expanded = (
                    _dedup_reranked_content(
                        reranked_expanded
                    )
                )


                timings[
                    "expanded_dedup_ms"
                ] = round(

                    (
                        time.perf_counter()
                        - t0
                    )

                    * 1000
                )


                # SAU CÙNG mới top-k
                final_chunks = (
                    unique_expanded[
                        :top_k
                    ]
                )


                log.info(
                    f"[RT4-EXPAND] "
                    f"Final after "
                    f"rerank + dedup: "
                    f"{len(unique_expanded)} "
                    f"unique "
                    f"→ {len(final_chunks)} "
                    f"final"
                )


            else:

                final_chunks = (
                    initial_chunks
                )


        # ═════════════════════════════════════
        # NO EXPANSION FALLBACK
        # ═════════════════════════════════════

        else:

            # Nếu không article expansion,
            # vẫn dedup initial result.
            final_chunks = (
                _dedup_reranked_content(
                    initial_chunks
                )
            )[:top_k]


        # ═════════════════════════════════════
        # FINAL LOGGING
        # ═════════════════════════════════════

        total_ms = sum(
            timings.values()
        )


        log.info(
            f"Retrieval done | "
            f"{n_candidates} "
            f"→ {len(final_chunks)} chunks | "
            f"total={total_ms}ms "
            f"(search="
            f"{timings.get('search_ms', 0)}ms, "
            f"rerank="
            f"{timings.get('rerank_ms', 0)}ms, "
            f"article_expand="
            f"{timings.get('article_expand_ms', 0)}ms, "
            f"rerank_expanded="
            f"{timings.get('rerank_expanded_ms', 0)}ms, "
            f"expanded_dedup="
            f"{timings.get('expanded_dedup_ms', 0)}ms)"
        )


        return RetrievalResult(

            chunks=(
                final_chunks
            ),

            query=(
                pr_result.original_query
            ),

            n_candidates=(
                n_candidates
            ),

            n_returned=(
                len(final_chunks)
            ),

            latency_ms=(
                timings
            ),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# DEBUG
# ═══════════════════════════════════════════════════════════════════════════════

def print_retrieval_result(
    result: RetrievalResult
):

    print(
        "\n"
        + "=" * 70
    )

    print(
        f"Query   : "
        f"{result.query}"
    )

    print(
        f"Results : "
        f"{result.n_returned}/"
        f"{result.n_candidates}"
    )

    print(
        "Latency : "
        f"search="
        f"{result.latency_ms.get('search_ms', 0)}ms | "
        f"rerank="
        f"{result.latency_ms.get('rerank_ms', 0)}ms | "
        f"expand="
        f"{result.latency_ms.get('article_expand_ms', 0)}ms | "
        f"rerank2="
        f"{result.latency_ms.get('rerank_expanded_ms', 0)}ms | "
        f"dedup="
        f"{result.latency_ms.get('expanded_dedup_ms', 0)}ms"
    )

    print(
        "=" * 70
    )


    for (
        index,
        chunk
    ) in enumerate(
        result.chunks,
        1
    ):

        print(
            f"\n[{index}] "
            f"{chunk.dieu} | "
            f"{chunk.source_file}"
        )

        print(
            f"vector_score="
            f"{chunk.vector_score:.4f} | "
            f"rerank_score="
            f"{chunk.rerank_score:.4f}"
        )

        print(
            chunk.raw_text[
                :300
            ]
        )

        print(
            "..."
        )


    print(
        "\nSources:"
    )

    print(
        result.sources()
    )


# ═══════════════════════════════════════════════════════════════════════════════
# QUICK TEST
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":

    logging.basicConfig(

        level=logging.INFO,

        format=(
            "%(asctime)s "
            "[%(levelname)s] "
            "%(message)s"
        ),
    )


    print(
        "retrieval.py loaded OK"
    )