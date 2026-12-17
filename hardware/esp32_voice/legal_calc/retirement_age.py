"""C1 – lộ trình tuổi và tháng đầu tiên đủ tuổi nghỉ hưu."""
from dataclasses import dataclass
from datetime import date, timedelta

from .common import ask, choice, flag, number, period, run, spoken
from .dates import DateRange, EventDate, end_month, month_distance, shift_month
from .params import POLICY, NoAuthority
from .types import CalcInput


@dataclass(frozen=True, kw_only=True)
class RetirementInput(CalcInput):
    as_of: EventDate | None = None
    sex: str | None = None
    mode: str = "schedule"  # schedule, retirement_month, eligibility
    birth: EventDate | None = None
    age_months: int | None = None
    age_on: date | None = None
    official_incomplete: bool = False
    voluntary_start: EventDate | None = None
    voluntary_months: int | None = None
    elect_normal: bool | None = None


def schedule(rule, sex, year):
    if year < rule["year"]:
        raise NoAuthority("retirement_schedule", "Kho chưa có lộ trình cho năm này.")
    step = rule[sex + "_step"]
    start = rule[sex + "_start_years"] * 12 + step
    return min(rule[sex + "_cap_years"] * 12, start + (year - rule["year"]) * step)


def transition_age(data, ctx, sex):
    if data.elect_normal is True:
        return None
    if data.voluntary_start is None and data.voluntary_months is None and data.elect_normal is not False:
        return None
    transition = ctx.param("voluntary_transition")
    required = transition["years"] * 12
    if data.voluntary_months is not None:
        months = number("voluntary_months", data.voluntary_months, "Bạn đã đóng tự nguyện mấy tháng?")
        if months < required:
            return None
    cutoff = date.fromisoformat(transition["before"])
    start = period("voluntary_start", data.voluntary_start, "Bạn bắt đầu đóng tự nguyện khi nào?")
    if start.start >= cutoff:
        return None
    if start.end >= cutoff:
        ask("voluntary_start", "Bạn tham gia tự nguyện trước ngày chuyển tiếp không?")
    if data.voluntary_months is None:
        ask("voluntary_months", "Bạn đã đóng tự nguyện bao nhiêu tháng?")
    if flag("elect_normal", data.elect_normal, "Bạn chọn lộ trình tuổi chung hay tuổi chuyển tiếp?"):
        return None
    return transition[sex] * 12


def _reached(born, sex, rule, fixed):
    first = born.replace(day=1)
    if fixed is not None:
        return end_month(shift_month(first, fixed)), fixed
    old_age = rule[sex + "_start_years"] * 12
    start = shift_month(first, old_age)
    transition = date.fromisoformat(rule["transition_retirement_on"])
    if end_month(start) == transition:
        return transition, old_age
    if start.year < rule["year"]:
        raise NoAuthority("retirement_birth_table", "Tháng đủ tuổi có thể thuộc lộ trình trước năm 2021.")
    # Chuyển năm có thể nâng ngưỡng tiếp. Dừng ở tháng đầu đạt đúng ngưỡng.
    while True:
        age = schedule(rule, sex, start.year)
        candidate = shift_month(first, age)
        if candidate <= start:
            return end_month(start), age
        start = candidate


def age_qualified(birth, event, sex, rule, fixed=None):
    """Đổi năm không làm mất điều kiện tuổi đã đạt tháng trước."""
    answers = set()
    for born in (birth.start, birth.end):
        for at in (event.start, event.end):
            threshold = fixed or schedule(rule, sex, at.year)
            months = month_distance(born, at)
            yes = months >= threshold
            if not yes and fixed is None and months >= rule[sex + "_start_years"] * 12:
                reached, _ = _reached(born, sex, rule, fixed)
                yes = month_distance(reached, at) >= 0
            answers.add(yes)
    if len(answers) != 1:
        ask("birth" if birth.start != birth.end else "retire_on",
            "Bạn cho biết chính xác tháng sinh và tháng xét tuổi được không?")
    return answers.pop()


def _latest_birth(on, months):
    latest = shift_month(on, -months)
    # Ví dụ người sinh 31/01 tròn một tháng vào ngày cuối tháng 02.
    return end_month(latest) if on == end_month(on) else latest


