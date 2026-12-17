"""Trợ cấp TNLĐ, BNN theo mức suy giảm đã giám định và thời gian đóng quỹ."""
from dataclasses import dataclass
from decimal import Decimal

from .common import ask, choice, flag, ineligible, number, outside, run
from .dates import EventDate
from .params import POLICY, NoAuthority
from .types import CalcInput


@dataclass(frozen=True, kw_only=True)
class InjuryInput(CalcInput):
    as_of: EventDate | None = None  # Thời điểm hưởng để xác định mức lương cơ sở.
    mode: str = "benefit_type"
    impairment_pct: int | None = None
    employer_failed_to_insure: bool | None = None  # Thuộc diện bắt buộc nhưng NSDLĐ không đóng.
    first_assessment: bool | None = None
    fund_years: int | Decimal | None = None  # Số năm tính hưởng đã được xác định cho quỹ TNLĐ, BNN.
    insured_wage: int | None = None  # Tiền lương đóng vào quỹ đúng kỳ làm căn cứ.


def _calculate(data, ctx):
    mode = choice("mode", data.mode, ("benefit_type", "amount"), "Bạn hỏi chế độ chi trả hay số tiền trợ cấp?")
    if mode == "amount" or data.first_assessment is not None:
        if not flag("first_assessment", data.first_assessment, "Đây có phải kết quả giám định lần đầu không?"):
            outside("Giám định lại hoặc tổng hợp cần đối chiếu chế độ đã giải quyết.")
    loss = number("impairment_pct", data.impairment_pct, "Mức suy giảm đã giám định là bao nhiêu phần trăm?",
                  maximum=100)
    thresholds = ctx.param("injury_classification")
    if loss < thresholds["once"]:
        ineligible("Mức suy giảm chưa đạt ngưỡng trợ cấp một lần.")
    is_monthly = loss >= thresholds["monthly"]
    key, kind, benefit_article = (("injury_monthly", "hằng tháng", "49") if is_monthly
                                  else ("injury_once", "một lần", "48"))
    substitute = (data.employer_failed_to_insure is not None
                  and flag("employer_failed_to_insure", data.employer_failed_to_insure,
                           "Đơn vị có thuộc diện phải đóng nhưng đã không đóng không?"))
    classification_key, article = "injury_classification", benefit_article
    if mode == "amount":
        rule = ctx.param(key)
        classification_key, article = key, "8" if substitute else "9"
    elif substitute:
        # Điều 39 của luật đã quy định nghĩa vụ trả thay trước khi có TT 28.
        try:
            ctx.policy.resolve(key, ctx.event)
        except NoAuthority:
            pass
        else:
            ctx.param(key)
            classification_key, article = key, "8"
    classification = tuple(s for s in ctx.sources if s.key == classification_key and s.article == article)
    ctx.value("injury_benefit_type", kind, "chế độ")
    ctx.step("Xác định chế độ theo mức suy giảm khả năng lao động.", (loss,), kind,
             classification_key, value_key="injury_benefit_type", citations=classification)
    if substitute:
        payer = "người sử dụng lao động"
        ctx.value("payer", payer, "bên chi trả")
        payer_basis = tuple(s for s in ctx.sources if s.article == "39") if article == benefit_article else classification
        ctx.step("Đơn vị có nghĩa vụ đóng phải trả thay cơ quan BHXH.", (kind,), payer,
                 classification_key, value_key="payer", citations=payer_basis)
    if mode == "benefit_type":
        return
    years = number("fund_years", data.fund_years, "Số năm đóng quỹ TNLĐ, BNN đã xác định để tính hưởng là bao nhiêu?",
                   decimal=True)
    if years > 1 and years != int(years):
        ask("fund_years", "Hồ sơ ghi bao nhiêu năm tính hưởng sau khi cơ quan BHXH quy đổi các tháng lẻ?")
    wage = number("insured_wage", data.insured_wage, "Tiền lương đóng quỹ làm căn cứ cho lần hưởng này là bao nhiêu?",
                  minimum=1)
    base = ctx.param("base_salary")
    impairment_part = base * (rule["base"] + (loss - rule["threshold"]) * rule["step"])
    career_part = wage * (rule["wage_base"] + max(0, years - 1) * rule["wage_step"])
    amount = impairment_part + career_part
    ctx.value("injury_benefit", amount, "đồng/tháng" if is_monthly else "đồng")
    sources = tuple(s for s in ctx.sources if s.key in ctx.resolved_keys["base_salary"]
                    or (s.key == key and s.article in ("9", benefit_article)))
    ctx.step("Cộng phần trợ cấp theo mức suy giảm và phần theo số năm đóng quỹ.",
             (loss, base, years, wage, impairment_part, career_part), amount, key, "base_salary",
             value_key="injury_benefit", citations=sources)


def calculate(data: InjuryInput, policy=POLICY):
    return run(data, policy, "as_of", _calculate)
