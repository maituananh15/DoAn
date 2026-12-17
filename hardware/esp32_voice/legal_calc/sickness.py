"""C8 – ốm đau, điều trị dài ngày và chăm từng con ốm."""
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal

from .benefit_dates import effective_from
from .common import ask, choice, flag, ineligible, number, outside, percent, run
from .dates import DateRange, EventDate
from .params import POLICY
from .types import CalcInput

SICKNESS_KINDS = ("self", "long", "child")


@dataclass(frozen=True, kw_only=True)
class SicknessInput(CalcInput):
    leave_on: EventDate | None = None
    kind: str | None = None  # self, long, child
    mode: str = "amount"  # limit, rate, amount
    participant_group: str | None = None  # employee: nhóm BB hưởng chế độ ốm đau
    conditions: str | None = None  # normal, listed_hazard, hardship_area
    eligible_event: bool | None = None  # Sự kiện thuộc Điều 42, không thuộc diện loại trừ.
    overlapping: bool | None = None  # Các ngày yêu cầu trùng nghỉ chế độ khác.
    overlap_days: int | None = None  # Số ngày làm việc trọn bị trùng.
    overlap_fractions: tuple[int | Decimal, ...] | None = None  # Phần trùng từng ngày trong workday_fractions.
    compulsory_months: int | None = None
    voluntary_months: int | None = None
    child_age_months: int | None = None
    year_days_used: int | Decimal | None = None  # Cùng người, cùng năm, cùng con nếu chăm con.
    transition_long_days: int | Decimal | None = None  # Phần trong tổng đã hưởng thuộc đợt dài ngày cũ.
    ordinary_exhausted: bool | None = None  # Đã hết hạn hưởng thông thường của năm đang xét.
    listed_long_illness: bool | None = None  # Đang điều trị tiếp bệnh đã xác nhận thuộc danh mục.
    approved_work_days: int | Decimal | None = None  # Các ngày trọn và tối đa một phần ngày.
    workday_fractions: tuple[int | Decimal, ...] | None = None  # Nhiều ngày không trọn.
    salary_basis: int | None = None  # Căn cứ tháng đã xác định theo Điều 45.1.


def _days(data, half):
    overlap_days = 0 if data.overlap_days is None else data.overlap_days
    start = DateRange.of(data.leave_on).end
    calendar_days_left = (start.replace(month=12, day=31) - start).days + 1

    def check_year(day_count):
        if day_count > calendar_days_left:
            ask("approved_work_days", "Đợt nghỉ có thể sang năm mới. Bạn cho số ngày được duyệt riêng của từng năm được không?")

    def rounded(part):
        whole = int(part)
        fraction = part - whole
        if not fraction:
            return whole
        return whole + (half if fraction < half else 1)

    if data.workday_fractions is None:
        raw = number("approved_work_days", data.approved_work_days, "Thực nghỉ bao nhiêu ngày làm việc?",
                     decimal=True)
        check_year(raw)
        excluded = number("overlap_days", overlap_days, "Có bao nhiêu ngày làm việc trọn bị trùng?",
                          maximum=int(raw))
        if data.overlap_fractions is not None:
            ask("workday_fractions", "Bạn cho thời gian nghỉ và phần trùng của từng ngày được không?")
        return rounded(raw - excluded)
    if data.approved_work_days is not None or not isinstance(data.workday_fractions, (list, tuple)):
        ask("workday_fractions", "Bạn cho thời gian thực nghỉ của từng ngày được không?")
    parts = [number("workday_fractions", part, "Mỗi ngày nghỉ bao nhiêu phần ngày?", maximum=1, decimal=True)
             for part in data.workday_fractions]
    check_year(sum(part > 0 for part in parts))
    if data.overlap_fractions is not None:
        overlaps = data.overlap_fractions
        if data.overlap_days is not None or not isinstance(overlaps, (tuple, list)) or len(overlaps) != len(parts):
            ask("overlap_fractions", "Bạn cho một phần thời gian trùng ứng với mỗi ngày nghỉ được không?")
        return sum(rounded(part - number("overlap_fractions", overlap, "Phần trùng trong từng ngày là bao nhiêu?",
                                         maximum=part, decimal=True)) for part, overlap in zip(parts, overlaps))
    excluded = number("overlap_days", overlap_days, "Có bao nhiêu ngày làm việc trọn bị trùng?",
                      maximum=parts.count(1))
    return sum(rounded(part) for part in parts) - excluded


