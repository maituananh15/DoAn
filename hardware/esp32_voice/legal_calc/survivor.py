"""C11 – mai táng và tử tuất bắt buộc, xét riêng từng thân nhân."""
from dataclasses import dataclass
from datetime import date

from .benefit_dates import single_month
from .common import ask, choice, flag, ineligible, number, outside, percent, period, run
from .dates import DateRange, EventDate, end_month, month_distance, shift_month
from .params import POLICY
from .retirement_age import age_qualified
from .types import CalcInput, Value


@dataclass(frozen=True, kw_only=True)
class Relative:
    person: str
    relation: str  # child, spouse, parent, parent_in_law, family, other
    birth: EventDate | None = None
    incomplete_birth_record: bool = False  # Hồ sơ chính thức chỉ ghi năm hoặc tháng/năm sinh.
    age_months: int | None = None  # Tháng tuổi tròn tại cuối tháng người lao động chết.
    posthumous: bool | None = None
    sex: str | None = None
    impairment: int | None = None  # Đã giám định hợp lệ trong thời hạn hoặc thuộc ngoại lệ.
    maintenance_duty: bool | None = None
    salaried_and_compulsory: bool | None = None
    income_kind: str | None = None  # none, merit, pension, incapacity, monthly_allowance
    income_vnd: int | None = None  # Mức hưởng xét ở tháng chết, đã tách khoản ưu đãi.
    without_carer: bool | None = None  # Đã đối chiếu Điều 18.3 TT 12.
    qualifying_deaths: int = 1  # Số người mất mà chính thân nhân này đủ điều kiện hưởng.
    prior_awards: int | None = None  # Số suất tuất tháng đã giải quyết trong số người mất nêu trên.
    prior_survivor_total: int | None = None  # Tổng tiền của riêng các suất tuất này.


@dataclass(frozen=True, kw_only=True)
class SurvivorInput(CalcInput):
    claim: str | None = None  # funeral, monthly, lump_sum
    death_on: EventDate | None = None
    regime: str | None = None
    deceased_status: str | None = None
    deceased_group: str = "article_2_1"  # Khoản 1 Điều 2. Lao động nước ngoài thuộc khoản 2.
    compulsory_months: int | None = None
    shortfall_paid: bool | None = None  # True nếu đã đóng tiếp, False nếu thân nhân chọn không đóng.
    last_insured_wage: int | None = None  # Lương đóng trước khi chết, hoặc trước khi nghỉ nếu bảo lưu.
    occupational_death: bool | None = None
    risk_impairment: int | None = None
    left_work: bool | None = None
    organizer: str = "funeral_organizer"
    court_declared: bool = False
    relatives: tuple[Relative, ...] | None = None  # Danh sách thân nhân đã xác minh.
    selected_people: tuple[str, ...] | None = None
    wants_lump_sum: bool | None = None  # Nguyện vọng của thân nhân thuộc diện hưởng hằng tháng.
    pension_vnd: int | None = None
    pension_month_index: int | None = None
    family_recipient: str = "surviving_family"


_PENSIONS = ("pension", "suspended_pension")
_RISK = ("risk_allowance", "suspended_risk_allowance")


