"""Payload truy xuất từ engine đang chạy; không gọi generation hay tính facts."""
import math

from adaptive_rag import K_BY_KIND
from query_router import classify, expand_terms
from question_text import clean_question


def _get(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def retrieve_payload(engine, text: str) -> dict:
    text = clean_question(text)
    kind = classify(text, False)
    queries = [expand_terms(text)]
    found = engine._retrieve(queries, K_BY_KIND[kind])
    chunks = []
    for chunk in found.chunks if found is not None else []:
        original = _get(chunk, 'original', chunk)
        payload = _get(original, 'payload', original) or {}
        score = _get(original, 'rerank_score')
        score = float(score) if score is not None else None
        chunks.append({'dieu': _get(payload, 'dieu', '') or '',
                       'file': _get(payload, 'source_file', '') or '',
                       'score': score if score is not None and math.isfinite(score) else None})
    return {'question': text, 'kind': kind, 'chunks': chunks}
