"""C4 – quyền hưởng và mức BHXH một lần theo ngày quyết định."""
from dataclasses import dataclass
from decimal import Decimal

from .common import (StopCalculation, ask, choice, flag, ineligible, number, outside,
                     rounded_years, run, spoken)
from .dates import EventDate
from .params import POLICY
from .types import CalcInput, Status


@dataclass(frozen=True, kw_only=True)
class LumpSumInput(CalcInput):
    decision_on: EventDate | None = None
    regime: str | None = None
    mode: str = "amount"
    claim_reason: str | tuple[str, ...] | None = None  # Một hoặc nhiều lý do đã khai.
    stopped: bool | None = None
    requested: bool | None = None
    months_pre2014: int | None = None
    months_since2014: int | None = None
    total_months: int | None = None
    confirmed_preserved: bool = True  # Hai số tháng chỉ gồm thời gian còn bảo lưu.
    age_qualified: bool | None = None
    has_pre_reform: bool | None = None
    gap_months: int | None = None  # Tháng liên tục tính đến liền trước tháng nộp.
    currently_compulsory: bool | None = None
    currently_voluntary: bool | None = None
    impairment_pct: Decimal | int | None = None
    severe_disability: bool | None = None
    adjusted_average: int | None = None
    paid_amount: int | None = None
    state_support: int | None = None
    paid_net_support: bool | None = False  # Số tiền đã đóng đầu vào đã trừ hỗ trợ.


def _months(data, *, split=False, optional=False):
    """Khi chỉ xét quyền, kiểm số tháng đã khai kể cả khi chưa biết tổng."""
    if not flag("confirmed_preserved", data.confirmed_preserved, "Số tháng đã trừ phần từng rút một lần chưa?"):
        ask("confirmed_preserved", "Sau khi trừ thời gian đã rút, bạn còn bảo lưu bao nhiêu tháng?")
    incomplete = None in (data.months_pre2014, data.months_since2014)
    if not split and incomplete and (data.total_months is not None or optional):
        total = data.total_months
        if total is not None:
            total = number("total_months", total, "Bạn còn bao nhiêu tháng đã đóng?")
        for key in ("months_pre2014", "months_since2014"):
            known = getattr(data, key)
            if known is not None:
                number(key, known, "Bạn kiểm tra lại số tháng còn bảo lưu trong từng giai đoạn được không?",
                       maximum=total)
        return total
    pre = number("months_pre2014", data.months_pre2014, "Bạn còn bao nhiêu tháng đóng trước năm 2014?")
    post = number("months_since2014", data.months_since2014, "Bạn còn bao nhiêu tháng đóng từ năm 2014?")
    if data.total_months is not None and pre + post != number("total_months", data.total_months,
                                                               "Bạn còn bao nhiêu tháng đã đóng?"):
        ask("total_months", "Số tháng từng giai đoạn có khớp tổng thời gian bảo lưu không?")
    return (pre, post) if split else pre + post


def _eligible(data, ctx, voluntary, reason):
    gate_key = "withdraw_tn_transition" if voluntary else "withdraw_other"
    gate = ctx.param(gate_key)
    if not flag("requested", data.requested, "Bạn có đề nghị hưởng bảo hiểm xã hội một lần không?"):
        ineligible("Hồ sơ chưa có đề nghị hưởng một lần.")
    if not voluntary or reason in ("waiting", "old_age"):
        if not flag("stopped", data.stopped, "Bạn đã dừng tham gia bảo hiểm xã hội chưa?"):
            ineligible("Hồ sơ còn tham gia bảo hiểm xã hội.")
    if reason == "old_age":
        if not flag("age_qualified", data.age_qualified, "Bạn đã đủ tuổi nghỉ hưu chưa?"):
            ineligible("Chưa đủ tuổi để áp dụng lý do này.")
        years = ctx.param("min_voluntary_pension") if voluntary else ctx.param("withdraw_old_age")
        if _months(data) >= years * 12:
            ineligible("Thời gian đóng đã đạt ngưỡng của nhánh hưởng hưu.")
    elif reason == "waiting":
        p = gate if voluntary else ctx.param("withdraw_wait")
        if not flag("has_pre_reform", data.has_pre_reform,
                    "Bạn còn thời gian đóng trước ngày 1 tháng 7 năm 2025 không?"):
            ineligible("Không còn thời gian đóng trước mốc chuyển tiếp.")
        if _months(data) >= p["limit_years"] * 12:
            ineligible("Thời gian đóng đã đạt giới hạn của diện chuyển tiếp.")
        gap = number("gap_months", data.gap_months, "Ngay trước tháng nộp, bạn đã ngừng đóng liên tục mấy tháng?")
        if gap < p["gap"]:
            ineligible("Khoảng ngừng tham gia chưa đủ theo diện chuyển tiếp.")
        if flag("currently_compulsory", data.currently_compulsory, "Khi nộp bạn còn thuộc diện đóng bắt buộc không?"):
            ineligible("Khi nộp hồ sơ vẫn thuộc diện đóng bắt buộc.")
        if flag("currently_voluntary", data.currently_voluntary, "Khi nộp bạn còn đóng tự nguyện không?"):
            ineligible("Khi nộp hồ sơ vẫn đang tham gia tự nguyện.")
    elif reason == "disability":
        pct = data.impairment_pct
        if data.severe_disability is not True:
            pct = number("impairment_pct", pct, "Hồ sơ xác định mức suy giảm bao nhiêu phần trăm?",
                         maximum=100, decimal=True)
            if pct < gate["impairment"]:
                if not flag("severe_disability", data.severe_disability, "Bạn có giấy xác nhận khuyết tật đặc biệt nặng không?"):
                    ineligible("Mức suy giảm chưa đạt ngưỡng của nhánh này.")
    ctx.step("Hồ sơ đáp ứng điều kiện của lý do đã khai.", (reason,), True, gate_key)