def _deceased_qualifies(data, ctx, monthly):
    if monthly:
        rule = ctx.param("survivor_gate")
        if data.deceased_group != "article_2_1":
            outside("Tuất hằng tháng theo Điều 86 yêu cầu đối tượng tại khoản 1 Điều 2.")
        threshold = rule["years"] * 12
    else:
        threshold = ctx.param("funeral_gate")
    if data.deceased_status in _PENSIONS or data.occupational_death is True:
        return
    months = data.compulsory_months
    if months is not None:
        months = number("compulsory_months", months, "Có bao nhiêu tháng bắt buộc còn được tính?")
        if months >= threshold:
            return
    if data.deceased_status in _RISK:
        if monthly:
            impairment = number("risk_impairment", data.risk_impairment,
                                "Mức suy giảm trong quyết định hưởng trợ cấp tai nạn là bao nhiêu phần trăm?",
                                maximum=100)
            if impairment >= rule["impairment"]:
                return
        else:
            # Đã nghỉ việc theo Điều 85.1.c, hoặc đang tham gia/bảo lưu theo Điều 19.1.a NĐ 158.
            return
    if months is None:
        ask("compulsory_months", "Người mất có bao nhiêu tháng bảo hiểm bắt buộc được tính?")
    flag("occupational_death", data.occupational_death, "Có xác nhận chết do tai nạn lao động hoặc bệnh nghề nghiệp không?")
    if monthly:
        topup = ctx.param("survivor_topup")
        missing = threshold - months
        if missing <= topup["max_months"]:
            ctx.value("shortfall_months", missing, "tháng", kind="statutory")
            if data.last_insured_wage is not None or data.shortfall_paid is True:
                wage = number("last_insured_wage", data.last_insured_wage,
                              "Mức lương đóng bảo hiểm cuối cùng trước khi chết hoặc trước khi bảo lưu là bao nhiêu?",
                              minimum=1)
                cost = percent(wage * missing, topup["rate"])
                ctx.value("topup_amount", cost, "đồng", kind="statutory")
                ctx.step("Tính tiền đóng một lần cho các tháng còn thiếu.", (missing, wage, topup["rate"]),
                         cost, "survivor_topup", value_key="topup_amount")
            if flag("shortfall_paid", data.shortfall_paid, "Thân nhân đã đóng tiếp một lần cho số tháng còn thiếu chưa?"):
                return
            ineligible("Thân nhân chọn không đóng tiếp cho số tháng thiếu. Hồ sơ được xét tuất một lần.")
    ineligible("Người mất chưa thuộc diện để giải quyết khoản trợ cấp này.")


def _family(data):
    members = data.relatives
    if not isinstance(members, (list, tuple)):
        ask("relatives", "Những thân nhân nào đang được xét hưởng?")
    if not all(isinstance(p, Relative) and isinstance(p.person, str) and p.person.strip() for p in members):
        ask("relatives", "Bạn cho thông tin riêng của từng thân nhân được không?")
    if len({p.person for p in members}) != len(members):
        ask("relatives", "Mỗi thân nhân trong hồ sơ cần được nhận diện riêng.")
    return members


def _age_and_start(member, death, month, child_years):
    first = shift_month(month, 1)
    key = member.person + ".birth"
    born = None
    age = member.age_months
    if age is not None:
        age = number(member.person + ".age_months", age, "Thân nhân đủ bao nhiêu tháng tuổi ở cuối tháng người mất?")
    if member.birth is not None:
        born = period(key, member.birth, "Thân nhân sinh vào tháng nào?")
        if member.relation == "child":
            after = born.start > death.end
            if born.start <= death.end and born.end >= death.start:
                after = flag(member.person + ".posthumous", member.posthumous,
                             "Người con sinh sau khi người được bảo hiểm mất có đúng không?")
            elif member.posthumous is not None and member.posthumous != after:
                ask(key, "Bạn kiểm tra lại ngày sinh của con so với ngày người được bảo hiểm mất được không?")
            if after:
                if age not in (0, None):
                    ask(key, "Bạn kiểm tra lại tuổi và tháng sinh của con được không?")
                return 0, born, single_month(key, born, "Người con sinh sau khi cha hoặc mẹ mất vào tháng nào?")
        if member.incomplete_birth_record:
            if born in (DateRange.year(born.start.year), DateRange.month(born.start.year, born.start.month)):
                born = DateRange.of(born.start)  # Điều 18.2.b TT 12, chỉ dùng để xét tuổi.
        if born.start > death.end:
            ask(key, "Bạn kiểm tra lại tháng sinh của thân nhân được không?")
        youngest = month_distance(born.end, month)
        oldest = month_distance(born.start, month)
        if age is not None:
            if not youngest <= age <= oldest:
                ask(key, "Tuổi và tháng sinh của thân nhân đã khớp với tháng người mất chưa?")
            born = DateRange.of(shift_month(month, -age))
        elif member.relation == "child":
            if youngest < child_years * 12 <= oldest:
                ask(key, "Tháng sinh hoặc năm sinh chính thức của người con được ghi thế nào?")
            age = youngest  # Hai đầu khoảng đều cùng phía ngưỡng tuổi.
    elif member.posthumous is True:
        ask(key, "Người con sinh sau khi cha hoặc mẹ mất vào tháng nào?")
    elif age is not None:
        born = DateRange.of(shift_month(month, -age))
    return age, born, first


