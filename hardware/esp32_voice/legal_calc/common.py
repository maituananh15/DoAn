"""Kiểm dữ kiện và ghi lại từng bước cùng căn cứ thực sự đã dùng."""
from datetime import date
from decimal import Decimal

from .dates import DateOverflow, DateRange
from .params import NoAuthority
from .types import CalcResult, MissingSlot, Status, Step, Value


class StopCalculation(Exception):
    def __init__(self, status, reason, slots=(), params=()):
        super().__init__(reason)
        self.status = status
        self.slots = slots
        self.params = params


def ask(key, question):
    raise StopCalculation(Status.NEED_INPUT, question, (MissingSlot(key, question),))


def outside(reason):
    raise StopCalculation(Status.OUT_OF_SCOPE, reason)


def ineligible(reason):
    raise StopCalculation(Status.INELIGIBLE, reason)


def number(key, value, question, *, minimum=0, maximum=None, decimal=False):
    accepted = (int, Decimal) if decimal else (int,)
    if type(value) not in accepted or not Decimal(value).is_finite():
        ask(key, question)
    if value < minimum or (maximum is not None and value > maximum):
        ask(key, question)
    return value


def choice(key, value, allowed, question):
    if value not in allowed:
        ask(key, question)
    return value


def flag(key, value, question):
    if type(value) is not bool:
        ask(key, question)
    return value


def period(key, value, question):
    if type(value) is not date and not isinstance(value, DateRange):
        ask(key, question)
    return DateRange.of(value)


def percent(amount, rate):
    return Decimal(amount) * Decimal(rate) / 100


def spoken(value):
    if isinstance(value, date):
        return f"ngày {value.day} tháng {value.month} năm {value.year}"
    if isinstance(value, Decimal):
        value = format(value, "f")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        return value.replace(".", ",")
    return str(value)


class Calculation:
    def __init__(self, data, policy, event_key):
        self.data = data
        self.policy = policy
        self.event_key = event_key
        self.event = getattr(data, event_key)
        self.sources = []
        self.values = []
        self.steps = []
        self.resolved_keys = {}

    def parameter(self, key, event=None, scope="national"):
        at = DateRange.of(event if event is not None else self.event)
        try:
            row = self.policy.resolve(key, at, scope)
        except NoAuthority:
            if at.start != at.end:
                versions = []
                for day in (at.start, at.end):
                    try:
                        versions.append(self.policy.resolve(key, day, scope))
                    except NoAuthority:
                        versions.append(None)
                if versions[0] != versions[1]:
                    ask(self.event_key, "Quy định thay đổi trong khoảng này. Bạn muốn tính cho tháng nào?")
            raise
        self.resolved_keys.setdefault(key, {})[row.key] = None
        for source in row.sources:
            if source not in self.sources:
                self.sources.append(source)
        return row

    def param(self, key, event=None, scope="national"):
        return self.parameter(key, event, scope).value

    def reference(self, event=None):
        factor = self.param("reference_link", event)
        return factor * self.param("base_salary", event)

    def value(self, key, amount, unit, *, kind="actual", party=None):
        if unit.startswith("đồng") and isinstance(amount, Decimal) and amount != amount.to_integral_value():
            kind = "unrounded" if kind == "actual" else kind
        self.values.append(Value(key, amount, unit, self.data.person, self.event, kind, party))

    def step(self, text, operands=(), result=None, *keys, value_key=None, person=None, citations=()):
        versions = dict.fromkeys(version for k in keys for version in self.resolved_keys.get(k, (k,)))
        self.steps.append(Step(text, tuple(operands), result, tuple(versions), value_key,
                               person or self.data.person, tuple(citations)))

    def policy_value(self, key, param_key, unit, text, *, field=None, kind="statutory"):
        """Trả trị số luật định độc lập với việc giải quyết hồ sơ."""
        rule = self.param(param_key)
        amount = rule if field is None else rule[field]
        self.value(key, amount, unit, kind=kind)
        self.step(text, (), amount, param_key, value_key=key)

    def require_params(self, requests):
        values, gaps, reasons = {}, [], []
        for key, scope in requests:
            try:
                values[key] = self.param(key, scope=scope)
            except NoAuthority as e:
                gaps.append(e.key)
                reasons.append(str(e))
        if gaps:
            raise StopCalculation(Status.NO_AUTHORITY, " ".join(dict.fromkeys(reasons)),
                                  params=tuple(gaps))
        return values

    def finish(self, status=Status.OK, reason="", slots=(), params=()):
        return CalcResult(status, tuple(self.values), tuple(self.steps), tuple(self.sources),
                          slots, params, reason)


