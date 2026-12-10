"""C9 – quyền nghỉ, tiền nghỉ và khoản một lần của từng cha hoặc mẹ."""
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from .benefit_dates import exact_day
from .common import ask, choice, flag, ineligible, number, outside, percent, run
from .dates import DateRange, EventDate
from .maternity_periods import contribution_windows, mother_qualifies, salary_months
from .params import POLICY, NoAuthority
from .types import CalcInput, CalcResult, Status, Step, Value

BIRTH_EVENTS = ("birth", "eligibility", "loss", "prenatal", "iud", "sterilization")
REFERRED_EVENTS = ("adoption", "surrogacy", "mother_died", "local_support")
FETAL_LOSS_KINDS = ("in_utero", "in_labor")


@dataclass(frozen=True)
class FetalLoss:
    kind: str  # in_utero, in_labor
    weeks: int | Decimal | None


@dataclass(frozen=True, kw_only=True)
class MaternityInput(CalcInput):
    event_date: EventDate | None = None
    event: str | None = None  # birth, eligibility, loss, prenatal, iud, sterilization
    role: str | None = None  # mother, father
    scheme: str | None = None  # compulsory; voluntary hoặc mixed để xét khoản tự nguyện
    mode: str = "leave"  # leave, eligibility, amount, grant, all
    children_this_birth: int | None = None  # Số con đã sinh, không tính lại thai chết.
    fetal_losses: tuple[FetalLoss, ...] = ()
    prior_children: int | None = None  # Số con trước lần sinh này.
    surgery: bool | None = None
    gestation_weeks: int | Decimal | None = None
    loss_kind: str | None = None
    eligible_bb_months_12: int | None = None
    eligible_bb_months_24: int | None = None
    contribution_months: tuple[date, ...] | None = None  # Lịch thực đóng, gồm tháng sinh nếu có.
    total_bb: int | None = None
    prescribed_rest: bool | None = None
    infertility_leave: bool | None = None
    current_bb: bool | None = None
    avg_insured_wage: int | Decimal | None = None  # Bình quân đã xác định theo Điều 59.1.
    insured_wages: tuple[int, ...] | None = None  # Những tháng đóng gần nhất, theo thứ tự từ cũ đến mới.
    prenatal_months: int | Decimal | None = None
    paid_full_months: int | None = None  # Nếu khai, tính phần hưởng thực tế gồm tháng và ngày lẻ.
    approved_days: int | None = None  # Số ngày thực nghỉ hoặc được chỉ định trong đợt.
    visits_used: int | None = None  # Lần khám đã nghỉ trước lượt đang xét.
    father_leave_starts: tuple[date, ...] | None = None  # Toàn bộ đợt ứng với tổng ngày yêu cầu.
    voluntary_or_mixed_12: int | None = None
    own_compulsory_right: bool | None = None
    other_parent_right: str | None = None  # none, compulsory, voluntary, both
    elected_parent: str | None = None


def _current(data, ctx):
    ctx.param("mat_salary")  # Có cả căn cứ đối tượng tại Điều 50.1.
    question = ("Theo Điều 50 Luật BHXH, khi vợ sinh con, người cha có đang tham gia BHXH bắt buộc không?"
                if data.event == "birth" and data.role == "father" else "Người xin nghỉ có đang tham gia bắt buộc không?")
    if not flag("current_bb", data.current_bb, question):
        ineligible("Trường hợp nghỉ này yêu cầu đang tham gia bảo hiểm xã hội bắt buộc.")


def _children(data, ctx, voluntary=False):
    children = number("children_this_birth", data.children_this_birth, "Có bao nhiêu con được sinh ra?")
    if not isinstance(data.fetal_losses, (tuple, list)):
        ask("fetal_losses", "Lần sinh này có thai chết trong tử cung hoặc khi chuyển dạ không?")
    if not children and not data.fetal_losses:
        ask("children_this_birth", "Bạn cho biết số con sinh ra và số thai chết của lần này được không?")
    if data.fetal_losses and not voluntary:
        if children + len(data.fetal_losses) > 1:
            ctx.param("maternity_days_multiloss")
        elif data.event != "loss":
            outside("Một thai chết đơn lẻ cần xét theo điều khoản về mất thai.")
    threshold = ctx.param("mat_voluntary_grant")["weeks"] if voluntary else None
    count = children
    for loss in data.fetal_losses:
        if not isinstance(loss, FetalLoss) or loss.kind not in FETAL_LOSS_KINDS:
            ask("fetal_losses", "Mỗi thai chết thuộc trường hợp trong tử cung hay khi chuyển dạ?")
        if threshold is None:
            if loss.weeks is not None:
                number("fetal_losses", loss.weeks, "Tuổi của thai đã xác nhận là bao nhiêu tuần?", decimal=True)
            count += 1
        else:
            weeks = number("fetal_losses", loss.weeks, "Thai chết lúc bao nhiêu tuần tuổi?", decimal=True)
            count += int(weeks >= threshold)
    return count


