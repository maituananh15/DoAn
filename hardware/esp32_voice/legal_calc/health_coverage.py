"""C7 – quyền lợi theo người bệnh, chi phí trong phạm vi và tuyến khám."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .benefit_dates import effective_from
from .common import ask, choice, flag, ineligible, number, outside, percent, period, run
from .dates import DateRange, EventDate
from .params import POLICY, NoAuthority
from .types import CalcInput


@dataclass(frozen=True, kw_only=True)
class HealthCoverageInput(CalcInput):
    visit_on: EventDate | None = None
    treatment_end: EventDate | None = None  # Ngày kết thúc cùng đợt điều trị.
    mode: str = "rate"  # group, rate, amount
    active_card: bool | None = None
    groups: tuple[str, ...] | None = None  # Mã khoản.điểm Điều 12 của chính người đi khám.
    prior_law_groups: tuple[str, ...] | None = None  # Nhóm đã xác nhận theo Điều 12 trước Luật 51.
    age_years: int | None = None
    route: str | None = None  # registered, referred, emergency, temporary_residence, self
    tier: str | None = None  # primary, basic, deep
    old_tier: str | None = None  # district, provincial, central, cùng cấp tương đương hoặc other
    inpatient: bool | None = None
    special_route: str | None = None  # listed_illness, protected_inpatient, none
    primary_facility: bool | None = None  # Đủ điểm c khoản 1, gồm ngoại trú phòng khám đa khoa khu vực.
    rating: int | Decimal | None = None
    temporary_basic: bool | None = None
    eligible_cost: int | None = None  # Chi phí trong phạm vi được hưởng của lượt khám.
    low_cost: bool | None = None  # Đã xác nhận quan hệ với ngưỡng khi chỉ hỏi tỷ lệ.
    continuous_5y: bool | None = None
    copay_above_threshold: bool | None = None  # Xác nhận của BHXH tại thời điểm hưởng.
    copay_ytd: int | None = None  # Phần cùng chi trả hợp lệ trong năm, trước lần khám.


def _group_date(data, ctx):
    visit = DateRange.of(data.visit_on)
    if data.treatment_end is None:
        return visit
    end = period("treatment_end", data.treatment_end, "Đợt điều trị kết thúc ngày nào?")
    if end.start < visit.end:
        ask("treatment_end", "Bạn kiểm tra lại ngày bắt đầu và kết thúc cùng đợt điều trị được không?")
    for key in ("health_groups", "health_groups_legacy"):
        cutoff = effective_from(ctx, key)
        if visit.start < cutoff <= end.end:
            if end.start < cutoff:
                ask("treatment_end", "Đợt điều trị kết thúc vào ngày nào?")
            return DateRange.of(cutoff)
    return visit


def _groups(data, ctx, at):
    rule = ctx.param("health_groups", at)
    if not isinstance(data.groups, (tuple, list, set, frozenset)) or not data.groups:
        ask("groups", "Người đi khám thuộc những nhóm nào tại Điều 12?")
    if any(not isinstance(code, str) for code in data.groups):
        ask("groups", "Bạn cho biết đầy đủ mã nhóm đã xác nhận của người đi khám được không?")
    groups = set(data.groups)
    groups.difference_update(rule.get("later_groups", ()))
    if not groups:
        raise NoAuthority("health_groups", "Nhóm này chưa có căn cứ hưởng theo mã đã khai ở kỳ khám.")
    if not groups.issubset(rule["valid"]):
        ask("groups", "Bạn cho biết đầy đủ mã nhóm đã xác nhận của người đi khám được không?")
    if "established" in rule:
        uncertain = groups.difference(rule["established"])
        if uncertain:
            prior = data.prior_law_groups
            if not isinstance(prior, (tuple, list)) or any(not isinstance(code, str) or code not in groups for code in prior):
                ask("prior_law_groups", "Những nhóm nào của người bệnh đã thuộc Điều 12 theo luật trước năm 2025?")
            groups.difference_update(uncertain.difference(prior))
            if not groups:
                raise NoAuthority("health_groups", "Chưa có nhóm được áp dụng mức hưởng trong kỳ khám.")
    if groups.intersection(rule["special_service"]):
        outside("Mức hưởng của lực lượng đặc thù cần tra cứu riêng.")
    if len(groups) > 1:
        ctx.param("health_multi", at)
    return groups, rule


def _group_rate(data, ctx, groups, rule, at):
    if groups.intersection(rule["full"]):
        return ctx.param("health_group_full", at)
    if groups.intersection(("4.a", "3.t")):
        start = effective_from(ctx, "health_special_2026")
        if at.end >= start:
            special = "4.a" in groups
            if not special:
                age = number("age_years", data.age_years, "Người hưởng trợ cấp hưu trí xã hội bao nhiêu tuổi?")
                special = age >= ctx.param("social_age")["normal"]
            if special:
                if at.start < start:
                    ask("visit_on", "Lượt khám xảy ra trước hay sau khi nhóm đặc thù đổi mức hưởng?")
                return ctx.param("health_special_2026")
    rates = ctx.param("health_group_lower", at)
    return rates["priority" if groups.intersection(rule["priority"]) else "ordinary"]


def _route(data, ctx):
    """Hệ số tuyến và việc tuyến này thuộc diện miễn cùng chi trả theo Điều 22.1.d."""
    route = choice("route", data.route, ("registered", "referred", "temporary_residence", "emergency", "self"),
                   "Đây là khám đúng nơi, chuyển đúng quy định, cấp cứu hay tự đi?")
    if route == "emergency":
        return ctx.param("health_emergency"), True
    if route != "self":
        full = ctx.param("health_full_percent")
        if route == "temporary_residence":
            tier = choice("tier", data.tier, ("primary", "basic", "deep"),
                          "Cơ sở ở nơi tạm trú, lưu trú mới thuộc cấp nào?")
            if tier != "basic":
                ask("route", "Tại cơ sở này người bệnh đi đúng nơi đăng ký, được chuyển, cấp cứu hay tự đi khám?")
        return full, True
    tier = choice("tier", data.tier, ("primary", "basic", "deep"), "Cơ sở khám thuộc cấp nào?")
    full = ctx.param("health_self_full")
    if tier == "primary":
        return full, True
    if data.special_route == "listed_illness" or data.old_tier == "district":
        return full, True
    special = choice("special_route", data.special_route, ("listed_illness", "protected_inpatient", "none"),
                     "Có thuộc trường hợp bệnh hoặc đối tượng được tự đi đúng quy định không?")
    inpatient = flag("inpatient", data.inpatient, "Đây là điều trị nội trú hay ngoại trú?")
    if special == "protected_inpatient":
        if tier != "deep" or not inpatient:
            ask("special_route", "Diện đặc biệt này đã được xác nhận cho nội trú cấp chuyên sâu chưa?")
        return full, True
    old = choice("old_tier", data.old_tier,
                 ("district", "provincial", "central", "provincial_equivalent", "central_equivalent", "other"),
                 "Trước khi xếp cấp mới, cơ sở này thuộc tuyến nào?")
    if inpatient:
        if tier == "basic":
            return full, False  # Điểm d khoản 4 không thuộc danh sách tại Điều 22.1.d.
        rates = ctx.param("health_inpatient")
        return rates["former_provincial" if old == "provincial" else "deep"], False
    if tier == "deep":
        if old == "provincial":
            return ctx.param("health_outpatient_old"), False
        raise NoAuthority("health_outpatient_deep", "Kho chưa xác lập hệ số ngoại trú cho cơ sở này.")
    if old in ("provincial", "central", "provincial_equivalent", "central_equivalent"):
        return ctx.param("health_outpatient_old"), True
    low = ctx.param("health_outpatient_low")
    if data.temporary_basic is True:
        return low["rate"], True
    score = number("rating", data.rating, "Cơ sở cấp cơ bản được xếp bao nhiêu điểm?",
                   decimal=True)
    if score < low["below"]:
        return low["rate"], True
    mid = ctx.param("health_outpatient_mid")
    if mid["lower"] <= score < mid["upper_exclusive"]:
        return mid["rate"], True
    raise NoAuthority("health_outpatient_mid", "Điểm xếp cấp nằm ngoài khoảng có quy định trong kho.")


def _five_years(data, ctx):
    rule = ctx.param("health_long")
    if data.copay_above_threshold is False:
        return False
    if not flag("continuous_5y", data.continuous_5y,
                f"Người khám đã tham gia liên tục đủ {rule['years']} năm chưa?"):
        return False
    if data.copay_above_threshold is not None:
        return flag("copay_above_threshold", data.copay_above_threshold,
                    "BHXH đã xác nhận người này vượt ngưỡng cùng chi trả chưa?")
    paid = number("copay_ytd", data.copay_ytd, "Phần cùng chi trả đúng diện từ đầu năm là bao nhiêu?")
    if not paid:
        return False
    at = DateRange.of(data.visit_on)
    start_year = date(at.start.year, 1, 1)
    if at.start.year != at.end.year:
        ask("visit_on", "Lượt khám thuộc năm tài chính nào?")
    try:
        salary = ctx.policy.resolve("base_salary", DateRange(start_year, at.end))
    except NoAuthority:
        ask("copay_above_threshold", "Theo số lũy kế BHXH xác nhận, người khám đã vượt ngưỡng chưa?")
    ctx.parameter(salary.key)
    return paid > salary.value * rule["reference_multiple"]


def _benefit_rate(data, ctx, groups, rule, five_year_route, at):
    if groups.intersection(rule["full"]):
        return ctx.param("health_group_full", at)
    if data.tier == "primary" or data.primary_facility is True:
        return ctx.param("health_primary")
    if data.tier is None and data.primary_facility is None:
        ask("primary_facility", "Lượt khám có thuộc diện hưởng đủ tại cơ sở ban đầu không?")
    ctx.param("health_priority")
    low_percent = ctx.param("health_low_cost")
    low = data.low_cost
    if data.eligible_cost is not None:
        cost = number("eligible_cost", data.eligible_cost, "Chi phí trong phạm vi hưởng là bao nhiêu?")
        try:
            threshold = percent(ctx.param("base_salary"), low_percent)
        except NoAuthority:
            if low is None:
                if five_year_route and data.continuous_5y is True and _five_years(data, ctx):
                    return ctx.param("health_full_percent")
                raise
        else:
            if low is not None and flag("low_cost", low, "Đã xác nhận chi phí dưới ngưỡng chưa?") != (cost < threshold):
                ask("eligible_cost", "Bạn kiểm tra lại chi phí trong phạm vi và ngưỡng đã khai được không?")
            low = cost < threshold
    if low is True or (five_year_route and _five_years(data, ctx)):
        full = ctx.param("health_full_percent")
        key = "health_low_cost" if low is True else "health_long"
        ctx.step("Lượt khám thuộc diện hưởng đủ chi phí trong phạm vi.", (), full, key, "health_priority")
        return full
    if low is None:
        ask("eligible_cost", "Chi phí trong phạm vi của một lượt khám là bao nhiêu?")
    flag("low_cost", low, "Chi phí một lượt đã được xác nhận dưới ngưỡng chưa?")
    return _group_rate(data, ctx, groups, rule, at)


def _calculate(data, ctx):
    if data.mode in ("payer", "card_procedure", "direct_payment", "requested_service"):
        outside("Cần tra cứu thủ tục, người đóng hoặc thanh toán riêng cho tình huống này.")
    mode = choice("mode", data.mode, ("group", "rate", "amount"), "Bạn hỏi mức theo nhóm hay lượt khám cụ thể?")
    if not flag("active_card", data.active_card, "Thẻ của người khám có hiệu lực vào ngày khám không?"):
        ctx.param("health_card_validity")
        ineligible("Cần xét tư cách tham gia và hiệu lực thẻ tại ngày khám.")
    at = _group_date(data, ctx)
    groups, rule = _groups(data, ctx, at)
    if mode == "group":
        rate = _group_rate(data, ctx, groups, rule, at)
        ctx.value("group_rate", rate, "%")
        ctx.step("Chọn mức cao nhất trong các nhóm của người khám.", sorted(groups), rate, "health_groups")
        return
    factor, five_year_route = _route(data, ctx)
    rate = _benefit_rate(data, ctx, groups, rule, five_year_route, at)
    effective = percent(rate, factor)
    ctx.value("benefit_rate", rate, "%")
    ctx.value("route_rate", factor, "% mức hưởng")
    ctx.value("effective_rate", effective, "%")
    rule_keys = tuple(dict.fromkeys(s.key for s in ctx.sources))
    ctx.step("Nhân mức hưởng của lượt khám với hệ số tuyến.", (rate, factor), effective, *rule_keys)
    if mode == "amount":
        cost = number("eligible_cost", data.eligible_cost, "Chi phí thuộc phạm vi của quỹ là bao nhiêu?")
        payment = percent(cost, effective)
        ctx.value("fund_payment", payment, "đồng")
        ctx.step("Tính phần quỹ thanh toán trên chi phí trong phạm vi.", (cost, effective), payment, *rule_keys)


def calculate(data: HealthCoverageInput, policy=POLICY):
    return run(data, policy, "visit_on", _calculate)
