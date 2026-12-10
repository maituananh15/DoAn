"""C2 – tỷ lệ, tiền hưu, dự phóng và điều chỉnh người đang hưởng."""
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from .common import (ask, career, choice, flag, ineligible, number, outside, percent,
                     period, rounded_years, run, spoken)
from .dates import DateRange, EventDate, month_distance, shift_month
from .params import POLICY, NoAuthority
from .retirement_age import age_qualified, schedule, transition_age
from .types import CareerInput


@dataclass(frozen=True, kw_only=True)
class PensionInput(CareerInput):
    mode: str | None = None
    sex: str | None = None
    retire_on: EventDate | None = None
    as_of: EventDate | None = None  # Kỳ tra tỷ lệ hoặc điều chỉnh người đang hưởng.
    stopped: bool | None = None
    age_qualified: bool | None = None  # Đã xác nhận cả nhánh tuổi áp dụng.
    adjusted_average: int | None = None  # Bình quân đúng chế độ, sau điều chỉnh.
    avg_compulsory: int | None = None
    avg_voluntary: int | None = None
    start_before_reform: bool | None = None  # Đã tham gia theo nhóm áp sàn trước mốc chuyển tiếp.
    floor_group_months: int | None = None  # Tháng thuộc đúng các điểm tại Điều 141.11.
    early: bool | None = False
    birth: EventDate | None = None
    age_at_retirement_months: int | None = None
    special_job_months: int = 0
    voluntary_start: EventDate | None = None
    elect_normal: bool | None = None
    impairment_pct: Decimal | int | None = None
    additional_months: int | None = None
    continue_paying: bool | None = None
    started_pension: EventDate | None = None
    start_basis: str = "ordinary"  # ordinary, application (bảo lưu), buyback (đóng bù).
    adjustment_group: str | None = None
    june_pension: int | None = None
    after_increase_pension: int | None = None  # Sau Điều 2.1, trước phần tăng thêm ở Điều 2.2 NĐ 162.
    continued_pre1995: bool | None = None  # Đã nghỉ hưởng mất sức trước mốc và tiếp tục theo QĐ 91/613.


def _rate(ctx, sex, scheme, months):
    rule = ctx.param("round_months")
    years = rounded_years(months, rule)
    if scheme == "compulsory":
        key = "pension_rate_m" if sex == "male" else "pension_rate_f"
        p = ctx.param(key)
    else:
        key = "voluntary_pension_rates"
        p = ctx.param(key)[sex]
    if sex == "male" and years < p["years"]:
        rate = p["short_base"] + (years - p["short_years"]) * p["short_step"]
    else:
        rate = min(p["cap"], p["base"] + (years - p["years"]) * p["step"])
    ctx.step(f"{months} tháng đóng được tính thành {spoken(years)} năm để xác định mức hưởng.",
             (months,), years, "round_months")
    ctx.step(f"Tỷ lệ trước khi xét nghỉ sớm là {spoken(rate)} phần trăm.", (years,), rate, key, value_key="rate")
    return rate