def _voluntary(data, ctx, mode):
    if data.event not in ("birth", "eligibility", "loss") or mode == "leave":
        outside("Chế độ tự nguyện này giải quyết khoản trợ cấp khi sinh.")
    if data.event == "loss" and not data.fetal_losses:
        kind = choice("loss_kind", data.loss_kind,
                      ("ectopic", "miscarriage", "abortion", "in_utero", "in_labor"),
                      "Hồ sơ ghi nhận loại biến cố thai kỳ nào?")
        ctx.param("mat_voluntary_grant")
        if kind not in ("in_utero", "in_labor"):
            ineligible("Biến cố này không thuộc trường hợp thai chết được trợ cấp tự nguyện.")
        if data.children_this_birth not in (None, 0):
            ask("children_this_birth", "Đây là mất thai đơn lẻ hay một lần sinh còn có con sinh ra?")
        data = replace(data, children_this_birth=0, fetal_losses=(FetalLoss(kind, data.gestation_weeks),))
    rule = ctx.param("mat_voluntary_elig")
    paid = number("voluntary_or_mixed_12", data.voluntary_or_mixed_12,
                  "Trong cửa sổ trước sinh đã đóng tự nguyện hoặc bắt buộc cộng tự nguyện mấy tháng?",
                  maximum=rule["window"])
    if paid < rule["required"]:
        ineligible("Chưa đủ số tháng tham gia để hưởng trợ cấp thai sản tự nguyện.")
    ctx.param("mat_voluntary_choice")
    if data.scheme == "mixed" or data.own_compulsory_right is not None:
        if flag("own_compulsory_right", data.own_compulsory_right,
                "Chính người này có đủ quyền thai sản bắt buộc không?"):
            ineligible("Người đủ cả hai chế độ được hưởng thai sản bắt buộc.")
    other = choice("other_parent_right", data.other_parent_right, ("none", "voluntary", "compulsory", "both"),
                   "Cha hoặc mẹ còn lại đủ điều kiện hưởng chế độ nào?")
    if other == "voluntary":
        elected = choice("elected_parent", data.elected_parent, ("mother", "father"),
                         "Hai người đã xác định cha hay mẹ nhận khoản tự nguyện?")
        if elected != data.role:
            ineligible("Người còn lại được chọn nhận khoản trợ cấp tự nguyện.")
    count = _children(data, ctx, voluntary=True)
    if not count:
        ineligible("Không có con hoặc thai chết đủ điều kiện tính trợ cấp.")
    ctx.step("Xét người nhận và số tháng tham gia trong cửa sổ trước sinh.",
             (data.role, paid, other), count, "mat_voluntary_elig", "mat_voluntary_choice")
    if mode == "eligibility":
        ctx.value("eligible", "yes", "điều kiện hưởng", kind="eligibility")
        ctx.step("Người đề nghị đáp ứng điều kiện hưởng trợ cấp thai sản tự nguyện.",
                 (paid, other), "yes", "mat_voluntary_elig", "mat_voluntary_choice", value_key="eligible")
    else:
        unit = ctx.param("mat_voluntary_grant")["amount"]
        ctx.value("grant_recipient", data.role, "người nhận")
        ctx.step("Xác định người nhận theo chế độ của cha và mẹ.",
                 (other,), data.role, "mat_voluntary_choice", value_key="grant_recipient")
        ctx.value("voluntary_grant", count * unit, "đồng")
        ctx.step("Nhân mức trợ cấp với số con và thai chết đủ điều kiện.", (count, unit),
                 count * unit, "mat_voluntary_grant", value_key="voluntary_grant")


