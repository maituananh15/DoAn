"""
evaluation.py  —  Tầng 5: Evaluation cho RAG BHXH
═══════════════════════════════════════════════════════════════
Đo lường chất lượng toàn bộ pipeline RAG theo 5 metrics cốt lõi:

  [EV1] Faithfulness          — câu trả lời có bám sát context không?
        · Phát hiện hallucination: thông tin trong answer có trong context?
        · Score: 0.0 (hoàn toàn bịa) → 1.0 (hoàn toàn bám context)

  [EV2] Answer Relevancy      — câu trả lời có đúng câu hỏi không?
        · Reverse generation: từ answer, tái tạo lại câu hỏi
        · Score: similarity giữa câu hỏi gốc và câu hỏi được tái tạo

  [EV3] Context Precision     — context retrieve có chứa thông tin đúng không?
        · Tỷ lệ chunk thực sự liên quan trong số chunk đã retrieve
        · Score: 0.0 (retrieve toàn rác) → 1.0 (mọi chunk đều đúng)

  [EV4] Context Recall        — context có đủ để trả lời không?
        · Tỷ lệ thông tin cần thiết có mặt trong context
        · Cần ground truth answer để tính (nếu có)

  [EV5] Answer Correctness    — câu trả lời có đúng với ground truth không?
        · Kết hợp semantic similarity + factual overlap
        · Cần ground truth answer để tính

Ngoài RAGAS metrics, còn có:
  [EV6] Latency Profiling     — đo thời gian từng tầng
  [EV7] Chunk Quality         — đánh giá chất lượng chunk sau indexing
  [EV8] Benchmark Runner      — chạy test set tự động, xuất report

Cách dùng:
    from evaluation import Evaluator
    ev = Evaluator(llm_client=llm, embedder=embedder)

    # Đánh giá 1 query
    result = ev.evaluate_single(
        query   = "nghỉ sinh được mấy tháng?",
        answer  = "Lao động nữ được nghỉ 6 tháng...",
        context = "...context string...",
        ground_truth = "6 tháng theo Điều 34 Luật BHXH 2014",  # optional
    )

    # Chạy benchmark cả test set
    report = ev.run_benchmark(test_cases, pipeline_fn=ask_bhxh)
    ev.save_report(report, "eval_report.json")
"""

import re
import json
import math
import time
import logging
import statistics
from dataclasses import dataclass, field
from typing import Optional, Callable
from pathlib import Path

from sentence_transformers import SentenceTransformer

log = logging.getLogger(__name__)

# ─── CONFIG ──────────────────────────────────────────────────────────────────

DEFAULT_LLM_MODEL   = "gpt-4o-mini"
EVAL_TEMPERATURE    = 0.0       # deterministic cho evaluation
EVAL_MAX_TOKENS     = 512

# Ngưỡng đánh giá chất lượng
THRESHOLDS = {
    "faithfulness"      : 0.75,   # < 0.75 → hallucination đáng lo ngại
    "answer_relevancy"  : 0.70,   # < 0.70 → trả lời lạc đề
    "context_precision" : 0.60,   # < 0.60 → retrieval nhiễu
    "context_recall"    : 0.65,   # < 0.65 → context thiếu thông tin
    "answer_correctness": 0.70,   # < 0.70 → câu trả lời sai
}


# ─── PROMPTS ─────────────────────────────────────────────────────────────────

FAITHFULNESS_PROMPT = """\
Cho đoạn context pháp lý và câu trả lời, hãy xác định từng mệnh đề \
trong câu trả lời có được hỗ trợ bởi context không.

CONTEXT:
{context}

CÂU TRẢ LỜI:
{answer}

Hãy liệt kê các mệnh đề chính trong câu trả lời và đánh giá từng mệnh đề.
Trả về JSON (không thêm gì khác):
{{
  "claims": [
    {{"claim": "mệnh đề 1", "supported": true/false, "evidence": "câu từ context hỗ trợ hoặc null"}},
    {{"claim": "mệnh đề 2", "supported": true/false, "evidence": "..."}}
  ],
  "faithfulness_score": 0.0-1.0
}}"""


RELEVANCY_PROMPT = """\
Cho câu trả lời sau, hãy tạo ra 3 câu hỏi mà câu trả lời này có thể đang trả lời.
Chỉ dựa vào nội dung câu trả lời, không thêm thông tin ngoài.

CÂU TRẢ LỜI:
{answer}

Trả về JSON (không thêm gì khác):
{{
  "generated_questions": ["câu hỏi 1", "câu hỏi 2", "câu hỏi 3"]
}}"""


