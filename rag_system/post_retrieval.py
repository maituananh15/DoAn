"""
post_retrieval.py — Tầng 3: Post-retrieval cho RAG BHXH
═══════════════════════════════════════════════════════

Nhận chunks từ Retriever → lọc + xử lý → context sạch cho LLM

Gồm:

[PR1] Relevance Filtering
      · Loại chunk dưới ngưỡng score
      · Kết hợp rerank_score + vector_score

[Dedup] Content Deduplication
      · Loại chunk có nội dung trùng hoàn toàn
      · Giữ chunk có relevance score cao nhất

[CC] Constraint Consistency Check
     · Phát hiện chunk có điều kiện đảo ngược so với query
     · Ví dụ:
         query: đủ thời gian đóng nhưng chưa đủ tuổi
         chunk: đủ tuổi nhưng chưa đủ thời gian đóng
     · Chỉ penalty score, không loại cứng

[PR3] MMR Diversity
      · Chọn chunk vừa liên quan vừa đa dạng

[PR2] Contextual Compression
      · Optional
      · Dùng LLM trích phần trực tiếp liên quan

[PR4] Context Assembly
      · Ghép context có cấu trúc
      · Giữ thứ tự relevance từ MMR

Luồng:

RetrievalResult.chunks
    → PR1 relevance filter
    → Dedup
    → CC constraint consistency
    → PR3 MMR
    → PR2 compression optional
    → PR4 assemble context
    → PostRetrievalResult
"""

import re
import logging
import time
import math
import unicodedata

from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger(__name__)

# Import từ tầng Retrieval
from retrieval import RetrievedChunk, RetrievalResult


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

# PR1
RERANK_SCORE_THRESHOLD = -3.0
VECTOR_SCORE_THRESHOLD = 0.30

# PR2
COMPRESSION_MAX_TOKENS = 180
LLM_TEMPERATURE = 0.1

# PR3
MMR_LAMBDA = 0.80

# PR4
CHUNK_SEPARATOR = "\n\n" + "─" * 50 + "\n\n"

CC_PENALTY = 2.0

# Scope consistency
SCOPE_PENALTY = 3.5 
HISTORICAL_PENALTY = 3.0
# ═══════════════════════════════════════════════════════════════════════════════
# PROMPT — CONTEXTUAL COMPRESSION
# ═══════════════════════════════════════════════════════════════════════════════

COMPRESSION_PROMPT = """\
Bạn là trợ lý pháp lý BHXH. Cho đoạn văn bản pháp luật và câu hỏi sau,
hãy trích xuất CHÍNH XÁC những câu/mệnh đề trong đoạn văn trực tiếp trả lời câu hỏi.

Yêu cầu:
- Chỉ giữ lại câu văn NGUYÊN GỐC từ đoạn văn, không paraphrase.
- Bỏ các câu không liên quan đến câu hỏi.
- Giữ nguyên số Điều, Khoản, tỷ lệ phần trăm nếu có.
- Không bỏ mất điều kiện bắt buộc.
- Nếu toàn bộ đoạn đều liên quan, trả về nguyên văn.
- Nếu không có câu nào liên quan, trả về: [KHÔNG LIÊN QUAN]

Câu hỏi:
{query}

Đoạn văn:
{chunk_text}

Phần liên quan:"""


# ═══════════════════════════════════════════════════════════════════════════════
# OUTPUT DATACLASS
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class ProcessedChunk:
    """
    Chunk sau khi đã qua Post-retrieval.
    """
    original: RetrievedChunk
    final_text: str
    is_compressed: bool = False
    is_filtered: bool = False
    mmr_score: float = 0.0


@dataclass
class PostRetrievalResult:
    """
    Output cuối cùng của tầng Post-retrieval.
    """
    chunks: list[ProcessedChunk]
    query: str
    context_string: str
    n_input: int
    n_filtered: int
    n_output: int
    token_estimate: int
    latency_ms: dict = field(default_factory=dict)

    def sources(self) -> list[dict]:
        """
        Danh sách nguồn duy nhất để citation / debug.
        """
        seen = set()
        result = []
        for pc in self.chunks:
            key = (
                pc.original.source_file,
                pc.original.dieu,
            )
            if key in seen:
                continue
            seen.add(key)
            result.append({
                "file": pc.original.source_file,
                "chuong": pc.original.chuong,
                "dieu": pc.original.dieu,
            })
        return result


# ═══════════════════════════════════════════════════════════════════════════════
# PR1 — RELEVANCE FILTER
# ═══════════════════════════════════════════════════════════════════════════════

def relevance_filter(
    chunks: list[RetrievedChunk],
    rerank_threshold: float = RERANK_SCORE_THRESHOLD,
    vector_threshold: float = VECTOR_SCORE_THRESHOLD,
) -> tuple[list[RetrievedChunk], list[RetrievedChunk]]:
    """
    Lọc chunk có relevance score quá thấp.
    Nếu đã rerank:
        dùng rerank_score
    Nếu chưa rerank:
        dùng vector_score
    Luôn giữ ít nhất 1 chunk để tránh context rỗng.
    """
    kept = []
    rejected = []
    for chunk in chunks:
        if chunk.rerank_score != 0.0:
            passes = (
                chunk.rerank_score
                >= rerank_threshold
            )
        else:
            passes = (
                chunk.vector_score
                >= vector_threshold
            )
        if passes:
            kept.append(chunk)
        else:
            rejected.append(chunk)
    # Fallback
    if not kept and chunks:
        best = max(
            chunks,
            key=lambda c:
            c.rerank_score
            if c.rerank_score != 0
            else c.vector_score
        )
        kept = [best]
        rejected = [
            c
            for c in chunks
            if c.chunk_id != best.chunk_id
        ]
        log.warning(
            "[PR1] Không chunk nào qua threshold "
            "→ giữ chunk tốt nhất"
        )
    log.info(
        f"[PR1] Filter: "
        f"{len(chunks)} → "
        f"{len(kept)} kept, "
        f"{len(rejected)} rejected"
    )
    return kept, rejected

# ═══════════════════════════════════════════════════════════════════════════════
# CONTENT DEDUP
# ═══════════════════════════════════════════════════════════════════════════════

def _chunk_score(
    chunk: RetrievedChunk
) -> float:
    if chunk.rerank_score != 0.0:
        return chunk.rerank_score
    return chunk.vector_score

def _normalize_text_for_dedup(
    text: str
) -> str:
    text = text.lower()
    text = re.sub(
        r"\s+",
        " ",
        text
    )
    return text.strip()

