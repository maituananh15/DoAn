"""Bảng chính sách chỉ nạp một lần. Tra cả khoảng ngày, kể cả hai đầu mút."""
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

from .dates import DateRange, EventDate


@dataclass(frozen=True)
class Citation:
    key: str
    path: str
    article: str
    clause: str  # Giữ cả điểm và dải khoản như trong bảng đối chiếu.
    quote: str
    start: date | None
    end: date | None
    footnote: str | None = None  # Chú thích chứa điều khoản của luật sửa đổi trong VBHN.

    @property
    def paragraph(self):
        return self.clause.partition(".")[0]

    @property
    def point(self):
        return self.clause.partition(".")[2] or None


@dataclass(frozen=True)
class Parameter:
    key: str
    value: object
    unit: str
    start: date | None
    end: date | None
    scope: str
    description: str
    sources: tuple[Citation, ...]
    reason: str = ""
    family: str | None = None


class NoAuthority(LookupError):
    def __init__(self, key, reason):
        super().__init__(reason)
        self.key = key


@dataclass(frozen=True)
class PolicySnapshot:
    rows: tuple[Parameter, ...]

    def resolve(self, key: str, event_date: EventDate, scope: str = "national") -> Parameter:
        period = DateRange.of(event_date)
        candidates = [p for p in self.rows if key in (p.key, p.family)
                      and (p.start or date.min) <= period.end and (p.end or date.max) >= period.start]
        matches = [p for p in candidates if p.scope == scope]
        if len(matches) == 1:
            p = matches[0]
            if (p.start or date.min) <= period.start and period.end <= (p.end or date.max):
                if p.sources and p.value is not None:
                    return p
                raise NoAuthority(p.key, p.reason or "Kho chưa có trị số áp dụng.")
        if not matches:
            for p in candidates:
                if p.scope == "local" and not p.sources:
                    raise NoAuthority(p.key, p.reason)
        raise NoAuthority(key, "Kho chưa có một phiên bản áp dụng cho toàn bộ kỳ này.")


def _frozen(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _frozen(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(map(_frozen, value))
    return value


def _load():
    entries = json.loads(Path(__file__).with_name("policy.json").read_text(encoding="utf-8"),
                         parse_float=Decimal)
    rows = []
    for entry in entries:
        for field in ("start", "end"):
            if entry[field]:
                entry[field] = date.fromisoformat(entry[field])
        entry["value"] = _frozen(entry["value"])
        entry["sources"] = tuple(Citation(key=entry["key"], start=entry["start"],
                                          end=entry["end"], **s) for s in entry["sources"])
        rows.append(Parameter(**entry))
    return PolicySnapshot(tuple(rows))


POLICY = _load()