CONTEXT_PRECISION_PROMPT = """\
Cho câu hỏi và từng đoạn context, hãy đánh giá đoạn context đó \
có liên quan và hữu ích để trả lời câu hỏi không.

CÂU HỎI: {query}

ĐOẠN CONTEXT:
{chunk_text}

Trả về JSON (không thêm gì khác):
{{
  "is_relevant": true/false,
  "relevance_score": 0.0-1.0,
  "reason": "lý do ngắn gọn"
}}"""


CONTEXT_RECALL_PROMPT = """\
Cho ground truth answer và context, hãy xác định từng thông tin \
trong ground truth có xuất hiện trong context không.

GROUND TRUTH:
{ground_truth}

CONTEXT:
{context}

Trả về JSON (không thêm gì khác):
{{
  "statements": [
    {{"statement": "thông tin 1", "found_in_context": true/false}},
    {{"statement": "thông tin 2", "found_in_context": true/false}}
  ],
  "recall_score": 0.0-1.0
}}"""


# ─── OUTPUT DATACLASSES ──────────────────────────────────────────────────────

@dataclass
class MetricResult:
    """Kết quả của 1 metric."""
    name        : str
    score       : float         # 0.0 → 1.0
    passed      : bool          # True nếu >= threshold
    threshold   : float
    details     : dict = field(default_factory=dict)
    error       : Optional[str] = None


@dataclass
class EvalResult:
    """Kết quả evaluation của 1 query."""
    query           : str
    answer          : str
    context         : str
    ground_truth    : Optional[str]
    metrics         : dict[str, MetricResult]
    latency_ms      : dict[str, int] = field(default_factory=dict)

    @property
    def overall_score(self) -> float:
        """Trung bình có trọng số của các metrics."""
        weights = {
            "faithfulness"      : 0.30,
            "answer_relevancy"  : 0.25,
            "context_precision" : 0.20,
            "context_recall"    : 0.15,
            "answer_correctness": 0.10,
        }
        total_w, total_s = 0.0, 0.0
        for name, metric in self.metrics.items():
            w = weights.get(name, 0.1)
            total_s += metric.score * w
            total_w += w
        return round(total_s / total_w, 4) if total_w > 0 else 0.0

    @property
    def passed_all(self) -> bool:
        return all(m.passed for m in self.metrics.values() if m.error is None)

    def summary(self) -> dict:
        return {
            "query"         : self.query[:80],
            "overall"       : self.overall_score,
            "passed"        : self.passed_all,
            "metrics"       : {
                k: {"score": round(v.score, 3), "passed": v.passed}
                for k, v in self.metrics.items()
            },
        }


@dataclass
class BenchmarkReport:
    """Report tổng hợp sau khi chạy toàn bộ test set."""
    total_cases     : int
    passed_cases    : int
    avg_scores      : dict[str, float]
    std_scores      : dict[str, float]
    avg_latency_ms  : dict[str, float]
    failed_cases    : list[dict]        # query nào failed và tại sao
    per_case_results: list[EvalResult]
    timestamp       : str = ""

    @property
    def pass_rate(self) -> float:
        return self.passed_cases / self.total_cases if self.total_cases > 0 else 0.0

    def print_summary(self):
        print(f"\n{'═'*60}")
        print(f"  BENCHMARK REPORT — BHXH RAG SYSTEM")
        print(f"{'═'*60}")
        print(f"  Test cases : {self.total_cases}")
        print(f"  Pass rate  : {self.pass_rate:.1%}  "
              f"({self.passed_cases}/{self.total_cases})")
        print(f"\n  {'Metric':<22} {'Avg Score':>10} {'Std':>8} {'Threshold':>10}")
        print(f"  {'-'*52}")
        for name, avg in self.avg_scores.items():
            std  = self.std_scores.get(name, 0.0)
            thr  = THRESHOLDS.get(name, 0.0)
            flag = "✓" if avg >= thr else "✗"
            print(f"  {flag} {name:<20} {avg:>10.3f} {std:>8.3f} {thr:>10.2f}")
        print(f"\n  Avg latency:")
        for k, v in self.avg_latency_ms.items():
            print(f"    {k}: {v:.0f}ms")
        if self.failed_cases:
            print(f"\n  Failed cases ({len(self.failed_cases)}):")
            for fc in self.failed_cases[:3]:
                print(f"    - {fc['query'][:60]}")
                print(f"      Failed metrics: {fc['failed_metrics']}")
        print(f"{'═'*60}\n")


