"""Trợ cấp hưu trí xã hội theo Điều 21 Luật BHXH 2024 và Điều 3 Nghị định 176/2025/NĐ-CP.

Người hỏi thường nói "bà tôi 76 tuổi không có lương hưu"; kho trả về khoản 1 (đủ 75 tuổi) mà bỏ sót
khoản 2 (70 đến dưới 75 tuổi thuộc hộ nghèo, cận nghèo), nên Gemini kết luận sai. Module này nêu sẵn kết luận.
"""
import re

_TOPIC = re.compile(r'hưu trí xã hội|(?:không|chưa)\s+(?:có\s+|được\s+|hưởng\s+)?lương hưu', re.I)
# "trước/dưới/trên/từ 75 tuổi" là mốc luật, không phải tuổi người được hỏi.
_AGE = re.compile(r'(?<!\d)(?<!trước )(?<!dưới )(?<!trên )(?<!từ )(\d{2,3})\s*tuổi', re.I)
_FOREIGN = re.compile(r'người nước ngoài|quốc tịch|công dân (?!việt)\w+', re.I)
_PAID = re.compile(r'\bđóng\b', re.I)
_POOR = re.compile(r'hộ\s+(?:cận\s+)?nghèo|cận nghèo', re.I)
_NOT_POOR = re.compile(r'không\s+(?:phải\s+|thuộc\s+|là\s+)*(?:hộ\s+)?(?:cận\s+)?nghèo', re.I)
LAW = 'Điều 21 Luật Bảo hiểm xã hội số 41/2024/QH15 và Điều 3 Nghị định số 176/2025/NĐ-CP'
_CONDITIONS = ('không hưởng lương hưu hoặc trợ cấp bảo hiểm xã hội hằng tháng (hoặc đang hưởng nhưng thấp hơn mức trợ cấp '
               'hưu trí xã hội) và có văn bản đề nghị hưởng trợ cấp hưu trí xã hội')
_AMOUNT = ('mức trợ cấp hưu trí xã hội là 500.000 đồng/tháng; văn bản đề nghị gửi Chủ tịch Ủy ban nhân dân cấp xã nơi '
           'cư trú (Điều 4 Nghị định số 176/2025/NĐ-CP)')


def social_pension_fact(text: str) -> str | None:
    """Dòng dữ kiện cho câu hỏi trợ cấp hưu trí xã hội có nêu tuổi; None nếu không áp dụng."""
    topic = _TOPIC.search(text)
    # Người có đóng BHXH mà chưa đủ năm hỏi về lương hưu, không hỏi trợ cấp hưu trí xã hội.
    if not topic or ('hưu trí xã hội' not in topic.group().lower() and _PAID.search(text)):
        return None
    # Chỉ công dân Việt Nam được hưởng (Điều 21); câu nói người nước ngoài thì không chèn kết luận.
    if _FOREIGN.search(text):
        return None
    ages = {int(match.group(1)) for match in _AGE.finditer(text)}
    # Câu có hai tuổi ("tôi 40 tuổi hỏi cho mẹ 76 tuổi"): không đoán người được hỏi.
    if len(ages) != 1:
        return None
    age = ages.pop()
    poor = bool(_POOR.search(text)) and not _NOT_POOR.search(text)
    short = 'không hưởng lương hưu hoặc trợ cấp bảo hiểm xã hội hằng tháng và có văn bản đề nghị'
    if age >= 75:
        verdict = (f'người {age} tuổi là công dân Việt Nam đã từ đủ 75 tuổi trở lên nên được hưởng trợ cấp hưu trí xã hội '
                   f'500.000 đồng/tháng nếu {short}.')
    elif age >= 70 and poor:
        verdict = (f'người {age} tuổi là công dân Việt Nam thuộc hộ nghèo hoặc hộ cận nghèo được hưởng trợ cấp hưu trí xã '
                   f'hội 500.000 đồng/tháng (khoản 2 Điều 21: từ đủ 70 tuổi đến dưới 75 tuổi thuộc hộ nghèo, hộ cận nghèo) '
                   f'nếu {short}.')
    elif age >= 70:
        verdict = (f'người {age} tuổi (từ đủ 70 tuổi đến dưới 75 tuổi) chỉ được hưởng nếu thuộc hộ nghèo hoặc hộ cận '
                   'nghèo; nếu không thuộc hộ nghèo, cận nghèo thì phải đủ 75 tuổi.')
    else:
        verdict = f'người {age} tuổi chưa đủ tuổi hưởng trợ cấp hưu trí xã hội.'
    rule = ('công dân Việt Nam từ đủ 75 tuổi trở lên, hoặc từ đủ 70 tuổi đến dưới 75 tuổi thuộc hộ nghèo, hộ cận nghèo, '
            f'được hưởng trợ cấp hưu trí xã hội nếu {_CONDITIONS}; {_AMOUNT}')
    return f'Theo {LAW}, {rule}. Như vậy, {verdict}'
