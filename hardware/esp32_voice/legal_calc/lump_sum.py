"""C4 – quyền hưởng và mức BHXH một lần theo ngày quyết định."""
from dataclasses import dataclass
from decimal import Decimal

from .common import (StopCalculation, ask, choice, flag, ineligible, number, outside,
                     rounded_years, run, spoken)
from .dates import EventDate
from .params import POLICY
from .types import CalcInput, Status


CLAIM_REASONS = ("listed_disease", "disability", "emigration", "old_age", "waiting")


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
    confirmed_preserved: bool | None = True  # API trực tiếp nhận thời gian bảo lưu. Bộ trích phải xác nhận.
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
    paid_net_support: bool | None = None  # Số tiền đã đóng đầu vào đã trừ hỗ trợ.


def _months(data):
    """Tổng và hai giai đoạn cùng tính trên thời gian còn bảo lưu."""
    if not flag("confirmed_preserved", data.confirmed_preserved, "Số tháng đã trừ phần từng rút một lần chưa?"):
        ask("confirmed_preserved", "Sau khi trừ thời gian đã rút, bạn còn bảo lưu bao nhiêu tháng?")
    total, pre, post = data.total_months, data.months_pre2014, data.months_since2014
    if total is not None:
        number("total_months", total, "Bạn còn bảo lưu bao nhiêu tháng?")
    if pre is not None:
        number("months_pre2014", pre, "Bạn còn bao nhiêu tháng đóng trước năm 2014?", maximum=total)
    if post is not None:
        number("months_since2014", post, "Bạn còn bao nhiêu tháng đóng từ năm 2014?", maximum=total)
    if pre is not None and post is not None:
        if total is not None and total != pre + post:
            ask("total_months", "Số tháng từng giai đoạn có khớp tổng thời gian bảo lưu không?")
        total = pre + post
    elif total is not None:
        if pre is not None:
            post = total - pre
        elif post is not None:
            pre = total - post
    return total, pre, post


def _eligible(data, ctx, voluntary, reason, total, pre):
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
        if number("total_months", total, "Bạn còn bảo lưu bao nhiêu tháng?") >= years * 12:
            ineligible("Thời gian đóng đã đạt ngưỡng của nhánh hưởng hưu.")
    elif reason == "waiting":
        p = gate if voluntary else ctx.param("withdraw_wait")
        before_reform = data.has_pre_reform
        if pre:
            if before_reform is not None and before_reform is not True:
                ask("has_pre_reform", "Có tháng bảo lưu trước năm 2014. Bạn kiểm tra lại thời gian trước cải cách được không?")
            before_reform = True
        if not flag("has_pre_reform", before_reform,
                    "Bạn còn thời gian đóng trước ngày 1 tháng 7 năm 2025 không?"):
            ineligible("Không còn thời gian đóng trước mốc chuyển tiếp.")
        if number("total_months", total, "Bạn còn bảo lưu bao nhiêu tháng?") >= p["limit_years"] * 12:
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
    ctx.step("Hồ sơ đáp ứng điều kiện của lý do đã khai.", (reason,), True, gate_key, value_key="eligible")


