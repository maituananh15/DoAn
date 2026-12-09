"""Tuổi nghỉ hưu theo lộ trình khoản 2 Điều 169 Bộ luật Lao động 2019.

Viết khi kho chưa có NĐ 135/2020 (Gemini phải tự cộng tháng và hay tính sai); module này tính theo
công thức trong luật rồi đưa kết quả vào ngữ cảnh. Từ 10/12/2026 kho có NĐ 135/2020 kèm các bảng phụ lục.
"""
import re
from datetime import date

# Khoản 2 Điều 169: từ 2021 nam 60 tuổi 3 tháng, nữ 55 tuổi 4 tháng; mỗi năm tăng 3 / 4 tháng
# đến khi nam đủ 62 tuổi (2028), nữ đủ 60 tuổi (2035). Trước 2021: 60 / 55 tuổi.
_RULE = {'nam': (60 * 12, 3, 62 * 12), 'nu': (55 * 12, 4, 60 * 12)}
_TOPIC = re.compile(r'nghỉ hưu|lương hưu', re.I)
_AGE = re.compile(r'\btuổi\b', re.I)
# "năm 2026" là năm hỏi; bỏ "sinh năm 1966", "bắt đầu đóng năm 2000", "đi làm từ năm 2005" và số hiệu "41/2024".
_YEAR = re.compile(r'\bnăm\s+((?:19|20)\d{2})\b', re.I)
# "từ năm 2028" vẫn là năm hỏi; chỉ bỏ năm gắn với sinh/bắt đầu đóng/đi làm (sau làm sạch "đóng bảo hiểm xã hội năm").
_NOT_RETIRE_YEAR = re.compile(r'(?:sinh|đóng|bắt đầu|đi làm|vào làm|tham gia)\W*(?:\w+\W+){0,5}(?:từ\s+)?$', re.I)
# "tôi nghỉ hưu được chưa", "khi nào được nghỉ hưu": hỏi tuổi nghỉ hưu dù không có chữ "tuổi".
_WHEN = re.compile(r'nghỉ hưu\s+được\s+chưa|(?:khi nào|bao giờ|lúc nào)\s+(?:thì\s+)?(?:được\s+)?nghỉ hưu', re.I)
# Giới tính người hỏi; "Việt Nam", "miền Nam" không phải giới tính.
_SEX = {'nam': re.compile(r'(?<!việt )(?<!miền )\bnam\b', re.I), 'nu': re.compile(r'\bnữ\b', re.I)}
# Tuổi người hỏi ("60 tuổi", "61 tuổi 6 tháng"); "trước/dưới/trên/từ 60 tuổi" là mốc luật.
_PERSON_AGE = re.compile(r'(?<!\d)(?<!trước )(?<!dưới )(?<!trên )(?<!từ )(\d{2})\s*tuổi(?:\s+(\d{1,2})\s*tháng)?', re.I)
_SEX_WORD = {'nam': 'nam', 'nu': 'nữ'}
# "sinh tháng 8/1972", "sinh tháng 4 năm 1970", "sinh 3/1966", "sinh ngày 12/3/1966" (tầng A khung huu_nam_sinh).
# "nam sinh năm 1970", "sinh 1975": chỉ có năm sinh.
_BIRTH_YEAR = re.compile(r'sinh\s+(?:vào\s+)?(?:năm\s+)?((?:19|20)\d{2})\b', re.I)
_BIRTH = re.compile(r'sinh\s+(?:ngày\s+\d{1,2}\s*/\s*|tháng\s+)?(\d{1,2})\s*(?:/|năm\s+)\s*((?:19|20)\d{2})\b', re.I)


def retirement_age(sex: str, year: int) -> tuple[int, int]:
    base, step, cap = _RULE[sex]
    months = base if year < 2021 else min(base + step * (year - 2020), cap)
    return divmod(months, 12)


def _say(age: tuple[int, int]) -> str:
    years, months = age
    return f'đủ {years} tuổi' + (f' {months} tháng' if months else '')


def _reach(sex: str, month: int, born: int) -> tuple[int, int, tuple[int, int]] | None:
    """(năm, tháng, tuổi cần đạt) khi người sinh tháng/năm đó đủ tuổi nghỉ hưu."""
    # Năm đủ tuổi Y phải khớp với tuổi nghỉ hưu của chính năm Y (lộ trình tăng theo năm).
    for year in range(born + 55, born + 64):
        need = retirement_age(sex, year)
        index = born * 12 + month - 1 + need[0] * 12 + need[1]
        if index // 12 == year:
            return year, index % 12 + 1, need
    return None


_LAW_64 = 'Theo Điều 64 Luật Bảo hiểm xã hội này, để hưởng lương hưu còn cần đóng bảo hiểm xã hội đủ 15 năm trở lên.'