def _deduplicate_chunks(
    chunks: list[RetrievedChunk]
) -> list[RetrievedChunk]:

    """
    Loại chunk có raw_text giống nhau.

    Nếu nhiều chunk cùng nội dung:
    → giữ chunk có relevance score cao nhất.
    """

    best_by_text: dict[
        str,
        RetrievedChunk
    ] = {}

    for chunk in chunks:

        normalized = (
            _normalize_text_for_dedup(
                chunk.raw_text
            )
        )

        current = (
            best_by_text.get(
                normalized
            )
        )

        if (
            current is None
            or _chunk_score(chunk)
            > _chunk_score(current)
        ):

            best_by_text[
                normalized
            ] = chunk

    unique = list(
        best_by_text.values()
    )

    # Giữ relevance order
    unique.sort(
        key=_chunk_score,
        reverse=True
    )

    n_removed = (
        len(chunks)
        - len(unique)
    )

    if n_removed:

        log.info(
            f"[Dedup] Loại "
            f"{n_removed} chunk "
            f"trùng nội dung "
            f"({len(chunks)} "
            f"→ {len(unique)})"
        )

    return unique


# ═══════════════════════════════════════════════════════════════════════════════
# CC — CONSTRAINT CONSISTENCY CHECK
# ═══════════════════════════════════════════════════════════════════════════════

def _normalize_constraint_text(
    text: str
) -> str:

    """
    Normalize nhẹ để regex ổn định hơn.

    Không thay đổi semantics.
    """

    text = text.lower()

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


def _extract_constraints(text: str) -> dict[str, str]:
    """
    Trích trạng thái các dimension từ từng mệnh đề cục bộ,
    tránh để marker của điều kiện này ảnh hưởng điều kiện khác.

    Ví dụ:
    "đã đóng BHXH đủ hai mươi năm nhưng chưa đủ tuổi nghỉ hưu"

    ->
    {
        "contribution_time": "positive",
        "age": "negative"
    }
    """

    text = text.lower()
    text = re.sub(r"\s+", " ", text).strip()

    constraints: dict[str, str] = {}

    # Tách các mệnh đề theo liên từ / dấu câu.
    # Giữ mỗi điều kiện trong phạm vi cục bộ.
    clauses = re.split(
        r"\s+(?:nhưng|tuy nhiên|trong khi|còn)\s+|[.;]",
        text
    )

    for clause in clauses:
        clause = clause.strip()

        if not clause:
            continue

        # ─────────────────────────────────────────
        # AGE
        # ─────────────────────────────────────────

        if re.search(
            r"\b(?:chưa|không)\s+đủ\s+(?:điều\s+kiện\s+về\s+)?tuổi\b",
            clause
        ):
            constraints["age"] = "negative"

        elif re.search(
            r"\b(?:đã\s+)?đủ\s+(?:điều\s+kiện\s+về\s+)?tuổi\b",
            clause
        ):
            constraints["age"] = "positive"

        elif re.search(
            r"\bchưa\s+(?:đến|đạt)\s+.*?tuổi\b",
            clause
        ):
            constraints["age"] = "negative"


        # ─────────────────────────────────────────
        # CONTRIBUTION TIME
        # ─────────────────────────────────────────

        # Clause phải thực sự nói về đóng BHXH/thời gian đóng.
        talks_about_contribution = bool(
            re.search(
                r"(?:đóng\s+(?:bảo\s+hiểm\s+xã\s+hội|bhxh)"
                r"|thời\s+gian\s+đóng"
                r"|năm\s+đóng\s+(?:bảo\s+hiểm\s+xã\s+hội|bhxh)"
                r"|tháng\s+đóng\s+(?:bảo\s+hiểm\s+xã\s+hội|bhxh))",
                clause
            )
        )

        if talks_about_contribution:

            # Negative check trước
            if (
                re.search(
                    r"(?:thời\s+gian\s+đóng"
                    r"|đóng\s+(?:bảo\s+hiểm\s+xã\s+hội|bhxh))"
                    r".{0,30}?"
                    r"(?:chưa|không)\s+đủ\b",
                    clause
                )
                or re.search(
                    r"\b(?:chưa|không)\s+đủ\b"
                    r".{0,30}?"
                    r"(?:năm|tháng)"
                    r".{0,30}?"
                    r"đóng",
                    clause
                )
            ):
                constraints["contribution_time"] = "negative"

            # Positive
            elif (
                re.search(
                    r"\b(?:đã\s+)?đóng\s+"
                    r"(?:bảo\s+hiểm\s+xã\s+hội|bhxh)"
                    r".{0,30}?"
                    r"\bđủ\b",
                    clause
                )
                or re.search(
                    r"\b(?:đủ|từ\s+đủ)\b"
                    r".{0,30}?"
                    r"(?:năm|tháng)"
                    r".{0,30}?"
                    r"đóng",
                    clause
                )
                or re.search(
                    r"\bcó\s+"
                    r"(?:\d+|[a-zà-ỹ\s]+?)\s+"
                    r"(?:năm|tháng)\s+"
                    r"đóng\s+"
                    r"(?:bảo\s+hiểm\s+xã\s+hội|bhxh)",
                    clause
                )
            ):
                constraints["contribution_time"] = "positive"


        # ─────────────────────────────────────────
        # PARTICIPATION
        # ─────────────────────────────────────────

        if re.search(
            r"\b(?:chưa|không)\s+(?:tham\s+gia|đóng)\s+"
            r"(?:bảo\s+hiểm\s+xã\s+hội|bhxh)\b",
            clause
        ):
            constraints["participation"] = "negative"

        elif re.search(
            r"\b(?:đang|đã)\s+(?:tham\s+gia|đóng)\s+"
            r"(?:bảo\s+hiểm\s+xã\s+hội|bhxh)\b",
            clause
        ):
            constraints["participation"] = "positive"


        # ─────────────────────────────────────────
        # WORK CAPACITY REDUCTION
        # ─────────────────────────────────────────

        if re.search(
            r"\b(?:không|chưa)\s+bị\s+suy\s+giảm\s+"
            r"khả\s+năng\s+lao\s+động\b",
            clause
        ):
            constraints["work_capacity_reduction"] = "negative"

        elif re.search(
            r"\bbị\s+suy\s+giảm\s+khả\s+năng\s+lao\s+động\b",
            clause
        ):
            constraints["work_capacity_reduction"] = "positive"

    return constraints

def _extract_scope_state(text: str) -> dict:
    text = (text or "").lower()

    scopes = {}

    # Nghề nặng nhọc / độc hại
    if re.search(
        r"(không|không\s+thuộc|không\s+làm).*"
        r"(nặng\s+nhọc|độc\s+hại|nguy\s+hiểm)",
        text,
    ):
        scopes["hazardous_work"] = "negative"

    elif re.search(
        r"(nặng\s+nhọc|độc\s+hại|nguy\s+hiểm|"
        r"khai\s+thác\s+than\s+trong\s+hầm\s+lò)",
        text,
    ):
        scopes["hazardous_work"] = "positive"

    # Quân đội / công an
    if re.search(
        r"(quân\s+nhân|công\s+an\s+nhân\s+dân|"
        r"lực\s+lượng\s+vũ\s+trang)",
        text,
    ):
        scopes["armed_forces"] = "positive"

    # Phụ cấp khu vực
    if re.search(
        r"(phụ\s+cấp\s+khu\s+vực|hệ\s+số\s+0[,.]7)",
        text,
    ):
        scopes["regional_allowance"] = "positive"

    return scopes


