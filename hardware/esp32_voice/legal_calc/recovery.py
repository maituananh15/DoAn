"""C10 – dưỡng sức theo đợt nghỉ liền trước."""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from .benefit_dates import exact_day
from .common import ask, choice, flag, ineligible, number, percent, run
from .dates import DateRange, EventDate
from .params import POLICY, NoAuthority
from .types import CalcInput


@dataclass(frozen=True, kw_only=True)
class RecoveryInput(CalcInput):
    after: str | None = None
    mode: str = "limit"
    compulsory: bool | None = None
    still_unwell: bool | None = None
    last_leave_end: EventDate | None = None
    recovery_start: EventDate | None = None
    eligible_event: str | None = None
    other_leave: bool | None = None  # Đang nghỉ khác hoặc không thực nghỉ dưỡng sức.
    sickness_days_in_year: int | Decimal | None = None
    last_episode_kind: str | None = None
    used_recovery_days: int | None = None  # Ngày đã dùng trong năm, chỉ cho nhánh sau ốm.
    children_this_birth: int | None = None
    surgery: bool | None = None
    returned_early: bool | None = None
    employment_ended_before_birth: bool | None = None  # Hợp đồng của người mang thai hộ.
    actual_days: int | None = None  # Tổng số ngày liên tục của đợt đã quyết định.


def _sick_limit(data, ctx, rule):
    if data.eligible_event != "sickness":
        ask("eligible_event", "Đợt nghỉ ngay trước dưỡng sức có phải nghỉ hưởng ốm đau không?")
    sickness = number("sickness_days_in_year", data.sickness_days_in_year,
                      "Trong năm đã nghỉ hưởng ốm đau bao nhiêu ngày?", decimal=True)
    if sickness < rule["sick"]:
        ineligible("Tổng ngày nghỉ hưởng ốm đau trong năm chưa đủ.")
    ctx.param("sickness_last_episode")
    limits = ctx.param("recovery_sick_days")
    kind = choice("last_episode_kind", data.last_episode_kind, tuple(limits),
                  "Đợt nghỉ ốm cuối do bệnh dài ngày, phẫu thuật hay lý do khác?")
    used = number("used_recovery_days", data.used_recovery_days,
                  "Trong năm đã nghỉ dưỡng sức sau ốm bao nhiêu ngày?", maximum=rule["cap"])
    return min(limits[kind], rule["cap"] - used)


def _maternity_limit(data, ctx):
    event = choice("eligible_event", data.eligible_event,
                   ("birth", "loss", "surrogate_birth", "father_leave", "prenatal", "birth_control", "other"),
                   "Đợt nghỉ hưởng thai sản ngay trước dưỡng sức thuộc trường hợp nào?")
    if event not in ("birth", "loss", "surrogate_birth"):
        ineligible("Đợt nghỉ không thuộc các sự kiện được dưỡng sức sau thai sản.")
    limits = ctx.param("recovery_mat_days")
    if event == "loss":
        return limits["other"]
    if event == "surrogate_birth" and flag(
            "employment_ended_before_birth", data.employment_ended_before_birth,
            "Người mang thai hộ đã chấm dứt hợp đồng hoặc thôi việc trước khi sinh chưa?"):
        ineligible("Người mang thai hộ đã thôi việc trước khi sinh nên không được dưỡng sức theo Điều 54.")
    if flag("returned_early", data.returned_early, "Người mẹ có trở lại làm việc trước khi hết thời gian nghỉ sinh không?"):
        ineligible("Trở lại làm việc trước hạn nghỉ sinh không thuộc diện dưỡng sức này.")
    count = number("children_this_birth", data.children_this_birth, "Lần này sinh bao nhiêu con?", minimum=1)
    if count > 1:
        return limits["multiple"]
    surgery = flag("surgery", data.surgery, "Lần sinh này có phải phẫu thuật không?")
    return limits["surgery" if surgery else "other"]


def _calculate(data, ctx):
    after = choice("after", data.after, ("sickness", "maternity"), "Bạn dưỡng sức sau ốm hay sau thai sản?")
    mode = choice("mode", data.mode, ("limit", "amount"), "Bạn hỏi số ngày tối đa hay tiền thực hưởng?")
    window_key = "recovery_sick_window" if after == "sickness" else "recovery_mat_window"
    rule = ctx.param(window_key)
    if not flag("compulsory", data.compulsory, "Người nghỉ thuộc chế độ bắt buộc không?"):
        ineligible("Dưỡng sức này thuộc chế độ bảo hiểm xã hội bắt buộc.")
    if not flag("still_unwell", data.still_unwell, "Sức khỏe còn chưa phục hồi khi bắt đầu dưỡng sức không?"):
        ineligible("Sức khỏe đã phục hồi.")
    if flag("other_leave", data.other_leave, "Đang nghỉ chế độ khác hoặc vẫn làm việc trong các ngày này không?"):
        ineligible("Những ngày này không phải ngày thực nghỉ dưỡng sức.")
    end = exact_day("last_leave_end", data.last_leave_end, "Đợt nghỉ hưởng chế độ kết thúc ngày nào?")
    start = exact_day("recovery_start", data.recovery_start, "Bắt đầu nghỉ dưỡng sức ngày nào?")
    window = rule["window"] if after == "sickness" else rule
    if not 0 < (start - end).days <= window:
        ineligible("Ngày bắt đầu dưỡng sức nằm ngoài khoảng sau khi hết đợt nghỉ.")
    limit = _sick_limit(data, ctx, rule) if after == "sickness" else _maternity_limit(data, ctx)
    ctx.value("benefit_year", start.year, "năm")
    ctx.value("max_days", limit, "ngày lịch", kind="maximum")
    days_key = "recovery_sick_days" if after == "sickness" else "recovery_mat_days"
    ctx.step("Xét số ngày tối đa của đợt dưỡng sức.", (end, start), limit, window_key, days_key, value_key="max_days")
    if not limit:
        ineligible("Đã dùng hết số ngày dưỡng sức có thể hưởng.")
    if mode == "limit":
        return
    days = min(limit, number("actual_days", data.actual_days, "Đợt dưỡng sức thực nghỉ liên tục mấy ngày?", minimum=1))
    try:
        span = DateRange(start, start + timedelta(days=days - 1))
    except OverflowError:
        ask("recovery_start", "Bạn kiểm tra lại ngày bắt đầu dưỡng sức được không?")
    try:
        ctx.policy.resolve("base_salary", span)
    except NoAuthority:
        if span.start.month != span.end.month:
            raise NoAuthority("base_salary", "Chưa có đủ căn cứ tính tiền cho cả đợt qua mốc thay đổi.")
        raise
    pay_key = "recovery_sick_pay" if after == "sickness" else "recovery_mat_pay"
    ref = ctx.param("reference_link", span) * ctx.param("base_salary", span)
    rate = ctx.param(pay_key, span)
    amount = percent(ref * days, rate)
    ctx.value("paid_days", days, "ngày lịch")
    ctx.value("amount", amount, "đồng")
    ctx.step("Nhân mức tham chiếu với tỷ lệ và số ngày lịch thực nghỉ.", (ref, rate, days), amount, pay_key, value_key="amount")


def calculate(data: RecoveryInput, policy=POLICY):
    return run(data, policy, "recovery_start", _calculate)
