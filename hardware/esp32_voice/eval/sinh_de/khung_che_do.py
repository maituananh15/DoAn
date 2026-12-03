"""Oracle thai sản, ốm đau, BHYT độc lập với các bộ tính của Emily.

Căn cứ trích từ kb.jsonl, riêng Luật 113 đọc word/document.xml của DOCX.
Các câu đặt rõ điều kiện hưởng; mức tham chiếu là giả định trong câu hỏi.
"""
from datetime import date
from functools import partial

from .co_so import Khung, oracle, so


def thang_nghi_sinh(ngay_sinh, thu_tu):
    # KB Bộ luật 45/2019 Điều 139.1: "là 06 tháng".
    # DOCX Luật 113/2025 Điều 29.1: "trường hợp sinh con thứ hai ... 07 tháng";
    # Điều 30.1: hiệu lực "ngày 01 tháng 7 năm 2026".
    return 7 if date.fromisoformat(ngay_sinh) >= date(2026, 7, 1) and thu_tu == 2 else 6


def ngay_cha(ngay_sinh, thu_tu, so_con=1, mo=False, non=False):
    # KB Luật 41/2024 Điều 53.2: 5; mổ/dưới 32 tuần 7; đôi 10/14;
    # từ con thứ ba thêm 3 ngày. DOCX 113 Điều 29.2 sửa điểm c:
    # "vợ sinh đôi hoặc vợ sinh con thứ hai ... 10 ngày làm việc".
    if so_con >= 2:
        return (14 if mo else 10) + 3 * (so_con - 2)
    if date.fromisoformat(ngay_sinh) >= date(2026, 7, 1) and thu_tu == 2:
        return 10
    return 7 if mo or non else 5


def ngay_om(nam_dong, nang_nhoc=False):
    # KB Luật 41/2024 Điều 43.1: bình thường 30/40/60 theo <15,15..<30,>=30;
    # nghề thuộc danh mục nặng nhọc 40/50/70, không tính ngày nghỉ tuần/lễ/tết.
    return (30 if nam_dong < 15 else 40 if nam_dong < 30 else 60) + (10 if nang_nhoc else 0)


def tien_om(luong, ngay):
    # KB Luật 41/2024 Điều 45.1,2,5: lương tháng trước, "bằng 75%", "chia cho 24 ngày".
    return luong * 75 * ngay // 2400


def _slots(rng, **fixed):
    birth = date(rng.choice([2025, 2026, 2027]), rng.randint(1, 12), rng.randint(1, 28))
    if birth < date(2025, 7, 1):
        birth = birth.replace(month=birth.month + 6)
    salary = rng.randrange(4_000_000, 30_000_001, 200_000)
    slots = dict(xung_ho=rng.choice(['tôi', 'em', 'chị', 'mình']),
                 luong=salary, luong_chu=f'{salary:,}'.replace(',', '.'),
                 nam_dong=rng.randint(1, 40), so_ngay=rng.randint(1, 20),
                 ngay_sinh=birth.isoformat(), ngay=birth.strftime('%d/%m/%Y'),
                 thu_tu=rng.choice([1, 2, 3]), so_con=1, mo=False, non=False,
                 tham_chieu=rng.choice([2_000_000, 2_340_000, 2_500_000]),
                 tuoi_con=rng.randint(0, 6))
    slots.update(fixed)
    if slots.get('_sau_moc') is not None:
        after = slots['_sau_moc']
        birth = date(2026, rng.randint(7, 12) if after else rng.randint(1, 6), rng.randint(1, 28))
        slots.update(ngay_sinh=birth.isoformat(), ngay=birth.strftime('%d/%m/%Y'))
    if slots.get('_tuoi_con') == 'duoi_3':
        slots['tuoi_con'] = rng.randint(1, 2)
    elif slots.get('_tuoi_con') == 'tu_3':
        slots['tuoi_con'] = rng.randint(3, 6)
    return slots


def _nghi_me(s):
    return oracle([so(thang_nghi_sinh(s['ngay_sinh'], s['thu_tu']), 'tháng')],
                  'Khoản 1 Điều 53 Luật 41/2024; Điều 139 BLLĐ; Điều 29,30 Luật 113/2025/QH15',
                  'thoi_gian_nghi')


def _nghi_cha(s):
    return oracle([so(ngay_cha(s['ngay_sinh'], s['thu_tu'], s['so_con'], s['mo'], s['non']), 'ngày')],
                  'Khoản 2 Điều 53 Luật 41/2024; khoản 2 Điều 29, Điều 30 Luật 113/2025/QH15',
                  'thoi_gian_nghi')


def _tien_me(s):
    # KB Điều 59.1: "bằng 100% mức bình quân tiền lương ... 06 tháng gần nhất".
    return oracle([so(s['luong'])], 'Khoản 1 Điều 59 Luật 41/2024/QH15')


