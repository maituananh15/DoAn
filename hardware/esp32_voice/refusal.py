"""Câu từ chối chuẩn và cách nhận diện câu trả lời thiếu thông tin."""

import unicodedata

REFUSAL_TEXT: str = (
    'Tôi chưa tìm thấy đủ thông tin trong tài liệu được cung cấp để kết luận '
    'chính xác về trường hợp này.'
)
REFUSAL_MARKERS: tuple[str, ...] = (
    'chưa tìm thấy', 'không tìm thấy', 'chưa đủ thông tin', 'không có thông tin',
    'chỉ hỗ trợ các câu hỏi về',
)


def is_refusal(text: str) -> bool:
    text = unicodedata.normalize('NFC', text).lower()
    return any(marker in text for marker in REFUSAL_MARKERS)