# ─── EV1: FAITHFULNESS ───────────────────────────────────────────────────────

def evaluate_faithfulness(
    answer      : str,
    context     : str,
    llm_client,
    llm_model   : str = DEFAULT_LLM_MODEL,
) -> MetricResult:
    """
    [EV1] Đo mức độ câu trả lời bám sát context.

    Thuật toán:
    1. LLM phân tích answer thành danh sách "claims" (mệnh đề)
    2. Với từng claim: kiểm tra có evidence trong context không
    3. score = số claim được hỗ trợ / tổng số claim

    Ví dụ BHXH:
    Answer: "Nghỉ thai sản 6 tháng, hưởng 100% lương"
    Claims:
      - "6 tháng" → context có "06 tháng" → supported ✓
      - "100% lương" → context không có → NOT supported ✗
    → faithfulness = 1/2 = 0.5
    """
    try:
        resp = llm_client.chat.completions.create(
            model       = llm_model,
            messages    = [{"role": "user", "content":
                            FAITHFULNESS_PROMPT.format(
                                context=context[:4000],
                                answer=answer)}],
            max_tokens  = EVAL_MAX_TOKENS,
            temperature = EVAL_TEMPERATURE,
        )
        raw  = resp.choices[0].message.content.strip()
        data = _parse_json(raw)

        claims = data.get("claims", [])
        score  = float(data.get("faithfulness_score", 0.0))

        # Tính lại score từ claims nếu LLM không cung cấp
        if claims and score == 0.0:
            supported = sum(1 for c in claims if c.get("supported", False))
            score = supported / len(claims)

        n_supported = sum(1 for c in claims if c.get("supported", False))

        return MetricResult(
            name      = "faithfulness",
            score     = round(score, 4),
            passed    = score >= THRESHOLDS["faithfulness"],
            threshold = THRESHOLDS["faithfulness"],
            details   = {
                "n_claims"   : len(claims),
                "n_supported": n_supported,
                "claims"     : claims,
            },
        )
    except Exception as e:
        log.warning(f"[EV1] Faithfulness lỗi: {e}")
        return MetricResult("faithfulness", 0.0, False,
                            THRESHOLDS["faithfulness"], error=str(e))


# ─── EV2: ANSWER RELEVANCY ───────────────────────────────────────────────────

def evaluate_answer_relevancy(
    query       : str,
    answer      : str,
    embedder    : SentenceTransformer,
    llm_client,
    llm_model   : str = DEFAULT_LLM_MODEL,
) -> MetricResult:
    """
    [EV2] Đo mức độ câu trả lời đúng với câu hỏi.

    Thuật toán (reverse generation):
    1. Từ answer → LLM tái tạo 3 câu hỏi có thể đang được trả lời
    2. Tính cosine similarity giữa query gốc và từng câu hỏi tái tạo
    3. score = trung bình similarity

    Ý tưởng: nếu answer thực sự trả lời query,
    thì câu hỏi tái tạo sẽ gần với query gốc.
    """
    try:
        resp = llm_client.chat.completions.create(
            model       = llm_model,
            messages    = [{"role": "user", "content":
                            RELEVANCY_PROMPT.format(answer=answer)}],
            max_tokens  = 256,
            temperature = EVAL_TEMPERATURE,
        )
        raw  = resp.choices[0].message.content.strip()
        data = _parse_json(raw)
        gen_questions = data.get("generated_questions", [])

        if not gen_questions:
            return MetricResult("answer_relevancy", 0.5, False,
                                THRESHOLDS["answer_relevancy"],
                                details={"note": "Không tạo được câu hỏi"})

        # Tính similarity bằng embedder
        all_texts = [query] + gen_questions
        vecs      = embedder.encode(all_texts, normalize_embeddings=True)
        query_vec = vecs[0]
        gen_vecs  = vecs[1:]

        similarities = [float(query_vec @ gv) for gv in gen_vecs]
        score = statistics.mean(similarities)

        return MetricResult(
            name      = "answer_relevancy",
            score     = round(max(0.0, score), 4),
            passed    = score >= THRESHOLDS["answer_relevancy"],
            threshold = THRESHOLDS["answer_relevancy"],
            details   = {
                "generated_questions": gen_questions,
                "similarities"       : [round(s, 4) for s in similarities],
            },
        )
    except Exception as e:
        log.warning(f"[EV2] Answer relevancy lỗi: {e}")
        return MetricResult("answer_relevancy", 0.0, False,
                            THRESHOLDS["answer_relevancy"], error=str(e))