def _mot_lan_sinh(s):
    # KB Điều 58.4: "cho mỗi con ... bằng 02 lần mức tham chiếu".
    return oracle([so(2 * s['tham_chieu'] * s['so_con'])], 'Khoản 4 Điều 58 Luật 41/2024/QH15')


def _om_ngay(s):
    return oracle([so(ngay_om(s['nam_dong'], s['nang_nhoc']), 'ngày')],
                  'Khoản 1 Điều 43 Luật 41/2024/QH15', 'thoi_gian_nghi')


def _om_tien(s):
    return oracle([so(tien_om(s['luong'], s['so_ngay']))], 'Khoản 1,2,5 Điều 45 Luật 41/2024/QH15')


def _con_om(s):
    # KB Điều 44.1: "tối đa là 20 ngày nếu con dưới 03 tuổi";
    # "tối đa là 15 ngày nếu con từ đủ 03 tuổi đến dưới 07 tuổi".
    return oracle([so(20 if s['tuoi_con'] < 3 else 15, 'ngày')],
                  'Khoản 1 Điều 44 Luật 41/2024/QH15', 'thoi_gian_nghi')


def _bhyt(s):
    # KB VBHN40 Điều 22.1.a,đ,e: 100/95/80%; đối chiếu Điều 12:
    # trẻ dưới 6 (3.h), hộ nghèo (3.o), hưu (2.a), cận nghèo (4.a), khác 80%.
    # Chỉ hỏi mức theo nhóm ở cơ sở chuyên sâu đúng thủ tục, không hỏi ngoại lệ cơ sở ban đầu.
    return oracle([so(s['ty_le'], '%')], 'Khoản 1 Điều 22; Điều 12 VBHN 40/VBHN-VPQH', 'ty_le_huong')


KHUNG = []


def _add(id, topic, templates, answer, **fixed):
    KHUNG.append(Khung(id, topic, templates, partial(_slots, **fixed), answer))


for key, fixed in [('con_dau', dict(thu_tu=1)),
                   ('con_hai_truoc', dict(thu_tu=2, _sau_moc=False)),
                   ('con_hai_sau', dict(thu_tu=2, _sau_moc=True))]:
    _add('thai_nghi_' + key, 'thai_san', [
        '{xung_ho} sinh một bé là con thứ {thu_tu} ngày {ngay}, bắt đầu nghỉ thai sản từ ngày sinh, tổng được nghỉ mấy tháng?',
        'Lao động nữ đủ điều kiện BHXH sinh con thứ {thu_tu}, một bé ngày {ngay}, bắt đầu nghỉ cùng ngày thì thời gian nghỉ sinh là bao nhiêu tháng?',
        'Ngày {ngay} {xung_ho} bắt đầu nghỉ và sinh một con, đây là con thứ {thu_tu}, theo luật được nghỉ thai sản bao lâu?',
    ], _nghi_me, **fixed)

for key, fixed in [('thuong', dict(thu_tu=1, tinh_huong='sinh thường một con đủ tháng')),
                   ('mo', dict(thu_tu=1, mo=True, tinh_huong='sinh mổ một con đủ tháng')),
                   ('non', dict(thu_tu=1, non=True, tinh_huong='sinh thường một con ở tuần thứ 30')),
                   ('doi', dict(thu_tu=1, so_con=2, tinh_huong='sinh đôi thường, lần đầu sinh con')),
                   ('doi_mo', dict(thu_tu=1, so_con=2, mo=True, tinh_huong='sinh đôi phải phẫu thuật, lần đầu sinh con')),
                   ('ba', dict(thu_tu=1, so_con=3, tinh_huong='sinh ba thường, lần đầu sinh con')),
                   ('con_hai', dict(thu_tu=2, _sau_moc=True, tinh_huong='sinh thường một bé, là con thứ hai'))]:
    _add('thai_cha_' + key, 'thai_san', [
        'Tôi là chồng đang đóng BHXH bắt buộc, vợ {tinh_huong} ngày {ngay}, tôi được nghỉ mấy ngày làm việc?',
        'Vợ {tinh_huong} ngày {ngay}, người chồng đang tham gia bảo hiểm xã hội bắt buộc được nghỉ bao nhiêu ngày?',
        'Chế độ thai sản cho nam đang đóng BHXH: vợ {tinh_huong} vào {ngay}, bố được nghỉ bao lâu?',
    ], _nghi_cha, **fixed)