def _require_mother(data, ctx, counts):
    if not mother_qualifies(data, ctx, counts):
        ineligible("Người mẹ chưa đủ thời gian đóng theo các trường hợp tại Điều 50.")
    if data.current_bb is False:
        ctx.param("mat_continued")
    ctx.step("Người mẹ đủ điều kiện thời gian đóng để hưởng tiền thai sản.", counts, "yes",
             *dict.fromkeys(s.key for s in ctx.sources if s.article == "50"), value_key="eligible")


def _mother_leave(data, ctx, count):
    span = DateRange.of(data.event_date)
    # Kiểm mọi mốc đổi phiên bản trong khoảng khai sinh, kể cả khoảng trống giữa hai bản.
    dates = {span.start}
    for row in ctx.policy.rows:
        if "mat_mother" in (row.key, row.family):
            if row.start and span.start < row.start <= span.end:
                dates.add(row.start)
            if row.end and span.start <= row.end < span.end:
                dates.add(row.end + date.resolution)
    try:
        rows = [ctx.parameter("mat_mother", day) for day in sorted(dates)]
    except NoAuthority:
        ctx.parameter("mat_mother", span)  # Hỏi kỳ nếu chỉ một phần có căn cứ.
        raise
    keys = tuple(row.key for row in rows)
    if data.prenatal_months is not None:
        number("prenatal_months", data.prenatal_months, "Đã nghỉ trước sinh mấy tháng?",
               maximum=min(row.value["prenatal_max"] for row in rows), decimal=True)
    extras = {(count - 1) * row.value["extra"] for row in rows}
    if len(extras) != 1:
        ask("event_date", "Lần sinh thuộc tháng nào để xác định phần nghỉ thêm do đa thai?")
    extra = extras.pop()
    prior = None
    if any("second_child" in row.value for row in rows):
        if count > 1:
            ctx.value("extra_months", extra, "tháng", kind="independent")
            ctx.step("Đã xác định phần nghỉ thêm do đa thai.", (count,), extra, *keys, value_key="extra_months")
        prior = number("prior_children", data.prior_children, "Trước lần sinh này người mẹ đã có bao nhiêu con?")
    bases = set()
    for row in rows:
        rule = row.value
        if "second_child" in rule and count > 1 and prior < 2:
            bases.add(None)
        else:
            bases.add(rule.get("second_child", rule["normal"]) if prior == 1 else rule["normal"])
    if len(bases) != 1:
        ask("event_date", "Bạn sinh vào tháng nào để xác định tổng thời gian nghỉ?")
    base = bases.pop()
    if base is None:
        raise NoAuthority("mat_second_multiple",
                          "Kho chưa phân xử cách phối hợp quyền sinh con thứ hai và sinh nhiều con trong lần này.")
    months = base + extra
    ctx.value("leave_months", months, "tháng", kind="statutory")
    ctx.step("Cộng phần nghỉ thêm do sinh nhiều con vào thời gian nghỉ sinh.", (base, extra), months, *keys, value_key="leave_months")
    return months


def _father_limit(data, ctx, count):
    _current(data, ctx)
    multiple = ctx.param("mat_father_multi")
    base = ctx.param("mat_father_base")
    if count > 1:
        surgery = flag("surgery", data.surgery, "Lần sinh nhiều con này có phải phẫu thuật không?")
        rule = ctx.param("mat_father_surgery") if surgery else multiple
        return rule["twins"] + (count - 2) * rule["extra"]
    if "second_child" in multiple:
        prior = number("prior_children", data.prior_children, "Trước lần sinh này gia đình đã có bao nhiêu con?")
        if prior == 1:
            return multiple["second_child"]
    if data.surgery is True:
        return base["surgery_or_preterm"]
    if data.gestation_weeks is not None and data.gestation_weeks < base["weeks"]:
        return base["surgery_or_preterm"]
    flag("surgery", data.surgery, "Lần sinh này có phải phẫu thuật không?")
    number("gestation_weeks", data.gestation_weeks, "Con sinh lúc bao nhiêu tuần tuổi?", decimal=True)
    return base["normal"]


