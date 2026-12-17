"""Căn cứ và hỗ trợ tự nguyện dùng chung khi đóng tháng và đóng bù."""
from .common import StopCalculation, ask, number, percent
from .dates import DateRange
from .params import NoAuthority
from .types import Status


def annual_key(ctx, prefix):
    span = DateRange.of(ctx.event)
    if span.start.year != span.end.year:
        ask(ctx.event_key, "Bạn đóng vào tháng nào, năm nào?")
    return f"{prefix}_{span.start.year}"


def income_basis(ctx, income, required):
    amount = number("chosen_income", income, "Bạn chọn thu nhập tháng bao nhiêu đồng?", minimum=1)
    values, gaps, reasons = {}, [], []
    try:
        ceiling = ctx.param("tn_base")["maximum"] * ctx.reference()
    except NoAuthority as error:
        gaps.append(error.key)
        reasons.append(str(error))
    else:
        if amount > ceiling:
            ask("chosen_income", "Thu nhập đã chọn vượt trần. Bạn chọn lại mức bao nhiêu đồng?")
    poverty_key = annual_key(ctx, "rural_poverty")
    for key, scope in [(poverty_key, "national"), *required]:
        try:
            values[key] = ctx.param(key, scope=scope)
        except NoAuthority as error:
            gaps.append(error.key)
            reasons.append(str(error))
    if poverty_key in values and amount < values[poverty_key]:
        ask("chosen_income", "Bạn chọn lại mức thu nhập trong khoảng được phép là bao nhiêu?")
    if gaps:
        raise StopCalculation(Status.NO_AUTHORITY, " ".join(dict.fromkeys(reasons)), params=tuple(gaps))
    return amount, values[poverty_key], values


def support_rate(ctx, groups):
    rates = ctx.param("voluntary_support")
    if not isinstance(groups, tuple) or not groups or any(g not in rates for g in groups):
        ask("support_classes", "Bạn thuộc nhóm nào được hỗ trợ đóng tự nguyện?")
    return max(rates[g] for g in groups)


def national_support(ctx, poverty, groups, used, months):
    limit = ctx.param("voluntary_support_limit")
    used = number("used_support_months", used, "Bạn đã được hỗ trợ đóng bao nhiêu tháng?")
    remaining = min(months, max(0, limit - used))
    if not remaining:
        return 0
    return percent(percent(poverty, ctx.param("voluntary_rate")), support_rate(ctx, groups)) * remaining