# ─── EV3: CONTEXT PRECISION ──────────────────────────────────────────────────

def evaluate_context_precision(
    query       : str,
    chunks      : list[str],        # list raw_text của từng chunk đã retrieve
    llm_client,
    llm_model   : str = DEFAULT_LLM_MODEL,
) -> MetricResult:
    """
    [EV3] Đo tỷ lệ chunk retrieve được thực sự liên quan.

    Đây là metric đánh giá RETRIEVAL chứ không phải generation.
    Score thấp → cần cải thiện hybrid search hoặc re-ranking.

    Thuật toán:
    1. Với từng chunk: hỏi LLM "chunk này có liên quan đến query không?"
    2. score = weighted precision (chunk liên quan × position weight)
       Chunk ở vị trí cao hơn có weight cao hơn
    """
    if not chunks:
        return MetricResult("context_precision", 0.0, False,
                            THRESHOLDS["context_precision"],
                            details={"note": "Không có chunk"})

    relevance_scores = []

    for i, chunk_text in enumerate(chunks):
        try:
            resp = llm_client.chat.completions.create(
                model       = llm_model,
                messages    = [{"role": "user", "content":
                                CONTEXT_PRECISION_PROMPT.format(
                                    query=query,
                                    chunk_text=chunk_text[:800])}],
                max_tokens  = 150,
                temperature = EVAL_TEMPERATURE,
            )
            raw  = resp.choices[0].message.content.strip()
            data = _parse_json(raw)

            is_relevant = bool(data.get("is_relevant", False))
            rel_score   = float(data.get("relevance_score", 0.5 if is_relevant else 0.0))
            relevance_scores.append({
                "chunk_idx"    : i,
                "is_relevant"  : is_relevant,
                "score"        : rel_score,
                "reason"       : data.get("reason", ""),
                "chunk_preview": chunk_text[:100],
            })
        except Exception as e:
            log.debug(f"  Chunk {i} precision eval lỗi: {e}")
            relevance_scores.append({
                "chunk_idx"  : i,
                "is_relevant": False,
                "score"      : 0.0,
                "reason"     : str(e),
            })

    # Weighted precision: chunk rank cao hơn có weight cao hơn
    # Formula: Σ (precision@k × relevant@k) / n_relevant
    n_relevant = sum(1 for r in relevance_scores if r["is_relevant"])
    if n_relevant == 0:
        precision_score = 0.0
    else:
        weighted_sum = 0.0
        running_relevant = 0
        for k, r in enumerate(relevance_scores, 1):
            if r["is_relevant"]:
                running_relevant += 1
                precision_at_k    = running_relevant / k
                weighted_sum     += precision_at_k
        precision_score = weighted_sum / n_relevant

    return MetricResult(
        name      = "context_precision",
        score     = round(precision_score, 4),
        passed    = precision_score >= THRESHOLDS["context_precision"],
        threshold = THRESHOLDS["context_precision"],
        details   = {
            "n_chunks"         : len(chunks),
            "n_relevant"       : n_relevant,
            "relevance_details": relevance_scores,
        },
    )


# ─── EV4: CONTEXT RECALL ─────────────────────────────────────────────────────

def evaluate_context_recall(
    context         : str,
    ground_truth    : str,
    llm_client,
    llm_model       : str = DEFAULT_LLM_MODEL,
) -> MetricResult:
    """
    [EV4] Đo tỷ lệ thông tin cần thiết có mặt trong context.

    Cần ground_truth — nếu không có thì skip metric này.
    Score thấp → chunking không đủ hoặc retrieval bỏ sót chunk quan trọng.

    Thuật toán:
    1. Phân tích ground_truth thành danh sách "statements"
    2. Với mỗi statement: kiểm tra có trong context không
    3. recall = số statement tìm thấy / tổng số statement
    """
    try:
        resp = llm_client.chat.completions.create(
            model       = llm_model,
            messages    = [{"role": "user", "content":
                            CONTEXT_RECALL_PROMPT.format(
                                ground_truth=ground_truth,
                                context=context[:4000])}],
            max_tokens  = EVAL_MAX_TOKENS,
            temperature = EVAL_TEMPERATURE,
        )
        raw  = resp.choices[0].message.content.strip()
        data = _parse_json(raw)

        statements = data.get("statements", [])
        score      = float(data.get("recall_score", 0.0))

        if statements and score == 0.0:
            found = sum(1 for s in statements if s.get("found_in_context", False))
            score = found / len(statements)

        n_found = sum(1 for s in statements if s.get("found_in_context", False))

        return MetricResult(
            name      = "context_recall",
            score     = round(score, 4),
            passed    = score >= THRESHOLDS["context_recall"],
            threshold = THRESHOLDS["context_recall"],
            details   = {
                "n_statements": len(statements),
                "n_found"     : n_found,
                "statements"  : statements,
            },
        )
    except Exception as e:
        log.warning(f"[EV4] Context recall lỗi: {e}")
        return MetricResult("context_recall", 0.0, False,
                            THRESHOLDS["context_recall"], error=str(e))


