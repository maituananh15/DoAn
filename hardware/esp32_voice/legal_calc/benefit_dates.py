"""Mốc ngày, tháng và phiên bản luật dùng để xét các chế độ."""
from .common import ask, period
from .params import NoAuthority


def exact_day(key, value, question):
    span = period(key, value, question)
    if span.start != span.end:
        ask(key, question)
    return span.start


def single_month(key, value, question):
    span = period(key, value, question)
    if (span.start.year, span.start.month) != (span.end.year, span.end.month):
        ask(key, question)
    return span.start.replace(day=1)


def effective_from(ctx, key):
    starts = [row.start for row in ctx.policy.rows if row.key == key and row.start is not None]
    if not starts:
        raise NoAuthority(key, "Kho chưa xác định mốc hiệu lực của quy định này.")
    return min(starts)