def _early_deduction(data, ctx, bb):
    if data.regime == "mixed":
        ctx.param("mixed_age")
    if bb < ctx.param("disability_min") * 12:
        ineligible("Chưa đủ thời gian đóng bắt buộc để nghỉ hưu do suy giảm khả năng lao động.")
    bands = ctx.param("disability_bands")
    pct = number("impairment_pct", data.impairment_pct, "Hồ sơ xác định mức suy giảm bao nhiêu phần trăm?",
                 maximum=100, decimal=True)
    if pct < bands["lower"]:
        ineligible("Mức suy giảm chưa đạt ngưỡng hưởng hưu sớm.")
    window = bands["second_window"] if pct >= bands["higher"] else bands["first_window"]
    born = period("birth", data.birth, "Bạn sinh tháng nào, năm nào?") if data.birth is not None else None
    age = data.age_at_retirement_months
    if age is not None:
        age = number("age_at_retirement_months", age, "Khi nghỉ, bạn đủ bao nhiêu tháng tuổi?")
    elif born is None:
        ask("birth", "Bạn sinh tháng nào, năm nào, hoặc đủ bao nhiêu tháng tuổi khi nghỉ?")
    retired = period("retire_on", data.retire_on, "Bạn nghỉ việc vào tháng nào?")
    if born and age is not None and not (
        month_distance(born.end, retired.start) <= age <= month_distance(born.start, retired.end)
    ):
        ask("birth", "Tuổi lúc nghỉ và tháng sinh chưa khớp. Bạn kiểm tra lại được không?")
    age_rule = ctx.param("retirement_schedule", retired)
    penalty = ctx.param("early_penalty")
    # Trong mỗi năm, số tháng nghỉ sớm giảm dần. Xét cả hai phía chỗ đổi năm.
    outcomes = set()
    for year in range(retired.start.year, retired.end.year + 1):
        for at in (max(retired.start, date(year, 1, 1)), min(retired.end, date(year, 12, 31))):
            threshold = schedule(age_rule, data.sex, year)
            ages = (age,) if age is not None else (month_distance(born.end, at), month_distance(born.start, at))
            for actual in ages:
                months = max(0, threshold - actual)
                if months > window * 12:
                    outcomes.add(None)
                else:
                    whole, extra = divmod(months, 12)
                    outcomes.add(whole * penalty["yearly"] +
                                 (penalty["half"] if extra >= penalty["half_months"] else 0))
    if len(outcomes) != 1:
        ask("birth" if born and born.start != born.end else "retire_on",
            "Bạn cho biết chính xác tháng sinh và tháng nghỉ hưu được không?")
    deduction = outcomes.pop()
    if deduction is None:
        ineligible("Số năm nghỉ trước tuổi vượt giới hạn ứng với mức suy giảm.")
    ctx.step(f"Nghỉ sớm làm giảm {deduction} điểm phần trăm.", (born or age, retired, pct), deduction,
             "retirement_schedule", "disability_bands", "early_penalty")
    return deduction


def _average_ratio(data, ctx, bb, tn):
    """Giữ tử và mẫu của bình quân để chỉ chia khi tính tiền hưu."""
    question = "Mức bình quân đã điều chỉnh để tính hưu là bao nhiêu đồng?"
    average = data.adjusted_average
    if not (bb and tn):
        slot = "avg_compulsory" if bb else "avg_voluntary"
        component = getattr(data, slot)
        if component is not None:
            component = number(slot, component, question, minimum=1)
            if average is not None and number("adjusted_average", average, question, minimum=1) != component:
                ask("adjusted_average", "Hai mức bình quân cho cùng thời gian đóng khác nhau. Mức nào đã được xác nhận?")
            return component, 1
    elif average is None or (data.avg_compulsory is not None and data.avg_voluntary is not None):
        ctx.param("mixed_floor")
        wage = number("avg_compulsory", data.avg_compulsory,
                      "Bình quân lương bắt buộc đã điều chỉnh là bao nhiêu đồng?", minimum=1)
        income = number("avg_voluntary", data.avg_voluntary,
                        "Bình quân thu nhập tự nguyện đã điều chỉnh là bao nhiêu đồng?", minimum=1)
        total = wage * bb + income * tn
        months = bb + tn
        if average is not None and total != months * number("adjusted_average", average, question, minimum=1):
            ask("adjusted_average", "Bạn kiểm tra lại bình quân chung và hai bình quân thành phần được không?")
        ctx.step(f"Cộng lương của {bb} tháng bắt buộc với thu nhập của {tn} tháng tự nguyện.",
                 (wage, bb, income, tn), total, "mixed_contributions", "mixed_floor")
        return total, months
    return number("adjusted_average", average, question, minimum=1), 1


