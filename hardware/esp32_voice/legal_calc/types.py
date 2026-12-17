"""Đầu vào và kết quả dùng chung cho các bộ tính."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from .dates import EventDate
from .params import Citation


class Status(str, Enum):
    OK = "ok"
    NEED_INPUT = "need_input"
    INELIGIBLE = "ineligible"
    OUT_OF_SCOPE = "out_of_scope"
    NO_AUTHORITY = "no_authority"

    @property
    def label(self):
        return {self.OK: "đã tính", self.NEED_INPUT: "thiếu dữ kiện",
                self.INELIGIBLE: "không áp dụng", self.OUT_OF_SCOPE: "không áp dụng",
                self.NO_AUTHORITY: "không đủ căn cứ"}[self]


@dataclass(frozen=True, kw_only=True)
class CalcInput:
    person: str = "self"
    work_class: str | None = "normal"


@dataclass(frozen=True, kw_only=True)
class CareerInput(CalcInput):
    """Số tháng từng chế độ trước khi trừ phần đã rút; tổng nếu khai cùng cơ sở."""
    regime: str | None = None
    compulsory_months: int | None = None
    voluntary_months: int | None = None
    total_months: int | None = None
    withdrawn_compulsory: int = 0
    withdrawn_voluntary: int = 0
    overlap_months: int = 0


@dataclass(frozen=True)
class MissingSlot:
    key: str
    question: str


@dataclass(frozen=True)
class Value:
    key: str
    amount: int | Decimal | date | str
    unit: str
    person: str
    period: EventDate
    kind: str
    party: str | None = None  # Bên đóng tiền cho người có hồ sơ.


@dataclass(frozen=True)
class Step:
    text: str
    operands: tuple
    result: object
    param_keys: tuple[str, ...]
    value_key: str | None = None
    person: str | None = None
    citations: tuple[Citation, ...] = ()


@dataclass(frozen=True)
class CalcResult:
    status: Status
    values: tuple[Value, ...]
    steps: tuple[Step, ...]
    sources: tuple[Citation, ...]
    missing_slots: tuple[MissingSlot, ...] = ()
    missing_params: tuple[str, ...] = ()
    reason: str = ""

    @property
    def needs_input(self):
        return bool(self.missing_slots)

    def value(self, key):
        for item in self.values:
            if item.key == key:
                return item.amount
        raise KeyError(key)

    def sources_for(self, step):
        primary = {s.key: s for s in reversed(self.sources)}
        selected = step.citations or tuple(primary[k] for k in step.param_keys if k in primary)
        return tuple(s for s in selected if s in self.sources and s.key in step.param_keys)
