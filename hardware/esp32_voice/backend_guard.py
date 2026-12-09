"""Báo lỗi CSDL đúng nghĩa và chọn cấu hình tìm kiếm theo phần cứng (không cần torch)."""

DATABASE_DOWN_MESSAGE = ('Mất kết nối cơ sở dữ liệu luật (Qdrant). '
                         'Hãy chạy "docker start qdrant" rồi hỏi lại.')

PROFILES = {
    # retrieve_top_k: số đoạn giữ sau rerank (AdaptiveRAG); ứng viên rerank = retrieve_top_k × candidate_mult.
    # Máy chỉ có CPU: ít ứng viên, không mở rộng Điều (bỏ lần rerank thứ hai).
    'laptop': {'name': 'laptop', 'retrieve_top_k': 16, 'candidate_mult': 2,
               'article_expansion': False, 'rerank_max_length': 512, 'rerank_batch': 8},
    'gpu': {'name': 'gpu', 'retrieve_top_k': 16, 'candidate_mult': 4,
            'article_expansion': True, 'rerank_max_length': 1024, 'rerank_batch': 8},
}


class DatabaseUnavailable(RuntimeError):
    pass


def qdrant_ping(client):
    try:
        client.get_collections()
        return True
    except Exception:
        return False


def guard_retrieve(retrieve, ping):
    """Không để Qdrant tắt bị hiểu nhầm thành 'không tìm thấy thông tin'."""
    def guarded(**kwargs):
        result = retrieve(**kwargs)
        if result.n_returned == 0 and not ping():
            raise DatabaseUnavailable(DATABASE_DOWN_MESSAGE)
        return result
    return guarded


def choose_profile(cuda_available, override=''):
    if override:
        if override not in PROFILES:
            raise ValueError(f'ASTROBOT_PROFILE phải là {"/".join(PROFILES)}, không phải {override!r}')
        return dict(PROFILES[override])
    return dict(PROFILES['gpu' if cuda_available else 'laptop'])