def _birth_range(data, ctx):
    birth = None
    if data.birth is not None:
        birth = period("birth", data.birth, "Bạn sinh tháng mấy, năm nào?")
        if birth.start != birth.end and data.official_incomplete is True:
            if birth not in (DateRange.year(birth.start.year), DateRange.month(birth.start.year, birth.start.month)):
                ask("birth", "Hồ sơ ghi năm sinh hay cả tháng và năm sinh?")
            try:
                ctx.param("record_birth_default")
            except NoAuthority:
                ctx.param("retirement_end_month")
            birth = DateRange.of(birth.start)
    if data.age_months is None:
        if birth is None:
            ask("birth", "Bạn sinh tháng mấy, năm nào?")
        return birth
    months = number("age_months", data.age_months, "Khi đó bạn đủ bao nhiêu tháng tuổi?")
    on = period("age_on", data.age_on, "Bạn đủ số tháng tuổi đó vào ngày nào?")
    oldest = date.min if month_distance(date.min, on.start) <= months else (
        _latest_birth(on.start, months + 1) + timedelta(days=1))
    youngest = _latest_birth(on.end, months)
    if birth is not None:
        oldest, youngest = max(oldest, birth.start), min(youngest, birth.end)
        if oldest > youngest:
            ask("birth", "Ngày sinh và tuổi tròn tại ngày đã khai chưa khớp. Bạn kiểm tra lại được không?")
    return DateRange(oldest, youngest)


def _calculate(data, ctx):
    mode = choice("mode", data.mode, ("schedule", "retirement_month", "eligibility"),
                  "Bạn muốn biết tuổi chung hay thời điểm đủ tuổi của mình?")
    sexes = ("male", "female", "both") if mode == "schedule" else ("male", "female")
    sex = choice("sex", data.sex, sexes, "Bạn muốn tính cho nam hay nữ?")
    as_of = DateRange.of(data.as_of)
    rule = ctx.param("retirement_schedule")
    for s in (("male", "female") if sex == "both" else (sex,)):
        fixed = transition_age(data, ctx, s)
        if mode == "schedule":
            ages = {fixed or schedule(rule, s, day.year) for day in (as_of.start, as_of.end)}
            if len(ages) != 1:
                ask("as_of", "Bạn muốn tra tuổi nghỉ hưu của năm nào?")
            age = ages.pop()
        else:
            birth = _birth_range(data, ctx)
            ctx.param("retirement_birth_table")
            ctx.param("retirement_end_month")
            if mode == "retirement_month":
                limits = [_reached(b, s, rule, fixed) for b in (birth.start, birth.end)]
                if limits[0] != limits[1]:
                    ask("birth", "Bạn sinh vào tháng nào?")
                end, age = limits[0]
                ctx.value("retirement_on", end, "ngày", kind="threshold")
                ctx.step(f"Tháng đủ tuổi kết thúc vào {spoken(end)}.", (birth.start,), end,
                         "retirement_end_month", value_key="retirement_on")
                if fixed:
                    ctx.step("Tháng bắt đầu hưởng còn phụ thuộc vào thời gian đóng và thời điểm dừng đóng.",
                             (end,), age, "voluntary_transition")
            else:
                qualified = age_qualified(birth, as_of, s, rule, fixed)
                ctx.value("age_qualified", qualified, "có/không", kind="threshold")
                ctx.step("Đã đủ tuổi theo tháng xét." if qualified else "Chưa đủ tuổi theo tháng xét.",
                         (birth, as_of), qualified, "retirement_birth_table", value_key="age_qualified")
                continue
        ctx.value(s + "_age_months" if sex == "both" else "age_months", age, "tháng", kind="threshold")
        years, remainder = divmod(age, 12)
        label = "nam" if s == "male" else "nữ"
        extra = f" {remainder} tháng" if remainder else ""
        ctx.step(f"Lao động {label} đủ tuổi ở mốc {years} tuổi{extra}.", (s, as_of), age,
                 "voluntary_transition" if fixed else "retirement_schedule", value_key=s + "_age_months" if sex == "both" else "age_months")


def calculate(data: RetirementInput, policy=POLICY):
    return run(data, policy, "as_of", _calculate)
