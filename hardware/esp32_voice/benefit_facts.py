"""Dữ kiện nêu sẵn cho ba chủ đề Gemini hay trả lời thiếu điều kiện (rà soát 28/11/2026).

- Rút BHXH một lần: hay nói "sau 12 tháng là rút được", bỏ điều kiện đóng trước 01/7/2025 và chưa đủ 20 năm.
- Bị trừ 10,5% lương: hay cộng nhầm 8% + 3% (3% là phần người sử dụng lao động đóng).
- Thiếu năm đóng để có lương hưu: hay chỉ nêu cách đóng bù tối đa 6 tháng, bỏ cách đóng tự nguyện một lần.
"""
import re

from datetime import date

from money import REFERENCE_LEVEL, salary_vnd, vnd as _vnd
from paid_time import paid_months
from spoken_quantities import date_is_bound, date_mentions, money_mentions, normalize
from retirement_age import _PERSON_AGE, _say, retirement_age

_WITHDRAW = re.compile(r'rút\s+(?:tiền\s+)?(?:bảo hiểm|bhxh|sổ|1 lần|một lần)'
                       r'|(?:bảo hiểm xã hội|bhxh)\s+(?:1|một)\s+lần', re.I)
_CONTRIB_RATE = re.compile(r'10[,.]5\s*%')
_DEDUCT = re.compile(r'\btrừ\b', re.I)
_INSURANCE = re.compile(r'bảo hiểm|\bbh(?:xh|yt|tn)?\b', re.I)
_PERCENT = re.compile(r'%|phần trăm|bao nhiêu', re.I)
# "người lao động / tôi (phải) đóng bảo hiểm bao nhiêu (tiền/mỗi tháng)": như hỏi bị trừ bao nhiêu (thử giọng 30/11).
_WORKER_PAYS = re.compile(r'(?:người lao động|tôi|mình|em)\s+(?:phải\s+|sẽ\s+|cần\s+)?đóng\b'
                          r'(?:(?!bao nhiêu).)*bao nhiêu(?!\s+(?:năm|tháng)\b)', re.I)
_PENSION = re.compile(r'lương hưu|nghỉ hưu', re.I)
_PAY = re.compile(r'\bđóng\b', re.I)
# "suy giảm 61%" là nói tắt suy giảm khả năng lao động (M6 lỗi 6).
_DISABILITY = re.compile(r'suy giảm khả năng lao động|suy giảm\s*(?:từ\s*)?\d{1,3}\s*%|mất sức lao động', re.I)
_VOLUNTARY = re.compile(r'tự nguyện', re.I)
# Không dùng riêng chữ "sinh": "sinh năm 1965" không phải sinh con.
_BIRTH = re.compile(r'thai sản|sinh con|sinh em bé|\bđẻ\b|mang thai|có bầu', re.I)
_COMPULSORY = re.compile(r'bắt buộc', re.I)
# Người nước ngoài có khoản luật riêng (khoản 2 Điều 2, khoản 2 Điều 70); người đang hưởng lương hưu không thuộc
# diện đóng bắt buộc (khoản 7 Điều 2 Luật BHXH 2024).
_FOREIGN = re.compile(r'người nước ngoài|quốc tịch|giấy phép lao động|công dân (?!việt)\w+|người (?:mỹ|nhật|hàn|trung quốc|đài loan|pháp|anh|đức|úc|thái|lào|campuchia|ấn độ|nga|singapore|philippines|indonesia|malaysia)\b', re.I)
_PENSIONER = re.compile(r'đang (?:hưởng|nhận|lãnh) lương hưu', re.I)
DISABILITY_PENSION_MONTHS = 20 * 12
MIN_PENSION_MONTHS = 15 * 12


def withdraw_once_fact(text: str) -> str | None:
    """Các trường hợp được hưởng BHXH một lần theo khoản 1 Điều 70 Luật BHXH 2024."""
    if not _WITHDRAW.search(text) or _FOREIGN.search(text):
        return None
    return ('Theo khoản 1 Điều 70 Luật Bảo hiểm xã hội số 41/2024/QH15, người đã chấm dứt tham gia có thể đề nghị hưởng bảo hiểm xã hội một lần. '
            'Phải thuộc một trong các trường hợp sau. '
            'Trường hợp thứ nhất là đủ tuổi hưởng lương hưu mà chưa đủ 15 năm đóng. '
            'Trường hợp thứ hai là ra nước ngoài để định cư. '
            'Trường hợp thứ ba là đang mắc ung thư, bại liệt, xơ gan mất bù, lao nặng, AIDS. '
            'Trường hợp thứ tư là suy giảm khả năng lao động từ 81% trở lên hoặc khuyết tật đặc biệt nặng. '
            'Trường hợp còn lại là có thời gian đóng bảo hiểm xã hội trước ngày 01/7/2025, ngày Luật có hiệu lực. '
            'Sau 12 tháng phải không thuộc đối tượng tham gia bảo hiểm xã hội bắt buộc, cũng không tham gia tự nguyện. '
            'Đồng thời phải có thời gian đóng chưa đủ 20 năm. '
            'Người chỉ bắt đầu đóng từ ngày 01/7/2025 trở đi thì không thuộc trường hợp "sau 12 tháng" này.' + _withdraw_amount(text))


_START_YEAR = re.compile(r'\btừ\s+(?:năm\s+)?((?:19|20)\d{2})\b', re.I)
# "1,5 năm đóng trước 2014": đọc trọn số thập phân, không bắt đầu giữa số (M6 lỗi 3).
_BEFORE_2014 = re.compile(r'(?<![\d,.])(\d{1,2}(?:[,.]\d)?)\s*năm\s+(?:đóng\s+)?trước\s+(?:năm\s+)?2014', re.I)
_FROM_2014 = re.compile(r'(?<![\d,.])(\d{1,2}(?:[,.]\d)?)\s*năm\s+(?:đóng\s+)?(?:(?:từ|sau)\s+(?:năm\s+)?2014'
                        r'|sau\s+(?:năm\s+)?2013)', re.I)
# Điểm b khoản 1 Điều 70: ra nước ngoài định cư không cần điều kiện "sau 12 tháng" của điểm đ (M6 lỗi 12).
_SETTLE = re.compile(r'định cư', re.I)


def _year_months(value: str) -> int:
    return round(float(value.replace(',', '.')) * 12)


def _say_years(months: int) -> float:
    """Số năm tính hưởng: tháng lẻ từ 01 đến 06 tháng là nửa năm, từ 07 đến 11 tháng là một năm (khoản 6 Điều 5)."""
    years, rest = divmod(months, 12)
    return years + (0 if not rest else 0.5 if rest <= 6 else 1)
_QUIT_MONTHS = re.compile(r'nghỉ (?:việc|làm)(?: được)?\s*(\d{1,2})\s*tháng', re.I)