def _annual_limit(data, ctx, kind):
    if kind == "child":
        rule = ctx.param("sick_child")
        age = number("child_age_months", data.child_age_months, "Con đang ốm bao nhiêu tháng tuổi?")
        idx = bisect_right([y * 12 for y in rule["ages"]], age)
        if idx >= len(rule["days"]):
            ineligible("Con đã vượt độ tuổi hưởng chế độ chăm con ốm.")
        return rule["days"][idx], None, "sick_child"
    months = number("compulsory_months", data.compulsory_months, "Bạn đã đóng bắt buộc bao nhiêu tháng?")
    conditions = choice("conditions", data.conditions, ("normal", "listed_hazard", "hardship_area"),
                        "Điều kiện làm việc khi nghỉ thuộc diện bình thường hay diện được tăng ngày?")
    key = "sick_days_normal" if conditions == "normal" else "sick_days_hazard"
    rule = ctx.param(key)
    band = bisect_right([y * 12 for y in rule["thresholds"]], months)
    return rule["days"][band], months, key


def _long_rate(ctx, months):
    rule = ctx.param("sick_long")
    band = bisect_right([y * 12 for y in rule["thresholds"]], months)
    return rule["rates"][band]


def _continued_treatment(data, ctx):
    ctx.param("sick_route")
    return flag("listed_long_illness", data.listed_long_illness,
                "Sau khi hết hạn thường, người nghỉ có tiếp tục điều trị bệnh thuộc danh mục dài ngày không?")


def _record_limit(data, ctx, kind):
    limit, months, key = _annual_limit(data, ctx, kind)
    ctx.value("annual_limit", limit, "ngày làm việc", kind="ordinary_maximum" if kind == "long" else "maximum")
    ctx.step("Xác định hạn ngày trong năm cho đúng người và đúng chế độ.", (), limit, key, value_key="annual_limit")
    return limit, months, key


def _daily_amount(data, ctx, rate, rate_key, divisor):
    ctx.param("sick_salary_base")
    salary = number("salary_basis", data.salary_basis, "Tiền lương tháng làm căn cứ hưởng là bao nhiêu?", minimum=1)
    daily = percent(salary, rate) / divisor
    ctx.value("daily_amount", daily, "đồng/ngày")
    ctx.step("Tính mức hưởng một ngày theo tiền lương tháng, tỷ lệ và số chia luật định.",
             (salary, rate, divisor), daily, rate_key, "sick_day_value", "sick_salary_base", value_key="daily_amount")
    return salary