def _birth_verdict(text: str) -> tuple[int, str] | None:
    """Thời điểm đủ tuổi nghỉ hưu theo tháng năm sinh (hoặc chỉ năm sinh); None nếu không rõ giới tính hoặc ngày sinh."""
    sexes = [sex for sex, pattern in _SEX.items() if pattern.search(text)]
    births = {(int(m.group(1)), int(m.group(2))) for m in _BIRTH.finditer(text)}
    if len(sexes) != 1:
        return None
    sex = sexes[0]
    who = f'Như vậy, lao động {_SEX_WORD[sex]}'
    normal = 'làm việc trong điều kiện lao động bình thường'
    if not births:
        # "sinh năm 1970": không biết tháng sinh, tính cả 12 tháng.
        years = {int(m.group(1)) for m in _BIRTH_YEAR.finditer(text)}
        if len(years) != 1:
            return None
        born = years.pop()
        reached = [r for r in (_reach(sex, month, born) for month in range(1, 13)) if r]
        if len(reached) != 12:
            return None
        first, last = reached[0], reached[-1]
        needs = sorted({r[2] for r in reached})
        need = _say(needs[0])[3:] + ('' if len(needs) == 1 else f' đến {_say(needs[-1])[3:]}')
        when = (f'vào năm {first[0]}' if first[0] == last[0]
                else f'vào năm {first[0]} hoặc năm {last[0]}, tùy tháng sinh')
        return first[0], (f'{who} sinh năm {born} {normal} sẽ đủ tuổi nghỉ hưu {when}. '
                          f'Tuổi cần đạt là {need}. {_LAW_64}')
    if len(births) != 1:
        return None
    month, born = births.pop()
    if not 1 <= month <= 12:
        return None
    reached = _reach(sex, month, born)
    if reached is None:
        return None
    year, at, need = reached
    return year, (f'{who} sinh tháng {month}/{born} {normal} sẽ đủ tuổi nghỉ hưu vào tháng {at}/{year}. '
                  f'Tuổi cần đạt là {_say(need)[3:]}. {_LAW_64}')


def _verdict(text: str, year: int) -> str | None:
    """So tuổi người hỏi với tuổi nghỉ hưu năm đó; None nếu không rõ giới tính hoặc có nhiều tuổi."""
    sexes = [sex for sex, pattern in _SEX.items() if pattern.search(text)]
    ages = {(int(m.group(1)), int(m.group(2) or 0)) for m in _PERSON_AGE.finditer(text)}
    if len(sexes) != 1 or len(ages) != 1:
        return None
    sex, (years, months) = sexes[0], ages.pop()
    need = retirement_age(sex, year)
    need_months = need[0] * 12 + need[1]
    who = f'Như vậy, lao động {_SEX_WORD[sex]} {years} tuổi' + (f' {months} tháng' if months else '') + f' trong năm {year}'
    normal = 'tuổi nghỉ hưu trong điều kiện lao động bình thường'
    if years * 12 + months >= need_months:
        return (f'{who} đã đủ {normal}. Tuổi cần đạt là {_say(need)}. '
                'Theo Điều 64 Luật Bảo hiểm xã hội này, để hưởng lương hưu còn cần đóng bảo hiểm xã hội đủ 15 năm trở lên.')
    # Chỉ nói số năm tròn: người 61 tuổi có thể đã hoặc chưa tròn 61 tuổi 6 tháng.
    if not months and (years + 1) * 12 > need_months:
        return f'{who} đủ {normal} khi tròn {_say(need)[3:]}.'
    # Lộ trình tăng theo năm: tuổi của năm hỏi không phải tuổi người này sẽ nghỉ (C18 NT018: nữ 50 tuổi năm 2026 được
    # nói "cần đủ 57 tuổi", đúng ra đủ 60 tuổi khoảng năm 2036). Không biết tháng sinh nên nói "khoảng năm".
    later = year
    while (years + later - year) * 12 + months < retirement_age(sex, later)[0] * 12 + retirement_age(sex, later)[1]:
        later += 1
    return (f'{who} chưa đủ {normal}. Tuổi nghỉ hưu năm {year} là {_say(need)}. '
            f'Tuổi nghỉ hưu tăng dần theo từng năm, nên người này đủ tuổi nghỉ hưu vào khoảng năm {later}, '
            f'khi {_say(retirement_age(sex, later))}. '
            'Theo Điều 64 Luật Bảo hiểm xã hội này, để hưởng lương hưu còn cần đóng bảo hiểm xã hội đủ 15 năm trở lên.')


def retirement_fact(text: str, today: date) -> str | None:
    """Dòng dữ kiện tính sẵn cho câu hỏi về tuổi nghỉ hưu; None nếu câu không hỏi về tuổi nghỉ hưu."""
    if not (_TOPIC.search(text) and (_AGE.search(text) or _WHEN.search(text))):
        return None
    years = [int(match.group(1)) for match in _YEAR.finditer(text)
             if not _NOT_RETIRE_YEAR.search(text[max(0, match.start() - 40):match.start()])]
    year = years[0] if years else today.year
    birth = _birth_verdict(text)
    if birth:
        year, verdict = birth
    else:
        verdict = _verdict(text, year)
    return (
        # Chỉ nêu kết quả đã tính, không nêu mốc 2021, để Gemini không lấy nhầm mốc đó làm đáp án.
        'Theo khoản 2 Điều 169 Bộ luật Lao động số 45/2019/QH14, tuổi nghỉ hưu trong điều kiện lao động bình thường được tính theo từng năm. '
        f'Trong năm {year}, tuổi này là {_say(retirement_age("nam", year))} với lao động nam. '
        f'Tuổi này là {_say(retirement_age("nu", year))} với lao động nữ. '
        'Theo khoản 3 Điều 169 Bộ luật này, một số người có thể nghỉ hưu ở tuổi thấp hơn, không quá 5 tuổi. '
        'Đó là người suy giảm khả năng lao động, làm nghề nặng nhọc, độc hại hoặc ở vùng đặc biệt khó khăn. '
        'Mức thấp hơn này có ngoại lệ khi luật khác quy định. '
        'Một số trường hợp tại Điều 64, Điều 65 Luật Bảo hiểm xã hội số 41/2024/QH15 được thấp hơn tối đa 10 tuổi. '
        'Theo khoản 4 Điều 169 Bộ luật này, người có trình độ chuyên môn, kỹ thuật cao có thể nghỉ hưu muộn hơn, không quá 5 tuổi.'
        + (f' {verdict}' if verdict else '')
    )