def _withdraw_amount(text: str) -> str:
    """Câu mốc M02: năm đóng từ 2014 trở đi tính 02 tháng bình quân mỗi năm (điểm b khoản 3 Điều 70)."""
    paid, start = paid_months(text), _START_YEAR.search(text)
    quit_match = _QUIT_MONTHS.search(text)
    parts = []
    if _SETTLE.search(text):
        parts.append('ra nước ngoài để định cư thuộc điểm b khoản 1 Điều 70 nên không phải chờ đủ 12 tháng sau khi nghỉ '
                     'việc như trường hợp điểm đ')
    elif quit_match and int(quit_match.group(1)) < 12:
        parts.append(f'mới nghỉ việc {quit_match.group(1)} tháng thì chưa đủ 12 tháng. Bạn còn khoảng '
                     f'{12 - int(quit_match.group(1))} tháng nữa nếu trong thời gian đó không đóng bảo hiểm xã hội bắt buộc hay tự nguyện')
    before, after = _BEFORE_2014.search(text), _FROM_2014.search(text)
    if before and after:
        before_months, after_months = _year_months(before.group(1)), _year_months(after.group(1))
        odd = before_months % 12
        before_years, after_years = before_months // 12, _say_years(after_months + odd)
        months = before_years * 1.5 + after_years * 2
        say = f'{months:g}'.replace('.', ',')
        after_say = f'{after_years:g}'.replace('.', ',')
        amount = f'{say} tháng mức bình quân tiền lương tháng đóng bảo hiểm xã hội đã điều chỉnh'
        salary = salary_vnd(text)
        if salary:
            amount += f'. Với bình quân {_vnd(salary)} thì số tiền là {_vnd(months * salary)}'
        moved = (f'{odd} tháng lẻ trước 2014 chuyển sang giai đoạn từ 2014. ' if odd else '')
        parts.append(f'{moved}{before_years} năm trước 2014 tính 1,5 tháng mỗi năm. {after_say} năm từ 2014 tính 02 '
                     f'tháng mỗi năm. Tổng là {amount}')
        return (' Theo điểm a và điểm b khoản 3 Điều 70 Luật này, mỗi năm đóng trước năm 2014 tính bằng 1,5 tháng bình quân lương đóng. '
                'Mỗi năm từ năm 2014 trở đi tính bằng 02 tháng mức bình quân tiền lương tháng đóng bảo hiểm xã hội. '
                'Thời gian đóng trước năm 2014 có tháng lẻ thì chuyển những tháng lẻ đó sang giai đoạn từ năm 2014 trở đi. '
                'Theo khoản 6 Điều 5 Luật này, tháng lẻ từ 01 đến 06 tháng tính là nửa năm. '
                'Từ 07 đến 11 tháng tính là một năm. '
                f'Cụ thể, {". ".join(parts)}.')
    if paid and paid % 12 == 0 and start and 2014 <= int(start.group(1)) <= 2025:
        months = paid // 12 * 2
        amount = f'{months} tháng mức bình quân tiền lương tháng đóng bảo hiểm xã hội đã điều chỉnh'
        salary = salary_vnd(text)
        if salary:
            amount += (f'. Nếu bình quân là {_vnd(salary)} thì khoảng {_vnd(months * salary)}. Chưa tính hệ số '
                       'điều chỉnh theo Điều 73')
        parts.append(f'{paid // 12} năm đóng từ năm {start.group(1)} được {amount}')
    if not parts:
        return ''
    return (' Theo điểm b khoản 3 Điều 70 Luật này, mỗi năm đóng từ năm 2014 trở đi được 02 tháng bình quân lương đóng bảo hiểm xã hội. '
            f'Cụ thể, {". ".join(parts)}.')


# "công ty phải đóng", và câu viết lại của câu hỏi tiếp "mức đóng ... đối với người sử dụng lao động" (tầng C NT015).
_EMPLOYER_ASK = re.compile(r'(?:công ty|cty|doanh nghiệp|chủ|người sử dụng lao động|sếp)[^.?!]{0,30}\bđóng'
                           r'|\bđóng\b[^.?!]{0,40}\b(?:đối với|của|phần) (?:người sử dụng lao động|công ty|doanh nghiệp)',
                           re.I)
_CONTRIBUTION_CAP_RULE = (' Theo điểm đ khoản 1 Điều 31 Luật Bảo hiểm xã hội này, căn cứ đóng bắt buộc cao nhất bằng 20 lần mức tham chiếu. '
                          f'Với mức tham chiếu {_vnd(REFERENCE_LEVEL)}, trần này là {_vnd(20 * REFERENCE_LEVEL)}. '
                          'Bảo hiểm y tế cũng tính trên căn cứ đóng bảo hiểm xã hội bắt buộc. '
                          'Theo khoản 2 Điều 34 Luật Việc làm số 74/2025/QH15, trần căn cứ đóng thất nghiệp bằng 20 lần lương tối thiểu tháng theo vùng. '
                          'Số tiền thất nghiệp và tổng đóng dưới đây giả sử tiền lương chưa vượt trần vùng này.')


def _contribution_amounts(text: str, salary: int) -> str:
    # Tỷ lệ theo câu mốc M10 (đối chiếu nguyên văn kho): NLĐ 8% + 1,5% + 1%; NSDLĐ 3% + 14% + 0,5% (mức bình thường
    # quỹ TNLĐ-BNN, khoản 1 Điều 4 NĐ 58/2020 sửa bởi NĐ 158/2025) + 3% BHYT + 1% BHTN.
    social_base = min(salary, 20 * REFERENCE_LEVEL)
    worker = [social_base * 0.08, social_base * 0.015, salary * 0.01]
    lines = (_CONTRIBUTION_CAP_RULE if social_base < salary else '')
    lines += (f' Cụ thể, với tiền lương {_vnd(salary)}, mỗi tháng bị trừ {_vnd(sum(worker))}. '
             f'Bảo hiểm xã hội là {_vnd(worker[0])}. Bảo hiểm y tế là {_vnd(worker[1])}. '
             f'Bảo hiểm thất nghiệp là {_vnd(worker[2])}. Lương còn {_vnd(salary - sum(worker))} trước thuế và khoản khấu trừ khác.')
    if _EMPLOYER_ASK.search(text):
        employer = [social_base * (0.03 + 0.14 + 0.005), social_base * 0.03, salary * 0.01]
        lines += (' Theo khoản 1 Điều 34 Luật này, người sử dụng lao động đóng 3% vào quỹ ốm đau và thai sản. '
                  'Mức đóng vào quỹ hưu trí và tử tuất là 14%. '
                  'Theo Điều 43 Nghị định số 158/2025/NĐ-CP, mức đóng bình thường vào quỹ tai nạn lao động, bệnh nghề nghiệp là 0,5%. '
                  'Công ty còn đóng 3% bảo hiểm y tế, bằng hai phần ba của 4,5%. Mức đóng bảo hiểm thất nghiệp là 1%. '
                  f'Công ty đóng thêm {_vnd(sum(employer))}. Bảo hiểm xã hội là {_vnd(employer[0])}. '
                  f'Bảo hiểm y tế là {_vnd(employer[1])}. Bảo hiểm thất nghiệp là {_vnd(employer[2])}.')
    return lines


