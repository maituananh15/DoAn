"""C6 – xét hồ sơ trước khi tính trợ cấp thất nghiệp."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .benefit_dates import effective_from, exact_day, single_month
from .common import Calculation, ask, choice, flag, ineligible, number, percent, run
from .dates import DateRange, EventDate, shift_month
from .params import POLICY, NoAuthority
from .types import CalcInput


RULE_MODES = ("duration_cap", "wage_period", "filing_window", "qualifying_period")


def qualifying_window(rule, contract):
    return rule["short_window" if contract == "short" else "normal_window"]


def paid_window_question(window):
    return f"Trong {window} tháng trước khi nghỉ, bạn đã đóng bảo hiểm thất nghiệp bao nhiêu tháng?"


@dataclass(frozen=True, kw_only=True)
class UnemploymentInput(CalcInput):
    mode: str = "eligibility"  # eligibility, amount, duration, deadline
    as_of: EventDate | None = None  # Kỳ tra quy định chung, độc lập với ngày chấm dứt hợp đồng.
    end_on: EventDate | None = None
    contract_kind: str | None = None  # short: hợp đồng từ đủ một đến dưới mười hai tháng
    lawful_end: bool | None = None
    pension_eligible: bool | None = None
    insured_at_end: bool | None = None  # Đã đối chiếu Điều 3 NĐ 374.
    recent_window_paid: int | None = None
    unapplied_months: int | None = None
    filing_on: date | None = None  # Ngày nộp đủ hồ sơ.
    filing_timely: bool | None = None  # Xác nhận hạn chính thức nếu khác mốc danh nghĩa.
    exclusion_in_wait: bool | None = None  # Kết quả xét toàn bộ thời gian chờ.
    workday_calendar: tuple[bool, ...] | None = None  # Từng ngày lịch liên tiếp sau ngày nộp đủ.
    employer_unable_to_pay: bool = False  # Trường hợp đã xác định theo Điều 3.6 NĐ 374.
    employer_confirmation_on: date | None = None
    pending_at_transition: bool | None = None
    last_contrib_month: EventDate | None = None
    last_region: str | None = None
    avg_last_six: int | Decimal | None = None
    paid_wages: tuple[int, ...] | None = None  # Từ cũ đến tháng đóng gần nhất.


def _law_date(data, ctx, filing_origin, filed):
    start = effective_from(ctx, "unemployment_transition")
    at = filed or filing_origin
    if DateRange.of(at).start >= start:
        return at
    if filed is None:
        if data.mode != "deadline":
            ask("filing_on", "Ngày nộp đủ hồ sơ là ngày nào để xác định quy định chuyển tiếp?")
        raise NoAuthority("unemployment_filing", "Kho chưa có thời hạn áp dụng cho hồ sơ cũ.")
    ctx.param("unemployment_transition", start)
    if not flag("pending_at_transition", data.pending_at_transition,
                "Hồ sơ còn chờ quyết định khi luật mới có hiệu lực không?"):
        raise NoAuthority("unemployment_transition", "Hồ sơ đã giải quyết theo luật cũ.")
    return start


def qualifying_rule_for_profile(facts, policy, today):
    data = UnemploymentInput(**facts)
    ctx = Calculation(data, policy, "end_on")
    origin = data.employer_confirmation_on or data.end_on or today
    at = _law_date(data, ctx, origin, data.filing_on)
    return ctx.param("unemployment_qualifying", at)


def _amount(data, ctx, at, end):
    rule = ctx.param("unemployment_amount", at)
    avg = data.avg_last_six
    if avg is not None:
        avg = number("avg_last_six", avg, "Bình quân lương thực đóng là bao nhiêu?",
                     minimum=1, decimal=True)
    if data.paid_wages is not None:
        wages = data.paid_wages
        if not isinstance(wages, (tuple, list)) or len(wages) < rule["months"]:
            ask("paid_wages", "Bạn cho đủ các tháng lương thực đóng gần nhất được không?")
        amounts = [number("paid_wages", w, "Mức lương thực đóng từng tháng là bao nhiêu?",
                          minimum=1) for w in wages]
        total = sum(amounts[-rule["months"]:])
        derived_avg = Decimal(total) / rule["months"]
        if avg is not None and avg != derived_avg:
            ask("avg_last_six", "Bình quân và các mức lương đã khai khác nhau. Số nào đúng?")
        avg = derived_avg
    if avg is None:
        ask("avg_last_six", "Bình quân lương các tháng đóng gần nhất là bao nhiêu?")
    last = single_month("last_contrib_month", data.last_contrib_month, "Tháng đóng cuối là tháng nào?")
    if last > end:
        ask("last_contrib_month", "Tháng đóng cuối trước khi chấm dứt hợp đồng là tháng nào?")
    region = choice("last_region", data.last_region, ("I", "II", "III", "IV"),
                    "Tháng đóng cuối áp dụng lương tối thiểu vùng nào?")
    wage_key = "min_wage_" + region.lower()
    historical = "min_wage_" + str(last.year)
    if any(p.key == historical and not p.sources for p in ctx.policy.rows):
        ctx.param(historical, last)
    cap = rule["cap"] * ctx.param(wage_key, last)
    # Giữ tổng lương đến bước cuối nếu dữ kiện là từng tháng đóng.
    raw = (percent(total, rule["rate"]) / rule["months"] if data.paid_wages is not None
           else percent(avg, rule["rate"]))
    amount = min(raw, cap)
    ctx.value("monthly_cap", cap, "đồng/tháng", kind="maximum")
    ctx.step("Tính trần theo lương tối thiểu vùng của tháng đóng cuối.",
             (last, region, rule["cap"]), cap, "unemployment_amount", wage_key, value_key="monthly_cap")
    ctx.value("monthly_amount", amount, "đồng/tháng")
    ctx.step("Đối chiếu mức tính theo lương với trần vùng của tháng đóng cuối.",
             (avg, rule["rate"], last, region, cap), amount, "unemployment_amount", wage_key, value_key="monthly_amount")


def _start_day(data, ctx, at, filed):
    ordinal = ctx.param("unemployment_start", at)
    ctx.value("start_workday", ordinal, "ngày làm việc thứ", kind="statutory")
    ctx.step("Xác định ngày làm việc bắt đầu hưởng kể từ khi nộp đủ hồ sơ.",
             (filed,), ordinal, "unemployment_start", value_key="start_workday")
    calendar = data.workday_calendar
    if calendar is None:
        return
    if not isinstance(calendar, (list, tuple)) or any(type(day) is not bool for day in calendar):
        ask("workday_calendar", "Bạn có lịch làm việc liên tục kể từ ngày sau khi nộp đủ hồ sơ không?")
    count = 0
    for offset, working in enumerate(calendar, 1):
        count += working
        if count == ordinal:
            try:
                first = filed + timedelta(days=offset)
            except OverflowError:
                ask("filing_on", "Bạn kiểm tra lại ngày nộp đủ hồ sơ được không?")
            ctx.value("start_on", first, "ngày")
            ctx.step("Đếm ngày làm việc theo lịch đã xác nhận, bắt đầu sau ngày nộp.",
                     (filed, ordinal), first, "unemployment_start", value_key="start_on")
            return


def _filing_origin(data):
    if flag("employer_unable_to_pay", data.employer_unable_to_pay,
            "Hồ sơ có thuộc trường hợp đơn vị không còn khả năng đóng theo quy định không?"):
        return "employer_confirmation_on", "ngày có xác nhận của cơ quan có thẩm quyền về việc đơn vị không có khả năng đóng"
    if data.employer_confirmation_on is not None:
        ask("employer_unable_to_pay", "Giấy xác nhận này có thuộc trường hợp đơn vị không còn khả năng đóng không?")
    return "end_on", "ngày chấm dứt hợp đồng hoặc chấm dứt làm việc"


def _calculate(data, ctx):
    mode = choice("mode", data.mode, ("eligibility", "deadline", "duration", "amount") + RULE_MODES,
                  "Bạn muốn xét quyền hưởng, thời hạn, số tháng hay số tiền?")
    if mode == "duration_cap":
        ctx.policy_value("duration_cap", "unemployment_duration", "tháng", "Xác định trần thời gian hưởng trợ cấp.",
                         field="cap", kind="maximum")
        return
    if mode == "wage_period":
        ctx.policy_value("wage_months", "unemployment_amount", "tháng",
                         "Lấy các tháng đã đóng BHTN gần nhất trước khi chấm dứt việc làm để tính bình quân.", field="months")
        return
    if mode == "filing_window":
        origin_key, label = _filing_origin(data)
        rule = ctx.parameter("unemployment_filing")
        basis = tuple(s for s in rule.sources if s.article == ("14" if origin_key == "employer_confirmation_on" else "38"))
        ctx.value("filing_months", rule.value, "tháng", kind="statutory")
        ctx.step(f"Tính thời hạn nộp đủ hồ sơ kể từ {label}.", (), rule.value, rule.key,
                 value_key="filing_months", citations=basis)
        return
    if mode == "qualifying_period":
        key = "unemployment_qualifying"
        ctx.policy_value("required_months", key, "tháng", "Đếm số tháng đã đóng BHTN trong khoảng xét.", field="required")
        ctx.policy_value("normal_window_months", key, "tháng", "Xét khoảng trước khi chấm dứt việc làm.", field="normal_window")
        ctx.policy_value("short_window_months", key, "tháng", "Xét khoảng riêng cho hợp đồng ngắn hạn theo Điều 38.",
                         field="short_window")
        return
    end = exact_day("end_on", data.end_on, "Bạn chấm dứt hợp đồng ngày nào?")
    filed = None
    if data.filing_on is not None:
        filed = exact_day("filing_on", data.filing_on, "Bạn đã nộp đủ hồ sơ ngày nào?")
        if filed < end:
            ask("filing_on", "Ngày nộp đủ hồ sơ sau khi chấm dứt hợp đồng là ngày nào?")
    origin_key, label = _filing_origin(data)
    origin = end if origin_key == "end_on" else exact_day(
        origin_key, data.employer_confirmation_on, "Cơ quan có thẩm quyền xác nhận đơn vị không còn khả năng đóng ngày nào?")
    if filed is not None and filed < origin:
        ask("filing_on", "Hồ sơ đã nộp đủ vào ngày nào sau khi được xác nhận?")
    at = _law_date(data, ctx, origin, filed)
    deadline = shift_month(origin, ctx.param("unemployment_filing", at))
    if mode == "deadline":
        ctx.value("nominal_deadline", deadline, "ngày", kind="nominal")
        basis = tuple(s for s in ctx.sources if s.key == "unemployment_filing" and
                      s.article == ("14" if origin_key == "employer_confirmation_on" else "38"))
        ctx.step(f"Cộng thời hạn theo tháng lịch kể từ {label}. Ngày nghỉ có thể ảnh hưởng hạn chính thức.",
                 (origin,), deadline, "unemployment_filing", value_key="nominal_deadline", citations=basis)
        return

    rule = ctx.param("unemployment_qualifying", at)
    # Loại ngay hồ sơ chắc chắn thiếu tháng, kể cả khi chưa có thông tin tiền lương.
    for key in ("recent_window_paid", "unapplied_months"):
        raw = getattr(data, key)
        if raw is not None and number(key, raw, "Số tháng đóng hợp lệ là bao nhiêu?") < rule["required"]:
            ineligible("Số tháng đóng chưa đủ điều kiện hưởng trợ cấp thất nghiệp.")
    if not flag("lawful_end", data.lawful_end, "Việc chấm dứt hợp đồng có đúng pháp luật không?"):
        ineligible("Người lao động đơn phương chấm dứt hợp đồng trái pháp luật.")
    if flag("pension_eligible", data.pension_eligible, "Khi nghỉ việc người này đã đủ điều kiện hưu chưa?"):
        ineligible("Người lao động nghỉ việc khi đã đủ điều kiện hưởng lương hưu.")
    if data.employer_unable_to_pay:
        if data.insured_at_end is not None and data.insured_at_end is not True:
            ask("insured_at_end", "Bạn kiểm tra lại tư cách đang đóng theo xác nhận của đơn vị được không?")
    elif not flag("insured_at_end", data.insured_at_end, "Hồ sơ có thuộc diện đang đóng khi nghỉ không?"):
        ineligible("Hồ sơ không thuộc diện đang đóng bảo hiểm thất nghiệp.")
    contract = choice("contract_kind", data.contract_kind, ("short", "regular"),
                      "Hợp đồng có thời hạn từ đủ một tháng đến dưới một năm không?")
    window = qualifying_window(rule, contract)
    recent = number("recent_window_paid", data.recent_window_paid,
                    paid_window_question(window), maximum=window)
    unused = number("unapplied_months", data.unapplied_months, "Còn bao nhiêu tháng đóng chưa sử dụng?")
    if filed is None:
        ask("filing_on", "Bạn đã nộp đủ hồ sơ vào ngày nào?")
    if data.filing_timely is not None or filed > deadline:
        if not flag("filing_timely", data.filing_timely, "Hồ sơ có được xác nhận nộp trong hạn chính thức không?"):
            ineligible("Hồ sơ nộp ngoài thời hạn.")
    wait = ctx.param("unemployment_wait", at)
    if flag("exclusion_in_wait", data.exclusion_in_wait,
            f"Trong {wait} ngày làm việc sau nộp có trường hợp bị loại trừ không?"):
        ineligible("Hồ sơ thuộc trường hợp loại trừ trong thời gian chờ.")
    ctx.value("window_months", window, "tháng", kind="qualifying_window")
    _start_day(data, ctx, at, filed)
    ctx.step("Đủ điều kiện về số tháng đóng, chấm dứt hợp đồng và nộp hồ sơ.",
             (recent, window, filed), True, "unemployment_qualifying", "unemployment_filing", "unemployment_wait")
    if mode == "duration":
        duration = ctx.param("unemployment_duration", at)
        extra = max(0, unused - duration["first_end"]) // duration["increment"]
        months = min(duration["cap"], duration["initial"] + extra)
        ctx.value("months", months, "tháng")
        ctx.step("Chỉ tính từ số tháng đóng chưa sử dụng.", (unused,), months, "unemployment_duration", value_key="months")
    if mode == "amount":
        _amount(data, ctx, at, end)


def calculate(data: UnemploymentInput, policy=POLICY):
    event = "as_of" if data.mode in RULE_MODES else "end_on"
    return run(data, policy, event, _calculate)
