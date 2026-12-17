"""Ghi đè lúc chạy hai bộ trừ điểm quá rộng của rag_system/post_retrieval.py (không sửa file gốc).

- Bộ "lịch sử" trừ 3 điểm mọi đoạn có "trước ngày <số>", "trước thời điểm"… → 397/8025 đoạn, phần lớn
  thuộc văn bản đang hiệu lực (vd. Điều 64 Luật 41/2024 bị trừ chỉ vì một vế "trước ngày 01 tháng 01 năm 2021").
  Sửa: chỉ coi là lịch sử đoạn thuộc điều "Quy định chuyển tiếp".
- Bộ "chủ đề" đoán chủ đề đoạn từ toàn văn → Điều 70 (BHXH một lần) bị xếp "hưu trí" vì nhắc "lương hưu".
  Sửa: lấy chủ đề theo tiêu đề Điều trước, chỉ dùng toàn văn khi tiêu đề không cho chủ đề.
"""
import logging

LOG = logging.getLogger('astrobot.scope_fix')
HISTORICAL_PATTERNS = [r'quy định chuyển tiếp']


def apply(post_module):
    post_module.HISTORICAL_CHUNK_PATTERNS = list(HISTORICAL_PATTERNS)
    detect = post_module._detect_topic
    chunk_score = post_module._chunk_score
    penalize_score = post_module.penalize_score

    def topic_consistency_check(query, chunks, penalty=3.0):
        query_topic = detect(query)
        if query_topic is None:
            return chunks
        for chunk in chunks:
            chunk_topic = detect(chunk.dieu or '') or detect(chunk.raw_text or '')
            if chunk_topic is not None and chunk_topic != query_topic:
                chunk.rerank_score = penalize_score(chunk.rerank_score, penalty)
        chunks.sort(key=chunk_score, reverse=True)
        return chunks

    post_module.topic_consistency_check = topic_consistency_check
    LOG.info('Đã ghi đè bộ trừ điểm lịch sử/chủ đề của post_retrieval')