# Câu hỏi riêng phần công ty: công ty là chủ ngữ của "đóng" ("tôi làm công ty, lương làm căn cứ đóng" thì không),
# và không hỏi phần người lao động (tầng A 29/11: "phần người lao động bị trrừ" gõ sai chữ "trừ").
_EMPLOYER_PAYS = re.compile(r'(?:công ty|cty|doanh nghiệp|người sử dụng lao động|chủ)\s+(?:phải\s+|sẽ\s+|cần\s+|thì\s+)*'
                            r'(?:đóng|trả|chịu)'
                            r'|\bđóng\b[^.?!]{0,40}\b(?:đối với|của|phần) (?:người sử dụng lao động|công ty|doanh nghiệp)',
                            re.I)
_WORKER_SHARE = re.compile(r'phần (?:của )?người lao động|người lao động (?:bị|phải đóng)|của tôi|lương tôi|tôi bị', re.I)
_EMPLOYER_RULE = ('Theo khoản 1 Điều 34 Luật Bảo hiểm xã hội số 41/2024/QH15, người sử dụng lao động đóng 3% vào quỹ ốm đau và thai sản. '
                  'Mức đóng vào quỹ hưu trí và tử tuất là 14% tiền lương tháng làm căn cứ đóng bảo hiểm xã hội của người lao động. '
                  'Theo Điều 43 Nghị định số 158/2025/NĐ-CP, mức đóng bình thường vào quỹ bảo hiểm tai nạn lao động, bệnh nghề nghiệp là 0,5%. '
                  'Theo điểm a khoản 1 Điều 6 Nghị định số 188/2025/NĐ-CP, người sử dụng lao động đóng 3% bảo hiểm y tế. '
                  'Phần này bằng hai phần ba của mức 4,5%. '
                  'Theo khoản 2 Điều 4 Nghị định số 374/2025/NĐ-CP, người sử dụng lao động đóng 1% bảo hiểm thất nghiệp.')


def _employer_contribution(text: str) -> str:
    """Câu hỏi riêng phần công ty đóng (tầng C NT015): 17,5% + 3% + 1% = 21,5%, không trừ vào lương."""
    salary = salary_vnd(text)
    amount = ''
    if salary:
        social_base = min(salary, 20 * REFERENCE_LEVEL)
        parts = [social_base * 0.175, social_base * 0.03, salary * 0.01]
        amount = (_CONTRIBUTION_CAP_RULE if social_base < salary else '')
        amount += (f' Cụ thể, với tiền lương {_vnd(salary)}, công ty đóng mỗi tháng {_vnd(sum(parts))}. '
                  f'Bảo hiểm xã hội là {_vnd(parts[0])}. Bảo hiểm y tế là {_vnd(parts[1])}. '
                  f'Bảo hiểm thất nghiệp là {_vnd(parts[2])}.')
    total = ('công ty đóng theo từng căn cứ sau khi áp trần riêng' if salary and salary > 20 * REFERENCE_LEVEL else
             'công ty đóng tổng cộng 21,5% tiền lương làm căn cứ đóng')
    worker_share = ('Riêng người lao động đóng theo căn cứ của từng loại.' if salary and salary > 20 * REFERENCE_LEVEL else
                    'Riêng người lao động bị trừ 10,5%.')
    return (f'{_EMPLOYER_RULE} Như vậy, {total}. '
            'Trong đó, bảo hiểm xã hội 17,5%, bảo hiểm y tế 3%, bảo hiểm thất nghiệp 1%. '
            f'Khoản này công ty tự trả, không trừ vào lương người lao động. {worker_share}' + amount)


def contribution_fact(text: str) -> str | None:
    """Tỷ lệ người lao động bị trừ lương để đóng BHXH, BHYT, BHTN."""
    if 'tự nguyện' in text.lower() or _FOREIGN.search(text) or _PENSIONER.search(text):
        return None
    if (_EMPLOYER_PAYS.search(text) and _PERCENT.search(text) and _INSURANCE.search(text)
            and not _DEDUCT.search(text) and not _CONTRIB_RATE.search(text) and not _WORKER_SHARE.search(text)):
        return _employer_contribution(text)
    salary = salary_vnd(text)
    worker_pays = bool(salary and _INSURANCE.search(text) and _WORKER_PAYS.search(text))
    if not (_CONTRIB_RATE.search(text) or worker_pays or (_DEDUCT.search(text) and _INSURANCE.search(text)
                                                          and _PERCENT.search(text))):
        return None
    total = ('đóng theo căn cứ của từng loại sau khi áp trần riêng' if salary and salary > 20 * REFERENCE_LEVEL else
             'bị trừ tổng cộng 10,5% tiền lương tháng làm căn cứ đóng')
    return ('Theo điểm a khoản 1 Điều 33 Luật Bảo hiểm xã hội số 41/2024/QH15, người lao động đóng 8% tiền lương tháng làm căn cứ đóng bảo hiểm xã hội. '
            'Khoản này vào quỹ hưu trí và tử tuất. '
            'Theo điểm a khoản 1 Điều 6 Nghị định số 188/2025/NĐ-CP, người lao động đóng 1,5% bảo hiểm y tế. '
            'Phần này bằng một phần ba của mức 4,5%. '
            'Theo khoản 1 Điều 4 Nghị định số 374/2025/NĐ-CP, người lao động là công dân Việt Nam đóng 1% bảo hiểm thất nghiệp. '
            f'Như vậy, người lao động là công dân Việt Nam làm việc theo hợp đồng lao động {total}. '
            'Khoản 3% vào quỹ ốm đau và thai sản do người sử dụng lao động đóng, theo Điều 34 Luật Bảo hiểm xã hội này. '
            'Khoản này không trừ vào lương người lao động.'
            + (_contribution_amounts(text, salary) if salary else ''))


def _say_months(months: int) -> str:
    years, rest = divmod(months, 12)
    return ' '.join(part for part in (f'{years} năm' if years else '', f'{rest} tháng' if rest else '') if part)