def run(data, policy, event_key, compute, *, work_classes=("normal",)):
    ctx = Calculation(data, policy, event_key)
    try:
        if data.work_class is None:
            ask("work_class", "Người này làm việc trong điều kiện lao động nào?")
        if data.work_class not in work_classes:
            outside("Trường hợp này cần tra quy định riêng về nghề hoặc lực lượng công tác.")
        period(event_key, ctx.event, "Bạn muốn tính cho thời điểm nào?")
        compute(data, ctx)
    except StopCalculation as e:
        return ctx.finish(e.status, str(e), e.slots, e.params)
    except NoAuthority as e:
        return ctx.finish(Status.NO_AUTHORITY, str(e), params=(e.key,))
    except DateOverflow as e:
        question = "Bạn kiểm tra lại mốc thời gian và số tháng đã khai được không?"
        return ctx.finish(Status.NEED_INPUT, str(e), (MissingSlot(event_key, question),))
    return ctx.finish()


def career(data, ctx):
    """Các tháng còn bảo lưu phải thuộc đúng chế độ và không trùng."""
    scheme = choice("regime", data.regime, ("compulsory", "voluntary", "mixed"),
                    "Bạn tham gia bắt buộc, tự nguyện hay cả hai?")
    if scheme == "mixed":
        ctx.param("mixed_contributions")
    total = data.total_months
    if total is not None:
        total = number("total_months", total, "Tổng thời gian đã đóng là bao nhiêu tháng?")
    amounts = []
    for name, raw, withdrawn in (("compulsory", data.compulsory_months, data.withdrawn_compulsory),
                                 ("voluntary", data.voluntary_months, data.withdrawn_voluntary)):
        title = "bắt buộc" if name == "compulsory" else "tự nguyện"
        slot = name + "_months"
        question = f"Bạn đã đóng bảo hiểm xã hội {title} bao nhiêu tháng?"
        if scheme != "mixed" and scheme != name:
            if raw is not None and (type(raw) is not int or raw != 0):
                ask("regime", "Hồ sơ có thời gian đóng ở cả hai chế độ không?")
            raw = 0
        elif scheme != "mixed" and raw is None:
            raw = total
        elif scheme == "mixed" and raw is None and total is not None:
            other = "voluntary_months" if name == "compulsory" else "compulsory_months"
            known = getattr(data, other)
            if known is not None:
                raw = total - number(other, known, "Bạn kiểm tra lại tổng thời gian và từng phần được không?",
                                     maximum=total)
        raw = number(slot, raw, question)
        redeemed = number("withdrawn_" + name, withdrawn,
                          f"Bao nhiêu tháng {title} đã được giải quyết một lần?", maximum=raw)
        amounts.append(raw - redeemed)
    if number("overlap_months", data.overlap_months, "Hồ sơ có bao nhiêu tháng đóng trùng?"):
        ask("overlap_months", "Sau khi xử lý tháng trùng, mỗi chế độ còn bao nhiêu tháng?")
    if total is not None:
        if total != sum(amounts) + data.withdrawn_compulsory + data.withdrawn_voluntary:
            ask("total_months", "Bạn kiểm tra lại tổng số tháng ở hai chế độ được không?")
    return tuple(amounts)


def rounded_years(months, rule):
    years, extra = divmod(months, rule["months_per_year"])
    if not extra:
        return Decimal(years)
    return years + (rule["half_year"] if extra <= rule["half_end"] else Decimal(1))