def _father_window(data, ctx, required, limit=None):
    window = ctx.param("mat_father_window")
    ctx.value("start_window_days", window, "ngày lịch", kind="maximum")
    ctx.step("Tính thời hạn bắt đầu từng đợt nghỉ kể từ ngày vợ sinh con.", (), window,
             "mat_father_window", value_key="start_window_days")
    if data.father_leave_starts is None and not required:
        return
    starts = data.father_leave_starts
    if not isinstance(starts, (list, tuple)) or not starts:
        ask("father_leave_starts", "Từng đợt nghỉ của người cha bắt đầu ngày nào?")
    birth = exact_day("event_date", data.event_date, "Ngày sinh cụ thể của con là ngày nào?")
    for start in starts:
        day = exact_day("father_leave_starts", start, "Đợt nghỉ của người cha bắt đầu ngày nào?")
        # Khoản 3 Điều 53 xét ngày bắt đầu từng đợt trong 60 ngày đầu, kể cả ngày sinh.
        if not 0 <= (day - birth).days < window:
            ineligible("Ngày bắt đầu đợt nghỉ nằm ngoài thời hạn kể từ ngày sinh.")
    if len(set(starts)) != len(starts):
        ask("father_leave_starts", "Bạn cho ngày bắt đầu riêng của từng đợt được không?")
    if limit is not None and len(starts) > limit:
        ask("father_leave_starts", "Số đợt nghỉ vượt số ngày được hưởng. Bạn kiểm tra lại các đợt thực nghỉ được không?")
    if data.approved_days is not None:
        actual = number("approved_days", data.approved_days, "Người cha thực nghỉ tổng cộng bao nhiêu ngày làm việc?")
        if len(starts) > actual:
            ask("approved_days", "Tổng số ngày thực nghỉ ít hơn số đợt đã khai. Tổng đúng là bao nhiêu?")


def father_leave_rule(as_of, policy=POLICY):
    """Quy tắc hiện hành, không cần hoặc lưu hồ sơ lương của cha hay mẹ."""
    def describe(data, ctx):
        base = ctx.param("mat_father_base")
        multiple = ctx.parameter("mat_father_multi")
        twins = multiple.value["twins"]
        surgery = ctx.param("mat_father_surgery")
        window = ctx.param("mat_father_window")
        normal, special, weeks = base["normal"], base["surgery_or_preterm"], base["weeks"]
        second = ""
        if "second_child" in multiple.value:
            effective = multiple.start.strftime("%d/%m/%Y")
            second = f" Từ {effective}, vợ sinh con thứ hai thì chồng được nghỉ {multiple.value['second_child']} ngày làm việc."
        leave = (f"Người chồng đang tham gia BHXH bắt buộc khi vợ sinh được nghỉ hưởng thai sản. "
                 f"Thời gian nghỉ thông thường là {normal} ngày làm việc, sinh phải phẫu thuật hoặc sinh dưới "
                 f"{weeks} tuần tuổi là {special} ngày. Sinh đôi được nghỉ {twins} ngày làm việc, sinh đôi "
                 f"phải phẫu thuật được nghỉ {surgery['twins']} ngày. Khi sinh ba trở lên, mỗi con từ con thứ ba "
                 f"được thêm {multiple.value['extra']} ngày làm việc"
                 f" (thêm {surgery['extra']} ngày mỗi con nếu phải phẫu thuật).{second} "
                 f"Đợt nghỉ phải bắt đầu trong {window} ngày kể từ ngày vợ sinh.")
        ctx.value("leave_rule", leave, "quy tắc", kind="rule")
        ctx.step("Xác định thời gian nghỉ của cha theo trường hợp sinh.", (), leave,
                 "mat_father_base", "mat_father_multi", "mat_father_surgery", "mat_father_window",
                 value_key="leave_rule")
        wage = ctx.param("mat_salary")
        divisor = ctx.param("mat_day_divisor")["visit_or_father"]
        pay = (f"Trợ cấp một ngày của chồng bằng {wage['rate']}% mức bình quân tiền lương đóng BHXH bắt buộc "
               f"của {wage['months']} tháng gần nhất trước khi nghỉ chia cho {divisor} ngày. "
               f"Nếu chồng đóng chưa đủ {wage['months']} tháng thì lấy bình quân các tháng đã đóng. "
               "Tổng tiền nghỉ bằng trợ cấp một ngày nhân số ngày làm việc thực nghỉ được hưởng.")
        ctx.value("pay_rule", pay, "quy tắc", kind="rule")
        ctx.step("Áp dụng mức hưởng theo ngày của người chồng.", (), pay, "mat_salary", "mat_day_divisor",
                 value_key="pay_rule", citations=tuple(s for s in ctx.sources if s.article == "59"
                                                       and s.clause in ("1", "2")))

    return run(MaternityInput(event_date=as_of), policy, "event_date", describe)