def pension_shortfall_fact(text: str) -> str | None:
    """Số năm đóng còn thiếu để đủ 15 năm hưởng lương hưu và các cách đóng cho đủ."""
    lower = text.lower()
    if not _PENSION.search(text) or 'thất nghiệp' in lower or _WITHDRAW.search(text):
        return None
    paid = paid_months(text)
    if paid is None:
        return None
    # Nghỉ hưu khi suy giảm khả năng lao động (Điều 65) cần từ đủ 20 năm đóng bắt buộc, không phải 15 năm.
    disability = bool(_DISABILITY.search(text))
    needed = DISABILITY_PENSION_MONTHS if disability else MIN_PENSION_MONTHS
    if paid >= needed:
        return None
    if disability:
        return ('Theo Điều 65 Luật Bảo hiểm xã hội số 41/2024/QH15, nghỉ hưu khi suy giảm khả năng lao động cần đủ thời gian đóng. '
                'Người lao động phải đóng bảo hiểm xã hội bắt buộc từ đủ 20 năm trở lên. '
                f'Như vậy, đã đóng {_say_months(paid)} thì còn thiếu {_say_months(needed - paid)}. Điều kiện hưởng '
                'lương hưu thông thường tại Điều 64 là đủ tuổi nghỉ hưu và có từ đủ 15 năm đóng bảo hiểm xã hội.')
    short = MIN_PENSION_MONTHS - paid
    if short <= 6:
        verdict = ('được đóng tiếp một lần cho số tháng còn thiếu để hưởng lương hưu. '
                   'Mức đóng bằng tổng mức đóng của người lao động và người sử dụng lao động trước khi nghỉ việc.')
    elif short <= 60:
        verdict = ('có thể tiếp tục đi làm có đóng bảo hiểm xã hội bắt buộc. Khi đã chấm dứt đóng bắt buộc thì có thể đóng '
                   'tiếp bảo hiểm xã hội tự nguyện. Người tham gia tự nguyện đã đủ tuổi nghỉ hưu thì được đóng một lần '
                   'cho số năm còn thiếu để đủ 15 năm và hưởng lương hưu.')
    else:
        verdict = ('có thể tiếp tục đi làm có đóng bảo hiểm xã hội bắt buộc. Khi đã chấm dứt đóng bắt buộc thì có thể đóng '
                   'tiếp bảo hiểm xã hội tự nguyện cho đến khi đủ 15 năm. Số còn thiếu trên 5 năm nên chưa thể đóng một '
                   'lần cho đủ.')
    return ('Theo khoản 1 Điều 64 Luật Bảo hiểm xã hội số 41/2024/QH15, người lao động đóng từ đủ 15 năm được hưởng lương hưu khi đủ tuổi nghỉ hưu. '
            'Theo khoản 7 Điều 33 Luật này, còn thiếu tối đa 06 tháng đóng bắt buộc thì được đóng tiếp một lần cho số tháng còn thiếu. '
            'Người đã chấm dứt đóng bảo hiểm xã hội bắt buộc mà còn thiếu trên 06 tháng có quyền đóng tiếp bảo hiểm xã hội tự nguyện. '
            'Theo khoản 1 Điều 7 Nghị định số 159/2025/NĐ-CP, người tham gia tự nguyện đã đủ tuổi nghỉ hưu được đóng một lần nếu thiếu không quá 5 năm. '
            f'Khoản đóng này để đủ 15 năm. Như vậy, đã đóng {_say_months(paid)} thì còn thiếu {_say_months(short)}. {verdict}')


_RATE_ASK = re.compile(r'phần trăm|%|tỷ lệ|tỉ lệ', re.I)
_AMOUNT_ASK = re.compile(r'tính (?:giúp )?lương hưu|lương hưu (?:(?:hằng |mỗi |một )?tháng )?(?:được |là |sẽ |nhận )*'
                         r'(?:bao nhiêu|mấy)|bao nhiêu tiền', re.I)
# "bình quân lương đã điều chỉnh" là cách tính bình quân, không hỏi mức điều chỉnh lương hưu (tầng A 29/11).
_RATE_NOT = re.compile(r'tăng|điều chỉnh lương hưu|lương hưu[^.?!]{0,20}điều chỉnh', re.I)
_MALE = re.compile(r'(?<!việt )\b(?:nam|đàn ông|anh|ông|chồng|bố|cha)\b', re.I)
_FEMALE = re.compile(r'\b(?:nữ|phụ nữ|chị|bà|vợ|mẹ)\b', re.I)
# "Chào anh", "anh ơi", "nhờ chị": gọi người nghe, không nói giới tính người hỏi (M6 lỗi 14).
_ADDRESSEE = re.compile(r'\b(?:chào|cảm ơn|cám ơn|nhờ|hỏi|thưa)\s+(?:anh|chị|ông|bà)\b|\b(?:anh|chị|ông|bà)\s+ơi\b', re.I)


def _pension_rate(years: int, male: bool) -> int:
    if male:
        rate = 40 + (years - 15) if years < 20 else 45 + 2 * (years - 20)
    else:
        rate = 45 + 2 * (years - 15)
    return min(rate, 75)


# C15 MOC01: "sau này lương hưu được bao nhiêu" là hỏi tỷ lệ lúc nghỉ hưu (chỉ dự tính khi biết tuổi).
_LATER = re.compile(r'đóng thêm|đóng tiếp|tiếp tục đóng|nghỉ hưu[^.?!,;]{0,20}năm nào|sau này|về hưu|'
                    r'(?:khi|lúc) (?:nghỉ hưu|đủ tuổi)', re.I)


def _projection_numbers(text: str, years: int, male: bool, today: date) -> tuple[int, int, int] | None:
    """(tuổi, năm đủ tuổi nghỉ hưu, tổng năm đóng lúc đó) khi hỏi đóng tiếp/sau này và nêu đúng một tuổi."""
    if not _LATER.search(text):
        return None
    ages = {int(match.group(1)) for match in _PERSON_AGE.finditer(text)}
    if len(ages) != 1:
        return None
    age = ages.pop()
    sex = 'nam' if male else 'nu'
    year = today.year
    def need_months(at_year):
        need_years, need_extra = retirement_age(sex, at_year)
        return need_years * 12 + need_extra

    while (age + year - today.year) * 12 < need_months(year):
        year += 1
    if year == today.year:
        return None
    return age, year, years + year - today.year


def _projection(text: str, years: int, male: bool, today: date) -> tuple[str, str]:
    """(căn cứ, kết luận) khi hỏi đóng tiếp/năm nghỉ hưu; nghề nặng nhọc và bảo lưu chỉ thêm khi được nhắc đến.

    C16b: tỷ lệ khi nghỉ hưu đứng ngay sau tỷ lệ hiện tại trong phần "Như vậy"; để ở câu "Cụ thể" xa phía sau thì
    Gemini chỉ giữ một trong hai.
    """
    numbers = _projection_numbers(text, years, male, today)
    if numbers is None:
        return '', ''
    age, year, later = numbers
    sex = 'nam' if male else 'nu'
    now_rate, later_rate = _pension_rate(years, male), _pension_rate(later, male)
    rule = (f' Theo khoản 2 Điều 169 Bộ luật Lao động số 45/2019/QH14, tuổi nghỉ hưu bình thường tính theo từng năm. '
            f'Năm {year}, lao động {"nam" if male else "nữ"} nghỉ hưu khi {_say(retirement_age(sex, year))}')
    work = re.sub(r'(?:không|chưa)\s+(?:làm\s+)?(?:nghề\s+|công việc\s+)?'
                  r'(?:nặng nhọc|độc hại|nguy hiểm)(?:\s*(?:,|và)?\s*(?:độc hại|nguy hiểm))*', '', text, flags=re.I)
    if re.search(r'nặng nhọc|độc hại|nguy hiểm', work, re.I):
        rule += ('. Theo khoản 3 Điều 169 Bộ luật này, người làm nghề, công việc nặng nhọc, độc hại, nguy hiểm có thể nghỉ hưu thấp hơn không quá 05 tuổi. '
                 'Theo điểm b khoản 1 Điều 64 Luật Bảo hiểm xã hội này, cần có từ đủ 15 năm đóng bắt buộc khi làm nghề, công việc thuộc danh mục đó')
    rule += '.'
    preservation = ''
    if re.search(r'nghỉ việc|nghỉ bây giờ|bảo lưu', text, re.I):
        rule += (' Theo Điều 71 Luật Bảo hiểm xã hội này, người nghỉ việc mà chưa hưởng bảo hiểm xã hội '
                 'một lần hoặc trợ cấp hằng tháng thì được bảo lưu thời gian đóng.')
        preservation = ('. Nếu nghỉ việc bây giờ và không rút một lần thì thời gian đóng được bảo lưu, đến tuổi vẫn '
                        f'hưởng {now_rate}%')
    return rule, (f' Người {age} tuổi năm {today.year} sẽ đủ tuổi nghỉ hưu vào khoảng năm {year}. Còn nếu tiếp tục đóng '
                  f'thêm đến lúc đó, tổng khoảng {later} năm, tỷ lệ là {later_rate}%{preservation}.')