def _relative_start(member, ctx, death, month, rule):
    """Trả tháng bắt đầu nếu đủ điều kiện, chưa tính tiền hoặc chọn người."""
    who = member.person
    relation = choice(who + ".relation", member.relation,
                      ("child", "spouse", "parent", "parent_in_law", "family", "other"),
                      "Thân nhân có quan hệ gì với người mất?")
    if relation == "other":
        return None
    if relation in ("parent", "parent_in_law", "family") and not flag(
            who + ".maintenance_duty", member.maintenance_duty, "Người mất có nghĩa vụ nuôi dưỡng thân nhân này không?"):
        return None
    age, born, first = _age_and_start(member, death, month, rule["child"])
    if relation == "child":
        if age is None:
            ask(who + ".age_months", "Người con đủ bao nhiêu tháng tuổi khi xét?")
        if age < rule["child"] * 12:
            return first  # Điểm a không chịu loại trừ thu nhập ở khoản 3.
    qualifies_by_age = False
    if relation != "child" and born is not None:
        sex = choice(who + ".sex", member.sex, ("male", "female"), "Thân nhân là nam hay nữ?")
        at = DateRange.of(end_month(month))
        schedule = ctx.param("retirement_schedule")
        ages = {age_qualified(DateRange.of(day), at, sex, schedule) for day in (born.start, born.end)}
        if len(ages) > 1:
            if member.impairment is None or number(who + ".impairment", member.impairment,
                    "Mức suy giảm đã giám định là bao nhiêu phần trăm?", maximum=100) < rule["impairment"]:
                ask(who + ".birth", "Hồ sơ thân nhân ghi tháng sinh nào hay chỉ xác định được năm sinh?")
        qualifies_by_age = all(ages)
    if not qualifies_by_age:
        if member.impairment is None and born is None:
            ask(who + ".birth", "Thân nhân sinh khi nào hoặc có kết quả giám định suy giảm hợp lệ chưa?")
        impairment = number(who + ".impairment", member.impairment,
                            "Mức suy giảm khả năng lao động đã giám định là bao nhiêu phần trăm?", maximum=100)
        if impairment < rule["impairment"]:
            if born is None:
                ask(who + ".birth", "Thân nhân sinh vào tháng nào?")
            return None

    multiple = ctx.param("survivor_exclusion")
    if flag(who + ".salaried_and_compulsory", member.salaried_and_compulsory,
            "Ở tháng người mất, thân nhân có vừa hưởng lương vừa tham gia bắt buộc không?"):
        return None
    income = choice(who + ".income_kind", member.income_kind,
                    ("none", "merit", "pension", "incapacity", "monthly_allowance"),
                    "Thân nhân đang hưởng loại lương hưu hoặc trợ cấp hằng tháng nào?")
    if income == "none" and member.income_vnd not in (None, 0):
        ask(who + ".income_kind", "Số tiền hằng tháng đã khai thuộc loại trợ cấp nào?")
    if income not in ("none", "merit"):
        amount = number(who + ".income_vnd", member.income_vnd, "Mức hưởng hằng tháng được xét là bao nhiêu?")
        if amount and amount >= ctx.reference() * multiple:
            return None
    return first