_add('thai_tien_thang', 'thai_san', [
    '{xung_ho} đủ điều kiện hưởng thai sản khi sinh con, lương bình quân đóng BHXH 6 tháng gần nhất {luong_chu} đồng thì trợ cấp mỗi tháng bao nhiêu?',
    'Tiền thai sản một tháng khi sinh con với bình quân lương đóng 6 tháng gần nhất {luong_chu} đồng, đã đủ điều kiện hưởng, tính giúp {xung_ho}.',
    'Sinh con đã đủ điều kiện nhận thai sản, bình quân 6 tháng tiền lương BHXH {luong_chu} đồng, trợ cấp tháng tính thế nào?',
], _tien_me)

_add('thai_tro_cap_mot_lan', 'thai_san', [
    'Đã đủ điều kiện hưởng trợ cấp một lần khi sinh {so_con} con, mức tham chiếu giả định {tham_chieu} đồng thì tổng nhận bao nhiêu?',
    '{xung_ho} đủ điều kiện trợ cấp một lần sinh {so_con} bé, nếu mức tham chiếu tháng sinh {tham_chieu} đồng thì tiền trợ cấp là bao nhiêu?',
    'Tính riêng trợ cấp một lần theo Điều 58 cho {so_con} con mới sinh, đủ điều kiện, mức tham chiếu giả sử {tham_chieu} đồng.',
], _mot_lan_sinh)

for heavy, key in [(False, 'thuong'), (True, 'nang_nhoc')]:
    _add('om_ngay_' + key, 'om_dau', [
        'Tôi làm công ty {cong_viec}, đóng BHXH {nam_dong} năm, ốm thông thường thì một năm nghỉ hưởng chế độ tối đa mấy ngày làm việc?',
        'Nghỉ ốm thông thường năm nay tối đa bao nhiêu ngày nếu đã đóng bảo hiểm xã hội {nam_dong} năm và làm việc {cong_viec}?',
        '{xung_ho} đóng BHXH {nam_dong} năm, làm việc {cong_viec}, chế độ ốm đau trong năm được bao nhiêu ngày, không hỏi bệnh dài ngày?',
    ], _om_ngay, nang_nhoc=heavy,
        cong_viec='nghề nặng nhọc thuộc danh mục' if heavy else 'trong điều kiện bình thường')

_add('om_tien', 'om_dau', [
    '{xung_ho} nghỉ ốm thông thường {so_ngay} ngày làm việc đủ điều kiện, lương đóng BHXH tháng trước {luong_chu} đồng, trợ cấp ốm đau bao nhiêu?',
    'Lương BHXH tháng liền trước {luong_chu} đồng, nghỉ ốm đau thông thường {so_ngay} ngày làm việc thì hưởng bao nhiêu tiền, đã đủ điều kiện?',
    'Tính tiền chế độ ốm đau thông thường cho {xung_ho}: {so_ngay} ngày làm việc, lương đóng tháng trước {luong_chu} đồng, hồ sơ hợp lệ.',
], _om_tien)

for key in ['duoi_3', 'tu_3']:
    _add('om_con_' + key, 'om_dau', [
        'Tôi đang đóng BHXH bắt buộc, con {tuoi_con} tuổi bị ốm, mỗi năm nghỉ chăm con hưởng chế độ tối đa mấy ngày làm việc?',
        'Chế độ con ốm: bé {tuoi_con} tuổi, cha mẹ đóng BHXH bắt buộc thì riêng mỗi người được nghỉ chăm con mấy ngày mỗi năm?',
        'Con của {xung_ho} {tuoi_con} tuổi bị ốm, {xung_ho} đóng BHXH bắt buộc thì thời gian nghỉ chăm bé tối đa trong năm là bao nhiêu ngày?',
    ], _con_om, _tuoi_con=key)

for key, group, rate in [('lao_dong', 'người lao động công ty chỉ thuộc nhóm thông thường', 80),
                          ('huu', 'người đang hưởng lương hưu, không thuộc nhóm hưởng cao hơn', 95),
                          ('tre', 'trẻ em 4 tuổi', 100),
                          ('ngheo', 'người thuộc hộ nghèo', 100),
                          ('can_ngheo', 'người thuộc hộ cận nghèo, không thuộc nhóm hưởng cao hơn', 95)]:
    _add('bhyt_' + key, 'bhyt', [
        '{xung_ho} hỏi mức hưởng BHYT của {nhom}, khám nội trú đúng thủ tục tại cơ sở chuyên sâu thì được thanh toán bao nhiêu phần trăm trong phạm vi quyền lợi?',
        'Đối tượng {nhom} có mức hưởng bảo hiểm y tế theo nhóm là bao nhiêu phần trăm, điều trị nội trú cơ sở chuyên sâu đúng tuyến?',
        'BHYT chi trả theo mức của nhóm nào cho {nhom}, tỷ lệ bao nhiêu khi nội trú đúng tuyến chuyên sâu, chưa đủ 5 năm liên tục?',
    ], _bhyt, nhom=group, ty_le=rate)