def _rate_case(text: str) -> tuple[int | None, int, bool, bool] | None:
    """(lương, số năm đóng chẵn, nam, nữ) khi câu hỏi tỷ lệ lương hưu theo số năm đóng; None nếu không phải."""
    salary = salary_vnd(text)
    asks = _RATE_ASK.search(text) or (salary and _AMOUNT_ASK.search(text))
    if not (_PENSION.search(text) and asks) or _RATE_NOT.search(text):
        return None
    if _DISABILITY.search(text) or _WITHDRAW.search(text):
        return None
    paid = paid_months(text)
    if paid is None or paid < MIN_PENSION_MONTHS or paid % 12:
        return None
    years = paid // 12
    asker = _ADDRESSEE.sub(' ', text)
    male, female = bool(_MALE.search(asker)), bool(_FEMALE.search(asker))
    return salary, years, male, female


def pension_rate_fact(text: str, today: date | None = None) -> str | None:
    """Tỷ lệ lương hưu theo số năm đóng chẵn và giới tính (khoản 1 Điều 66); Gemini không tự cộng 2% mỗi năm."""
    case = _rate_case(text)
    if case is None:
        return None
    salary, years, male, female = case
    if male != female:
        who = 'lao động nam' if male else 'lao động nữ'
        result = f'{who} đóng {years} năm thì tỷ lệ lương hưu là {_pension_rate(years, male)}%'
        if male and years < 20:
            rule = ('lao động nam đóng từ đủ 15 năm đến dưới 20 năm có mức khởi đầu là 40%. '
                    'Mức này tương ứng 15 năm, sau đó mỗi năm tính thêm 1%')
        else:
            rule = (f'lương hưu hằng tháng của {who} có mức khởi đầu là 45%. '
                    f'Mức này tính trên bình quân tiền lương làm căn cứ đóng bảo hiểm xã hội, tương ứng {20 if male else 15} năm đóng. '
                    'Sau đó cứ thêm mỗi năm đóng thì tính thêm 2%. Mức tối đa bằng 75%')
    else:
        result = (f'đóng {years} năm thì lao động nữ có tỷ lệ lương hưu {_pension_rate(years, False)}%, lao động nam '
                  f'{_pension_rate(years, True)}%')
        rule = ('lương hưu hằng tháng của lao động nữ có mức khởi đầu là 45%, tương ứng 15 năm đóng. '
                'Lao động nam có mức khởi đầu bằng 45%, tương ứng 20 năm đóng. '
                'Các mức này tính trên bình quân tiền lương làm căn cứ đóng bảo hiểm xã hội. '
                'Sau đó cứ thêm mỗi năm đóng thì tính thêm 2%. Mức tối đa bằng 75%. '
                'Lao động nam đóng từ đủ 15 năm đến dưới 20 năm thì bằng 40% tương ứng 15 năm. Sau đó mỗi năm tính thêm 1%')
    basis, later = _projection(text, years, male, today or date.today()) if male != female else ('', '')
    continuation = ('. Khi đó, nếu tiếp tục đóng thêm thì tỷ lệ tính theo tổng số năm đóng khi nghỉ hưu'
                    if _LATER.search(text) and not later else '')
    return (f'Theo khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, {rule}.{basis} '
            f'Như vậy, {result}.{later} Tỷ lệ tính trên mức bình quân tiền lương làm căn cứ đóng bảo hiểm xã hội, khi đủ điều kiện hưởng lương hưu{continuation}.'
            + (_pension_amount(salary, years, male, female) if salary else ''))


def pension_projection_results(text: str, today: date | None = None) -> list[tuple[str, str]]:
    """Kết quả câu trả lời bắt buộc có: (tỷ lệ, câu nói tỷ lệ đó) khi hỏi "sau này" và biết tuổi, giới tính.

    C17 (29/11) MOC01: người dùng chốt phải nói cả tỷ lệ hiện tại và tỷ lệ khi đóng tiếp tới tuổi nghỉ hưu. Ba lần đổi
    chỗ câu trong dữ kiện, Gemini lúc giữ tỷ lệ này, lúc giữ tỷ lệ kia; AdaptiveRAG bổ sung câu còn thiếu.
    """
    case = _rate_case(text)
    if case is None:
        return []
    _, years, male, female = case
    if male == female:
        return []
    numbers = _projection_numbers(text, years, male, today or date.today())
    if numbers is None:
        return []
    _, year, later = numbers
    who = 'lao động nam' if male else 'lao động nữ'
    now_rate, later_rate = _pension_rate(years, male), _pension_rate(later, male)
    return [(f'{now_rate}%', f'Hiện nay, {who} đóng {years} năm thì tỷ lệ lương hưu là {now_rate}%.'),
            (f'{later_rate}%', f'Nếu tiếp tục đóng đến khi đủ tuổi nghỉ hưu năm {year}, tổng khoảng {later} năm, '
                               f'tỷ lệ là {later_rate}%.')]


def _pension_amount(salary, years, male, female):
    """C6 M6-14 (29/11): số tiền đứng trước phép tính; chưa rõ giới tính thì nêu mức của cả nữ và nam."""
    if male != female:
        return (f' Cụ thể, lương hưu khoảng {_vnd(salary * _pension_rate(years, male) / 100)} mỗi tháng, bằng '
                f'{_pension_rate(years, male)}% của mức bình quân tiền lương làm căn cứ đóng {_vnd(salary)}.')
    return (f' Cụ thể, lương hưu khoảng {_vnd(salary * _pension_rate(years, False) / 100)} mỗi tháng nếu là lao động nữ. '
            f'Nếu là lao động nam thì khoảng {_vnd(salary * _pension_rate(years, True) / 100)} mỗi tháng. '
            f'Các mức này tính trên bình quân tiền lương làm căn cứ đóng {_vnd(salary)}.')