def _floor(data, ctx, bb, amount):
    if not bb:
        return amount
    rule = ctx.param("retirement_floor_law")
    if bb < rule["years"] * 12 or data.start_before_reform is False:
        return amount
    if data.floor_group_months is not None:
        group = number("floor_group_months", data.floor_group_months,
                       "Có bao nhiêu tháng bắt buộc thuộc nhóm được áp sàn?", maximum=bb)
        if group < rule["years"] * 12:
            return amount
    # Khi tiền theo công thức đã cao hơn sàn thì phân loại không đổi kết quả.
    if data.start_before_reform is not True or data.floor_group_months is None:
        try:
            if amount >= rule["minimum"] * ctx.reference():
                return amount
        except NoAuthority:
            pass  # Xác định diện áp sàn trước khi cần trị số sàn.
        before = spoken(date.fromisoformat(rule["before"]))
        flag("start_before_reform", data.start_before_reform,
             f"Bạn đã đóng bắt buộc theo nhóm được áp sàn trước {before} chưa?")
        number("floor_group_months", data.floor_group_months,
               "Có bao nhiêu tháng bắt buộc thuộc nhóm được áp sàn?", maximum=bb)
    key = "mixed_floor" if data.regime == "mixed" else "floor_transition"
    ctx.param(key)
    minimum = rule["minimum"] * ctx.reference()
    if amount < minimum:
        ctx.step(f"Hồ sơ được nâng lên mức sàn {spoken(minimum)} đồng.", (amount, minimum), minimum,
                 "retirement_floor_law", key, "reference_link", "base_2026", value_key="pension")
    return max(amount, minimum)


def _adjust(data, ctx):
    p = ctx.param("adjust_existing_pension")
    start = period("started_pension", data.started_pension, "Bạn bắt đầu hưởng từ tháng nào?")
    cutoff = next(s.start for s in ctx.sources if s.key == "adjust_existing_pension")
    if start.start >= cutoff:
        ineligible("Hồ sơ bắt đầu hưởng sau kỳ lương dùng để điều chỉnh.")
    if start.end >= cutoff:
        ask("started_pension", "Bạn bắt đầu hưởng vào tháng mấy?")
    if data.adjustment_group in ("đ", "e", "g"):
        outside("Nhóm đang hưởng thuộc lực lượng có chế độ riêng.")
    if data.adjustment_group is None:
        ask("adjustment_group", "Hồ sơ thuộc nhóm nào theo Điều 1 Nghị định 162?")
    if data.adjustment_group not in p["groups"]:
        ineligible("Hồ sơ không thuộc các nhóm được điều chỉnh đợt này.")
    amount = data.after_increase_pension
    if amount is not None:
        amount = number("after_increase_pension", amount, "Mức sau lần tăng đầu, trước phần tăng thêm là bao nhiêu đồng?",
                        minimum=1)
    if data.june_pension is not None or amount is None:
        june = number("june_pension", data.june_pension, "Mức đang hưởng tháng 6 năm 2026 là bao nhiêu đồng?",
                      minimum=1)
        adjusted = june + percent(june, p["increase"])
        if amount is not None and amount != adjusted:
            ask("after_increase_pension", "Mức sau lần tăng đầu và tiền tháng 6 chưa khớp. Bạn kiểm tra lại được không?")
        amount = adjusted
    gate = ctx.param("adjust_pre1995_gate")
    before = date.fromisoformat(gate["before"])
    top_up = data.adjustment_group in gate["groups"] and amount < gate["limit"]
    if top_up and start.end >= before:
        continued = data.adjustment_group == "c" and flag(
            "continued_pre1995", data.continued_pre1995,
            "Bạn đã nghỉ hưởng mất sức trước ngày 1 tháng 1 năm 1995 rồi hưởng tiếp theo Quyết định 91 hoặc 613 chưa?")
        if not continued and start.start < before:
            ask("started_pension", "Bạn bắt đầu hưởng trước hay từ ngày 1 tháng 1 năm 1995?")
        top_up = continued
    _record_topup(ctx, amount, top_up)