# ─── EV5: ANSWER CORRECTNESS ─────────────────────────────────────────────────

def evaluate_answer_correctness(
    answer          : str,
    ground_truth    : str,
    embedder        : SentenceTransformer,
) -> MetricResult:
    """
    [EV5] Đo độ chính xác câu trả lời so với ground truth.

    Kết hợp 2 signals:
    1. Semantic similarity (embedding cosine sim) — 60% weight
       Đo xem answer có cùng ý nghĩa với ground truth không
    2. Token F1 overlap — 40% weight
       Đo xem answer có dùng cùng từ khóa với ground truth không
       (quan trọng với số liệu: "6 tháng", "100%", "Điều 34"...)
    """
    # Signal 1: Semantic similarity
    vecs    = embedder.encode([answer, ground_truth], normalize_embeddings=True)
    sem_sim = float(vecs[0] @ vecs[1])

    # Signal 2: Token F1 (đặc biệt quan trọng cho số liệu BHXH)
    def tokenize(text: str) -> set[str]:
        return set(re.findall(r"\w+", text.lower()))

    ans_tokens = tokenize(answer)
    gt_tokens  = tokenize(ground_truth)

    if not ans_tokens or not gt_tokens:
        token_f1 = 0.0
    else:
        common    = ans_tokens & gt_tokens
        precision = len(common) / len(ans_tokens)
        recall    = len(common) / len(gt_tokens)
        token_f1  = (2 * precision * recall / (precision + recall)
                     if (precision + recall) > 0 else 0.0)

    # Weighted combination
    score = 0.60 * sem_sim + 0.40 * token_f1

    return MetricResult(
        name      = "answer_correctness",
        score     = round(max(0.0, score), 4),
        passed    = score >= THRESHOLDS["answer_correctness"],
        threshold = THRESHOLDS["answer_correctness"],
        details   = {
            "semantic_similarity": round(sem_sim, 4),
            "token_f1"          : round(token_f1, 4),
            "weights"           : {"semantic": 0.60, "token_f1": 0.40},
        },
    )


# ─── EV6: LATENCY PROFILING ──────────────────────────────────────────────────

def profile_latency(pipeline_fn: Callable, query: str, n_runs: int = 3) -> dict:
    """
    [EV6] Đo latency pipeline qua nhiều lần chạy.
    Trả về p50, p95, p99 latency.
    """
    latencies = []
    for _ in range(n_runs):
        t0 = time.perf_counter()
        pipeline_fn(query)
        latencies.append((time.perf_counter() - t0) * 1000)

    latencies.sort()
    n = len(latencies)
    return {
        "p50_ms" : round(latencies[int(n * 0.50)], 1),
        "p95_ms" : round(latencies[int(n * 0.95)], 1),
        "p99_ms" : round(latencies[min(int(n * 0.99), n-1)], 1),
        "avg_ms" : round(statistics.mean(latencies), 1),
        "n_runs" : n_runs,
    }


# ─── EV7: CHUNK QUALITY ──────────────────────────────────────────────────────

