"""C5 – đóng theo bảng lương, đóng tự nguyện và BHYT hộ gia đình."""
from dataclasses import dataclass
from decimal import Decimal

from .common import StopCalculation, ask, choice, flag, ineligible, number, outside, percent, period, run, spoken
from .dates import DateRange, EventDate, shift_month
from .params import POLICY, NoAuthority
from .types import CalcInput, Status
from .voluntary import annual_key, income_basis, national_support, support_rate


@dataclass(frozen=True, kw_only=True)
class ContributionInput(CalcInput):
    kind: str | None = None
    period: EventDate | None = None  # Tháng đóng hoặc đầu kỳ của một lần nộp.
    mode: str = "amount"  # amount, rate; riêng tự nguyện thêm gross.
    party: str | None = None
    covered_funds: tuple[str, ...] | None = None
    insured_wage: int | None = None  # Lương làm căn cứ trước áp trần, không phải lương thực lĩnh.
    wage_kind: str = "basis"  # before_limits trước cả sàn, trần; final nếu đã chốt.
    unemployment_wage: int | None = None  # Khi căn cứ Điều 34 khác lương trên.
    region: str | None = None
    risk_approval: bool | None = None  # Quyết định giảm còn hiệu lực trong kỳ.
    disability_hire_relief: bool | None = None  # Doanh nghiệp đã đăng ký đúng hồ sơ.
    hire_month_number: int | None = None
    chosen_income: int | None = None
    support_classes: tuple[str, ...] | None = None
    used_support_months: int | None = None
    province: str | None = None  # Nếu có, yêu cầu cả mức hỗ trợ địa phương.
    household_rank: int | None = None
    joint_fiscal_year: bool | None = None
    months: int | None = None
    paid_on: EventDate | None = None  # Một lần nộp đã khóa mức cho các tháng này.
    arrears_amount: int | None = None  # Tiền gốc của một khoản BHXH bắt buộc hoặc BHTN.
    overdue_days: int | None = None  # Số ngày khoản đó chịu tỷ lệ trong kỳ xét.


def _social_base(data, ctx):
    p = ctx.param("bb_base")
    reference = ctx.reference()
    wage = number("insured_wage", data.insured_wage, "Lương tháng làm căn cứ là bao nhiêu đồng?", minimum=1)
    ceiling = p["maximum"] * reference
    if data.wage_kind == "before_limits":
        return max(p["minimum"] * reference, min(wage, ceiling))
    if wage < p["minimum"] * reference or (data.wage_kind == "final" and wage > ceiling):
        ask("insured_wage", "Bạn kiểm tra lại mức lương làm căn cứ đã khai được không?")
    return min(wage, ceiling)


def _unemployment_base(data, ctx):
    historic_key = annual_key(ctx, "min_wage")
    if any(p.key == historic_key and not p.sources for p in ctx.policy.rows):
        ctx.require_params([(historic_key, "national"), ("unemployment_payroll_cap", "national"),
                            ("payroll_unemployment", "national")])
    multiple = ctx.param("unemployment_payroll_cap")
    wage = data.unemployment_wage
    if wage is None:
        wage = data.insured_wage
        if data.wage_kind == "final" and wage == ctx.param("bb_base")["maximum"] * ctx.reference():
            ask("unemployment_wage", "Trước khi áp trần, lương làm căn cứ đóng thất nghiệp là bao nhiêu?")
    wage = number("unemployment_wage", wage, "Lương tháng làm căn cứ đóng thất nghiệp là bao nhiêu?", minimum=1)
    regions = ("I", "II", "III", "IV")
    if data.region is None:
        possible = {min(wage, multiple * ctx.param("min_wage_" + r.lower())) for r in regions}
        if len(possible) == 1:
            return possible.pop()
    r = choice("region", data.region, regions, "Nơi làm việc thuộc vùng lương tối thiểu nào?")
    return min(wage, multiple * ctx.param("min_wage_" + r.lower()))