def constraint_consistency_check(
    query: str,
    chunks: list[RetrievedChunk],
    penalty: float = CC_PENALTY,
) -> list[RetrievedChunk]:

    query_constraints = _extract_constraints(query)

    if not query_constraints:
        log.debug("[CC] Query không có constraint rõ ràng → bỏ qua")
        return chunks

    log.info(f"[CC] Query constraints: {query_constraints}")

    kept_chunks = []
    n_penalized = 0
    n_rejected = 0

    for chunk in chunks:

        chunk_constraints = _extract_constraints(chunk.raw_text)

        flipped = []

        for dimension, query_direction in query_constraints.items():

            chunk_direction = chunk_constraints.get(dimension)

            if chunk_direction is None:
                continue

            if chunk_direction != query_direction:
                flipped.append(dimension)

        # --------------------------------------------------
        # Full scenario inversion
        # --------------------------------------------------
        if len(flipped) >= 2:

            n_rejected += 1

            log.info(
                f"[CC] Reject | "
                f"source='{chunk.source_file}' | "
                f"dieu='{chunk.dieu}' | "
                f"chunk_constraints={chunk_constraints} | "
                f"contradictions={flipped}"
            )

            continue

        # --------------------------------------------------
        # Chỉ lệch 1 điều kiện → penalty nhẹ
        # --------------------------------------------------
        if len(flipped) == 1:

            old_score = chunk.rerank_score

            if chunk.rerank_score != 0.0:
                chunk.rerank_score -= penalty

            n_penalized += 1

            log.info(
                f"[CC] Penalty | "
                f"source='{chunk.source_file}' | "
                f"contradictions={flipped} | "
                f"{old_score:.3f} → "
                f"{chunk.rerank_score:.3f}"
            )

        kept_chunks.append(chunk)

    log.info(
        f"[CC] Result: "
        f"{len(chunks)} → {len(kept_chunks)} kept | "
        f"{n_penalized} penalized | "
        f"{n_rejected} rejected"
    )

    kept_chunks.sort(
        key=_chunk_score,
        reverse=True
    )

    return kept_chunks

# ═══════════════════════════════════════════════════════════════════════════════
# SCOPE CONSISTENCY CHECK
# ═══════════════════════════════════════════════════════════════════════════════

# Mỗi scope gồm:
# - chunk_patterns: dấu hiệu cho thấy chunk chỉ áp dụng cho trường hợp đặc thù
# - query_patterns: dấu hiệu người dùng thực sự đang hỏi trường hợp đó
SCOPE_RULES = {
    # Quy định chuyển tiếp / lịch sử trước năm 2003
    "historical_pre_2003": {
        "chunk_patterns": [
            r"trước\s+ngày\s+0?1\s+tháng\s+0?1\s+năm\s+2003",
            r"trước\s+0?1[/-]0?1[/-]2003",
            r"trước\s+năm\s+2003",
        ],
        "query_patterns": [
            r"trước\s+ngày\s+0?1\s+tháng\s+0?1\s+năm\s+2003",
            r"trước\s+0?1[/-]0?1[/-]2003",
            r"trước\s+năm\s+2003",
            r"\bnăm\s+200[0-3]\b",
        ],
    },

    # Người đã nghỉ việc rồi chờ đủ tuổi
    "waiting_retirement_age": {
        "chunk_patterns": [
            r"nghỉ\s+việc\s+chờ\s+đủ",
            r"chờ\s+đủ\s+điều\s+kiện\s+(?:về\s+)?tuổi",
            r"quyết\s+định\s+nghỉ\s+việc\s+chờ",
        ],
        "query_patterns": [
            r"nghỉ\s+việc\s+chờ\s+đủ",
            r"chờ\s+đủ\s+tuổi",
            r"đã\s+nghỉ\s+việc.*chờ",
        ],
    },

    # Nghề/công việc nặng nhọc, độc hại, nguy hiểm
    "hazardous_work": {
        "chunk_patterns": [
            r"nặng\s+nhọc",
            r"độc\s+hại",
            r"đặc\s+biệt\s+nặng\s+nhọc",
            r"nguy\s+hiểm",
        ],
        "query_patterns": [
            r"nặng\s+nhọc",
            r"độc\s+hại",
            r"nguy\s+hiểm",
            r"nghề\s+đặc\s+biệt",
            r"công\s+việc\s+đặc\s+biệt",
        ],
    },

    # Khu vực đặc biệt / phụ cấp khu vực
    "regional_allowance": {
        "chunk_patterns": [
            r"phụ\s+cấp\s+khu\s+vực",
            r"hệ\s+số\s+0[,.]7",
            r"khu\s+vực\s+hệ\s+số\s+0[,.]7",
        ],
        "query_patterns": [
            r"phụ\s+cấp\s+khu\s+vực",
            r"hệ\s+số\s+0[,.]7",
            r"khu\s+vực\s+0[,.]7",
            r"vùng\s+đặc\s+biệt",
        ],
    },

    # Quân đội / công an / lực lượng vũ trang
    "armed_forces": {
        "chunk_patterns": [
            r"\bquân\s+nhân\b",
            r"\bcông\s+an\s+nhân\s+dân\b",
            r"\blực\s+lượng\s+vũ\s+trang\b",
            r"\bngười\s+làm\s+công\s+tác\s+cơ\s+yếu\b",

            r"\bBQP\b",
            r"\bBCA\b",
            r"33/2016/NĐ-CP",
            r"Nghị\s+định\s+(?:số\s+)?33/2016",
            r"Bộ\s+Quốc\s+phòng",
            r"Bộ\s+Công\s+an",

            # filename thực tế
            r"\bCA\b",
            r"QĐ[oôộ]i",
            r"Quân\s*đội",
            r"Công\s*an",
        ],

        "query_patterns": [
            r"\bquân\s+nhân\b",
            r"\bcông\s+an\b",
            r"\blực\s+lượng\s+vũ\s+trang\b",
            r"\bcơ\s+yếu\b",
            r"\bquân\s+đội\b",
            r"Bộ\s+Quốc\s+phòng",
            r"Bộ\s+Công\s+an",
        ],
    },

    # Nghỉ hưu trước tuổi / suy giảm KNLĐ
    "early_retirement": {
        "chunk_patterns": [
            r"nghỉ\s+hưu\s+trước\s+tuổi",
            r"nghỉ\s+hưu\s+ở\s+tuổi\s+thấp\s+hơn",
            r"suy\s+giảm\s+khả\s+năng\s+lao\s+động",
        ],
        "query_patterns": [
            r"nghỉ\s+hưu\s+trước\s+tuổi",
            r"về\s+hưu\s+trước\s+tuổi",
            r"suy\s+giảm\s+khả\s+năng\s+lao\s+động",
            r"mất\s+khả\s+năng\s+lao\s+động",
        ],
    },
}


