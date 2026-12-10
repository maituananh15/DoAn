"""Mốc dân sự, giữ nguyên độ chính xác người dùng cung cấp."""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date


class DateOverflow(ValueError):
    """Mốc suy ra nằm ngoài lịch dân sự có thể biểu diễn."""


def end_month(value: date) -> date:
    return value.replace(day=monthrange(value.year, value.month)[1])


def shift_month(value: date, months: int) -> date:
    year, index = divmod(value.year * 12 + value.month - 1 + months, 12)
    if not date.min.year <= year <= date.max.year:
        raise DateOverflow("Mốc suy ra nằm ngoài khoảng năm hợp lệ.")
    return date(year, index + 1, min(value.day, monthrange(year, index + 1)[1]))


def month_distance(first: date, last: date) -> int:
    return (last.year - first.year) * 12 + last.month - first.month


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self):
        if type(self.start) is not date or type(self.end) is not date or self.start > self.end:
            raise ValueError("Khoảng ngày không hợp lệ.")

    @classmethod
    def year(cls, year: int):
        return cls(date(year, 1, 1), date(year, 12, 31))

    @classmethod
    def month(cls, year: int, month: int):
        first = date(year, month, 1)
        return cls(first, end_month(first))

    @classmethod
    def of(cls, value):
        return value if isinstance(value, cls) else cls(value, value)


EventDate = date | DateRange