def _monthly_wage(data, ctx):
    rule = ctx.param("mat_salary")
    avg = data.avg_insured_wage
    wages = data.insured_wages
    required = rule["months"]
    total_months = data.total_bb
    if total_months is not None:
        total_months = number("total_bb", total_months, "Có bao nhiêu tháng đã thực đóng BHXH bắt buộc?",
                              minimum=1)
    if avg is not None:
        avg = number("avg_insured_wage", avg, "Mức bình quân lương đóng bảo hiểm là bao nhiêu?",
                     minimum=1, decimal=True)
    if wages is not None:
        if not isinstance(wages, (list, tuple)) or not 0 < len(wages) <= required:
            ask("insured_wages", "Bạn cho các tháng lương đóng gần nhất trước nghỉ được không?")
        if total_months is not None and len(wages) > total_months:
            ask("insured_wages", "Số mức lương vượt tổng số tháng đã đóng. Bạn kiểm tra lại lịch lương được không?")
        if len(wages) < required:
            if data.event == "birth" and data.role == "mother":
                ask("insured_wages", "Cần đủ các tháng đóng gần nhất để tính tiền nghỉ sinh của mẹ.")
            if total_months != len(wages):
                ask("insured_wages", "Có phải đây là toàn bộ các tháng đã đóng trước khi nghỉ không?")
        wages = [number("insured_wages", w, "Lương mỗi tháng thực đóng là bao nhiêu?", minimum=1) for w in wages]
        calculated = Decimal(sum(wages)) / len(wages)
        if avg is not None and avg != calculated:
            ask("avg_insured_wage", "Bình quân và lịch lương thực đóng chưa khớp. Số nào đúng?")
        avg = calculated
    if avg is None:
        ask("avg_insured_wage", "Mức bình quân tiền lương đóng bảo hiểm theo Điều 59 là bao nhiêu?")
    if data.contribution_months is not None:
        count = len(wages) if wages is not None else min(required, total_months if total_months is not None else required)
        leave = data.event_date
        if data.event == "birth" and data.role == "father" and data.father_leave_starts is not None:
            leave = min(data.father_leave_starts)
        months = salary_months(data, ctx, leave, count, total_months)
        caps = [ctx.param("bb_base", m)["maximum"] * ctx.reference(m) for m in months]
        if wages is not None:
            for m, wage, cap in zip(months, wages, caps):
                if wage > cap:
                    ask("insured_wages", f"Lương khai tháng {m.month}/{m.year} vượt trần. "
                        "Tiền lương làm căn cứ đóng BHXH của tháng đó là bao nhiêu?")
        elif avg * count > sum(caps):
            ask("avg_insured_wage", "Mức bình quân vượt trần của các tháng đã đóng. Bạn kiểm tra lại lương làm căn cứ đóng?")
    return percent(avg, rule["rate"])


def _daily_wage(data, ctx, workdays):
    wage = _monthly_wage(data, ctx)
    divisor = ctx.param("mat_day_divisor")["visit_or_father" if workdays else "other"]
    daily = wage / divisor
    basis = tuple(s for s in ctx.sources if s.article == "59" and
                  s.clause in ("1", "2" if workdays else "3"))
    ctx.value("daily_amount", daily, "đồng/ngày")
    ctx.step("Chia trợ cấp thai sản tháng cho số ngày quy định để tính tiền nghỉ một ngày.",
             (wage, divisor), daily, "mat_salary", "mat_day_divisor", value_key="daily_amount",
             citations=basis)
    return wage, divisor