_DISABILITY_PERCENT = re.compile(r'suy giảm khả năng lao động\s*(?:là|từ|khoảng)?\s*(\d{1,3})\s*%', re.I)
_PAID_DURATION = (r'(?<![\d.,/])\d{1,2}(?:[.,]\d+)?\s*năm(?:\s+rưỡi)?'
                  r'(?:\s*(?:và\s*)?\d{1,2}\s*tháng)?|(?<![\d.,/])\d{1,3}\s*tháng')
_COMPULSORY_TIME = re.compile(r'(?P<before>' + _PAID_DURATION + r')\s+(?:(?:đóng|bảo hiểm xã hội|bhxh)\s+)*bắt buộc'
                              r'|bắt buộc\s+(?:(?:là|được|đã|tổng cộng)\s+)?(?P<after>' + _PAID_DURATION + r')', re.I)
_SPECIAL_JOB_TIME = re.compile(r'(?P<duration>' + _PAID_DURATION + r')\s+làm\s+(?:nghề|công việc)\s+'
                               r'đặc biệt nặng nhọc[^.!?;]{0,70}?thuộc danh mục', re.I)


def _compulsory_months(text: str) -> int | None:
    """Tách thời gian bắt buộc khi câu đã nêu riêng, không lấy tổng gồm cả tự nguyện."""
    found = _COMPULSORY_TIME.search(text)
    if found:
        return paid_months('đóng ' + (found.group('before') or found.group('after')))
    return None


def _asker_sex(text: str) -> bool | None:
    """True nếu người hỏi là nam, False nếu nữ, None nếu không rõ ("Chào anh" là gọi người nghe)."""
    asker = _ADDRESSEE.sub(' ', text)
    male, female = bool(_MALE.search(asker)), bool(_FEMALE.search(asker))
    return male if male != female else None


def disability_pension_fact(text: str, today: date | None = None) -> str | None:
    """Nghỉ hưu khi suy giảm khả năng lao động (Điều 65) và mức giảm 2% mỗi năm nghỉ trước tuổi (khoản 3 Điều 66).

    Tầng C7 29/11: thiếu dữ kiện này thì tìm luật lấy nhầm Điều 219 Bộ luật Lao động (sửa Luật BHXH 2014 cũ)."""
    percent = _DISABILITY_PERCENT.search(text)
    if not (_PENSION.search(text) and percent) or _WITHDRAW.search(text):
        return None
    paid = paid_months(text)
    if paid is None or paid < DISABILITY_PENSION_MONTHS:
        return None
    rule = ('Theo khoản 1 Điều 65 Luật Bảo hiểm xã hội số 41/2024/QH15, người nghỉ hưu do suy giảm khả năng lao động cần đóng bắt buộc đủ thời gian. '
            'Thời gian cần từ đủ 20 năm trở lên để hưởng lương hưu với mức thấp hơn. '
            'Nếu suy giảm từ 61% đến dưới 81%, tuổi được thấp hơn tối đa 05 tuổi so với tuổi nghỉ hưu bình thường. '
            'Nếu suy giảm từ 81% trở lên, tuổi được thấp hơn tối đa 10 tuổi. '
            'Theo khoản 3 Điều 66 Luật này, lương hưu tính như thông thường, rồi giảm theo thời gian nghỉ trước tuổi. '
            'Lao động nữ hưởng 45% cho 15 năm đóng. Lao động nam hưởng 45% cho 20 năm đóng. '
            'Mỗi năm thêm 2%, tối đa 75%. Cứ mỗi năm nghỉ hưu trước tuổi thì giảm 2%. '
            'Thời gian nghỉ trước tuổi dưới 06 tháng thì không giảm. Từ đủ 06 tháng đến dưới 12 tháng thì giảm 1%.')
    if paid % 12:
        rule += (' Theo khoản 6 Điều 5 Luật này, khi tính mức hưởng, tháng lẻ từ 01 đến 06 tháng được tính là nửa năm. '
                 'Từ 07 đến 11 tháng được tính là một năm.')
    compulsory = _compulsory_months(text)
    if compulsory is not None and compulsory < DISABILITY_PENSION_MONTHS:
        return (f'{rule} Như vậy, mới có {_say_months(compulsory)} đóng bắt buộc, chưa đủ 20 năm đóng bắt buộc. '
                'Thời gian tự nguyện không thay thế điều kiện này nên chưa đủ điều kiện hưởng lương hưu theo Điều 65.')
    level, male = int(percent.group(1)), _asker_sex(text)
    ages = {(int(m.group(1)), int(m.group(2) or 0)) for m in _PERSON_AGE.finditer(text)}
    if level < 61:
        return (f'{rule} Như vậy, suy giảm khả năng lao động {level}% chưa đến mức 61% nên không nghỉ hưu trước tuổi '
                'theo Điều 65.')
    job = _SPECIAL_JOB_TIME.search(text)
    special = bool(job and not re.search(r'(?:không|chưa)\s+(?:có\s+|đủ\s+)*$', text[:job.start()], re.I)
                   and paid_months('đóng ' + job.group('duration')) >= 15 * 12)
    if special:
        rule += (' Theo điểm c khoản 1 Điều 65 Luật này, đủ 15 năm làm nghề đặc biệt nặng nhọc thuộc danh mục và suy giảm từ 61% thì không giới hạn tuổi. '
                 'Theo điểm b khoản 2 Điều 13 Nghị định số 158/2025/NĐ-CP, mốc tuổi tính giảm theo điểm b khoản 1 Điều 64 Luật này. '
                 'Mốc này thấp hơn 05 tuổi so với tuổi nghỉ hưu bình thường.')
    if male is None or len(ages) != 1:
        return (f'{rule} Như vậy, cần biết giới tính và tuổi hiện nay của người hỏi để tính số năm nghỉ trước tuổi và '
                'tỷ lệ bị giảm.')
    years, months = ages.pop()
    today = today or date.today()
    normal = retirement_age('nam' if male else 'nu', today.year)
    reference_age = (normal[0] - 5, normal[1]) if special else normal
    early = max(reference_age[0] * 12 + reference_age[1] - (years * 12 + months), 0)
    limit = 60 if level < 81 else 120
    who = 'lao động nam' if male else 'lao động nữ'
    head = (f'{rule} Như vậy, tuổi nghỉ hưu bình thường năm {today.year} của {who} là {_say(normal)}. Người {years} '
            f'tuổi{f" {months} tháng" if months else ""} nghỉ trước '
            f'{_say_months(early) if early else "0 tháng"}')
    if special:
        head = (f'{rule} Như vậy, người hỏi đủ điều kiện theo điểm c khoản 1 Điều 65 khi nghỉ việc. '
                f'Mốc tuổi tính giảm năm {today.year} là {_say(reference_age)}. Người {years} tuổi'
                f'{f" {months} tháng" if months else ""} nghỉ trước {_say_months(early) if early else "0 tháng"}')
    if early > limit and not special:
        return (f'{head}. Cụ thể, suy giảm {level}% chỉ được nghỉ sớm tối đa {limit // 12} tuổi nên hiện chưa đủ điều kiện '
                f'nghỉ hưu theo Điều 65, phải chờ thêm {_say_months(early - limit)}.')
    full, rest = divmod(early, 12)
    cut = 2 * full + (1 if rest >= 6 else 0)
    base = _pension_rate(_say_years(paid), male)
    rate = base - cut
    amount = salary_vnd(text)
    # C10 M6-06: hỏi "bao nhiêu phần trăm" thì Gemini viết lại câu "Cụ thể" quanh tỷ lệ và bỏ số tiền; câu "Như vậy"
    # thì giữ, nên tỷ lệ cuối cùng và số tiền nằm ở câu "Như vậy".
    result = f'. Tỷ lệ lương hưu còn {rate:g}%' + (f'. Số tiền khoảng {_vnd(amount * rate / 100)} mỗi tháng' if amount else '')
    return (f'{head}{result}. Cụ thể, đóng {_say_months(paid)} thì tỷ lệ thông thường là {base:g}%, nghỉ trước tuổi bị giảm '
            f'{cut}%. Còn {rate:g}% mức bình quân tiền lương làm căn cứ đóng bảo hiểm xã hội'
            + (f' {_vnd(amount)}' if amount else '') + '.')


