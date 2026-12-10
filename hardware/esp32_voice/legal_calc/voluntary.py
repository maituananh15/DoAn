"""Căn cứ và hỗ trợ tự nguyện dùng chung khi đóng tháng và đóng bù."""
from .common import ask, number, percent
from .dates import DateRange


def annual_key(ctx, prefix):
    span = DateRange.of(ctx.event)
    if span.start.year != span.end.year:
        ask(ctx.event_key, "Bạn đóng vào tháng nào, năm nào?")
    return f"{prefix}_{span.start.year}"


def income_basis(ctx, income, poverty):
    amount = number("chosen_income", income, "Bạn chọn thu nhập tháng bao nhiêu đồng?", minimum=1)
    ceiling = ctx.param("tn_base")["maximum"] * ctx.reference()
    if not poverty <= amount <= ceiling:
        ask("chosen_income", "Bạn chọn lại mức thu nhập trong khoảng được phép là bao nhiêu?")
    return amount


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