def _rate(data, ctx, party, fund):
    if fund == "social":
        if data.kind == "manager":
            p = ctx.param("manager_rates")
            return p["sickness"] + p["pension"], "manager_rates"
        if party == "employee":
            return ctx.param("worker_rate"), "worker_rate"
        p = ctx.param("employer_rates")
        return p["sickness"] + p["pension"], "employer_rates"
    if fund == "health":
        p = ctx.param("payroll_health")
        return Decimal(p["rate"]) * p[party + "_parts"] / p["parts"], "payroll_health"
    if fund == "risk":
        approved = flag("risk_approval", data.risk_approval, "Doanh nghiệp có quyết định giảm đóng còn hiệu lực không?")
        p = ctx.param("occupational_risk")
        return p["approved"] if approved else p["normal"], "occupational_risk"
    normal = ctx.param("payroll_unemployment")[party]
    if party == "employer" and flag("disability_hire_relief", data.disability_hire_relief,
                                    "Doanh nghiệp đã đăng ký giảm đóng khi tuyển người khuyết tật chưa?"):
        p = ctx.param("unemployment_hiring")
        month = number("hire_month_number", data.hire_month_number,
                       "Đây là tháng thứ mấy kể từ khi tuyển dụng?", minimum=1)
        if month <= p["months"]:
            return p["rate"], "unemployment_hiring"
    return normal, "payroll_unemployment"


def _payroll(data, ctx):
    all_funds = ("social", "health", "unemployment", "risk")
    funds = data.covered_funds
    if not isinstance(funds, tuple) or not funds or any(f not in all_funds for f in funds):
        ask("covered_funds", "Hồ sơ tham gia những quỹ bảo hiểm nào?")
    if len(set(funds)) != len(funds):
        ask("covered_funds", "Bạn kiểm tra lại danh sách quỹ bị lặp được không?")
    which = choice("party", data.party, ("employee", "employer", "both"),
                   "Bạn muốn tính phần người lao động hay phần doanh nghiệp?")
    if data.kind in ("manager", "commune") and (funds != ("social",) or which != "employee"):
        outside("Với nhóm này, bộ tính chỉ xét phần bảo hiểm xã hội mà người tham gia phải đóng.")
    if which == "employee" and funds == ("risk",):
        ctx.param("occupational_risk")
        ineligible("Quỹ tai nạn lao động, bệnh nghề nghiệp do người sử dụng lao động đóng.")
    if data.mode == "amount":
        choice("wage_kind", data.wage_kind, ("basis", "before_limits", "final"),
               "Bạn có mức lương làm căn cứ đóng, trước hay sau khi áp trần?")
    names = {"social": "bảo hiểm xã hội", "health": "bảo hiểm y tế",
             "risk": "quỹ tai nạn lao động", "unemployment": "bảo hiểm thất nghiệp"}
    missing_slots, missing_params, reasons = [], [], []
    for party in (("employee", "employer") if which == "both" else (which,)):
        rows = []
        subject = "Người lao động" if party == "employee" else "Doanh nghiệp"
        payable = [f for f in all_funds if f in funds and (f != "risk" or party == "employer")]
        for fund in payable:
            base = None
            try:
                if data.mode == "amount":
                    base = (_unemployment_base(data, ctx) if fund == "unemployment"
                            else _social_base(data, ctx))
                rate, key = _rate(data, ctx, party, fund)
            except (NoAuthority, StopCalculation) as error:
                reasons.append(f"{subject}, {names[fund]}: {error}")
                if isinstance(error, NoAuthority):
                    missing_params.append(error.key)
                else:
                    missing_slots.extend(error.slots)
                    missing_params.extend(error.params)
                continue
            if data.mode == "rate":
                ctx.value(party + "_" + fund + "_rate", rate, "%", party=party)
                ctx.step(f"{subject} đóng {spoken(rate)} phần trăm cho {names[fund]}.",
                         (party, fund), rate, key, value_key=party + '_' + fund + '_rate')
                continue
            amount = percent(base, rate)
            rows.append((rate, base, amount, key))
            ctx.value(party + "_" + fund, amount, "đồng/tháng", party=party)
            if fund == "social" and key in ("manager_rates", "employer_rates"):
                for name, share in ctx.param(key).items():
                    ctx.value(party + "_" + name, percent(base, share), "đồng/tháng", party=party)
            ctx.step(f"{subject} đóng {spoken(amount)} đồng cho {names[fund]}.",
                     (base, rate), amount, key, value_key=party + '_' + fund)
        if data.mode == "rate" or len(rows) != len(payable):
            continue
        total = sum(row[2] for row in rows)
        ctx.value(party + "_total", total, "đồng/tháng", party=party)
        ctx.step(f"Tổng phần {subject.lower()} là {spoken(total)} đồng một tháng.",
                 [row[2] for row in rows], total, *(row[3] for row in rows), value_key=party + '_total')
        if rows and len({row[1] for row in rows}) == 1:
            ctx.value(party + "_rate", sum(row[0] for row in rows), "%", party=party)
    if reasons:
        raise StopCalculation(Status.NEED_INPUT if missing_slots else Status.NO_AUTHORITY,
                              " ".join(reasons), tuple(dict.fromkeys(missing_slots)),
                              tuple(dict.fromkeys(missing_params)))