_DEATH = re.compile(r'\b(?:mất|qua đời|chết|từ trần|tạ thế)\b', re.I)
_ON_PENSION = re.compile(r'(?:đang|vẫn) (?:hưởng|nhận|lãnh|lĩnh|ăn) lương hưu', re.I)


# "tôi 70 tuổi đang hưởng lương hưu 6 triệu": thân nhân tự có lương hưu (khoản 3 Điều 86, M6 lỗi 13).
_OWN_PENSION = re.compile(r'(?:^|[.?!;,]\s*|\b(?:còn|nhưng|và)\s+)(?:tôi|em|mình)\b(?!\s+(?:tôi|em|mình)\b)'
                          r'(?:(?!\b(?:không|chưa|chồng|vợ|bố|mẹ|cha|con|ông|bà)\b)[^.?!;,]){0,30}?'
                          r'(?:đang|vẫn) (?:hưởng|nhận|lãnh|lĩnh) lương hưu'
                          r'(?:(?!\b(?:không|chưa)\b)[^.?!;,]){0,15}?\d', re.I)
_SENTENCE = re.compile(r'[;?!]|\.(?!\d)')
_DEATH_BEFORE_DATE = re.compile(_DEATH.pattern + r'(?:\s+(?:vào|hôm|ngày|tháng))*\s*$')
_DEATH_AFTER_DATE = re.compile(
    r'\s*,?\s*(?:(?:bố|mẹ|cha|ông|bà|chồng|vợ|người)\s+)?(?:(?:tôi|em|mình|ấy)\s+)?'
    r'(?:' + _ON_PENSION.pattern + r'\s+)?(?:(?:thì|đã|vừa|mới)\s+)*' + _DEATH.pattern)
_BENEFIT_BEFORE_DATE = re.compile(r'\b(?:tiền |trợ cấp )?tuất\b[^.;?!,\d]*(?:tháng|ngày|kỳ)\s*$')
_REFERENCE = re.compile(r'\b(?:(giả sử|giả định|nếu)\s+)?mức tham chiếu\b')
_DEATH_SCOPE = re.compile(r'\bth(?:áng)? (?:mất|chết)\b')
_BENEFIT_SCOPE = re.compile(r'\b(?:tháng|kỳ) hưởng\b')


def _survivor_periods(words, today):
    deaths, benefits = set(), set()
    for sentence in _SENTENCE.split(words):
        for m in date_mentions(sentence, today):
            if len(m.value) < 7 or date_is_bound(sentence, m.start, m.end):
                continue
            before, after = sentence[:m.start], sentence[m.end:]
            if (_DEATH_BEFORE_DATE.search(before)
                    or (re.fullmatch(r'\s*(?:(?:vào|hôm|ngày|tháng)\s+)*', before)
                        and _DEATH_AFTER_DATE.match(after))):
                deaths.add(m.value[:7])
            elif _BENEFIT_BEFORE_DATE.search(before):
                benefits.add(m.value[:7])
    death = next(iter(deaths)) if len(deaths) == 1 else None
    if death and not benefits:
        year, month = map(int, death.split('-'))
        benefits.add(f'{year + month // 12:04d}-{month % 12 + 1:02d}')
    benefit = next(iter(benefits)) if len(benefits) == 1 else None
    return death, benefit


def _assumed_reference(words, period, scope, today):
    values = set()
    for m in _REFERENCE.finditer(words):
        clause = re.split(r',(?!\s*(?:áp dụng |có hiệu lực |tính )?từ\b)|[;?!]|\.(?!\d)',
                          words[m.end():], maxsplit=1)[0]
        amount = next(money_mentions(clause), None)
        if amount is None:
            continue
        before, after = clause[:amount.start], clause[amount.end:]
        # Chỉ lấy trị số của chính cụm "mức tham chiếu", kể cả khi kỳ đứng sau số tiền.
        if not re.fullmatch(r'[\s:\d/.-]*(?:(?:tại|của|từ|ngày|tháng|th|kỳ|mất|chết|hưởng|là|bằng)[\s:\d/.-]*)*', before):
            continue
        period_text = before + ' ' + after
        death_scope = bool(_DEATH_SCOPE.search(period_text))
        benefit_scope = bool(_BENEFIT_SCOPE.search(period_text))
        if (death_scope and scope != 'death') or (benefit_scope and scope != 'benefit'):
            continue
        if not (m[1] or death_scope or benefit_scope):
            continue
        dates = list(date_mentions(period_text, today))
        if dates:
            if len(dates) != 1 or len(dates[0].value) < 7 or not period:
                continue
            at = dates[0].value[:7]
            since = re.search(r'\btừ(?: ngày| tháng)?\s*$', period_text[:dates[0].start])
            if date_is_bound(period_text, dates[0].start, dates[0].end) or (period < at if since else period != at):
                continue
        elif not (death_scope or benefit_scope):
            if scope != 'death' or re.search(r'\b(?:từ|tháng|năm|hiện nay)\b', period_text):
                continue
        values.add(int(amount.value))
    return next(iter(values)) if len(values) == 1 else None


def _reference_for_month(month):
    if month is None:
        return None
    try:
        from legal_calc.dates import DateRange
        from legal_calc.params import NoAuthority, POLICY
    except (ModuleNotFoundError, FileNotFoundError):
        return REFERENCE_LEVEL if month >= '2026-07' else None
    year, number = map(int, month.split('-'))
    at = DateRange.month(year, number)
    try:
        return POLICY.resolve('reference_link', at).value * POLICY.resolve('base_salary', at).value
    except NoAuthority:
        return None