def evaluate_chunk_quality(chunks_raw_texts: list[str]) -> dict:
    """
    [EV7] Đánh giá chất lượng chunk sau indexing — không cần LLM.

    Metrics:
    - Phân phối độ dài (avg, min, max, std)
    - Tỷ lệ chunk quá ngắn (< 50 chars) — khả năng embed kém
    - Tỷ lệ chunk quá dài (> 600 chars) — khả năng context bị loãng
    - Entropy từ vựng — chunk đa dạng từ vựng hay bị lặp?
    """
    if not chunks_raw_texts:
        return {"error": "Không có chunk"}

    lengths = [len(c) for c in chunks_raw_texts]

    def vocab_entropy(text: str) -> float:
        words = re.findall(r"\w+", text.lower())
        if not words:
            return 0.0
        freq = {}
        for w in words:
            freq[w] = freq.get(w, 0) + 1
        total = len(words)
        return -sum((f/total) * math.log2(f/total) for f in freq.values())

    entropies = [vocab_entropy(c) for c in chunks_raw_texts]
    n = len(chunks_raw_texts)

    return {
        "n_chunks"      : n,
        "length"        : {
            "avg"   : round(statistics.mean(lengths), 1),
            "min"   : min(lengths),
            "max"   : max(lengths),
            "median": statistics.median(lengths),
            "std"   : round(statistics.stdev(lengths) if n > 1 else 0, 1),
        },
        "quality_flags" : {
            "too_short_pct" : round(sum(1 for l in lengths if l < 50) / n * 100, 1),
            "too_long_pct"  : round(sum(1 for l in lengths if l > 600) / n * 100, 1),
            "ideal_range_pct": round(sum(1 for l in lengths if 50 <= l <= 600) / n * 100, 1),
        },
        "vocab_entropy" : {
            "avg"   : round(statistics.mean(entropies), 3),
            "min"   : round(min(entropies), 3),
        },
        "recommendation": _chunk_recommendation(lengths),
    }


def _chunk_recommendation(lengths: list[int]) -> list[str]:
    recs = []
    short_pct = sum(1 for l in lengths if l < 50) / len(lengths)
    long_pct  = sum(1 for l in lengths if l > 600) / len(lengths)

    if short_pct > 0.15:
        recs.append(f"{short_pct:.0%} chunk quá ngắn → tăng MIN_CHUNK_CHARS hoặc merge chunk nhỏ")
    if long_pct > 0.10:
        recs.append(f"{long_pct:.0%} chunk quá dài → giảm CHUNK_MAX_LINES hoặc tăng overlap cắt")
    if not recs:
        recs.append("Phân phối chunk hợp lý ✓")
    return recs


# ─── PARSE JSON HELPER ───────────────────────────────────────────────────────

def _parse_json(text: str) -> dict:
    """Parse JSON từ LLM response, xử lý cả ```json...``` wrapper."""
    # Strip markdown code block nếu có
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    text = text.rstrip("`").strip()

    # Tìm JSON object
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"Không tìm thấy JSON trong: {text[:200]}")
    return json.loads(match.group())


# ─── MAIN EVALUATOR CLASS ────────────────────────────────────────────────────