def _award_count(member, deaths, cap, ref, death):
    limit = cap["multiple"]
    posthumous = member.relation == "child" and (member.posthumous is True or
                  (member.birth is not None and DateRange.of(member.birth).start > death.end))
    prior = member.prior_awards
    if prior is None and (member.prior_survivor_total is not None or
            (deaths > 1 and not posthumous and member.income_kind not in ("none", "merit"))):
        ask(member.person + ".prior_awards", "Thân nhân đã được giải quyết bao nhiêu suất tuất tháng trước lần này?")
    prior = number(member.person + ".prior_awards", 0 if prior is None else prior,
                   "Số suất tuất cũ là bao nhiêu trong tổng số người mất đã khai?", maximum=deaths - 1)
    if not prior:
        if member.prior_survivor_total not in (0, None):
            ask(member.person + ".prior_awards", "Đã có khoản tuất cũ. Khoản này gồm bao nhiêu suất?")
        return min(deaths, limit), 0
    previous = number(member.person + ".prior_survivor_total", member.prior_survivor_total,
                      "Tổng số tiền của các suất tuất tháng đã giải quyết là bao nhiêu?", minimum=1)
    if member.income_kind == "monthly_allowance" and member.income_vnd is not None and previous > member.income_vnd:
        ask(member.person + ".income_vnd", "Tổng trợ cấp tháng đã khai có bao gồm các suất tuất cũ chưa?")
    if prior == limit and previous < ref:
        return cap["extra_award"], previous
    return max(0, min(deaths, limit) - prior), previous


def _monthly(data, ctx, eligible):
    if not eligible:
        ineligible("Không có thân nhân đủ điều kiện hưởng tuất hằng tháng.")
    cap = ctx.param("survivor_cap")
    selected = data.selected_people
    if selected is not None:
        names = {member.person for member, first in eligible}
        if (not isinstance(selected, (tuple, list)) or not selected
                or any(not isinstance(p, str) or p not in names for p in selected)
                or len(set(selected)) != len(selected)):
            ask("selected_people", "Danh sách đã xác định gồm những người đủ điều kiện nào?")
        eligible = [(member, first) for member, first in eligible if member.person in selected]
    if len(eligible) > cap["beneficiaries"]:
        ask("selected_people", "Số người đủ điều kiện vượt giới hạn. Ai đã được xác định nhận tuất?")
    ctx.param("survivor_reference_start")
    rates = ctx.param("survivor_rates")
    awards = []
    for member, first in eligible:
        alone = flag(member.person + ".without_carer", member.without_carer,
                     "Thân nhân có thuộc diện không có người trực tiếp nuôi dưỡng không?")
        deaths = number(member.person + ".qualifying_deaths", member.qualifying_deaths,
                        "Thân nhân này đủ điều kiện xét tuất từ bao nhiêu người mất?", minimum=1)
        ref = ctx.param("reference_link", first) * ctx.param("base_salary", first)
        factor, previous = _award_count(member, deaths, cap, ref, DateRange.of(data.death_on))
        rate = rates["without_carer" if alone else "normal"]
        additional = percent(ref * factor, rate)
        awards.append((member.person, first, ref, rate, factor, previous, additional))
    for who, first, ref, rate, factor, previous, additional in awards:
        amount = previous + additional
        if previous:
            ctx.values.append(Value("additional_monthly_amount", additional, "đồng/tháng", who, first, "actual"))
        ctx.values.extend((Value("start_on", first, "ngày", who, first, "statutory"),
                           Value("monthly_amount", amount, "đồng/tháng", who, first, "actual")))
        ctx.step("Cộng tiền tuất được xét thêm với tổng các suất đã giải quyết.", (who, previous, ref, rate, factor), amount,
                 "survivor_rates", "survivor_cap", "survivor_reference_start", value_key="monthly_amount", person=who)