def _matches_any_scope_pattern(
    text: str,
    patterns: list[str],
) -> bool:
    """True nếu text match ít nhất một regex scope."""
    text = (text or "").lower()

    return any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE | re.UNICODE,
        )
        for pattern in patterns
    )


def _chunk_scope_heading(chunk: RetrievedChunk) -> str:
    """Use document and section headings, never the clause or body."""
    article = (chunk.dieu or "").strip()
    if not article:
        article = next(
            (
                line.strip()
                for line in (chunk.raw_text or "").splitlines()
                if line.strip() and not line.strip().startswith("[BẢNG]")
            ),
            "",
        )[:200]

    return " ".join([chunk.source_file or "", chunk.chuong or "", article])


def _strip_scope_accents(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(char)
    ).replace("đ", "d").replace("Đ", "D")


def _chunk_special_scopes(chunk: RetrievedChunk) -> list[str]:
    heading = _chunk_scope_heading(chunk)
    # Only filenames get accent folding; section headings retain distinctions.
    filename = re.sub(r"[-_.]", " ", _strip_scope_accents(chunk.source_file or ""))

    return [
        scope_name
        for scope_name, rule in SCOPE_RULES.items()
        if _matches_any_scope_pattern(heading, rule["chunk_patterns"])
        or _matches_any_scope_pattern(
            filename,
            [_strip_scope_accents(pattern) for pattern in rule["chunk_patterns"]],
        )
    ]


def _unasked_scopes(query: str, chunk: RetrievedChunk) -> list[str]:
    return [
        scope_name
        for scope_name in _chunk_special_scopes(chunk)
        if not _matches_any_scope_pattern(query, SCOPE_RULES[scope_name]["query_patterns"])
    ]


def scope_consistency_check(
    query: str,
    chunks: list[RetrievedChunk],
    penalty: float = SCOPE_PENALTY,
) -> list[RetrievedChunk]:

    if not chunks:
        return []

    query_scopes = _extract_scope_state(query)

    kept_chunks = []
    generic_chunks = []
    special_chunks = []

    n_penalized = 0

    for chunk in chunks:

        # ==================================================
        # 1. XỬ LÝ NEGATIVE SCOPE TRƯỚC
        # ==================================================

        chunk_scopes = _extract_scope_state(
            chunk.raw_text
        )

        negative_mismatch = []

        for scope_name, chunk_state in chunk_scopes.items():

            query_state = query_scopes.get(
                scope_name
            )

            if (
                query_state == "negative"
                and chunk_state == "positive"
            ):
                negative_mismatch.append(
                    scope_name
                )

        if negative_mismatch:

            old_score = chunk.rerank_score

            chunk.rerank_score -= penalty

            n_penalized += 1

            log.info(
                f"[SCOPE] Negative penalty | "
                f"source='{chunk.source_file}' | "
                f"dieu='{chunk.dieu}' | "
                f"scope={negative_mismatch} | "
                f"{old_score:.3f} → "
                f"{chunk.rerank_score:.3f}"
            )


        # ==================================================
        # 2. SCOPE_RULES: classify by heading
        # ==================================================

        mismatched_scopes = _unasked_scopes(query, chunk)

        if mismatched_scopes:

            old_score = chunk.rerank_score

            chunk.rerank_score -= penalty

            n_penalized += 1

            special_chunks.append(chunk)

            log.info(
                f"[SCOPE] Penalty | "
                f"source='{chunk.source_file}' | "
                f"dieu='{chunk.dieu}' | "
                f"scope={mismatched_scopes} | "
                f"{old_score:.3f} → "
                f"{chunk.rerank_score:.3f}"
            )

        else:
            generic_chunks.append(chunk)

    MIN_GENERIC_CHUNKS = 3

    if len(generic_chunks) >= MIN_GENERIC_CHUNKS:

        kept_chunks = generic_chunks

        if special_chunks:
            log.info(
                f"[SCOPE] Drop "
                f"{len(special_chunks)} special-scope chunks | "
                f"{len(generic_chunks)} generic chunks available"
            )

    else:

        # Không đủ tài liệu chung
        # → giữ special làm fallback
        kept_chunks = (
            generic_chunks
            + special_chunks
        )
    kept_chunks.sort(
        key=_chunk_score,
        reverse=True,
    )

    log.info(
        f"[SCOPE] Result: "
        f"{len(chunks)} → "
        f"{len(kept_chunks)} kept | "
        f"{n_penalized} penalized"
    )

    return kept_chunks


def relative_relevance_filter(
    chunks: list[RetrievedChunk],
    max_score_gap: float = 2.5,
) -> list[RetrievedChunk]:
    """
    Chỉ giữ các chunk có rerank_score không thấp hơn top chunk quá max_score_gap.

    Mục tiêu:
    - tránh MMR chọn chunk lệch chủ đề chỉ vì diversity
    - vẫn giữ nhiều chunk nếu đều đủ liên quan
    """

    if not chunks:
        return []

    reranked = [
        c for c in chunks
        if c.rerank_score != 0.0
    ]

    if not reranked:
        return chunks

    top_score = max(
        c.rerank_score
        for c in reranked
    )

    kept = []
    removed = []

    for chunk in chunks:
        if chunk.rerank_score == 0.0:
            kept.append(chunk)
            continue

        gap = top_score - chunk.rerank_score

        if gap <= max_score_gap:
            kept.append(chunk)
        else:
            removed.append(chunk)

    if removed:
        log.info(
            f"[REL-GATE] top={top_score:.3f} | "
            f"gap<={max_score_gap:.2f} | "
            f"{len(chunks)} → {len(kept)} kept"
        )

    # fallback: không để rỗng
    if not kept:
        min_keep = min(3, len(chunks))

        if len(kept) < min_keep:

            ranked = sorted(
                chunks,
                key=_chunk_score,
                reverse=True
            )

            kept_ids = {
                chunk.chunk_id
                for chunk in kept
            }

            for chunk in ranked:

                if chunk.chunk_id in kept_ids:
                    continue

                kept.append(chunk)
                kept_ids.add(chunk.chunk_id)

                if len(kept) >= min_keep:
                    break

            kept.sort(
                key=_chunk_score,
                reverse=True
            )

            log.info(
                f"[REL-GATE] ensure min_keep="
                f"{min_keep}"
            )
    return kept
