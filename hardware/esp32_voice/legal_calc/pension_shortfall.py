"""C3 – thời gian còn thiếu và hai cách đóng một lần để đủ điều kiện."""
from dataclasses import dataclass
from decimal import Decimal

from .benefit_dates import single_month
from .common import ask, career, choice, flag, ineligible, number, outside, percent, run, spoken
from .dates import EventDate, month_distance
from .params import POLICY
from .types import CareerInput
from .voluntary import annual_key, income_basis, national_support


@dataclass(frozen=True, kw_only=True)
class ShortfallInput(CareerInput):
    pay_month: EventDate | None = None
    target: str = "ordinary"
    mode: str = "shortfall"  # shortfall, options, amount
    age_qualified: bool | None = None
    qualifying_month: EventDate | None = None  # Tháng đủ điều kiện theo Điều 12.2.c TT 12.
    stopped: bool | None = None
    last_regime: str | None = None
    buyback_route: str | None = None
    last_pension_contribution: int | None = None
    chosen_income: int | None = None
    support_classes: tuple[str, ...] | None = None
    used_support_months: int | None = None
    province: str | None = None


def _voluntary_payment(data, ctx, months):
    ctx.param("buyback_compound")
    interest = annual_key(ctx, "buyback_interest")
    requests = [(interest, "national")]
    if data.province:
        requests.append(("local_voluntary_extra", data.province))
    income, poverty, p = income_basis(ctx, data.chosen_income, requests)
    premium = percent(income, ctx.param("voluntary_rate"))
    multiplier = 1 + Decimal(p[interest]) / 100
    gross = sum(premium * multiplier ** i for i in range(1, months + 1))
    support = national_support(ctx, poverty, data.support_classes, data.used_support_months, months)
    local = p.get("local_voluntary_extra", 0) * months
    ctx.value("gross_payment", gross, "đồng")
    ctx.value("state_support", support, "đồng")
    ctx.value("payment", gross - support - local, "đồng")
    ctx.step("Mỗi tháng còn thiếu được tính lãi gộp đến kỳ đóng.",
             (months, income, p[interest]), gross, "buyback_compound", interest, "voluntary_rate", value_key="gross_payment")


def _compulsory_payment_month(data):
    if data.qualifying_month is None and data.age_qualified is True:
        return
    first = single_month("qualifying_month", data.qualifying_month, "Bạn đủ điều kiện hưởng hưu vào tháng nào?")
    paid = single_month("pay_month", data.pay_month, "Bạn muốn nộp tiền vào tháng nào?")
    remaining = month_distance(paid, first)
    if remaining > 1:
        ineligible("Chưa đến tháng liền kề trước tháng đủ điều kiện hưởng lương hưu.")
    if remaining < 0 and data.age_qualified is False:
        ask("qualifying_month", "Tháng đủ điều kiện và thông tin chưa đủ tuổi chưa khớp. Bạn kiểm tra lại được không?")


def _calculate(data, ctx):
    if data.target != "ordinary":
        outside("Cần tra riêng điều kiện của loại chế độ này.")
    mode = choice("mode", data.mode, ("shortfall", "options", "amount"), "Bạn muốn biết thời gian hay số tiền đóng bù?")
    bb, tn = career(data, ctx)
    key = "min_compulsory_pension" if data.regime == "compulsory" else "min_voluntary_pension"
    target = ctx.param(key) * ctx.param("round_months")["months_per_year"]
    months = max(0, target - bb - tn)
    ctx.value("missing_months", months, "tháng")
    ctx.step(f"Đã đóng {bb + tn} tháng, còn thiếu {months} tháng.", (target, bb, tn), months,
             key, "round_months", value_key="missing_months")
    if not months or mode == "shortfall":
        return
    route = data.buyback_route
    if route is not None:
        choice("buyback_route", route, ("compulsory", "voluntary"), "Bạn muốn xét cách đóng bù nào?")
    can_pay_bb = route != "voluntary" and bb > 0 and target - bb <= ctx.param("buyback_bb")
    active = data.regime
    if can_pay_bb and active == "mixed":
        active = choice("last_regime", data.last_regime, ("compulsory", "voluntary"),
                        "Trước khi nghỉ, bạn đóng bắt buộc hay tự nguyện?")
    if can_pay_bb and active == "compulsory":
        _compulsory_payment_month(data)
        if not flag("stopped", data.stopped, "Bạn đã nghỉ việc để xét đóng phần còn thiếu chưa?"):
            ineligible("Chưa nghỉ việc để áp dụng cách đóng bù bắt buộc.")
        count = target - bb
        ctx.value("method", "compulsory", "phương thức")
        ctx.value("buyback_months", count, "tháng")
        ctx.step("Có thể đóng một lần vào quỹ hưu trí và tử tuất.", (bb, target), count, "buyback_bb", value_key="buyback_months")
        if mode == "amount":
            last = number("last_pension_contribution", data.last_pension_contribution,
                          "Trước khi nghỉ, hai bên đóng tổng bao nhiêu đồng mỗi tháng vào quỹ hưu trí và tử tuất?",
                          minimum=1)
            ctx.value("payment", count * last, "đồng")
            ctx.step(f"Số tiền đóng một lần là {spoken(count * last)} đồng.", (count, last),
                     count * last, "buyback_bb", value_key="payment")
        return
    if route == "compulsory":
        ineligible("Hồ sơ chưa đáp ứng điều kiện đóng một lần theo diện bắt buộc.")
    if not flag("age_qualified", data.age_qualified, "Bạn đã đủ tuổi nghỉ hưu thông thường chưa?"):
        ineligible("Chưa đủ tuổi để đóng một lần cho thời gian còn thiếu theo diện tự nguyện.")
    if months > ctx.param("buyback_tn"):
        ctx.value("method", "continue", "phương thức")
        ctx.step("Cần tiếp tục đóng trước khi có thể đóng bù một lần.", (months,), months, "buyback_tn")
        if mode == "amount":
            ineligible("Số tháng còn thiếu vượt thời gian được đóng bù một lần.")
        return
    if mode == "amount" and data.regime != "voluntary" and data.stopped is not True:
        last = data.regime
        if last == "mixed":
            last = choice("last_regime", data.last_regime, ("compulsory", "voluntary"),
                          "Gần nhất bạn đang đóng theo diện bắt buộc hay tự nguyện?")
        if last == "compulsory" and not flag("stopped", data.stopped, "Bạn đã thôi thuộc diện đóng bắt buộc chưa?"):
            ineligible("Bạn đang thuộc diện đóng bắt buộc nên chưa thể đóng bù theo diện tự nguyện.")
    ctx.value("method", "voluntary", "phương thức", kind="conditional")
    ctx.step("Khi đã thôi thuộc diện bắt buộc và tham gia tự nguyện, có thể đóng một lần cho phần còn thiếu.",
             (months,), months, "buyback_tn")
    if mode == "amount":
        _voluntary_payment(data, ctx, months)


def calculate(data: ShortfallInput, policy=POLICY):
    return run(data, policy, "pay_month", _calculate)