def _calculate(data, ctx):
    claim = choice("claim", data.claim, ("funeral", "monthly", "lump_sum", "recipient_limit", "funeral_factor", "monthly_rates"),
                   "Bạn hỏi mai táng, tuất tháng hay tuất một lần?")
    regime = choice("regime", data.regime, ("compulsory", "voluntary", "mixed"), "Người mất tham gia chế độ nào?")
    if regime != "compulsory":
        outside("Hồ sơ tử tuất có thời gian tự nguyện cần xét theo quy định riêng.")
    if claim == "recipient_limit":
        ctx.policy_value("max_recipients", "survivor_cap", "người", "Xét số thân nhân đủ điều kiện khi một người mất.",
                         field="beneficiaries", kind="maximum")
        return
    if claim == "funeral_factor":
        ctx.policy_value("funeral_factor", "funeral_amount", "lần mức tham chiếu",
                         "Áp dụng hệ số mai táng trên mức tham chiếu của tháng người tham gia mất.")
        return
    if claim == "monthly_rates":
        ctx.policy_value("normal_monthly_rate", "survivor_rates", "% mức tham chiếu",
                         "Xét mức tuất tháng cho mỗi thân nhân đủ điều kiện.", field="normal")
        ctx.policy_value("without_carer_rate", "survivor_rates", "% mức tham chiếu",
                         "Xét mức tuất tháng cho thân nhân đủ điều kiện không có người trực tiếp nuôi dưỡng.",
                         field="without_carer")
        return
    status = choice("deceased_status", data.deceased_status, ("active", "reserved") + _PENSIONS + _RISK,
                    "Khi mất, người này đang đóng, bảo lưu hay hưởng loại chế độ nào?")
    if claim == "funeral":
        _deceased_qualifies(data, ctx, False)
        declared = flag("court_declared", data.court_declared, "Đây có phải trường hợp tòa tuyên bố đã chết không?")
        if declared:
            ctx.param("funeral_court_recipient")
        recipient = data.family_recipient if declared else data.organizer
        if not isinstance(recipient, str) or not recipient.strip():
            ask("family_recipient" if declared else "organizer", "Ai là người nhận khoản trợ cấp mai táng?")
        ref = ctx.reference()
        factor = ctx.param("funeral_amount")
        amount = ref * factor
        ctx.values.append(Value("funeral_grant", amount, "đồng", recipient, data.death_on, "actual"))
        ctx.step("Lấy mức tham chiếu tháng mất nhân hệ số mai táng.", (ref, factor), amount, "funeral_amount", value_key="funeral_grant", person=recipient)
        return
    if claim == "lump_sum":
        ctx.param("survivor_lump_gate")
        if status not in _PENSIONS:
            outside("Công thức tuất một lần này áp dụng cho người đang hưởng hoặc tạm dừng hưởng hưu.")
    else:
        _deceased_qualifies(data, ctx, True)
    family = _family(data)
    if claim == "lump_sum":
        members = []
        for member in family:
            relation = choice(member.person + ".relation", member.relation,
                              ("child", "spouse", "parent", "parent_in_law", "family", "other"),
                              "Người này có quan hệ gì với người mất?")
            if relation == "family" and not flag(member.person + ".maintenance_duty", member.maintenance_duty,
                                                  "Người mất có nghĩa vụ nuôi dưỡng thành viên gia đình này không?"):
                continue
            if relation != "other":
                members.append(member)
        if not members:
            outside("Hồ sơ không có thân nhân phải xét theo pháp luật thừa kế.")
        family = members
    if claim == "monthly" or data.wants_lump_sum is not True:
        death = DateRange.of(data.death_on)
        month = single_month("death_on", death, "Người được bảo hiểm mất vào tháng nào?")
        rule = ctx.param("survivor_people")
        eligible = []
        for member in family:
            start = _relative_start(member, ctx, death, month, rule)
            if start is not None:
                eligible.append((member, start))
        if claim == "monthly":
            _monthly(data, ctx, eligible)
            return
        if eligible and not flag("wants_lump_sum", data.wants_lump_sum, "Các thân nhân đủ diện tuất tháng đã chọn hưởng một lần chưa?"):
            ineligible("Thân nhân đủ diện tuất hằng tháng chưa chọn hưởng một lần.")
    rule = ctx.param("survivor_pension_lump")
    index = number("pension_month_index", data.pension_month_index, "Người hưởng hưu mất vào tháng hưởng thứ mấy?", minimum=1)
    pension = number("pension_vnd", data.pension_vnd, "Lương hưu của tháng đang hưởng là bao nhiêu?", minimum=1)
    factor = max(rule["minimum"], rule["base"] - rule["decrement"] * max(0, index - rule["window"]))
    amount = pension * factor
    ctx.values.append(Value("lump_sum", amount, "đồng", data.family_recipient, data.death_on, "actual"))
    ctx.step("Tính hệ số theo tháng hưởng hưu, rồi nhân lương hưu đang hưởng.",
             (index, factor, pension), amount, "survivor_lump_gate", "survivor_pension_lump", value_key="lump_sum", person=data.family_recipient)


def calculate(data: SurvivorInput, policy=POLICY):
    return run(data, policy, "death_on", _calculate)