def _detect_topic(text: str) -> str | None:
    text = text.lower()

    topic_keywords = {
        "tai_nan_lao_dong": [
            "tai nạn lao động",
            "tai nạn trên đường",
            "tai nạn trên tuyến đường",
        ],
        "huu_tri": [
            "lương hưu",
            "hưu trí",
            "nghỉ hưu",
        ],
        "thai_san": [
            "thai sản",
            "sinh con",
            "nghỉ sinh",
        ],
        "om_dau": [
            "ốm đau",
            "nghỉ ốm",
        ],
        "bhxh_mot_lan": [
            "bảo hiểm xã hội một lần",
            "bhxh một lần",
        ],
    }

    scores = {}

    for topic, keywords in topic_keywords.items():
        score = sum(
            1
            for kw in keywords
            if kw in text
        )

        if score:
            scores[topic] = score

    if not scores:
        return None

    return max(scores, key=scores.get)

def topic_consistency_check(
    query: str,
    chunks: list[RetrievedChunk],
    penalty: float = 3.0,
) -> list[RetrievedChunk]:

    query_topic = _detect_topic(query)

    if query_topic is None:
        return chunks

    log.info(
        f"[TOPIC] Query topic: {query_topic}"
    )

    for chunk in chunks:

        chunk_topic = _detect_topic(
            chunk.raw_text
        )

        if chunk_topic is None:
            continue

        if chunk_topic != query_topic:

            old_score = chunk.rerank_score

            chunk.rerank_score -= penalty

            log.info(
                f"[TOPIC] Penalty | "
                f"{chunk.source_file} | "
                f"{chunk_topic} != {query_topic} | "
                f"{old_score:.3f} → "
                f"{chunk.rerank_score:.3f}"
            )

    chunks.sort(
        key=_chunk_score,
        reverse=True
    )

    return chunks

HISTORICAL_QUERY_PATTERN = re.compile(
    r"\b(19|20)\d{2}\b|"
    r"trước năm|"
    r"trước ngày|"
    r"thời điểm đó|"
    r"trước đây|"
    r"năm đó|"
    r"giai đoạn",
    re.IGNORECASE
)
HISTORICAL_CHUNK_PATTERNS = [
    r"trước ngày\s+\d",
    r"trước thời điểm",
    r"đến trước ngày",
    r"từ ngày .* đến ngày",
    r"đã nghỉ việc trước",
    r"trước năm\s+\d{4}",
    r"giai đoạn từ",
    r"quy định chuyển tiếp",
]
def historical_scope_check(
    query: str,
    chunks: list[RetrievedChunk],
    penalty: float = HISTORICAL_PENALTY,
) -> list[RetrievedChunk]:

    if not chunks:
        return chunks

    # Người dùng đang hỏi rõ một thời điểm lịch sử
    if HISTORICAL_QUERY_PATTERN.search(query):
        return chunks

    penalized = 0

    for chunk in chunks:

        chunk_text = " ".join([
            chunk.source_file or "",
            chunk.dieu or "",
            chunk.khoan or "",
            chunk.raw_text or "",
        ])

        is_historical = _matches_any_scope_pattern(
            chunk_text,
            HISTORICAL_CHUNK_PATTERNS
        )

        if not is_historical:
            continue

        chunk.rerank_score -= penalty
        penalized += 1

        log.info(
            f"[HIST] penalty | "
            f"score={chunk.rerank_score:.3f} | "
            f"{chunk.source_file}"
        )

    chunks.sort(
        key=lambda c: c.rerank_score,
        reverse=True
    )

    log.info(
        f"[HIST] {penalized} historical chunks penalized"
    )

    return chunks
# ═══════════════════════════════════════════════════════════════════════════════
# PR3 — MMR
# ═══════════════════════════════════════════════════════════════════════════════

def _cosine_sim_texts(
    text_a: str,
    text_b: str
) -> float:

    """
    Cosine similarity bằng bag-of-words.

    Chỉ dùng để đo redundancy,
    không dùng để đánh giá semantic relevance.
    """

    def tokenize(
        text: str
    ) -> dict[str, int]:

        words = re.findall(
            r"\w+",
            text.lower()
        )

        freq = {}

        for word in words:

            freq[word] = (
                freq.get(
                    word,
                    0
                )
                + 1
            )

        return freq


    freq_a = tokenize(
        text_a
    )

    freq_b = tokenize(
        text_b
    )

    common = (
        set(freq_a)
        & set(freq_b)
    )

    if not common:
        return 0.0

    dot = sum(
        freq_a[word]
        * freq_b[word]
        for word in common
    )

    norm_a = math.sqrt(
        sum(
            value * value
            for value
            in freq_a.values()
        )
    )

    norm_b = math.sqrt(
        sum(
            value * value
            for value
            in freq_b.values()
        )
    )

    if (
        norm_a == 0
        or norm_b == 0
    ):
        return 0.0

    return (
        dot
        / (norm_a * norm_b)
    )

