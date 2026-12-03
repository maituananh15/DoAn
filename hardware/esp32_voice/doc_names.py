"""Tên chính thức của văn bản trong kho, dựng từ tên file ("Nghị-định-159-2025-NĐ-CP.docx" → "Nghị định số 159/2025/NĐ-CP").

Ngữ cảnh gửi Gemini ghi nguồn bằng tên file; lời nhắc cấm đọc tên file nên Gemini hay chỉ nói "Điều 5" hoặc
"Luật Bảo hiểm xã hội 2024". Đổi tên file thành tên có số hiệu để câu trả lời nêu được "theo Luật ... số .../...".
"""
import re

# Luật cần thêm tên gọi; văn bản khác chỉ cần loại + số hiệu.
_TITLES = {
    'Luật-41-2024-QH15': 'Luật Bảo hiểm xã hội số 41/2024/QH15',
    'Bộ-luật-45-2019-QH14': 'Bộ luật Lao động số 45/2019/QH14',
    'Luật-74-2025-QH15': 'Luật Việc làm số 74/2025/QH15',
    'Luật-84-2015-QH13': 'Luật An toàn, vệ sinh lao động số 84/2015/QH13',
    'Luật-113-2025-QH15': 'Luật Dân số số 113/2025/QH15',
    'Văn-bản-hợp-nhất-40-VBHN-VPQH': 'Luật Bảo hiểm y tế, Văn bản hợp nhất số 40/VBHN-VPQH',
}
_KINDS = ('Thông-tư-liên-tịch', 'Bộ-luật', 'Luật', 'Nghị-định', 'Nghị-quyết', 'Thông-tư', 'Quyết-định', 'Công-văn')
_MERGED = 'Nội-dung-hợp-nhất-'
_SOURCE = re.compile(r'(Nguồn:\s*)([^|\n]+?\.(?:docx|doc|pdf))', re.I)


def document_name(file_name: str) -> str:
    stem = re.sub(r'\.(?:docx|doc|pdf)$', '', file_name.strip(), flags=re.I).rstrip('-')
    if stem in _TITLES:
        return _TITLES[stem]
    merged = stem.startswith(_MERGED)
    body = stem[len(_MERGED):] if merged else stem
    for kind in _KINDS:
        if body.startswith(kind + '-'):
            parts = body[len(kind) + 1:].split('-')
            if not parts[0].isdigit():
                break
            # "159-2025-NĐ-CP" → "159/2025/NĐ-CP"; công văn không có năm: "890-BHXH-QLT" → "890/BHXH-QLT".
            has_year = len(parts) > 2 and re.fullmatch(r'(?:19|20)\d{2}', parts[1])
            head = parts[:2] if has_year else parts[:1]
            number = '/'.join(head + ['-'.join(parts[len(head):])])
            name = f'{kind.replace("-", " ")} số {number}'
            return name + (' (nội dung hợp nhất)' if merged else '')
    return stem


def name_sources(context: str) -> str:
    """Đổi tên file trong các dòng "Nguồn: ..." của ngữ cảnh thành tên văn bản có số hiệu."""
    return _SOURCE.sub(lambda match: match.group(1) + document_name(match.group(2)), context)
