"""Oracle độc lập, căn cứ các đoạn luật trong kho luật đã nạp (kb.jsonl).

Mỗi hàm oracle dẫn điều khoản ở ngay phần tính. Không nhập bộ tính Emily.
Các mức tham chiếu được cho trong câu là giả định, không khẳng định mức hiện hành.
"""
from datetime import date
from functools import partial

from .co_so import Khung, oracle, so


def ty_le_huu(gioi, nam_dong):
    # KB Luật-41-2024-QH15, Điều 66 khoản 1: nữ 45%/15 năm;
    # nam 40%/15 năm +1%/năm đến dưới 20; 45%/20 +2%/năm; trần 75%.
    if nam_dong < 15:
        raise ValueError('Tình huống tính tỷ lệ cần đủ ít nhất 15 năm đóng')
    if gioi not in ('nam', 'nữ'):
        raise ValueError('Giới phải là nam hoặc nữ')
    rate = (45 + 2 * (nam_dong - 15) if gioi == 'nữ' else
            40 + nam_dong - 15 if nam_dong < 20 else 45 + 2 * (nam_dong - 20))
    return min(75, rate)


def tuoi_huu_thang(gioi, nam):
    # KB Bộ-luật-45-2019-QH14, Điều 169 khoản 2: từ 2021 nam 60t3,
    # nữ 55t4; mỗi năm tăng 3/4 tháng, tối đa 62/60 tuổi.
    # Chỉ tính mốc đủ tuổi theo Điều 169; ngày hưởng lương hưu và nghề đặc biệt
    # theo các phụ lục NĐ 135/2020 (có trong kho từ 10/12/2026) không suy diễn ở đây.
    if nam < 2021 or gioi not in ('nam', 'nữ'):
        raise ValueError('Ngoài phạm vi lộ trình')
    base, step, cap = (720, 3, 744) if gioi == 'nam' else (660, 4, 720)
    return min(cap, base + (nam - 2020) * step)


def moc_du_tuoi(gioi, nam_sinh, thang_sinh):
    # Cùng căn cứ Điều 169: tìm tháng sớm nhất tuổi đạt lộ trình năm đó.
    for year in range(max(2021, nam_sinh + 55), nam_sinh + 64):
        for month in range(1, 13):
            age = (year - nam_sinh) * 12 + month - thang_sinh
            if age >= tuoi_huu_thang(gioi, year):
                return year, month
    raise ValueError('Không tìm thấy tháng đủ tuổi')


