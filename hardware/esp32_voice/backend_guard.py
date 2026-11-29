"""Báo lỗi CSDL đúng nghĩa và chọn cấu hình tìm kiếm theo phần cứng (không cần torch)."""

DATABASE_DOWN_MESSAGE = ('Mất kết nối cơ sở dữ liệu luật (Qdrant). '
                         'Hãy chạy "docker start qdrant" rồi hỏi lại.')

PROFILES = {
    # Máy chỉ có CPU: ít ứng viên rerank, không mở rộng Điều (bỏ lần rerank thứ hai).
    'laptop': {'name': 'laptop', 'top_k': 5, 'candidate_mult': 2,
               'article_expansion': False, 'rerank_max_length': 512},
    'gpu': {'name': 'gpu', 'top_k': 8, 'candidate_mult': 4,
            'article_expansion': True, 'rerank_max_length': 1024},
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