class Evaluator:
    """
    Tầng 5 — Evaluation pipeline hoàn chỉnh.

    Ví dụ evaluate 1 query:
        ev = Evaluator(llm_client=llm, embedder=embedder)
        result = ev.evaluate_single(
            query        = "nghỉ sinh được mấy tháng?",
            answer       = gen_result.answer,
            context      = post_result.context_string,
            chunks_texts = [c.raw_text for c in post_result.chunks],
            ground_truth = "Lao động nữ được nghỉ thai sản 6 tháng theo Điều 34 Luật BHXH 2014",
        )

    Ví dụ benchmark cả test set:
        report = ev.run_benchmark(TEST_CASES, pipeline_fn=ask_bhxh)
        ev.save_report(report, "eval_v1.json")
    """

    def __init__(
        self,
        llm_client,
        embedder    : SentenceTransformer,
        llm_model   : str = DEFAULT_LLM_MODEL,
    ):
        self.llm      = llm_client
        self.embedder = embedder
        self.model    = llm_model

    def evaluate_single(
        self,
        query           : str,
        answer          : str,
        context         : str,
        chunks_texts    : Optional[list[str]] = None,
        ground_truth    : Optional[str]       = None,
    ) -> EvalResult:
        """
        Đánh giá 1 query. Chạy tất cả metrics có thể.
        Metrics cần ground_truth sẽ bị skip nếu không có.
        """
        metrics: dict[str, MetricResult] = {}
        timings: dict[str, int] = {}

        log.info(f"\nEvaluating: '{query[:60]}'")

        # EV1: Faithfulness
        t0 = time.perf_counter()
        metrics["faithfulness"] = evaluate_faithfulness(
            answer, context, self.llm, self.model)
        timings["faithfulness_ms"] = round((time.perf_counter() - t0) * 1000)
        log.info(f"  [EV1] faithfulness = {metrics['faithfulness'].score:.3f} "
                 f"({'✓' if metrics['faithfulness'].passed else '✗'})")

        # EV2: Answer Relevancy
        t0 = time.perf_counter()
        metrics["answer_relevancy"] = evaluate_answer_relevancy(
            query, answer, self.embedder, self.llm, self.model)
        timings["relevancy_ms"] = round((time.perf_counter() - t0) * 1000)
        log.info(f"  [EV2] answer_relevancy = {metrics['answer_relevancy'].score:.3f} "
                 f"({'✓' if metrics['answer_relevancy'].passed else '✗'})")

        # EV3: Context Precision (cần chunk texts)
        if chunks_texts:
            t0 = time.perf_counter()
            metrics["context_precision"] = evaluate_context_precision(
                query, chunks_texts, self.llm, self.model)
            timings["precision_ms"] = round((time.perf_counter() - t0) * 1000)
            log.info(f"  [EV3] context_precision = {metrics['context_precision'].score:.3f} "
                     f"({'✓' if metrics['context_precision'].passed else '✗'})")

        # EV4 + EV5: Cần ground truth
        if ground_truth:
            # EV4: Context Recall
            t0 = time.perf_counter()
            metrics["context_recall"] = evaluate_context_recall(
                context, ground_truth, self.llm, self.model)
            timings["recall_ms"] = round((time.perf_counter() - t0) * 1000)
            log.info(f"  [EV4] context_recall = {metrics['context_recall'].score:.3f} "
                     f"({'✓' if metrics['context_recall'].passed else '✗'})")

            # EV5: Answer Correctness
            t0 = time.perf_counter()
            metrics["answer_correctness"] = evaluate_answer_correctness(
                answer, ground_truth, self.embedder)
            timings["correctness_ms"] = round((time.perf_counter() - t0) * 1000)
            log.info(f"  [EV5] answer_correctness = {metrics['answer_correctness'].score:.3f} "
                     f"({'✓' if metrics['answer_correctness'].passed else '✗'})")

        result = EvalResult(
            query        = query,
            answer       = answer,
            context      = context,
            ground_truth = ground_truth,
            metrics      = metrics,
            latency_ms   = timings,
        )
        log.info(f"  Overall = {result.overall_score:.3f} | "
                 f"Passed = {result.passed_all}")
        return result

    def run_benchmark(
        self,
        test_cases  : list[dict],
        pipeline_fn : Callable[[str], dict],
    ) -> BenchmarkReport:
        """
        Chạy evaluation trên toàn bộ test set.

        test_cases format:
        [
          {
            "query"       : "nghỉ sinh được mấy tháng?",
            "ground_truth": "6 tháng theo Điều 34 Luật BHXH 2014",  # optional
          },
          ...
        ]

        pipeline_fn: hàm nhận query → dict có keys:
          "answer", "context", "chunks_texts"
        """
        import datetime
        log.info(f"\nBenchmark: {len(test_cases)} test cases")

        all_results: list[EvalResult] = []
        failed_cases: list[dict] = []

        for i, tc in enumerate(test_cases, 1):
            query        = tc["query"]
            ground_truth = tc.get("ground_truth")

            log.info(f"\n[{i}/{len(test_cases)}] {query[:60]}")

            try:
                # Chạy pipeline
                t0       = time.perf_counter()
                pipeline_output = pipeline_fn(query)
                pipeline_ms     = round((time.perf_counter() - t0) * 1000)

                answer       = pipeline_output.get("answer", "")
                context      = pipeline_output.get("context", "")
                chunks_texts = pipeline_output.get("chunks_texts", [])

                # Evaluate
                result = self.evaluate_single(
                    query        = query,
                    answer       = answer,
                    context      = context,
                    chunks_texts = chunks_texts,
                    ground_truth = ground_truth,
                )
                result.latency_ms["pipeline_ms"] = pipeline_ms
                all_results.append(result)

                if not result.passed_all:
                    failed_metrics = [
                        name for name, m in result.metrics.items()
                        if not m.passed and m.error is None
                    ]
                    failed_cases.append({
                        "query"         : query,
                        "overall_score" : result.overall_score,
                        "failed_metrics": failed_metrics,
                    })

            except Exception as e:
                log.error(f"  Pipeline lỗi cho '{query}': {e}")
                failed_cases.append({
                    "query"         : query,
                    "overall_score" : 0.0,
                    "failed_metrics": ["pipeline_error"],
                    "error"         : str(e),
                })

        # Tổng hợp report
        metric_names = ["faithfulness", "answer_relevancy",
                        "context_precision", "context_recall", "answer_correctness"]

        avg_scores, std_scores = {}, {}
        for name in metric_names:
            scores = [r.metrics[name].score
                      for r in all_results if name in r.metrics]
            if scores:
                avg_scores[name] = round(statistics.mean(scores), 4)
                std_scores[name] = round(statistics.stdev(scores) if len(scores) > 1 else 0.0, 4)

        # Latency
        latency_keys = set()
        for r in all_results:
            latency_keys.update(r.latency_ms.keys())
        avg_latency = {}
        for key in latency_keys:
            vals = [r.latency_ms[key] for r in all_results if key in r.latency_ms]
            if vals:
                avg_latency[key] = round(statistics.mean(vals), 1)

        report = BenchmarkReport(
            total_cases      = len(test_cases),
            passed_cases     = sum(1 for r in all_results if r.passed_all),
            avg_scores       = avg_scores,
            std_scores       = std_scores,
            avg_latency_ms   = avg_latency,
            failed_cases     = failed_cases,
            per_case_results = all_results,
            timestamp        = datetime.datetime.now().isoformat(),
        )
        report.print_summary()
        return report

    def save_report(self, report: BenchmarkReport, path: str):
        """Lưu report ra file JSON để track qua các version."""
        data = {
            "timestamp"     : report.timestamp,
            "summary"       : {
                "total_cases" : report.total_cases,
                "pass_rate"   : round(report.pass_rate, 4),
                "avg_scores"  : report.avg_scores,
                "std_scores"  : report.std_scores,
                "avg_latency" : report.avg_latency_ms,
            },
            "failed_cases"  : report.failed_cases,
            "per_case"      : [r.summary() for r in report.per_case_results],
        }
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2))
        log.info(f"Report saved → {path}")