def _survivor_amounts(text, today):
    words = normalize(text)
    death, benefit = _survivor_periods(words, today)
    undated = not (list(date_mentions(words, today)) or
                   re.search(r'\b(?:ngày|tháng|năm|hôm|tuần)\s+(?:\d|trước|qua|sau|ngoái|này)', words))
    funeral_ref = _assumed_reference(words, death, 'death', today)
    if funeral_ref is not None:
        funeral = (f'Như vậy, nếu mức tham chiếu tháng mất là {_vnd(funeral_ref)} như người hỏi giả định, '
                   f'người lo mai táng nhận {_vnd(10 * funeral_ref)}. ')
    else:
        official = REFERENCE_LEVEL if undated else _reference_for_month(death)
        if official is None:
            funeral = 'Như vậy, cần đối chiếu mức tham chiếu áp dụng tại tháng mất để tính tiền mai táng. '
        else:
            condition = 'với mức tham chiếu tại tháng mất' if death else 'nếu tháng mất áp dụng mức từ ngày 01/7/2026'
            funeral = f'Như vậy, {condition}, người lo mai táng nhận {_vnd(10 * official)}. '
    if death and benefit and benefit <= death:
        return funeral + 'Theo khoản 3 Điều 87, kỳ hưởng tuất hằng tháng bắt đầu sớm nhất từ tháng liền sau tháng mất. '
    ref = _assumed_reference(words, benefit, 'benefit', today)
    if ref is None:
        ref = _reference_for_month(benefit)
    if ref is None and undated:
        # Chưa có kỳ hưởng: chỉ minh họa nếu kỳ đó cũng dùng mức giả định.
        ref = funeral_ref if funeral_ref is not None else REFERENCE_LEVEL
    if ref is None:
        return funeral + 'Cần đối chiếu mức tham chiếu của kỳ hưởng để tính tiền tuất hằng tháng. '
    period = f'tháng {int(benefit[5:])}/{benefit[:4]}' if benefit else 'kỳ hưởng'
    return (funeral + f'{_own_pension(text, ref)}Nếu {period} áp dụng mức tham chiếu {_vnd(ref)}, '
            f'mỗi thân nhân đủ điều kiện nhận tuất hằng tháng {_vnd(ref * 0.5)}. '
            f'Nếu không có người trực tiếp nuôi dưỡng thì nhận {_vnd(ref * 0.7)}. ')


def survivor_fact(text: str, today: date | None = None) -> str | None:
    """Câu mốc M09: người đang hưởng lương hưu (bắt buộc) mất → mai táng (Điều 85), tuất hằng tháng (Điều 86, 87)
    hoặc một lần (Điều 89), hồ sơ trong 90 ngày (Điều 91)."""
    if not (_DEATH.search(text) and _ON_PENSION.search(text)) or _VOLUNTARY.search(text):
        return None
    return ('Theo khoản 1 và khoản 2 Điều 85 Luật Bảo hiểm xã hội số 41/2024/QH15, người đang hưởng lương hưu chết thì có trợ cấp mai táng. '
            'Tổ chức, cá nhân lo mai táng được nhận một lần bằng 10 lần mức tham chiếu tại tháng người đó chết. '
            'Theo điểm b khoản 1 và khoản 2 Điều 86 Luật này, thân nhân được hưởng tuất hằng tháng gồm các nhóm sau. '
            'Con dưới 18 tuổi hoặc con suy giảm khả năng lao động từ 81% trở lên thuộc nhóm được hưởng. '
            'Vợ hoặc chồng đủ tuổi nghỉ hưu hoặc suy giảm từ 81% trở lên cũng thuộc nhóm được hưởng. '
            'Còn có cha mẹ đủ tuổi nghỉ hưu hoặc suy giảm từ 81% trở lên mà người chết có nghĩa vụ nuôi dưỡng. '
            'Theo khoản 1 Điều 87 Luật này, mức tuất hằng tháng mỗi thân nhân bằng 50% mức tham chiếu. '
            'Nếu không có người trực tiếp nuôi dưỡng thì bằng 70%. '
            'Theo khoản 2 Điều 89 Luật này, tuất một lần bằng 48 tháng lương hưu nếu chết trong 02 tháng đầu hưởng lương hưu. '
            'Từ tháng thứ ba mỗi tháng giảm 0,5 tháng nhưng không thấp hơn 03 tháng lương hưu. '
            'Theo khoản 1 Điều 91 Luật này, thân nhân nộp hồ sơ cho cơ quan bảo hiểm xã hội trong 90 ngày kể từ ngày người đó chết. '
            'Theo khoản 3 Điều 86 Luật này, có trường hợp loại trừ với con suy giảm, vợ, chồng, cha, mẹ. '
            'Họ không được tuất hằng tháng nếu đang hưởng tiền lương và tham gia bảo hiểm xã hội bắt buộc. '
            'Tương tự nếu đang hưởng lương hưu, trợ cấp hằng tháng bằng hoặc cao hơn mức tham chiếu. '
            'Theo khoản 13 Điều 141 Luật này, mức tham chiếu bằng lương cơ sở khi chưa bãi bỏ mức lương cơ sở. '
            'Khoản 2 Điều 3 Nghị định số 161/2026/NĐ-CP ấn định mức lương cơ sở mới từ ngày 01/7/2026. '
            + _survivor_amounts(text, today) +
            'Nếu không có ai đủ điều kiện hưởng hằng tháng hoặc thân nhân chọn nhận một lần thì tính theo số tháng người mất đã hưởng lương hưu. '
            'Hồ sơ nộp trong 90 ngày kể từ ngày mất.')


def _own_pension(text: str, ref: int) -> str:
    match = _OWN_PENSION.search(text)
    amount = salary_vnd('lương ' + text[match.end() - 1:]) if match else None
    if not amount or amount < ref:
        return ''
    return (f'Người hỏi đang hưởng lương hưu {_vnd(amount)}, bằng hoặc cao hơn mức tham chiếu {_vnd(ref)}. '
            'Vì vậy, người hỏi không thuộc diện hưởng tuất hằng tháng. '
            'Nếu không còn thân nhân khác đủ điều kiện hưởng hằng tháng thì gia đình nhận tuất một lần. ')


def voluntary_maternity_fact(text: str) -> str | None:
    """Trợ cấp thai sản cho người đóng BHXH tự nguyện (Điều 94, Điều 95 Luật BHXH 2024)."""
    if not (_VOLUNTARY.search(text) and _BIRTH.search(text)):
        return None
    return ('Theo khoản 1 Điều 94 Luật Bảo hiểm xã hội số 41/2024/QH15, người đóng tự nguyện đủ thời gian quy định được hưởng trợ cấp thai sản. '
            'Cần đóng từ đủ 06 tháng trở lên trong thời gian 12 tháng trước khi sinh con. '
            'Thời gian này có thể chỉ đóng tự nguyện hoặc vừa đóng bắt buộc vừa đóng tự nguyện. '
            'Theo khoản 1 Điều 95 Luật này, trợ cấp là 2.000.000 đồng cho mỗi con được sinh ra.'
            + (' Theo khoản 4 Điều 94 Luật này, người đủ điều kiện cả hai chế độ chỉ được hưởng chế độ thai sản trong bảo hiểm xã hội bắt buộc. '
               'Theo khoản 3 Điều 94 Luật này, nếu cả cha và mẹ cùng đủ điều kiện hưởng trợ cấp tự nguyện thì chỉ cha hoặc mẹ được hưởng.'
               if _COMPULSORY.search(text) else ''))