def _voluntary(data, ctx):
    if data.mode == "duration":
        limit = ctx.param("voluntary_support_limit")
        ctx.value("support_limit_months", limit, "tháng", kind="maximum")
        ctx.step("Thời gian hỗ trợ tính trên tổng thời gian tham gia được hỗ trợ.", (), limit,
                 "voluntary_support_limit", value_key="support_limit_months")
        if data.used_support_months is not None:
            used = number("used_support_months", data.used_support_months, "Đã được hỗ trợ bao nhiêu tháng?")
            remaining = max(0, limit - used)
            ctx.value("support_remaining_months", remaining, "tháng")
            ctx.step("Trừ số tháng đã được hỗ trợ khỏi thời gian hỗ trợ tối đa.", (limit, used),
                     remaining, "voluntary_support_limit", value_key="support_remaining_months")
        return
    rate = ctx.param("voluntary_rate")
    ctx.value("voluntary_rate", rate, "%")
    ctx.step(f"Mức đóng bằng {spoken(rate)} phần trăm thu nhập đã chọn.", (), rate, "voluntary_rate", value_key="voluntary_rate")
    if data.support_classes and data.mode != "gross":
        share = support_rate(ctx, data.support_classes)
        if data.used_support_months is not None:
            used = number("used_support_months", data.used_support_months,
                          "Bạn đã được hỗ trợ bao nhiêu tháng?")
            if used >= ctx.param("voluntary_support_limit"):
                share = 0
        ctx.value("support_rate", share, "% mức đóng theo chuẩn nghèo",
                  kind="conditional" if data.used_support_months is None else "actual")
        ctx.step(f"Tỷ lệ hỗ trợ trên mức đóng theo chuẩn nghèo là {share} phần trăm.",
                 (data.support_classes, data.used_support_months), share, "voluntary_support", value_key="support_rate")
    if data.mode == "rate":
        return
    required = []
    if data.province and data.mode != "gross":
        required.append(("local_voluntary_extra", data.province))
    income, poverty, p = income_basis(ctx, data.chosen_income, required)
    gross = percent(income, rate)
    ctx.value("gross_premium", gross, "đồng/tháng")
    ctx.step(f"Mức đóng trước hỗ trợ là {spoken(gross)} đồng.", (income, rate), gross, "voluntary_rate", value_key="gross_premium")
    if data.mode == "amount":
        support = national_support(ctx, poverty, data.support_classes, data.used_support_months, 1)
        local = p.get("local_voluntary_extra", 0)
        ctx.value("national_support", support, "đồng/tháng")
        if data.province:
            ctx.value("local_support", local, "đồng/tháng")
        ctx.value("voluntary_premium", gross - support - local, "đồng/tháng")
        ctx.step("Số tự đóng bằng mức đóng trừ các khoản hỗ trợ.", (gross, support, local),
                 gross - support - local, "voluntary_support", "voluntary_support_limit", value_key="voluntary_premium")