def _calculate(data, ctx):
    mode = choice("mode", data.mode, ("limit", "rate", "amount", "daily"), "Bạn hỏi hạn ngày, tỷ lệ hay tiền trợ cấp?")
    if data.participant_group in ("military", "officer", "police", "cipher", "special"):
        outside("Đối tượng này hưởng chế độ theo quy định chuyên ngành.")
    ctx.param("sick_eligible")
    span = DateRange.of(data.leave_on)
    if span.start.year != span.end.year:
        ask("leave_on", "Đợt nghỉ qua năm mới. Bạn cho số ngày theo từng năm được không?")
    group = choice("participant_group", data.participant_group, ("employee", "voluntary", "other"),
                   "Người nghỉ có thuộc nhóm tham gia bắt buộc được hưởng ốm đau không?")
    if group != "employee":
        ineligible("Người nghỉ không thuộc nhóm được hưởng chế độ ốm đau bắt buộc.")
    kind = choice("kind", data.kind, SICKNESS_KINDS, "Nghỉ cho bản thân, điều trị tiếp hay chăm con?")
    lookup_limit = mode == "limit" and kind != "long"
    if not lookup_limit or data.eligible_event is not None:
        if not flag("eligible_event", data.eligible_event, "Đợt nghỉ đã được xác nhận thuộc diện ốm đau chưa?"):
            ineligible("Lý do nghỉ không đủ điều kiện hưởng ốm đau.")
    if (lookup_limit and data.overlapping in (None, False)
            and data.overlap_days is None and data.overlap_fractions is None):
        _record_limit(data, ctx, kind)
        return
    overlaps = flag("overlapping", data.overlapping, "Đợt đang đề nghị có phần nào trùng với thời gian nghỉ chế độ khác không?")
    actual = None
    if overlaps or data.overlap_days is not None or data.overlap_fractions is not None:
        if overlaps and data.overlap_days is None and data.overlap_fractions is None:
            ask("overlap_days", "Trùng bao nhiêu ngày làm việc trọn, hoặc trùng phần nào trong từng ngày nghỉ?")
        half = ctx.param("sick_day_value")["half_day"]
        actual = _days(data, half)
        has_overlap = bool(data.overlap_days or (data.overlap_fractions and any(data.overlap_fractions)))
        if overlaps != has_overlap:
            ask("overlap_days", "Bạn kiểm tra lại số ngày trùng với thông tin về thời gian nghỉ chế độ khác được không?")
        if overlaps and not actual:
            ineligible("Toàn bộ thời gian đề nghị trùng với thời gian nghỉ chế độ khác.")
    day_rule = ctx.param("sick_day_value")
    if lookup_limit:
        _record_limit(data, ctx, kind)
        return
    if actual is None and (data.approved_work_days is not None or data.workday_fractions is not None):
        actual = _days(data, day_rule["half_day"])
    exhausted = data.ordinary_exhausted
    if exhausted is not None:
        flag("ordinary_exhausted", exhausted, "Đã hết hạn hưởng ốm đau thông thường của năm này chưa?")
    if (mode == "daily" and kind == "self" and exhausted is False and actual is None
            and data.year_days_used is None and data.transition_long_days is None):
        rate = ctx.param("sick_ordinary")
        _daily_amount(data, ctx, rate, "sick_ordinary", day_rule["divisor"])
        return
    if kind == "long" and exhausted is False and data.year_days_used is None:
        ctx.param("sick_route")
        ineligible("Chưa hết hạn hưởng thông thường để chuyển sang diện điều trị dài ngày.")
    if kind != "child" and exhausted is True and data.year_days_used is None and data.transition_long_days is None:
        remaining = 0
        months = number("compulsory_months", data.compulsory_months, "Bạn đã đóng bắt buộc bao nhiêu tháng?")
    else:
        limit, months, limit_key = _record_limit(data, ctx, kind)
        used = number("year_days_used", data.year_days_used, "Đã hưởng bao nhiêu ngày trong năm cho trường hợp này?",
                      decimal=True)
        if Decimal(used) % day_rule["half_day"]:
            ask("year_days_used", "Số ngày đã được giải quyết sau quy đổi là bao nhiêu?")
        if kind != "child" and span.start.year == effective_from(ctx, "sick_transition_2025").year:
            ctx.param("sick_transition_2025")
            if used or data.transition_long_days is not None:
                excluded = number("transition_long_days", data.transition_long_days,
                                  "Trong tổng đã hưởng, bao nhiêu ngày thuộc đợt bệnh dài ngày bắt đầu trước 01/07/2025?",
                                  maximum=used, decimal=True)
                if Decimal(excluded) % day_rule["half_day"]:
                    ask("transition_long_days", "Số ngày chuyển tiếp đã được giải quyết sau quy đổi là bao nhiêu?")
                used -= excluded
        remaining = max(0, limit - used)
        if kind != "child" and exhausted is not None and exhausted != (remaining == 0):
            ask("ordinary_exhausted", "Số ngày đã hưởng và thông tin hết hạn thường chưa khớp. Bạn kiểm tra lại được không?")
    if not remaining and kind == "self":
        kind = "long"
    if kind == "long":
        if remaining:
            ctx.param("sick_route")
            ineligible("Chưa hết hạn hưởng thông thường để chuyển sang diện điều trị dài ngày.")
        if not _continued_treatment(data, ctx):
            ineligible("Đợt điều trị tiếp chưa thuộc danh mục bệnh dài ngày.")
        rate = _long_rate(ctx, months)
        rate_key = "sick_long"
        ctx.step("Thời gian điều trị tiếp tính theo ngày làm việc được chỉ định.", (), None, "sick_route")
    else:
        ctx.value("remaining_days", remaining, "ngày làm việc", kind="maximum")
        ctx.step("Trừ số ngày đã hưởng trong năm khỏi hạn nghỉ của chế độ.",
                 (limit, used), remaining, limit_key, "sick_day_value", value_key="remaining_days")
        if not remaining:
            ineligible("Đã dùng hết số ngày của chế độ này trong năm.")
        rate_key = "sick_ordinary"
        rate = ctx.param(rate_key)
    ctx.value("rate", rate, "%")
    ctx.step("Áp tỷ lệ của chế độ cho thời gian nghỉ tương ứng.",
             (kind, months), rate, rate_key, value_key="rate")
    if mode == "limit" or (mode == "rate" and data.approved_work_days is None
                           and data.workday_fractions is None):
        return
    if mode == "daily" and (kind != "self" or (data.approved_work_days is None and data.workday_fractions is None)):
        _daily_amount(data, ctx, rate, rate_key, day_rule["divisor"])
        return
    if actual is None:
        actual = _days(data, day_rule["half_day"])
    days = actual if kind == "long" else min(actual, remaining)
    weighted = days * rate
    rate_keys = (rate_key,)
    if kind == "self" and actual > days and _continued_treatment(data, ctx):
        extra = actual - days
        long_rate = _long_rate(ctx, months)
        ctx.value("ordinary_days", days, "ngày làm việc")
        ctx.value("long_days", extra, "ngày làm việc")
        ctx.step("Giới hạn số ngày hưởng mức thông thường trong phần còn lại của năm.",
                 (actual, remaining), days, limit_key, value_key="ordinary_days")
        ctx.step("Phần thực nghỉ vượt hạn thông thường thuộc đợt điều trị tiếp.",
                 (actual, days), extra, limit_key, "sick_route", value_key="long_days")
        ctx.value("long_rate", long_rate, "%")
        ctx.step("Áp tỷ lệ điều trị dài ngày cho phần sau khi hết hạn thường.",
                 (months, extra), long_rate, "sick_route", "sick_long", value_key="long_rate")
        rate_keys = (rate_key, "sick_route", "sick_long")
        weighted += extra * long_rate
        days = actual
    if mode == "rate":
        return
    salary = _daily_amount(data, ctx, rate, rate_key, day_rule["divisor"])
    amount = percent(salary, weighted) / day_rule["divisor"]
    if kind == "self" and actual > remaining and days > remaining:
        long_daily = percent(salary, long_rate) / day_rule["divisor"]
        ctx.value("long_daily_amount", long_daily, "đồng/ngày")
        ctx.step("Tính riêng mức một ngày điều trị tiếp sau khi hết hạn thông thường.",
                 (salary, long_rate, day_rule["divisor"]), long_daily, "sick_long", "sick_day_value", "sick_salary_base", value_key="long_daily_amount")
    if mode == "daily":
        return
    ctx.value("paid_days", days, "ngày làm việc")
    ctx.value("amount", amount, "đồng")
    ctx.step("Tính trợ cấp trên lương đóng và số ngày ở từng mức hưởng.",
             (salary, weighted, day_rule["divisor"]), amount, *rate_keys, "sick_day_value", "sick_salary_base", value_key="amount")


def calculate(data: SicknessInput, policy=POLICY):
    work_classes = ("normal", "heavy") if data.conditions == "listed_hazard" else ("normal",)
    return run(data, policy, "leave_on", _calculate, work_classes=work_classes)