# ─── BHXH TEST SET MẪU ───────────────────────────────────────────────────────

BHXH_TEST_CASES = [
    {
        "query"       : "Lao động nữ sinh con được nghỉ thai sản mấy tháng?",
        "ground_truth": "Lao động nữ sinh con được nghỉ thai sản 6 tháng theo Điều 34 Luật BHXH 2014. Trường hợp sinh đôi trở lên, từ con thứ hai mỗi con được nghỉ thêm 1 tháng.",
    },
    {
        "query"       : "Điều kiện để được hưởng chế độ hưu trí là gì?",
        "ground_truth": "Người lao động đủ điều kiện hưởng hưu trí khi đủ tuổi nghỉ hưu theo quy định và có thời gian đóng BHXH từ đủ 20 năm trở lên.",
    },
    {
        "query"       : "Mức hưởng chế độ ốm đau tính như thế nào?",
        "ground_truth": "Mức hưởng chế độ ốm đau bằng 75% mức tiền lương đóng BHXH của tháng liền kề trước khi nghỉ việc.",
    },
    {
        "query"       : "Người lao động đóng BHXH bao nhiêu phần trăm?",
        "ground_truth": "Người lao động đóng 8% tiền lương tháng vào quỹ hưu trí và tử tuất.",
    },
    {
        "query"       : "Thời gian hưởng trợ cấp thất nghiệp tối đa là bao lâu?",
        "ground_truth": "Thời gian hưởng trợ cấp thất nghiệp tối đa không quá 12 tháng với thời gian đóng từ đủ 36 tháng.",
    },
]


# ─── QUICK TEST ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    # Test chunk quality không cần LLM
    fake_chunks = [
        "Lao động nữ sinh con được nghỉ thai sản 6 tháng.",
        "Điều 34. Thời gian hưởng chế độ thai sản khi sinh con.",
        "Mức hưởng bằng 100% tiền lương bình quân tháng đóng BHXH của 6 tháng trước khi nghỉ.",
        "a)",  # chunk rác quá ngắn
        "Người lao động phải đóng BHXH từ đủ 6 tháng trở lên trong thời gian 12 tháng trước khi sinh con hoặc nhận con nuôi.",
    ]

    print("=== EV7: Chunk Quality Test ===")
    quality = evaluate_chunk_quality(fake_chunks)
    print(json.dumps(quality, ensure_ascii=False, indent=2))

    print("\n=== Test Cases mẫu ===")
    for tc in BHXH_TEST_CASES:
        print(f"  Q: {tc['query']}")
        print(f"  A: {tc['ground_truth'][:80]}...")
        print()

    print("evaluation.py loaded OK — cần LLM client để chạy đầy đủ.")