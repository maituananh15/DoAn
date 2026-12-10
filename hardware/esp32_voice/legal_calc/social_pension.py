"""C12 – trợ cấp hưu trí xã hội và trường hợp đồng thời hưởng trợ cấp xã hội."""
from dataclasses import dataclass

from .benefit_dates import single_month
from .common import ask, choice, flag, ineligible, number, outside, run
from .dates import DateRange, EventDate
from .params import POLICY
from .types import CalcInput


@dataclass(frozen=True, kw_only=True)
class SocialPensionInput(CalcInput):
    as_of: EventDate | None = None
    age_on_event: int | None = None
    vn_citizen: bool | None = None
    poor_or_near_poor: bool | None = None
    filing_state: str | None = None  # filed, not_filed, transferred (đã xác nhận theo Điều 7)
    decision_signed_on: EventDate | None = None  # Ngày hoặc tháng ký quyết định hưởng.
    pension_or_monthly_bhxh: int | None = None  # 0 nếu xác nhận không hưởng.
    existing_social_allowance: int | None = None  # 0 nếu không đồng thời thuộc diện.
    mode: str = "amount"  # eligibility, amount, local
    province: str | None = None


def _calculate(data, ctx):
    if data.mode == "health_coverage":
        outside("Quyền lợi khi đi khám thuộc bộ tính bảo hiểm y tế.")
    mode = choice("mode", data.mode, ("eligibility", "amount", "local"),
                  "Bạn hỏi điều kiện, mức toàn quốc hay cả khoản hỗ trợ của tỉnh?")
    ages = ctx.param("social_age")
    if not flag("vn_citizen", data.vn_citizen, "Người đề nghị có quốc tịch Việt Nam không?"):
        ineligible("Chế độ này yêu cầu quốc tịch Việt Nam.")
    age = number("age_on_event", data.age_on_event, "Người đề nghị đã đủ bao nhiêu tuổi?")
    if age < ages["poor"]:
        ineligible("Chưa đủ tuổi xét trợ cấp hưu trí xã hội.")
    if age < ages["normal"] and not flag("poor_or_near_poor", data.poor_or_near_poor,
                                         "Người này có thuộc hộ nghèo hoặc cận nghèo không?"):
        ineligible("Ở độ tuổi này, người đề nghị cần thuộc hộ nghèo hoặc cận nghèo.")
    national = ctx.param("social_grant")
    pension = number("pension_or_monthly_bhxh", data.pension_or_monthly_bhxh,
                     "Lương hưu hoặc trợ cấp bảo hiểm xã hội hằng tháng hiện là bao nhiêu?")
    if pension >= national:
        ineligible("Mức lương hưu hoặc trợ cấp bảo hiểm xã hội đã đạt ngưỡng luật định.")
    ctx.value("personal_eligibility", "eligible", "điều kiện nhân thân", kind="eligibility")
    filing = choice("filing_state", data.filing_state, ("filed", "not_filed", "transferred"),
                    "Đã nộp văn bản đề nghị hoặc được chuyển chế độ theo quyết định chưa?")
    if filing == "not_filed":
        ineligible("Đã đủ điều kiện nhân thân. Cần có văn bản đề nghị hưởng.")
    if filing == "transferred":
        ctx.param("social_transition")
    ctx.step("Đối chiếu tuổi, nhóm hộ, thu nhập bảo hiểm và tình trạng đề nghị.",
             (age, pension, filing), "eligible", "social_age", "social_grant", value_key="personal_eligibility")
    if mode == "eligibility":
        return
    ctx.value("national_amount", national, "đồng/tháng", kind="statutory")
    other = number("existing_social_allowance", data.existing_social_allowance,
                   "Mức trợ cấp xã hội hằng tháng mà người này đồng thời thuộc diện hưởng là bao nhiêu?")
    social = national
    if mode == "local":
        if not isinstance(data.province, str) or not data.province.strip():
            ask("province", "Người đề nghị cư trú ở tỉnh, thành phố nào?")
        ctx.param("social_local_authority")
        social += ctx.param("local_social_extra", scope=data.province)
    if filing == "filed" and social >= other:
        signed = single_month("decision_signed_on", data.decision_signed_on,
                              "Chủ tịch UBND cấp xã ký quyết định hưởng vào tháng nào?")
        at = DateRange.of(data.as_of)
        if at.end < signed:
            social = 0
        elif at.start < signed:
            ask("as_of", "Bạn muốn tính trợ cấp cho tháng nào so với tháng ký quyết định?")
        ctx.step("Xét thời gian hưởng từ tháng ký quyết định.", (signed,), social, "social_grant")
    amount = max(other, social)
    ctx.value("selected_scheme", "social_allowance" if other > social else "social_pension", "chế độ")
    ctx.value("monthly_amount", amount, "đồng/tháng")
    ctx.step("Chọn chế độ có mức cao hơn.", (other, social), amount, "social_grant", value_key="monthly_amount")


def calculate(data: SocialPensionInput, policy=POLICY):
    return run(data, policy, "as_of", _calculate)