def _record_topup(ctx, previous, top_up):
    amount = previous
    if top_up:
        extra = ctx.param("adjust_pre1995_extra")
        amount = amount + extra["extra"] if amount <= extra["threshold"] else extra["target"]
    keys = ("adjust_existing_pension", "adjust_pre1995_gate") + (("adjust_pre1995_extra",) if top_up else ())
    difference = amount - previous
    ctx.value("additional_pension", difference, "đồng/tháng")
    ctx.step("Xác định khoản tăng thêm từ mức đã qua lần điều chỉnh đầu.",
             (previous, amount), difference, *keys, value_key="additional_pension")
    ctx.value("adjusted_pension", amount, "đồng/tháng")
    ctx.step("Cộng khoản tăng thêm vào mức sau lần điều chỉnh đầu.", (previous, difference), amount,
             *keys, value_key="adjusted_pension")


def topup_for_eligible_group(as_of, post_increase, increase_pct, policy=POLICY):
    """Tính ví dụ cho nhóm đã nêu tại khoản 2 Điều 1, không kết luận hồ sơ cá nhân."""
    def compute(data, ctx):
        first = ctx.param("adjust_existing_pension")
        if increase_pct is not None and increase_pct != first["increase"]:
            outside("Tỷ lệ trong ví dụ thuộc lần điều chỉnh khác.")
        amount = number("after_increase_pension", data.after_increase_pension,
                        "Mức sau lần điều chỉnh đầu là bao nhiêu đồng?", minimum=1, decimal=True)
        gate = ctx.param("adjust_pre1995_gate")
        _record_topup(ctx, amount, amount < gate["limit"])

    return run(PensionInput(as_of=as_of, after_increase_pension=post_increase), policy, "as_of", compute)


def _set_pension_period(data, ctx):
    """Hồ sơ thông thường nghỉ trong tháng, hưởng từ đầu tháng liền kề."""
    retired = (period("retire_on", data.retire_on, "Bạn nghỉ việc vào tháng nào?")
               if data.retire_on is not None else None)
    basis = choice("start_basis", data.start_basis, ("ordinary", "application", "buyback"),
                   "Hồ sơ nghỉ thông thường, đang bảo lưu hay đã đóng bù?")
    if data.started_pension is not None or basis != "ordinary" or data.early is True:
        start = period("started_pension", data.started_pension,
                       "Tháng đầu hưởng lương hưu được xác định trong hồ sơ là tháng nào?")
        if retired is not None and month_distance(retired.end, start.start) < 0:
            ask("started_pension", "Bạn kiểm tra lại tháng đầu hưởng và tháng nghỉ việc được không?")
        ctx.event_key = "started_pension"
    else:
        start = DateRange(shift_month(retired.start.replace(day=1), 1),
                          shift_month(retired.end.replace(day=1), 1))
    ctx.event = start.start if start.start == start.end else start
    ctx.param("pension_start_month")
    ctx.step("Xét chế độ và mức lương hưu tại tháng bắt đầu hưởng.", (retired,) if retired else (), ctx.event,
             "pension_start_month")


def _check_special_age(ctx, months):
    if months and months >= ctx.param("disability_bands")["special_job_years"] * 12:
        outside("Cần tra mốc tuổi và điều kiện riêng của nghề đặc thù.")