def _daily(data, ctx, mode, limit, workdays):
    ctx.value("max_days", limit, "ngày làm việc" if workdays else "ngày lịch", kind="maximum")
    limit_keys = tuple(dict.fromkeys(s.key for s in ctx.sources))
    ctx.step("Xác định số ngày nghỉ tối đa của sự kiện.", (), limit, *limit_keys, value_key="max_days")
    if mode == "estimate":
        wage, divisor = _daily_wage(data, ctx, workdays)
        amount = wage * limit / divisor
        ctx.value("maximum_leave_amount", amount, "đồng", kind="maximum")
        ctx.step("Tính tiền nếu nghỉ đủ số ngày làm việc được phép trong thời hạn quy định.",
                 (wage, limit, divisor), amount, *limit_keys, "mat_salary", "mat_day_divisor",
                 value_key="maximum_leave_amount")
    elif mode == "amount":
        actual = number("approved_days", data.approved_days, "Có bao nhiêu ngày thực nghỉ đã được xác nhận?")
        days = min(actual, limit)
        wage, divisor = _daily_wage(data, ctx, workdays)
        amount = wage * days / divisor
        ctx.value("paid_days", days, "ngày làm việc" if workdays else "ngày lịch")
        ctx.step("Giới hạn số ngày thực nghỉ theo chế độ áp dụng.",
                 (actual, limit), days, *limit_keys, value_key="paid_days")
        ctx.value("amount", amount, "đồng")
        ctx.step("Nhân trợ cấp tháng với số ngày được hưởng rồi chia theo chế độ.",
                 (wage, days, divisor), amount, "mat_salary", "mat_day_divisor", value_key="amount")


def _birth_grant(data, ctx, count, counts):
    factor = ctx.param("mat_birth_grant")
    if data.role == "mother":
        _require_mother(data, ctx, counts)
    else:
        rule = ctx.param("mat_ordinary")
        qualifies = {number("eligible_bb_months_12", recent, "Người cha đóng bắt buộc mấy tháng trong cửa sổ trước sinh?")
                     >= rule["required"] for recent, extended, total in counts}
        if len(qualifies) != 1:
            ask("event_date", "Ngày sinh nằm trước hay từ ngày tính cả tháng sinh?")
        if not qualifies.pop():
            ineligible("Người cha chưa đủ thời gian đóng để nhận khoản một lần.")
        other = choice("other_parent_right", data.other_parent_right, ("compulsory", "both", "none", "voluntary"),
                       "Người mẹ có đủ điều kiện nhận khoản bắt buộc khi sinh không?")
        if other in ("compulsory", "both"):
            ineligible("Khoản trợ cấp một lần thuộc về người mẹ đủ điều kiện.")
    ref = ctx.reference()
    amount = count * factor * ref
    ctx.value("grant_recipient", data.role, "người nhận")
    recipient_basis = [s for s in ctx.sources if s.key == "mat_birth_grant" and s.paragraph == "1"]
    ctx.step("Xác định người nhận khoản trợ cấp một lần khi sinh.", (data.role,), data.role,
             "mat_birth_grant", value_key="grant_recipient", citations=recipient_basis)
    ctx.value("birth_grant", amount, "đồng")
    ctx.step("Tính riêng khoản một lần cho người nhận đủ điều kiện.", (count, ref, factor), amount,
             "mat_birth_grant", "reference_link", "base_salary", value_key="birth_grant")


def _birth(data, ctx, mode, count, counts):
    if mode == "grant":
        _birth_grant(data, ctx, count, counts)
        return
    if data.role == "father":
        limit = _father_limit(data, ctx, count)
        _father_window(data, ctx, required=mode == "amount", limit=limit)
        _daily(data, ctx, mode, limit, True)
        return
    if mode != "leave":
        _require_mother(data, ctx, counts)
        if mode == "eligibility":
            return
    months = _mother_leave(data, ctx, count)
    if mode == "amount":
        wage = _monthly_wage(data, ctx)
        ctx.value("monthly_amount", wage, "đồng/tháng")
        ctx.step("Tính trợ cấp một tháng từ bình quân tiền lương đóng bảo hiểm.",
                 (), wage, "mat_salary", value_key="monthly_amount")
        full = months
        days = 0
        divisor = ctx.param("mat_day_divisor")["other"]
        if data.paid_full_months is not None or data.approved_days is not None:
            full = number("paid_full_months", data.paid_full_months, "Thực hưởng bao nhiêu tháng trọn?", maximum=months)
            days = number("approved_days", data.approved_days, "Ngoài tháng trọn còn bao nhiêu ngày lẻ?",
                          maximum=0 if full == months else divisor - 1)
        amount = wage * full + wage * days / divisor
        ctx.value("amount", amount, "đồng")
        basis = tuple(s for s in ctx.sources if s.article == "59" and s.clause in ("1", "3"))
        ctx.step("Tính tiền theo số tháng trọn và số ngày lẻ trong tổng thời gian hưởng.",
                 (wage, full, days, divisor), amount, "mat_salary", "mat_day_divisor", value_key="amount",
                 citations=basis)


