"""Hiệu lực văn bản trong kho luật và mốc ngày dùng để lọc khi tìm kiếm.

Ngày lưu dạng số yyyymmdd. hl_tu: bắt đầu hiệu lực (0 = không rõ),
hl_den: hết hiệu lực (99991231 = còn hiệu lực). loai_tl: van_ban | du_thao.

Văn bản cũ không có trong danh sách chính thức được *ước tính*: văn bản BHXH
hết hiệu lực khi Luật BHXH 2024 có hiệu lực (01/7/2025); văn bản bảo hiểm thất
nghiệp theo Luật Việc làm 2013 hết khi Luật Việc làm 2025 có hiệu lực (01/01/2026).
Danh sách và lý do được xuất ra báo cáo để người phụ trách rà soát.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import re
import unicodedata

IN_FORCE = 99991231
LAW_2024_START = 20250701
EMPLOYMENT_2025_START = 20260101

# Văn bản tải chính thức ngày 14/11 và 26/11/2026 (rag_system/data_luat_moi, xem NGUON.json).
OFFICIAL = {
    '01_vbhn-19-2026': (20260212, IN_FORCE, 'Luật BHXH hợp nhất 19/VBHN-VPQH'),
    '02_luat-41-2024': (20250701, 20260212, 'Bản gốc Luật 41/2024; đọc bản hợp nhất từ 12/02/2026'),
    '03_nd-158-2025': (20250701, IN_FORCE, ''), '04_nd-159-2025': (20250701, IN_FORCE, ''),
    '05_nd-176-2025': (20250701, IN_FORCE, ''), '06_nd-274-2025': (20251130, IN_FORCE, ''),
    '07_nq-78-2025': (20250701, IN_FORCE, ''),
    '08_nd-157-2025': (20250701, IN_FORCE, ''), '09_luat-74-2025': (20260101, IN_FORCE, ''),
    '10_nd-374-2025': (20260101, IN_FORCE, ''), '11_tt-11-2025': (20250701, IN_FORCE, ''),
    # Bổ sung ngày 26/11/2026.
    '12_vbhn-40-2026': (20260316, IN_FORCE, 'Luật BHYT hợp nhất 40/VBHN-VPQH'),
    '13_tt-12-2025': (20250701, IN_FORCE, ''), '14_nd-188-2025': (20250815, IN_FORCE, ''),
    '15_tt-25-2025': (20250701, IN_FORCE, ''), '16_nd-293-2025': (20260101, IN_FORCE, 'Lương tối thiểu vùng'),
    '17_nd-161-2026': (20260701, IN_FORCE, 'Lương cơ sở'),
}
# Văn bản cũ trong kho vẫn còn hiệu lực.
STILL_IN_FORCE = {
    'bo lua lao dong so 45-2019': (20210101, 'Bộ luật Lao động 2019'),
    'nd 135-20 tuoi nghi huu': (20210101, 'NĐ 135/2020 tuổi nghỉ hưu'),
    'cv 362-21 hd tuoi nghi huu 135': (20210101, 'Công văn hướng dẫn NĐ 135/2020'),
    'thong tu so 15.2016.tt-byt': (20160701, 'TT 15/2016/TT-BYT bệnh nghề nghiệp (sửa đổi bởi TT 02/2023)'),
}
DRAFT = re.compile(r'du ?thao|so sanh|bc tong hop|y kien thao luan|tiep thu giai trinh|\bdt luat')
UNEMPLOYMENT = re.compile(r'luat vl|bhtn|that nghiep|viec lam')
YEAR_WORDS = r'(?:năm|trong năm|vào năm|từ năm|đến năm)'

_as_of = ContextVar('astrobot_as_of', default=None)


def _plain(text):
    text = unicodedata.normalize('NFD', text.lower()).replace('đ', 'd')
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def classify(source_file):
    name = _plain(source_file)
    for key, (start, end, note) in OFFICIAL.items():
        if name.startswith(key):
            return dict(loai_tl='van_ban', hl_tu=start, hl_den=end, xac_dinh='chinh_thuc', ghi_chu=note)
    if DRAFT.search(name):
        return dict(loai_tl='du_thao', hl_tu=0, hl_den=0, xac_dinh='chinh_thuc',
                    ghi_chu='Dự thảo/so sánh/báo cáo: không dùng để trả lời')
    for key, (start, note) in STILL_IN_FORCE.items():
        if name.startswith(key):
            return dict(loai_tl='van_ban', hl_tu=start, hl_den=IN_FORCE, xac_dinh='chinh_thuc', ghi_chu=note)
    years = re.findall(r'(?<!\d)(19[4-9]\d|20[0-2]\d)(?!\d)', name)
    start = int(years[-1]) * 10000 + 101 if years else 0
    if UNEMPLOYMENT.search(name):
        return dict(loai_tl='van_ban', hl_tu=start, hl_den=EMPLOYMENT_2025_START, xac_dinh='uoc_tinh',
                    ghi_chu='Bảo hiểm thất nghiệp theo luật cũ; thay bởi Luật Việc làm 2025')
    return dict(loai_tl='van_ban', hl_tu=start, hl_den=LAW_2024_START, xac_dinh='uoc_tinh',
                ghi_chu='Văn bản BHXH trước Luật 2024; ước tính hết hiệu lực 01/7/2025')


def question_date(text, today=None):
    """Mốc ngày để chọn văn bản: năm đã qua được nêu rõ → cuối năm đó, còn lại → hôm nay."""
    today = today or date.today()
    match = re.search(rf'{YEAR_WORDS}\s+((?:19|20)\d{{2}})\b', text, flags=re.IGNORECASE)
    if match and int(match.group(1)) < today.year:
        return int(match.group(1)) * 10000 + 1231
    return today.year * 10000 + today.month * 100 + today.day


def current_as_of():
    value = _as_of.get()
    return value if value is not None else question_date('')


@contextmanager
def use_as_of(value):
    token = _as_of.set(value)
    try:
        yield
    finally:
        _as_of.reset(token)


def validity_conditions(as_of):
    return {'must': [('hl_tu', 'lte', as_of), ('hl_den', 'gt', as_of)],
            'must_not': [('loai_tl', 'du_thao')]}


def plan_tags(file_counts):
    plan = []
    for source_file in sorted(file_counts):
        info = classify(source_file)
        plan.append({'source_file': source_file, 'chunks': file_counts[source_file],
                     'payload': {k: info[k] for k in ('loai_tl', 'hl_tu', 'hl_den')},
                     'xac_dinh': info['xac_dinh'], 'ghi_chu': info['ghi_chu']})
    return plan