def _calculate(data, ctx):
    if data.regime in ("foreign", "international"):
        outside("Hồ sơ này cần tra quy định riêng về người lao động nước ngoài.")
    scheme = choice("regime", data.regime, ("compulsory", "voluntary", "mixed"),
                    "Bạn đã đóng bắt buộc, tự nguyện hay cả hai?")
    mode = choice("mode", data.mode, ("amount", "eligibility"), "Bạn hỏi điều kiện hay số tiền?")
    order = ("listed_disease", "disability", "emigration", "old_age", "waiting")
    reasons = data.claim_reason if isinstance(data.claim_reason, tuple) else (data.claim_reason,)
    if not reasons or any(r not in order for r in reasons):
        ask("claim_reason", "Bạn đề nghị hưởng một lần theo lý do nào?")
    voluntary = scheme != "compulsory"
    if scheme == "mixed":
        ctx.param("withdraw_tn")
    pending, denied = None, None
    for reason in order:
        if reason not in reasons:
            continue
        try:
            _eligible(data, ctx, voluntary, reason)
        except StopCalculation as e:
            if e.status == Status.NEED_INPUT:
                pending = pending or e
            else:
                denied = e
            continue
        # Một lý do khác đủ điều kiện, nhưng chưa biết có được giữ hỗ trợ hay không.
        if (pending and voluntary and mode == "amount" and reason not in order[:2]
                and "disability" in reasons and data.state_support != 0):
            raise pending
        break
    else:
        raise pending or denied
    total = _months(data, optional=mode == "eligibility")
    if total == 0:
        ineligible("Không còn thời gian đóng để giải quyết hưởng một lần.")
    if mode == "eligibility":
        ctx.value("eligible", True, "có/không")
        return
    avg = number("adjusted_average", data.adjusted_average, "Mức bình quân đã điều chỉnh là bao nhiêu đồng?",
                 minimum=1)
    rounding = ctx.param("round_months")
    year = rounding["months_per_year"]
    exempt = reason in ("listed_disease", "disability")
    subsidy = 0
    net_paid = False
    if voluntary:
        formula = ctx.param("withdraw_tn")
        # Trường hợp số thực đóng đã trừ trợ cấp, khôi phục số gộp trước khi áp trần.
        if total < year and data.state_support != 0:
            net_paid = flag("paid_net_support", data.paid_net_support,
                            "Số tiền đã đóng bạn khai đã trừ phần Nhà nước hỗ trợ chưa?")
        if not exempt or net_paid:
            subsidy = number("state_support", data.state_support, "Nhà nước đã hỗ trợ tổng cộng bao nhiêu đồng?")
    else:
        formula = ctx.param("withdraw_formula")
        if data.state_support or data.paid_net_support:
            ask("regime", "Hồ sơ có thời gian tự nguyện được Nhà nước hỗ trợ không?")
    if total < year:
        paid = number("paid_amount", data.paid_amount, "Số tiền đã đóng cho thời gian này là bao nhiêu đồng?")
        cap = formula["short_cap"] if voluntary else ctx.param("withdraw_short")
        gross = min(paid + (subsidy if net_paid else 0), cap * avg)
        ctx.step(f"Dưới một năm đóng, số tiền trước hỗ trợ là {spoken(gross)} đồng.",
                 (paid, avg, cap, subsidy if net_paid else 0), gross,
                 "withdraw_tn" if voluntary else "withdraw_short")
    else:
        pre, post = _months(data, split=True)
        if post:
            full, remainder = divmod(pre, year)
            pre_years, post_years = full, rounded_years(post + remainder, rounding)
        else:
            pre_years, post_years = rounded_years(pre, rounding), 0
        factor = pre_years * formula["before"] + post_years * formula["since"]
        gross = avg * factor
        ctx.step(f"Mức hưởng bằng {spoken(factor)} tháng bình quân.", (pre_years, post_years),
                 gross, "withdraw_tn" if voluntary else "withdraw_formula", "round_months")
    if exempt:
        ctx.param("withdraw_tn" if voluntary else "withdraw_subsidy_exception")
    if not exempt and subsidy > gross:
        ask("state_support", "Bạn kiểm tra lại tổng hỗ trợ và số tiền đã đóng được không?")
    amount = gross if exempt else gross - subsidy
    ctx.value("lump_sum", amount, "đồng")
    ctx.step(f"Số tiền hưởng một lần là {spoken(amount)} đồng.", (gross, 0 if exempt else subsidy),
             amount, "withdraw_tn" if voluntary else "withdraw_formula")


def calculate(data: LumpSumInput, policy=POLICY):
    return run(data, policy, "decision_on", _calculate)
