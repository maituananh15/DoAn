"""Đối chiếu tháng thực đóng và các cửa sổ Điều 50 Luật BHXH."""
from datetime import date

from .common import ask, flag, number
from .dates import DateRange, shift_month


def contribution_windows(data, ctx):
    ordinary = ctx.param("mat_ordinary")
    fertility = ctx.param("mat_fertility")
    shorter, longer = ordinary["window"], fertility["window"]
    counts = [data.eligible_bb_months_12, data.eligible_bb_months_24]
    total = data.total_bb
    if total is not None:
        total = number("total_bb", total, "Tổng thời gian bắt buộc đã đóng là bao nhiêu tháng?")
    for i, window in enumerate((shorter, longer)):
        if counts[i] is not None:
            counts[i] = number(f"eligible_bb_months_{window}", counts[i],
                               f"Trong {window} tháng trước sinh có bao nhiêu tháng đóng bắt buộc?",
                               maximum=window if total is None else min(total, window))
    recent, extended = counts
    if recent is not None and extended is not None and not 0 <= extended - recent <= longer - shorter:
        ask("eligible_bb_months_24", "Bạn kiểm tra lại số tháng đóng ở hai cửa sổ lồng nhau được không?")
    if data.contribution_months is not None:
        records = data.contribution_months
        if not isinstance(records, (tuple, list)):
            ask("contribution_months", "Những tháng nào đã thực đóng bảo hiểm bắt buộc?")
        months = set()
        for item in records:
            if type(item) is not date or item.replace(day=1) in months:
                ask("contribution_months", "Bạn kiểm tra lại các tháng đã đóng, mỗi tháng ghi một lần được không?")
            months.add(item.replace(day=1))
        if total is not None and len(months) > total:
            ask("total_bb", "Số tháng trong lịch đóng vượt tổng thời gian. Tổng đúng là bao nhiêu?")
        span = DateRange.of(data.event_date)
        first = span.start.replace(day=1)
        if span.end.replace(day=1) != first:
            ask("event_date", "Sự kiện thai sản thuộc tháng nào?")
        cutoff = ctx.param("maternity_month_cutoff")
        last_months = {first if day.day >= cutoff and first in months else shift_month(first, -1)
                       for day in (span.start, span.end)}
        options = []
        for last in sorted(last_months):
            pair = tuple(sum(shift_month(last, 1 - window) <= m <= last for m in months)
                         for window in (shorter, longer))
            if all(claimed is None or claimed == actual for claimed, actual in zip(counts, pair)):
                options.append((*pair, total))
        if not options:
            ask("contribution_months", "Số tháng khai trong cửa sổ khác với lịch thực đóng. Số nào đúng?")
        return tuple(dict.fromkeys(options))
    return ((recent, extended, total),)


def mother_qualifies(data, ctx, counts):
    answers = {_qualifies_in_window(data, ctx, window) for window in counts}
    if len(answers) != 1:
        ask("event_date", "Ngày sinh nằm trước hay từ ngày tính cả tháng sinh?")
    return answers.pop()


def _qualifies_in_window(data, ctx, counts):
    recent, extended, total = counts
    ordinary = ctx.param("mat_ordinary")
    if recent is not None and recent >= ordinary["required"]:
        return True
    fertility = ctx.param("mat_fertility")
    if data.infertility_leave is True and extended is not None and extended >= fertility["required"]:
        return True
    rest = ctx.param("mat_prescribed")
    if (data.prescribed_rest is True and total is not None and total >= rest["total"]
            and recent is not None and recent >= rest["required"]):
        return True
    if total is not None and total < min(ordinary["required"], fertility["required"], rest["total"]):
        return False
    if recent is None:
        ask("eligible_bb_months_12", "Trong cửa sổ trước sinh đã đóng bắt buộc bao nhiêu tháng?")
    if recent >= rest["required"] and (total is None or total >= rest["total"]):
        if flag("prescribed_rest", data.prescribed_rest, "Có phải nghỉ dưỡng thai theo chỉ định không?"):
            if total is None:
                ask("total_bb", "Tổng cộng đã đóng bắt buộc bao nhiêu tháng?")
            return True
    if extended is None or extended >= fertility["required"]:
        if flag("infertility_leave", data.infertility_leave, "Có phải nghỉ việc để điều trị vô sinh không?"):
            if extended is None:
                ask("eligible_bb_months_24", "Trong cửa sổ điều trị vô sinh đã đóng bắt buộc bao nhiêu tháng?")
            return True
    return False