def _calculate(data, ctx):
    if data.regime in ("foreign", "international"):
        outside("Hồ sơ này cần tra quy định riêng về người lao động nước ngoài.")
    scheme = choice("regime", data.regime, ("compulsory", "voluntary", "mixed"),
                    "Bạn đã đóng bắt buộc, tự nguyện hay cả hai?")
    mode = choice("mode", data.mode, ("amount", "eligibility", "year_factors"), "Bạn hỏi điều kiện, hệ số hay số tiền?")
    if mode == "year_factors":
        key = "withdraw_formula" if scheme == "compulsory" else "withdraw_tn"
        year = ctx.param(key)["split_year"]
        unit = "tháng mức bình quân tiền lương" if scheme == "compulsory" else "lần mức bình quân thu nhập tháng"
        if scheme == "mixed":
            unit = "lần mức bình quân tiền lương và thu nhập tháng"
        ctx.policy_value("before_year_factor", key, unit, f"Áp dụng cho mỗi năm đóng trước năm {year}.", field="before")
        ctx.policy_value("since_year_factor", key, unit, f"Áp dụng cho mỗi năm đóng từ năm {year} trở đi.", field="since")
        return
    order = CLAIM_REASONS
    reasons = data.claim_reason if isinstance(data.claim_reason, tuple) else (data.claim_reason,)
    if not reasons or any(r not in order for r in reasons):
        ask("claim_reason", "Bạn đề nghị hưởng một lần theo lý do nào?")
    voluntary = scheme != "compulsory"
    if scheme == "mixed":
        ctx.param("withdraw_tn")
        if data.currently_compulsory is not None or (data.stopped is not True and data.currently_voluntary is not True):
            if flag("currently_compulsory", data.currently_compulsory, "Khi nộp hồ sơ bạn còn thuộc diện bắt buộc không?"):
                ctx.param("withdraw_other")
                if data.currently_voluntary is True:
                    ask("currently_compulsory", "Khi nộp hồ sơ bạn đang đóng theo chế độ nào?")
                ineligible("Bạn còn tham gia bảo hiểm xã hội bắt buộc nên chưa được hưởng một lần.")
    total, pre, post = _months(data)
    pending, denied = None, None
    for reason in order:
        if reason not in reasons:
            continue
        try:
            _eligible(data, ctx, voluntary, reason, total, pre)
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
    if total == 0:
        ineligible("Không còn thời gian đóng để giải quyết hưởng một lần.")
    if mode == "eligibility":
        if total is None and not (pre or post):
            ask("total_months", "Bạn còn bảo lưu bao nhiêu tháng sau khi trừ thời gian đã hưởng một lần?")
        ctx.value("eligible", True, "có/không")
        return
    total = number("total_months", total, "Bạn còn bảo lưu tổng cộng bao nhiêu tháng?")
    avg = number("adjusted_average", data.adjusted_average, "Mức bình quân đã điều chỉnh là bao nhiêu đồng?",
                 minimum=1)
    rounding = ctx.param("round_months")
    year = rounding["months_per_year"]
    exempt = reason in ("listed_disease", "disability")
    subsidy = 0
    if voluntary:
        formula = ctx.param("withdraw_tn")
        if not exempt:
            subsidy = number("state_support", data.state_support, "Nhà nước đã hỗ trợ tổng cộng bao nhiêu đồng?")
    else:
        formula = ctx.param("withdraw_formula")
        if data.state_support or data.paid_net_support:
            ask("regime", "Hồ sơ có thời gian tự nguyện được Nhà nước hỗ trợ không?")
    if total < year:
        paid = number("paid_amount", data.paid_amount, "Số tiền đã đóng cho thời gian này là bao nhiêu đồng?")
        cap = formula["short_cap"] if voluntary else ctx.param("withdraw_short")
        support_in_payment = 0
        if voluntary and paid < cap * avg and data.state_support != 0:
            if flag("paid_net_support", data.paid_net_support, "Số tiền bạn khai đã trừ phần Nhà nước hỗ trợ chưa?"):
                support_in_payment = number("state_support", data.state_support, "Nhà nước đã hỗ trợ bao nhiêu đồng?")
        gross = min(paid + support_in_payment, cap * avg)
        ctx.step(f"Dưới một năm đóng, số tiền trước hỗ trợ là {spoken(gross)} đồng.",
                 (paid, avg, cap, support_in_payment), gross,
                 "withdraw_tn" if voluntary else "withdraw_short")
    else:
        if pre is None:
            ask("months_pre2014", "Trong tổng thời gian bảo lưu, có bao nhiêu tháng đóng trước năm 2014?")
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
             amount, "withdraw_tn" if voluntary else "withdraw_formula", value_key="lump_sum")


def calculate(data: LumpSumInput, policy=POLICY):
    return run(data, policy, "decision_on", _calculate)