def _normalize_for_match(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


QUERY_DIMENSIONS = {

    # ─────────────────────────────────────────
    # Điều kiện cá nhân / lao động
    # ─────────────────────────────────────────
    "age": [
        "tuổi",
        "độ tuổi",
        "tuổi đời",
        "tuổi nghỉ hưu",
    ],
    "duration": [
        "thời gian",
        "bao lâu",
        "bao nhiêu năm",
        "bao nhiêu tháng",
    ],
    "contribution_time": [
        "thời gian đóng",
        "năm đóng",
        "tháng đóng",
        "đóng bảo hiểm xã hội",
        "đóng bhxh",
    ],

    "participation": [
        "tham gia bảo hiểm xã hội",
        "tham gia bhxh",
        "đối tượng tham gia",
        "thuộc đối tượng",
    ],

    "salary": [
        "tiền lương",
        "mức lương",
        "lương tháng",
        "tiền lương tháng",
    ],

    "contribution_rate": [
        "mức đóng",
        "tỷ lệ đóng",
        "phần trăm đóng",
        "% mức lương",
    ],

    # ─────────────────────────────────────────
    # Chế độ BHXH
    # ─────────────────────────────────────────
    "retirement": [
        "lương hưu",
        "hưu trí",
        "nghỉ hưu",
    ],

    "maternity": [
        "thai sản",
        "sinh con",
        "nghỉ sinh",
        "dưỡng thai",
    ],

    "sickness": [
        "ốm đau",
        "nghỉ ốm",
    ],

    "work_accident": [
        "tai nạn lao động",
        "tai nạn trên đường",
        "tai nạn",
    ],

    "occupational_disease": [
        "bệnh nghề nghiệp",
    ],

    "one_time_bhxh": [
        "bảo hiểm xã hội một lần",
        "bhxh một lần",
        "rút bảo hiểm xã hội",
        "rút bhxh",
    ],

    "survivor": [
        "tử tuất",
        "trợ cấp tuất",
        "mai táng",
    ],

    # ─────────────────────────────────────────
    # Quan hệ lao động
    # ─────────────────────────────────────────
    "employment_contract": [
        "hợp đồng lao động",
        "hđlđ",
        "hợp đồng thử việc",
        "thử việc",
    ],

    "termination": [
        "nghỉ việc",
        "thôi việc",
        "chấm dứt hợp đồng",
    ],

    # ─────────────────────────────────────────
    # Điều kiện đặc biệt
    # ─────────────────────────────────────────
    "work_capacity_reduction": [
        "suy giảm khả năng lao động",
        "mất khả năng lao động",
    ],

    "hazardous_work": [
        "nặng nhọc",
        "độc hại",
        "nguy hiểm",
        "hầm lò",
    ],

    "regional_allowance": [
        "phụ cấp khu vực",
        "hệ số khu vực",
    ],

    "armed_forces": [
        "quân nhân",
        "quân đội",
        "công an",
        "lực lượng vũ trang",
        "cơ yếu",
    ],
}


def detect_query_dimensions(
    query: str
) -> list[str]:
    """
    Xác định query đang đề cập tới những khía cạnh nào.

    Không hiểu luật, chỉ nhận diện các dimension ngữ nghĩa
    có tín hiệu trực tiếp trong câu hỏi.
    """

    q = _normalize_for_match(query)

    dimensions = []

    for dimension, keywords in QUERY_DIMENSIONS.items():

        if any(
            keyword in q
            for keyword in keywords
        ):
            dimensions.append(dimension)

    if dimensions:
        log.info(
            f"[COVERAGE] Query dimensions: "
            f"{dimensions}"
        )

    return dimensions


def _chunk_dimension_coverage(
    chunk: RetrievedChunk,
    query_dimensions: list[str],
) -> tuple[int, list[str]]:
    """
    Đếm số dimension của query xuất hiện trong chunk.

    Trả:
        coverage_count
        matched_dimensions
    """

    text = _normalize_for_match(
        " ".join([
            chunk.source_file or "",
            chunk.chuong or "",
            chunk.dieu or "",
            chunk.khoan or "",
            chunk.raw_text or "",
        ])
    )

    matched = []

    for dimension in query_dimensions:

        keywords = QUERY_DIMENSIONS.get(
            dimension,
            []
        )

        if any(
            keyword in text
            for keyword in keywords
        ):
            matched.append(dimension)

    return len(matched), matched


def select_query_critical_chunks(
    query: str,
    chunks: list[RetrievedChunk],
    max_pinned: int = 2,
) -> tuple[
    list[RetrievedChunk],
    list[RetrievedChunk]
]:
    """
    Coverage selection tổng quát.

    Mục tiêu:
    - Query có nhiều khía cạnh thì ưu tiên chunk cover nhiều khía cạnh.
    - Không hard-code theo từng câu hỏi.
    - Rerank score vẫn là tiêu chí phụ quan trọng.
    - Không thay thế MMR, chỉ pin các chunk có coverage tốt.
    """

    if not chunks:
        return [], []

    query_dimensions = (
        detect_query_dimensions(query)
    )

    # Không detect được dimension
    # → để MMR xử lý bình thường
    if not query_dimensions:
        return [], chunks

    scored = []

    for chunk in chunks:

        if _unasked_scopes(query, chunk):
            continue

        coverage, matched = (
            _chunk_dimension_coverage(
                chunk,
                query_dimensions
            )
        )

        if coverage <= 0:
            continue

        coverage_ratio = (
            coverage
            / len(query_dimensions)
        )

        scored.append(
            (
                coverage_ratio,
                coverage,
                _chunk_score(chunk),
                matched,
                chunk,
            )
        )

    if not scored:
        return [], chunks

    # Ưu tiên:
    # 1. cover tỷ lệ query lớn nhất
    # 2. cover nhiều dimension nhất
    # 3. rerank score cao nhất
    scored.sort(
        key=lambda x: (
            x[0],
            x[1],
            x[2],
        ),
        reverse=True,
    )

    pinned = []

    seen_signatures = set()

    for (
        coverage_ratio,
        coverage,
        score,
        matched,
        chunk,
    ) in scored:

        if len(pinned) >= max_pinned:
            break

        # Tránh pin nhiều chunk có coverage y hệt nhau
        # nếu đã có chunk tương đương.
        signature = tuple(
            sorted(matched)
        )

        if signature in seen_signatures:
            continue

        seen_signatures.add(signature)
        pinned.append(chunk)

        log.info(
            f"[COVERAGE] Pin | "
            f"coverage={coverage}/"
            f"{len(query_dimensions)} "
            f"({coverage_ratio:.0%}) | "
            f"dims={matched} | "
            f"score={score:.3f} | "
            f"source='{chunk.source_file}' | "
            f"dieu='{chunk.dieu}'"
        )

    pinned_ids = {
        chunk.chunk_id
        for chunk in pinned
    }

    remaining = [
        chunk
        for chunk in chunks
        if chunk.chunk_id not in pinned_ids
    ]

    return pinned, remaining

def _mmr_relevance(chunk: RetrievedChunk) -> float:
    """Keep reranker probabilities and clamp scores reduced by penalties."""
    score = chunk.rerank_score
    if score != 0.0:
        if score > 1.0:
            return 1.0 / (1.0 + math.exp(-score))
        return min(1.0, max(0.0, score))
    return chunk.vector_score


def _redundancy_text(chunk: RetrievedChunk) -> str:
    """Remove only shared leading structure from the redundancy comparison."""
    lines = chunk.raw_text.splitlines(keepends=True)
    article = (chunk.dieu or "").strip()
    after_article = False

    for index, line in enumerate(lines):
        text = line.strip()
        if not text:
            continue
        if text.startswith("[BẢNG]"):
            after_article = False
            continue
        if text == article or re.match(r"Điều\s+\d+\b", text, re.IGNORECASE):
            after_article = True
            continue
        if after_article and re.match(r"\d+\.\s+", text) and text.endswith(":"):
            after_article = False
            continue
        return "".join(lines[index:])

    return chunk.raw_text


def mmr_select(
    chunks: list[RetrievedChunk],
    top_k: int,
    mmr_lambda: float = MMR_LAMBDA,
) -> list[ProcessedChunk]:

    """
    Maximal Marginal Relevance.

    MMR =
        lambda * relevance
        -
        (1-lambda) * redundancy
    """

    if not chunks:
        return []

    if len(chunks) <= top_k:

        return [
            ProcessedChunk(
                original=chunk,
                final_text=chunk.raw_text,
                mmr_score=0.0,
            )
            for chunk in chunks
        ]


    remaining = list(
        chunks
    )

    selected = []

    selected_processed = []


    while (
        remaining
        and len(selected)
        < top_k
    ):

        best_chunk = None
        best_mmr = -float("inf")


        for candidate in remaining:

            rel = _mmr_relevance(
                candidate
            )

            if not selected:

                mmr_score = rel

            else:

                max_similarity = max(

                    _cosine_sim_texts(
                        _redundancy_text(candidate),
                        _redundancy_text(selected_chunk),
                    )

                    for selected_chunk
                    in selected
                )

                mmr_score = (

                    mmr_lambda
                    * rel

                    -

                    (
                        1
                        - mmr_lambda
                    )
                    * max_similarity
                )


            if (
                mmr_score
                > best_mmr
            ):

                best_mmr = (
                    mmr_score
                )

                best_chunk = (
                    candidate
                )


        if best_chunk is None:
            break


        selected.append(
            best_chunk
        )

        selected_processed.append(

            ProcessedChunk(

                original=best_chunk,

                final_text=(
                    best_chunk.raw_text
                ),

                mmr_score=(
                    best_mmr
                ),
            )
        )

        remaining.remove(
            best_chunk
        )


    log.info(
        f"[PR3] MMR: "
        f"{len(chunks)} "
        f"→ {len(selected_processed)} "
        f"diverse chunks "
        f"(λ={mmr_lambda})"
    )

    return selected_processed


# ═══════════════════════════════════════════════════════════════════════════════
# PR2 — CONTEXTUAL COMPRESSION
# ═══════════════════════════════════════════════════════════════════════════════

def compress_chunks(
    chunks: list[ProcessedChunk],
    query: str,
    llm_client,
    llm_model: str = "gpt-4o-mini",
    min_chars: int = 80,
) -> list[ProcessedChunk]:

    """
    Optional contextual compression.

    Hiện project BHXH nên để OFF
    nếu chưa benchmark kỹ vì compression
    có nguy cơ làm mất điều kiện pháp lý.
    """

    log.info(
        f"[PR2] Compressing "
        f"{len(chunks)} chunks..."
    )

    for pc in chunks:

        # Không compress chunk ngắn
        if (
            len(pc.final_text)
            < min_chars
        ):
            continue

        # Không compress bảng
        if (
            pc.original.chunk_type
            == "table"
        ):
            continue


        try:

            response = (
                llm_client
                .chat
                .completions
                .create(

                    model=llm_model,

                    messages=[{

                        "role": "user",

                        "content":
                        COMPRESSION_PROMPT.format(

                            query=query,

                            chunk_text=(
                                pc.final_text
                            ),
                        )
                    }],

                    max_tokens=(
                        COMPRESSION_MAX_TOKENS
                    ),

                    temperature=(
                        LLM_TEMPERATURE
                    ),
                )
            )


            compressed = (
                response
                .choices[0]
                .message
                .content
                .strip()
            )


            if (
                "[KHÔNG LIÊN QUAN]"
                in compressed
            ):
                continue


            if (
                len(compressed)
                <= 20
            ):
                continue


            original_len = len(
                pc.final_text
            )

            compressed_len = len(
                compressed
            )

            ratio = (
                compressed_len
                / original_len
            )


            # Chỉ dùng nếu thực sự giảm context
            if ratio < 0.85:

                pc.final_text = (
                    compressed
                )

                pc.is_compressed = (
                    True
                )

                log.debug(
                    f"[PR2] "
                    f"{original_len} "
                    f"→ {compressed_len} chars "
                    f"({ratio:.0%})"
                )


        except Exception as exc:

            log.warning(
                f"[PR2] Compression lỗi: "
                f"{exc} "
                f"→ giữ raw_text"
            )


    n_compressed = sum(
        1
        for pc in chunks
        if pc.is_compressed
    )

    log.info(
        f"[PR2] Compressed "
        f"{n_compressed}/"
        f"{len(chunks)} chunks"
    )

    return chunks


# ═══════════════════════════════════════════════════════════════════════════════
# PR4 — CONTEXT ASSEMBLY
# ═══════════════════════════════════════════════════════════════════════════════

def assemble_context(
    chunks: list[ProcessedChunk],
    query: str,
    separator: str = CHUNK_SEPARATOR,
) -> str:

    """
    Ghép context cuối cùng.

    Giữ nguyên thứ tự từ MMR.
    """

    if not chunks:
        return ""

    parts = []

    for pc in chunks:

        header = (

            f"Nguồn: "
            f"{pc.original.source_file} | "

            f"{pc.original.chuong} | "

            f"{pc.original.dieu}"
        )


        tags = []

        if (
            pc.original.chunk_type
            == "table"
        ):

            tags.append(
                "BẢNG SỐ LIỆU"
            )


        if pc.is_compressed:

            tags.append(
                "ĐÃ TÓM TẮT"
            )


        tag_text = ""

        if tags:

            tag_text = (
                " ["
                + " | ".join(tags)
                + "]"
            )


        block = (

            f"── {header}"
            f"{tag_text} ──\n"

            f"{pc.final_text}"
        )


        parts.append(
            block
        )


    return separator.join(
        parts
    )


def _estimate_tokens(
    text: str
) -> int:

    """
    Ước lượng token tiếng Việt.
    """

    return int(
        len(text)
        / 1.5
    )


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN CLASS
# ═══════════════════════════════════════════════════════════════════════════════

class PostRetriever:

    """
    Post-retrieval pipeline.

    Flow:

    PR1
      ↓
    Dedup
      ↓
    Constraint Consistency
      ↓
    MMR
      ↓
    Compression optional
      ↓
    Context Assembly
    """

    def __init__(
        self,
        llm_client=None,
        llm_model: str = "gpt-4o-mini",
        use_compression: bool = False,
        rerank_threshold: float = RERANK_SCORE_THRESHOLD,
        vector_threshold: float = VECTOR_SCORE_THRESHOLD,
        mmr_lambda: float = MMR_LAMBDA,
    ):

        self.llm = (
            llm_client
        )

        self.llm_model = (
            llm_model
        )

        self.use_compression = (
            use_compression
        )

        self.rerank_thresh = (
            rerank_threshold
        )

        self.vector_thresh = (
            vector_threshold
        )

        self.mmr_lambda = (
            mmr_lambda
        )


        if (
            use_compression
            and llm_client is None
        ):

            raise ValueError(
                "use_compression=True "
                "cần llm_client"
            )


    def process(
        self,
        ret_result: RetrievalResult,
        final_top_k: int = 5,
    ) -> PostRetrievalResult:

        """
        Chạy toàn bộ Post-retrieval.
        """

        timings = {}

        query = (
            ret_result.query
        )

        chunks = (
            ret_result.chunks
        )


        log.info(
            "\n"
            f"Post-retrieval | "
            f"query='{query}' | "
            f"input={len(chunks)} chunks"
        )


        # ─────────────────────────────────────
        # PR1
        # ─────────────────────────────────────

        t0 = (
            time.perf_counter()
        )

        kept, rejected = (
            relevance_filter(

                chunks=chunks,

                rerank_threshold=(
                    self.rerank_thresh
                ),

                vector_threshold=(
                    self.vector_thresh
                ),
            )
        )

        timings["filter_ms"] = round(
            (
                time.perf_counter()
                - t0
            )
            * 1000
        )

        n_filtered = len(
            rejected
        )


        # ─────────────────────────────────────
        # Dedup
        # ─────────────────────────────────────

        t0 = (
            time.perf_counter()
        )

        kept = (
            _deduplicate_chunks(
                kept
            )
        )

        timings["dedup_ms"] = round(
            (
                time.perf_counter()
                - t0
            )
            * 1000
        )


        # ─────────────────────────────────────
        # Constraint Consistency
        # ─────────────────────────────────────

        t0 = (
            time.perf_counter()
        )

        kept = (
            constraint_consistency_check(

                query=query,

                chunks=kept,

                penalty=CC_PENALTY,
            )
        )

        timings["cc_ms"] = round(
            (
                time.perf_counter()
                - t0
            )
            * 1000
        )

        kept = topic_consistency_check(
            query=query,
            chunks=kept,
        )

        # ─────────────────────────────────────
        # Scope Consistency
        # ─────────────────────────────────────

        t0 = time.perf_counter()

        kept = scope_consistency_check(
            query=query,
            chunks=kept,
            penalty=SCOPE_PENALTY,
        )

        timings["scope_ms"] = round(
            (time.perf_counter() - t0)
            * 1000
        )

        # Historical scope
        t0 = time.perf_counter()

        kept = historical_scope_check(
            query=query,
            chunks=kept,
            penalty=HISTORICAL_PENALTY,
        )

        timings["historical_ms"] = round(
            (time.perf_counter() - t0) * 1000
        )

        # Relative relevance gate
        kept = relative_relevance_filter(
            chunks=kept,
            max_score_gap=4.0,
        )

        # ── Query-critical coverage + [PR3] MMR ─────────────────────────
        t0 = time.perf_counter()

        pinned, remaining = select_query_critical_chunks(
            query=query,
            chunks=kept,
            max_pinned=2,
        )

        remaining_slots = max(
            0,
            final_top_k - len(pinned)
        )

        # MMR chỉ chọn các slot còn lại
        if remaining_slots > 0 and remaining:
            selected_by_mmr = mmr_select(
                chunks=remaining,
                top_k=remaining_slots,
                mmr_lambda=self.mmr_lambda,
            )
        else:
            selected_by_mmr = []

        # pinned đang là RetrievedChunk
        # → phải convert sang ProcessedChunk
        pinned_processed = [
            ProcessedChunk(
                original=chunk,
                final_text=chunk.raw_text,
                mmr_score=chunk.rerank_score,
            )
            for chunk in pinned
        ]

        # Chunk critical đứng đầu context
        processed = pinned_processed + selected_by_mmr

        timings["mmr_ms"] = round(
            (time.perf_counter() - t0) * 1000
        )


        # ─────────────────────────────────────
        # Compression
        # ─────────────────────────────────────

        timings[
            "compress_ms"
        ] = 0


        if (
            self.use_compression
            and self.llm
            and processed
        ):

            t0 = (
                time.perf_counter()
            )

            processed = (
                compress_chunks(

                    chunks=processed,

                    query=query,

                    llm_client=(
                        self.llm
                    ),

                    llm_model=(
                        self.llm_model
                    ),
                )
            )

            timings[
                "compress_ms"
            ] = round(

                (
                    time.perf_counter()
                    - t0
                )
                * 1000
            )


        # ─────────────────────────────────────
        # Context Assembly
        # ─────────────────────────────────────

        t0 = (
            time.perf_counter()
        )

        context_string = (
            assemble_context(

                chunks=processed,

                query=query,
            )
        )

        timings[
            "assembly_ms"
        ] = round(

            (
                time.perf_counter()
                - t0
            )
            * 1000
        )


        token_estimate = (
            _estimate_tokens(
                context_string
            )
        )


        total_ms = sum(
            timings.values()
        )


        log.info(
            f"Post-retrieval done | "
            f"{len(chunks)} input → "
            f"{n_filtered} filtered → "
            f"{len(processed)} final | "
            f"~{token_estimate} tokens | "
            f"total={total_ms}ms"
        )


        return PostRetrievalResult(

            chunks=processed,

            query=query,

            context_string=(
                context_string
            ),

            n_input=len(
                chunks
            ),

            n_filtered=(
                n_filtered
            ),

            n_output=len(
                processed
            ),

            token_estimate=(
                token_estimate
            ),

            latency_ms=(
                timings
            ),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# DEBUG HELPER
# ═══════════════════════════════════════════════════════════════════════════════

def print_post_result(
    result: PostRetrievalResult
):

    print(
        "\n"
        + "=" * 70
    )

    print(
        f"Query        : "
        f"{result.query}"
    )

    print(
        f"Chunks       : "
        f"{result.n_input} in "
        f"→ {result.n_filtered} filtered "
        f"→ {result.n_output} out"
    )

    print(
        f"Token est.   : "
        f"~{result.token_estimate}"
    )

    print(
        "Latency      : "
        f"filter="
        f"{result.latency_ms.get('filter_ms')}ms | "
        f"dedup="
        f"{result.latency_ms.get('dedup_ms')}ms | "
        f"cc="
        f"{result.latency_ms.get('cc_ms')}ms | "
        f"mmr="
        f"{result.latency_ms.get('mmr_ms')}ms | "
        f"compress="
        f"{result.latency_ms.get('compress_ms')}ms"
    )

    print(
        "=" * 70
    )

    print(
        "\n--- CONTEXT ---\n"
    )

    print(
        result.context_string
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
        "=" * 70
    )

    print(
        "TEST CONSTRAINT EXTRACTION"
    )

    print(
        "=" * 70
    )


    test_queries = [

        (
            "Người lao động đã đóng bảo hiểm xã hội "
            "đủ hai mươi năm nhưng chưa đủ tuổi nghỉ hưu "
            "thì có được hưởng lương hưu ngay không?"
        ),

        (
            "Người lao động đã đủ tuổi nghỉ hưu "
            "nhưng thời gian đóng bảo hiểm xã hội "
            "chưa đủ 20 năm."
        ),

        (
            "Người lao động đang đóng bảo hiểm xã hội "
            "và bị suy giảm khả năng lao động từ 5% trở lên."
        ),
    ]


    for query in test_queries:

        constraints = (
            _extract_constraints(
                query
            )
        )

        print(
            "\nQUERY:"
        )

        print(
            query
        )

        print(
            "CONSTRAINTS:"
        )

        print(
            constraints
        )


    print(
        "\n"
        + "=" * 70
    )

    print(
        "EXPECTED TEST QUAN TRỌNG"
    )

    print(
        "=" * 70
    )

    q = (
        "Người lao động đã đóng bảo hiểm xã hội "
        "đủ hai mươi năm nhưng chưa đủ tuổi nghỉ hưu "
        "thì có được hưởng lương hưu ngay không?"
    )

    print(
        _extract_constraints(q)
    )

    print(
        "\nExpected gần giống:"
    )

    print({
        "age": "negative",
        "contribution_time": "positive"
    })