def _loss(data, ctx, mode, counts):
    kind, weeks = data.loss_kind, data.gestation_weeks
    if not isinstance(data.fetal_losses, (tuple, list)):
        ask("fetal_losses", "Hồ sơ ghi nhận những thai nào đã mất?")
    if len(data.fetal_losses) == 1:
        loss = data.fetal_losses[0]
        if not isinstance(loss, FetalLoss) or loss.kind not in FETAL_LOSS_KINDS:
            ask("fetal_losses", "Hồ sơ ghi thai chết trong tử cung hay khi chuyển dạ?")
        if loss.weeks is not None:
            number("fetal_losses", loss.weeks, "Tuổi của thai đã xác nhận là bao nhiêu tuần?", decimal=True)
        if kind not in (None, loss.kind) or (weeks is not None and loss.weeks is not None and weeks != loss.weeks):
            ask("fetal_losses", "Bạn đối chiếu lại loại biến cố và tuổi thai với hồ sơ mất thai được không?")
        kind = loss.kind
        weeks = loss.weeks if weeks is None else weeks
    kind = choice("loss_kind", kind, ("ectopic", "miscarriage", "abortion", "in_utero", "in_labor"),
                  "Hồ sơ ghi nhận loại biến cố thai kỳ nào?")
    weeks = number("gestation_weeks", weeks, "Thai được bao nhiêu tuần tuổi?", decimal=True)
    if mode == "grant":
        outside("Chỉ định nghỉ do mất thai cần được phân biệt với trợ cấp một lần khi sinh.")
    if weeks >= ctx.param("mat_loss_birth") and kind != "ectopic":
        if data.role == "mother":
            equivalent = mother_qualifies(data, ctx, counts)
        else:
            other = choice("other_parent_right", data.other_parent_right, ("none", "voluntary", "compulsory", "both"),
                           "Người mẹ có đủ điều kiện hưởng bắt buộc như sinh con không?")
            equivalent = other in ("compulsory", "both")
        if equivalent:
            if not data.fetal_losses and kind in ("in_utero", "in_labor"):
                data = replace(data, fetal_losses=(FetalLoss(kind, weeks),))
            if data.fetal_losses:
                count = _children(data, ctx)
            else:
                if data.children_this_birth is not None:
                    number("children_this_birth", data.children_this_birth,
                           "Đây là một lần sảy, phá thai riêng hay một lần sinh có nhiều thai?", maximum=0)
                count = 1
            _birth(replace(data, gestation_weeks=weeks), ctx, mode, count, counts)
            return
    if data.role != "mother":
        ineligible("Trường hợp này không phát sinh quyền nghỉ của người chồng.")
    _current(data, ctx)
    rule = ctx.param("mat_loss_days")
    _daily(data, ctx, mode, rule["days"][bisect_right(rule["weeks"], weeks)], False)


