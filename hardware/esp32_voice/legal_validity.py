"""Hiệu lực văn bản trong kho luật và mốc ngày dùng để lọc khi tìm kiếm.

Ngày lưu dạng số yyyymmdd. hl_tu: bắt đầu hiệu lực (0 = không rõ),
hl_den: hết hiệu lực (99991231 = còn hiệu lực). loai_tl: van_ban | du_thao.

Kho chỉ giữ văn bản đang áp dụng (rag_system/db_bhxh, xếp theo loại văn bản).
Ngày bắt đầu lấy từ điều "Hiệu lực thi hành" của chính văn bản; văn bản không
có điều đó (công văn, quyết định nghiệp vụ) ghi xac_dinh='chua_ro' và vẫn coi là
còn hiệu lực, để bộ lọc không bỏ nhầm văn bản đang dùng.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import re
import unicodedata

IN_FORCE = 99991231

# Khóa: tên tệp bỏ dấu, viết thường. Giá trị: (hl_tu, ghi chú).
EFFECTIVE = {
    'bo-luat-45-2019': (20210101, 'Bộ luật Lao động 2019'),
    'luat-35-2018': (20190101, ''), 'luat-41-2024': (20250701, 'Luật BHXH 2024'),
    'luat-74-2025': (20260101, 'Luật Việc làm 2025'), 'luat-84-2015': (20160701, 'Luật An toàn, vệ sinh lao động'),
    'luat-113-2025': (20260701, 'Luật Dân số; điểm c, d khoản 1 Điều 14 từ 01/01/2027'),
    'nghi-quyet-78-2025': (20250701, ''),
    'nghi-dinh-135-2020': (20210101, 'Tuổi nghỉ hưu; khoản 2 Điều 3, khoản 1 và 3 Điều 7, khoản 2 Điều 8 '
                           'bị NĐ 158/2025 bãi bỏ'),
    'nghi-dinh-158-2025': (20250701, ''), 'nghi-dinh-159-2025': (20250701, ''),
    'nghi-dinh-161-2026': (20260701, 'Lương cơ sở'), 'nghi-dinh-162-2026': (20260701, 'Điều chỉnh lương hưu'),
    'nghi-dinh-164-2025': (20250701, ''), 'nghi-dinh-176-2025': (20250701, ''),
    'nghi-dinh-188-2025': (20250815, 'Một số điều áp dụng từ 01/7/2025'),
    'nghi-dinh-197-2025': (20250707, ''), 'nghi-dinh-233-2025': (20250701, 'Áp dụng từ 01/7/2025'),
    'nghi-dinh-274-2025': (20251130, ''), 'nghi-dinh-283-2026': (20260910, ''),
    'nghi-dinh-293-2025': (20260101, 'Lương tối thiểu vùng'),
    'nghi-dinh-374-2025': (20260101, ''), 'nghi-dinh-85-2026': (20260510, ''),
    'noi-dung-hop-nhat-thong-tu-01-2020-tt-btc': (20200220, ''),
    'noi-dung-hop-nhat-thong-tu-15-2016-tt-byt': (20160701, 'Sửa đổi bởi TT 02/2023/TT-BYT'),
    'noi-dung-hop-nhat-thong-tu-37-2021': (20220315, ''),
    'van-ban-hop-nhat-40-vbhn-vpqh': (20090701, 'Luật BHYT hợp nhất, gồm các lần sửa đổi tới 2026'),
    'quyet-dinh-313-qd-bhxh': (20260401, ''), 'quyet-dinh-613-qd-ttg': (20100701, ''),
    'quyet-dinh-688-qd-bhxh': (20210701, ''),
    'thong-tu-01-2025-tt-byt': (20250101, ''), 'thong-tu-02-2023-tt-byt': (20230401, ''),
    'thong-tu-102-2018-tt-btc': (20190101, ''), 'thong-tu-11-2025-tt-bnv': (20250701, ''),
    'thong-tu-12-2025-tt-bnv': (20250701, ''), 'thong-tu-19-2018': (20181215, ''),
    'thong-tu-19-2021': (20220130, ''), 'thong-tu-20-2020-tt-btc': (20200520, ''),
    'thong-tu-24-2020-tt-btc': (20200530, ''), 'thong-tu-25-2025-tt-byt': (20250701, ''),
    'thong-tu-28-2021': (20220301, ''), 'thong-tu-30-2019': (20200212, ''),
    'thong-tu-88-2025-tt-bca': (20251001, ''), 'thong-tu-lien-tich-11-2014': (20140419, ''),
}
DRAFT = re.compile(r'du ?thao|so sanh|bc tong hop|y kien thao luan|tiep thu giai trinh|\bdt luat')
YEAR_WORDS = r'(?:năm|trong năm|vào năm|từ năm|đến năm)'

_as_of = ContextVar('astrobot_as_of', default=None)


def _plain(text):
    text = unicodedata.normalize('NFD', text.lower()).replace('đ', 'd')
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def classify(source_file):
    name = _plain(source_file)
    if DRAFT.search(name):
        return dict(loai_tl='du_thao', hl_tu=0, hl_den=0, xac_dinh='chinh_thuc',
                    ghi_chu='Dự thảo/so sánh/báo cáo: không dùng để trả lời')
    for key, (start, note) in EFFECTIVE.items():
        if name.startswith(key):
            return dict(loai_tl='van_ban', hl_tu=start, hl_den=IN_FORCE, xac_dinh='chinh_thuc', ghi_chu=note)
    years = re.findall(r'(?<!\d)(19[4-9]\d|20[0-2]\d)(?!\d)', name)
    start = int(years[0]) * 10000 + 101 if years else 0
    return dict(loai_tl='van_ban', hl_tu=start, hl_den=IN_FORCE, xac_dinh='chua_ro',
                ghi_chu='Văn bản không có điều hiệu lực thi hành; coi là đang áp dụng, cần người rà soát')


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