def thang_that_nghiep(thang_dong):
    # KB Luật-74-2025-QH15 Điều 39 khoản 2: 12..36 ->3 tháng;
    # sau đó thêm đủ 12 -> thêm 1, tối đa 12 tháng.
    if thang_dong < 12:
        raise ValueError('Chưa đủ thời gian đóng để tính số tháng hưởng')
    return min(12, 3 + max(0, thang_dong - 36) // 12)


def _slots(rng, **fixed):
    sex = fixed.get('gioi', rng.choice(['nam', 'nữ']))
    salary = rng.randrange(4_000_000, 30_000_001, 100_000)
    year = rng.choice([2026, 2027])
    birth = rng.randint(1964, 1967) if sex == 'nam' else rng.randint(1968, 1972)
    result = dict(gioi=sex, xung_ho='anh' if sex == 'nam' else 'chị',
                  tuoi=rng.randint(18, 75), nam_dong=rng.randint(15, 40),
                  luong=salary, luong_chu=f'{salary:,}'.replace(',', '.'),
                  nam=year, ngay=date(year, rng.randint(1, 12), rng.randint(1, 28)).strftime('%d/%m/%Y'),
                  nam_sinh=birth, thang_sinh=rng.randint(1, 12),
                  thang_thieu=rng.randint(1, 18), thang_dong=rng.randint(12, 180),
                  truoc=rng.randint(1, 10), sau=rng.randint(1, 11),
                  tham_chieu=rng.choice([2_000_000, 2_340_000, 2_500_000]),
                  nhom=rng.choice(['hộ nghèo', 'hộ cận nghèo', 'người dân tộc thiểu số', 'đối tượng khác']))
    result.update(fixed)
    return result


def _rate(s):
    return oracle([so(ty_le_huu(s['gioi'], s['nam_dong']), '%')],
                  'Khoản 1 Điều 66 Luật 41/2024/QH15', 'ty_le_huong')


def _pension(s):
    # Điều 66 khoản 1: tỷ lệ nhân mức bình quân tiền lương.
    return oracle([so(s['luong'] * ty_le_huu(s['gioi'], s['nam_dong']) // 100)],
                  'Khoản 1 Điều 66 Luật 41/2024/QH15')


def _age(s):
    years, months = divmod(tuoi_huu_thang(s['gioi'], s['nam']), 12)
    return oracle([so(years, 'tuổi')] + ([so(months, 'tháng')] if months else []),
                  'Khoản 2 Điều 169 Bộ luật Lao động 45/2019/QH14', 'tuoi_nghi_huu')


def _birth(s):
    year, month = moc_du_tuoi(s['gioi'], s['nam_sinh'], s['thang_sinh'])
    return oracle([[f'{month:02d}/{year}', f'{month}/{year}',
                    f'tháng {month} năm {year}', f'tháng {month:02d} năm {year}']],
                  'Khoản 2 Điều 169 Bộ luật Lao động 45/2019/QH14', 'tuoi_nghi_huu')


def _short(s):
    # KB Luật 41 Điều 64 khoản 1: đủ 15 năm; Điều 33 khoản 7:
    # thiếu <=6 tháng được đóng tiếp một lần; >6 tháng có quyền đóng tự nguyện.
    group = ['đóng tiếp một lần', 'đóng một lần', 'đóng bù'] if s['thang_thieu'] <= 6 else ['tự nguyện']
    return oracle([group], 'Khoản 1 Điều 64; khoản 7 Điều 33 Luật 41/2024/QH15', 'thieu_nam_dong')


def _follow_slots(rng):
    s = _slots(rng)
    s['lich_su'] = [dict(role='user', content=f"Tôi là {s['gioi']}, đủ tuổi hưu, đóng BHXH {s['nam_dong']} năm."),
                      dict(role='assistant', content='Bạn muốn hỏi tỷ lệ hay số tiền lương hưu?')]
    return s


def _withdraw(s):
    # KB Luật 41 Điều 70 khoản 3: 1,5 tháng mỗi năm trước 2014, 2 tháng từ 2014.
    return oracle([so(s['luong'] * (3 * s['truoc'] + 4 * s['sau']) // 2)],
                  'Khoản 3 Điều 70 Luật 41/2024/QH15')


def _unemployment_money(s):
    # KB Luật 74 Điều 39 khoản 1: 60%, trần 5 lần lương tối thiểu vùng.
    # Câu hỏi đặt rõ trường hợp dưới trần nên không đoán số lương tối thiểu.
    return oracle([so(s['luong'] * 60 // 100)], 'Khoản 1 Điều 39 Luật 74/2025/QH15')


def _unemployment_months(s):
    return oracle([so(thang_that_nghiep(s['thang_dong']), 'tháng')],
                  'Khoản 2 Điều 39 Luật 74/2025/QH15', 'thoi_gian_huong')


def _unemployment_conditions(_):
    # KB Luật 74 Điều 38 khoản 1 điểm b: hợp đồng >=12 tháng, 12 trong 24.
    return oracle([so(12, 'tháng'), so(24, 'tháng')],
                  'Điểm b khoản 1 Điều 38 Luật 74/2025/QH15', 'dieu_kien')


def _unemployment_deadline(_):
    # KB Luật 74 Điều 38 khoản 1 điểm c: nộp trong 03 tháng từ chấm dứt.
    return oracle([so(3, 'tháng')], 'Điểm c khoản 1 Điều 38 Luật 74/2025/QH15', 'han_nop')


def _voluntary(s):
    # KB Luật 41 Điều 36 khoản 1: 22% thu nhập lựa chọn.
    return oracle([so(s['luong'] * 22 // 100)], 'Khoản 1 Điều 36 Luật 41/2024/QH15')


def _voluntary_min(_):
    # KB Luật 41 Điều 31 khoản 2: thấp nhất bằng chuẩn hộ nghèo nông thôn.
    # Không có số chuẩn được xác minh cho tất cả 2025..2027, giữ định tính.
    return oracle([['chuẩn hộ nghèo', 'chuẩn nghèo'], ['nông thôn']],
                  'Khoản 2 Điều 31 Luật 41/2024/QH15', 'muc_dong_thap_nhat')


def _support(s):
    # KB NĐ 159/2025 Điều 5 khoản 1: 50/40/30/20% trên mức đóng theo chuẩn nghèo.
    rate = {'hộ nghèo': 50, 'hộ cận nghèo': 40, 'người dân tộc thiểu số': 30, 'đối tượng khác': 20}[s['nhom']]
    return oracle([so(rate, '%')], 'Khoản 1 Điều 5 Nghị định 159/2025/NĐ-CP', 'ty_le_ho_tro')


def _funeral(s):
    # KB Luật 41 Điều 85 khoản 2: 10 lần mức tham chiếu tháng chết.
    return oracle([so(10 * s['tham_chieu'])], 'Khoản 2 Điều 85 Luật 41/2024/QH15')


def _survivor(s):
    # KB Luật 41 Điều 87 khoản 1: 50%, không có người trực tiếp nuôi dưỡng 70%.
    return oracle([so(s['tham_chieu'] * (70 if s['khong_nuoi'] else 50) // 100)],
                  'Khoản 1 Điều 87 Luật 41/2024/QH15')


def _contribution(s, kind):
    # KB Luật 41 Điều 33 khoản 1: BHXH 8%; NĐ 188/2025 Điều 6.1.a:
    # BHYT 4,5% chia NLĐ 1/3 ->1,5%; NĐ 374/2025 Điều 4.1: BHTN 1%.
    rates = {'bhxh': (8, 100, 'Điểm a khoản 1 Điều 33 Luật 41/2024/QH15'),
             'bhyt': (15, 1000, 'Điểm a khoản 1 Điều 6 Nghị định 188/2025/NĐ-CP'),
             'bhtn': (1, 100, 'Khoản 1 Điều 4 Nghị định 374/2025/NĐ-CP')}
    num, den, law = rates[kind]
    return oracle([so(s['luong'] * num // den)], law)


KHUNG = []


def _add(id, topic, samples, answer, **fixed):
    KHUNG.append(Khung(id, topic, samples, partial(_slots, **fixed), answer))


for sex, key in [('nam', 'nam'), ('nữ', 'nu')]:
    _add('huu_ty_le_' + key, 'huu_tri', [
        'Tôi là {gioi}, đủ tuổi nghỉ hưu năm {nam}, đóng BHXH {nam_dong} năm thì tỷ lệ lương hưu bao nhiêu phần trăm?',
        '{xung_ho} đóng bảo hiểm xã hội tròn {nam_dong} năm, là {gioi}, đã đủ tuổi hưu, được hưởng tỷ lệ bao nhiêu?',
        'Người lao động {gioi} đã đủ tuổi hưu và có {nam_dong} năm đóng thì lương hưu được mấy phần trăm?',
    ], _rate, gioi=sex)
_add('huu_tien', 'huu_tri', [
    'Tôi là {gioi} đủ tuổi hưu, đóng BHXH {nam_dong} năm, bình quân lương đóng sau điều chỉnh {luong_chu} đồng thì lương hưu tháng bao nhiêu?',
    '{xung_ho} là {gioi}, {nam_dong} năm đóng, bình quân tiền lương BHXH đã điều chỉnh {luong_chu} đồng, đủ tuổi thì nhận lương hưu bao nhiêu tiền?',
    'Tính lương hưu cho {gioi} đủ tuổi, tròn {nam_dong} năm BHXH, mức bình quân lương đã điều chỉnh {luong_chu} đồng giúp tôi.',
], _pension)
_add('huu_tuoi_nam', 'huu_tri', [
    'Năm {nam}, {gioi} làm việc bình thường đủ bao nhiêu tuổi thì nghỉ hưu?',
    'Tuổi nghỉ hưu bình thường của lao động {gioi} năm {nam} là mấy tuổi mấy tháng?',
    'Cho tôi hỏi mốc tuổi hưu năm {nam} với {gioi}, không làm nghề nặng nhọc?',
], _age)
_add('huu_nam_sinh', 'huu_tri', [
    'Tôi là {gioi} sinh tháng {thang_sinh}/{nam_sinh}, làm việc bình thường thì tháng năm nào đủ tuổi nghỉ hưu?',
    '{xung_ho} sinh tháng {thang_sinh} năm {nam_sinh}, giới {gioi}, không làm nghề nặng nhọc, khi nào đủ tuổi hưu?',
    'Người {gioi} sinh {thang_sinh}/{nam_sinh} làm việc bình thường đủ tuổi nghỉ hưu vào tháng năm nào?',
], _birth)
_add('huu_thieu_thang', 'huu_tri', [
    'Tôi đủ tuổi hưu, BHXH bắt buộc còn thiếu {thang_thieu} tháng mới đủ 15 năm, đóng tiếp thế nào?',
    '{xung_ho} vừa nghỉ việc, đủ tuổi hưu nhưng thiếu {thang_thieu} tháng để đủ 15 năm BHXH thì bù thế nào?',
    'Đã đủ tuổi nghỉ hưu mà đóng bắt buộc thiếu {thang_thieu} tháng so với 15 năm, có cách nào đóng cho đủ?',
], _short)
KHUNG.append(Khung('huu_hoi_tiep', 'huu_tri', [
    'Vậy tỷ lệ được bao nhiêu?', 'Còn phần trăm thì sao?', 'Thế được mấy phần trăm?',
], _follow_slots, _rate))
for key, fixed in [('truoc', dict(sau=0)), ('sau', dict(truoc=0)), ('hon_hop', {})]:
    _add('rut_' + key, 'rut_mot_lan', [
        'Tôi đủ điều kiện rút BHXH một lần, đóng tròn {truoc} năm trước 2014 và {sau} năm từ 2014, bình quân lương đã điều chỉnh {luong_chu} đồng thì nhận bao nhiêu?',
        'Tính tiền bảo hiểm xã hội một lần: {truoc} năm trước 2014, {sau} năm sau 2013, lương bình quân sau điều chỉnh {luong_chu} đồng, đã đủ điều kiện rút.',
        '{xung_ho} đủ điều kiện hưởng BHXH một lần, có {truoc} năm trước 2014 và {sau} năm từ 2014 trở đi, lương bình quân đã điều chỉnh {luong_chu} đồng, tính giúp số tiền.',
    ], _withdraw, **fixed)
_add('that_nghiep_tien', 'that_nghiep', [
    'Năm {nam}, đủ điều kiện hưởng thất nghiệp, bình quân lương đóng 6 tháng cuối {luong_chu} đồng, giả sử chưa chạm trần thì nhận bao nhiêu mỗi tháng?',
    'Tiền trợ cấp thất nghiệp năm {nam} tính ra sao nếu lương bình quân 6 tháng đóng gần nhất {luong_chu} đồng, đã đủ điều kiện và không vượt trần?',
    '{xung_ho} đủ điều kiện hưởng bảo hiểm thất nghiệp năm {nam}, lương bình quân 6 tháng gần nhất {luong_chu} đồng; dưới mức trần thì tiền tháng là bao nhiêu?',
], _unemployment_money)
_add('that_nghiep_thang', 'that_nghiep', [
    'Năm {nam} tôi đủ điều kiện hưởng thất nghiệp, đã đóng {thang_dong} tháng chưa dùng lần nào thì được mấy tháng trợ cấp?',
    '{xung_ho} đóng BHTN tổng {thang_dong} tháng chưa hưởng, đủ điều kiện năm {nam} thì được nhận trong bao lâu?',
    'Có {thang_dong} tháng bảo hiểm thất nghiệp còn bảo lưu và đủ điều kiện, năm {nam} được hưởng bao nhiêu tháng?',
], _unemployment_months)
_add('that_nghiep_dieu_kien', 'that_nghiep', [
    'Năm {nam}, hợp đồng không xác định thời hạn, phải đóng BHTN bao nhiêu tháng trong thời gian nào trước nghỉ việc để đủ điều kiện?',
    'Điều kiện về số tháng đóng bảo hiểm thất nghiệp năm {nam} cho hợp đồng từ 12 tháng trở lên là gì?',
    'Tôi làm hợp đồng dài hạn, năm {nam} nghỉ việc thì cần đủ bao nhiêu tháng đóng thất nghiệp trong khoảng nào?',
], _unemployment_conditions)
_add('that_nghiep_han_nop', 'that_nghiep', [
    'Tôi nghỉ việc ngày {ngay}, hạn nộp hồ sơ hưởng thất nghiệp là bao nhiêu tháng kể từ nghỉ?',
    'Chấm dứt hợp đồng ngày {ngay}, trong mấy tháng phải nộp đủ hồ sơ bảo hiểm thất nghiệp?',
    '{xung_ho} thôi việc {ngay}, muốn hưởng trợ cấp thất nghiệp thì phải nộp hồ sơ trong thời hạn nào?',
], _unemployment_deadline)
_add('tu_nguyen_tien', 'tu_nguyen', [
    'Thu nhập chọn đóng bảo hiểm xã hội tự nguyện {luong_chu} đồng thì mỗi tháng đóng bao nhiêu trước hỗ trợ?',
    '{xung_ho} chọn thu nhập {luong_chu} đồng để đóng BHXH tự nguyện, chưa trừ hỗ trợ thì tiền đóng là bao nhiêu?',
    'Tính tiền đóng bảo hiểm tự nguyện một tháng trên mức thu nhập {luong_chu} đồng, không tính hỗ trợ Nhà nước.',
], _voluntary)
_add('tu_nguyen_toi_thieu', 'tu_nguyen', [
    'Năm {nam} thu nhập thấp nhất làm căn cứ đóng BHXH tự nguyện dựa vào chuẩn nào?',
    '{xung_ho} muốn chọn mức thu nhập thấp nhất đóng bảo hiểm xã hội tự nguyện năm {nam}, căn cứ là gì?',
    'Mức sàn thu nhập đóng BHXH tự nguyện năm {nam} lấy theo chuẩn nghèo ở khu vực nào?',
], _voluntary_min, _dinh_luong=False)
_add('tu_nguyen_ho_tro', 'tu_nguyen', [
    'Năm {nam}, người thuộc {nhom} đóng BHXH tự nguyện được Nhà nước hỗ trợ bao nhiêu phần trăm trên mức đóng theo chuẩn nghèo?',
    'Hỗ trợ trung ương cho {nhom} tham gia bảo hiểm xã hội tự nguyện năm {nam} là tỷ lệ bao nhiêu, chưa kể địa phương?',
    'Tỷ lệ hỗ trợ tiền đóng BHXH tự nguyện của Nhà nước đối với {nhom} năm {nam} là mấy phần trăm?',
], _support)
_add('mai_tang_tien', 'tu_tuat', [
    'Người đang hưởng lương hưu mất, giả sử mức tham chiếu tháng mất {tham_chieu} đồng thì trợ cấp mai táng bao nhiêu?',
    'Đủ điều kiện nhận trợ cấp mai táng BHXH, nếu mức tham chiếu {tham_chieu} đồng thì người lo mai táng nhận mấy đồng?',
    'Tính trợ cấp mai táng cho người hưởng hưu qua đời với mức tham chiếu giả định {tham_chieu} đồng.',
], _funeral)
for no_carer, key in [(False, 'co_nuoi'), (True, 'khong_nuoi')]:
    _add('tu_tuat_' + key, 'tu_tuat', [
        'Thân nhân đủ điều kiện hưởng tuất hằng tháng, {nuoi}, mức tham chiếu giả định {tham_chieu} đồng thì hưởng bao nhiêu?',
        'Trợ cấp tuất tháng cho người {nuoi}, đã đủ điều kiện, lấy mức tham chiếu {tham_chieu} đồng thì tính ra mấy đồng?',
        'Một thân nhân {nuoi} đủ điều kiện nhận tuất tháng, giả sử mức tham chiếu {tham_chieu} đồng, tiền trợ cấp là bao nhiêu?',
    ], _survivor, khong_nuoi=no_carer,
        nuoi='không có người trực tiếp nuôi dưỡng' if no_carer else 'có người trực tiếp nuôi dưỡng')
for kind, name in [('bhxh', 'bảo hiểm xã hội'), ('bhyt', 'bảo hiểm y tế'), ('bhtn', 'bảo hiểm thất nghiệp')]:
    _add('dong_' + kind, 'muc_dong', [
        'Năm {nam} tôi làm công ty, lương làm căn cứ đóng {bao_hiem} là {luong_chu} đồng, phần người lao động bị trừ mỗi tháng bao nhiêu?',
        'Lương đóng bảo hiểm {luong_chu} đồng năm {nam}, chỉ tính phần {bao_hiem} người lao động phải đóng thì bao nhiêu tiền?',
        '{xung_ho} làm hợp đồng lao động năm {nam}, căn cứ đóng {luong_chu} đồng, tiền {bao_hiem} trừ vào lương của tôi là bao nhiêu?',
    ], partial(_contribution, kind=kind), bao_hiem=name)