def _calculate(data, ctx):
    if data.event in REFERRED_EVENTS:
        outside("Sự kiện này cần xét theo quy định riêng.")
    event = choice("event", data.event, BIRTH_EVENTS,
                   "Bạn cần tính cho sự kiện thai sản nào?")
    role = choice("role", data.role, ("mother", "father"), "Người xin hưởng là cha hay mẹ?")
    scheme = choice("scheme", data.scheme, ("compulsory", "voluntary", "mixed"), "Bạn xét chế độ bắt buộc hay tự nguyện?")
    mode = choice("mode", data.mode, ("leave", "eligibility", "amount", "grant", "daily", "monthly", "estimate", "start_window"),
                  "Bạn hỏi quyền nghỉ, mức theo ngày, theo tháng, tổng tiền hay khoản một lần?")
    if event == "eligibility":
        mode = "eligibility"
    if data.gestation_weeks is not None:
        number("gestation_weeks", data.gestation_weeks, "Tuổi thai đã xác nhận là bao nhiêu tuần?", decimal=True)
    if mode in ("daily", "monthly", "estimate", "start_window"):
        if scheme != "compulsory" or event != "birth" or role != ("mother" if mode == "monthly" else "father"):
            outside("Quy định này áp dụng cho thời gian nghỉ khi sinh con của người tham gia BHXH bắt buộc.")
        if mode == "start_window":
            _current(data, ctx)
            _father_window(data, ctx, required=False)
            return
        if mode == "daily":
            _current(data, ctx)
            if data.father_leave_starts is not None:
                _father_window(data, ctx, required=True)
            _daily_wage(data, ctx, True)
            return
        if mode == "monthly":
            _require_mother(data, ctx, contribution_windows(data, ctx))
            wage = _monthly_wage(data, ctx)
            ctx.value("monthly_amount", wage, "đồng/tháng")
            ctx.step("Tính mức hưởng tháng theo bình quân tiền lương đóng của người mẹ.",
                     (), wage, "mat_salary", value_key="monthly_amount")
            return
    if scheme != "compulsory":
        _voluntary(data, ctx, mode)
        return
    if mode == "leave" and event == "birth" and role == "mother":
        _mother_leave(data, ctx, _children(data, ctx))
        return
    counts = contribution_windows(data, ctx)
    if event in ("eligibility", "birth"):
        if mode == "eligibility":
            if role == "mother":
                _require_mother(data, ctx, counts)
            else:
                _current(data, ctx)
                ctx.param("mat_father_base")
                if data.father_leave_starts is not None:
                    _father_window(data, ctx, required=False)
                ctx.step("Người cha đang tham gia bắt buộc khi vợ sinh.", (), "yes", "mat_father_base", value_key="eligible")
            ctx.value("eligible", "yes", "điều kiện hưởng", kind="eligibility")
            return
        _birth(data, ctx, mode, _children(data, ctx), counts)
        return
    if event == "loss":
        _loss(data, ctx, mode, counts)
        return
    if mode == "grant":
        outside("Sự kiện này chỉ xét chế độ nghỉ thai sản.")
    rule = ctx.param("mat_prenatal" if event == "prenatal" else "birth_control")
    if role != "mother" and event != "sterilization":
        ineligible("Người yêu cầu không thuộc đối tượng của sự kiện này.")
    _current(data, ctx)
    if event == "prenatal":
        ctx.value("max_visits", rule["visits"], "lần", kind="maximum")
        used = number("visits_used", data.visits_used, "Trước lượt này đã nghỉ khám thai mấy lần?")
        if used >= rule["visits"]:
            ineligible("Đã hết số lần khám thai được nghỉ.")
        _daily(data, ctx, mode, rule["days"], True)
    else:
        _daily(data, ctx, mode, rule[event], False)


def calculate(data: MaternityInput, policy=POLICY):
    if data.mode != "all":
        return run(data, policy, "event_date", _calculate)
    if data.event != "birth" or data.scheme != "compulsory":
        return calculate(replace(data, mode="amount"), policy)
    # Hai khoản độc lập. Thiếu căn cứ của một khoản vẫn giữ được khoản kia.
    parts = [calculate(replace(data, mode=mode), policy) for mode in ("amount", "grant")]
    status = next((p.status for p in parts if p.status in (Status.NEED_INPUT, Status.NO_AUTHORITY)), None)
    if status is None:
        status = Status.OK if any(p.status == Status.OK for p in parts) else parts[0].status
    values = tuple(v for p in parts for v in p.values)
    steps = tuple(dict.fromkeys(step for p in parts for step in p.steps))
    if all(p.status == Status.OK for p in parts):
        amounts = (parts[0].value("amount"), parts[1].value("birth_grant"))
        total = sum(amounts)
        components = [(p, s) for p in parts for s in p.steps if s.value_key in ("amount", "birth_grant")]
        keys = tuple(dict.fromkeys(k for _, s in components for k in s.param_keys))
        basis = tuple(dict.fromkeys(source for p, s in components for source in p.sources_for(s)))
        values += (Value("combined_amount", total, "đồng", data.person, data.event_date, "actual"),)
        steps += (Step("Cộng tiền nghỉ và trợ cấp một lần của cùng người hưởng.", amounts, total,
                       keys, "combined_amount", data.person, basis),)
    return CalcResult(status, values, steps,
                      tuple(dict.fromkeys(s for p in parts for s in p.sources)),
                      tuple(dict.fromkeys(m for p in parts for m in p.missing_slots)),
                      tuple(dict.fromkeys(k for p in parts for k in p.missing_params)),
                      " ".join(dict.fromkeys(p.reason for p in parts if p.reason)))