def _calculate(data, ctx):
    mode = choice("mode", data.mode, ("rate", "amount", "projection", "adjustment"),
                  "Bạn muốn tính tỷ lệ, số tiền, dự phóng hay điều chỉnh lương đang hưởng?")
    if mode == "adjustment":
        return _adjust(data, ctx)
    if mode == "amount" or (mode == "rate" and data.started_pension is not None):
        _set_pension_period(data, ctx)
    special = number("special_job_months", data.special_job_months, "Bạn đã làm nghề đặc thù bao nhiêu tháng?")
    sex = choice("sex", data.sex, ("male", "female"), "Người tính lương hưu là nam hay nữ?")
    bb, tn = career(data, ctx)
    total = bb + tn
    scheme = data.regime
    if scheme == "mixed":
        mixed = ctx.param("mixed_age")
        scheme = "compulsory" if bb >= mixed["normal"] * 12 else "voluntary"
    minimum_key = "min_compulsory_pension" if scheme == "compulsory" else "min_voluntary_pension"
    minimum = ctx.param(minimum_key) * 12
    if mode != "projection" and total < minimum:
        ineligible("Thời gian thực đóng còn bảo lưu chưa đủ để hưởng lương hưu.")
    early = flag("early", data.early, "Bạn có xét nghỉ hưu sớm do suy giảm khả năng lao động không?")
    if early:
        _check_special_age(ctx, special)
    if mode == "projection":
        if early:
            outside("Dự phóng hưu sớm cần xét lại hồ sơ suy giảm tại thời điểm nghỉ.")
        continuing = flag("continue_paying", data.continue_paying, "Bạn có dự kiến tiếp tục đóng đến lúc nghỉ không?")
        additional = (number("additional_months", data.additional_months, "Bạn dự kiến đóng thêm bao nhiêu tháng?")
                      if continuing else 0)
        if total >= minimum:
            rate = _rate(ctx, sex, scheme, total)
            ctx.value("preserved_rate", rate, "%", kind="projection")
            ctx.step(f"Nếu bảo lưu, tỷ lệ là {spoken(rate)} phần trăm.", (total,), rate, minimum_key, value_key="preserved_rate")
        if total + additional < minimum:
            ineligible("Đến mốc dự kiến vẫn chưa đủ số tháng đóng để hưởng hưu.")
        rate = _rate(ctx, sex, scheme, total + additional)
        ctx.value("projected_rate", rate, "%", kind="projection")
        ctx.step(f"Với thời gian đóng dự kiến, tỷ lệ là {spoken(rate)} phần trăm.",
                 (total, additional), rate, minimum_key, value_key="projected_rate")
        return
    if mode == "amount":
        if not flag("stopped", data.stopped, "Bạn đã nghỉ việc hoặc dừng đóng để nhận lương hưu chưa?"):
            ineligible("Hồ sơ chưa nghỉ để hưởng lương hưu.")
        if not early:
            qualified = data.age_qualified
            if data.birth is not None:
                born = period("birth", data.birth, "Bạn sinh tháng nào, năm nào?")
                fixed = transition_age(replace(data, voluntary_months=tn), ctx, sex) if tn else None
                retired = DateRange.of(data.retire_on)
                checked = age_qualified(born, retired, sex, ctx.param("retirement_schedule", retired), fixed)
                if qualified is not None and qualified is not checked:
                    if not checked:
                        _check_special_age(ctx, special)
                    ask("age_qualified", "Tháng sinh và điều kiện tuổi khai báo chưa khớp. Bạn kiểm tra lại được không?")
                qualified = checked
            if not flag("age_qualified", qualified, "Bạn đã đủ tuổi theo diện nghỉ hưu chưa?"):
                _check_special_age(ctx, special)
                ineligible("Hồ sơ chưa đủ tuổi hưởng lương hưu.")
    deduction = _early_deduction(data, ctx, bb) if early else 0
    rate = _rate(ctx, sex, scheme, total) - deduction
    if mode == "rate":
        ctx.value("rate", rate, "%", kind="conditional")
        return
    total_wages, months = _average_ratio(data, ctx, bb, tn)
    amount = Decimal(total_wages) * rate / (months * 100)
    whole = amount.to_integral_value()
    reading = spoken(whole) if amount == whole else f"khoảng {spoken(whole)}"
    ctx.step(f"Mức hưu trước khi xét sàn là {reading} đồng.", (total_wages, months, rate), amount,
             "voluntary_pension_rates" if scheme != "compulsory" else
             ("pension_rate_m" if sex == "male" else "pension_rate_f"), value_key="pension")
    amount = _floor(data, ctx, bb, amount)
    ctx.value("rate", rate, "%")
    ctx.value("pension", amount, "đồng/tháng")


def calculate(data: PensionInput, policy=POLICY):
    key = "retire_on"
    if data.mode == "rate" and data.early is not True and data.retire_on is None:
        key = "started_pension" if data.started_pension is not None else "as_of"
    elif data.as_of is not None and data.mode == "adjustment":
        key = "as_of"
    return run(data, policy, key, _calculate)