def _household(data, ctx):
    rank = number("household_rank", data.household_rank, "Bạn là thành viên đóng thứ mấy trong hộ?", minimum=1)
    joint = rank == 1 or flag("joint_fiscal_year", data.joint_fiscal_year,
                              "Các thành viên có cùng tham gia trong năm tài chính không?")
    covered = DateRange.of(data.period)
    at = period("paid_on", data.paid_on, "Hộ đã đóng vào tháng nào?") if data.paid_on else covered
    def member_share(rule):
        factors = rule["factors"]
        return factors[min(rank, len(factors)) - 1] if joint else factors[0]

    if data.mode == "household_share":
        factor = member_share(ctx.param("household_health", at))
        ctx.value("household_share", factor, "% mức đóng của người thứ nhất", kind="statutory")
        ctx.step("Xác định mức đóng tương đối theo thứ tự tham gia của thành viên trong năm tài chính.",
                 (rank, joint), factor, "household_health", value_key="household_share")
        return

    def effective_rate(day):
        rule = ctx.param("household_health", day)
        return percent(rule["rate"], member_share(rule))

    if data.mode == "rate":
        rate = effective_rate(at)
        ctx.value("household_rate", rate, "%")
        ctx.step(f"Mức đóng bằng {spoken(rate)} phần trăm lương cơ sở.",
                 (rank, joint), rate, "household_health", value_key="household_rate")
        return
    months = number("months", data.months, "Bạn tính cho bao nhiêu tháng tham gia?", minimum=1)
    if (covered.start.year, covered.start.month) != (covered.end.year, covered.end.month):
        ask("period", "Kỳ tham gia bắt đầu từ tháng nào?")
    if data.paid_on:
        if months not in ctx.param("household_health", at)["payment_months"]:
            ask("months", "Mỗi lần nộp của hộ có kỳ hạn riêng. Bạn đã nộp cho những kỳ nào, vào tháng nào?")
        if at.start > covered.end:
            ask("paid_on", "Khoản trả trước được nộp vào tháng nào?")
        payments = ((at, months),)
    else:
        last = shift_month(covered.start, months - 1)
        if last.year != covered.start.year and rank > 1:
            ask("joint_fiscal_year", "Trong từng năm, bạn là người tham gia thứ mấy trong hộ?")
        # Từng kỳ đóng riêng có thể chịu hai mức khác nhau.
        payments = ((shift_month(covered.start, i), 1) for i in range(months))
    bases = {}
    for day, count in payments:
        rate = effective_rate(day)
        base = ctx.parameter("base_salary", day)
        group = (base.key, base.value, rate)
        bases[group] = bases.get(group, 0) + count
    premium = 0
    for (key, wage, rate), count in bases.items():
        amount = percent(wage, rate) * count
        premium += amount
        ctx.step(f"Tiền đóng trong {count} tháng là {spoken(amount)} đồng.",
                 (wage, rate, count), amount, "household_health", key)
    ctx.value("household_premium", premium, "đồng/kỳ")


CONTRIBUTION_KINDS = ("payroll", "manager", "commune", "voluntary", "household", "late_payment", "evasion")


def _arrears(data, ctx):
    if data.covered_funds is not None and (
            not isinstance(data.covered_funds, (list, tuple)) or not data.covered_funds
            or any(f not in ("social", "unemployment") for f in data.covered_funds)):
        outside("Khoản nộp thêm này áp dụng cho BHXH bắt buộc và BHTN.")
    key = "arrears_late" if data.kind == "late_payment" else "arrears_evasion"
    rule = ctx.parameter(key)
    if data.party not in (None, "employer", "both"):
        outside("Khoản nộp thêm do người sử dụng lao động chậm đóng hoặc trốn đóng phải nộp.")
    rate = rule.value
    ctx.value("daily_rate", rate, "%/ngày")
    ctx.step("Áp dụng tỷ lệ nộp thêm mỗi ngày trên số tiền gốc của từng khoản.",
             (), rate, key, value_key="daily_rate")
    if data.mode == "amount":
        principal = number("arrears_amount", data.arrears_amount, "Tiền gốc của khoản chậm hoặc trốn đóng là bao nhiêu đồng?")
        days = number("overdue_days", data.overdue_days, "Khoản tiền này bị tính nộp thêm bao nhiêu ngày?")
        amount = percent(principal, rate) * days
        ctx.value("surcharge", amount, "đồng")
        ctx.step("Nhân tiền gốc với tỷ lệ mỗi ngày và số ngày của chính khoản đó.",
                 (principal, rate, days), amount, key, value_key="surcharge")


def _calculate(data, ctx):
    if data.mode == "base_salary":
        ctx.policy_value("base_salary", "base_salary", "đồng/tháng", "Tra lương cơ sở theo kỳ áp dụng.")
        return
    kind = data.kind
    if kind is None:
        ask("kind", "Bạn đóng theo bảng lương, tự nguyện hay hộ gia đình?")
    if kind not in CONTRIBUTION_KINDS:
        outside("Cần xác định diện tham gia trước khi tính số tiền đóng.")
    modes = ("amount", "rate") + {"voluntary": ("gross", "duration"), "household": ("household_share",)}.get(kind, ())
    choice("mode", data.mode, modes, "Bạn cần tỷ lệ hay số tiền đóng?")
    if kind in ("late_payment", "evasion"):
        _arrears(data, ctx)
    elif kind == "voluntary":
        _voluntary(data, ctx)
    elif kind == "household":
        _household(data, ctx)
    else:
        _payroll(data, ctx)


def calculate(data: ContributionInput, policy=POLICY):
    return run(data, policy, "period", _calculate)
