"""C11 – Điều 85–89 Luật 41, Điều 18 Thông tư 12."""
import unittest
from dataclasses import replace
from datetime import date

from legal_calc.dates import DateRange
from legal_calc.survivor import Relative, SurvivorInput, calculate


class SurvivorTests(unittest.TestCase):
    child = Relative(person="con", relation="child", age_months=120, without_carer=False)
    spouse = Relative(person="vợ", relation="spouse", sex="female", age_months=65 * 12,
                      without_carer=True, salaried_and_compulsory=False, income_kind="none")

    def claim(self, **changes):
        facts = dict(claim="funeral", death_on=date(2026, 10, 12), regime="compulsory",
                     deceased_status="active", compulsory_months=180, occupational_death=False,
                     relatives=(self.child,))
        return calculate(SurvivorInput(**(facts | changes)))

    def test_funeral_boundary_and_recipient(self):
        r = self.claim(compulsory_months=12, organizer="chị Hoa")
        self.assertEqual(r.value("funeral_grant"), 25_300_000)
        self.assertEqual(r.values[-1].person, "chị Hoa")
        self.assertEqual(self.claim(compulsory_months=11).status, "ineligible")
        self.assertEqual(self.claim(compulsory_months=1, occupational_death=True).status, "ok")

    def test_pension_and_risk_allowance_cases(self):
        for status in ("pension", "suspended_pension"):
            self.assertEqual(self.claim(deceased_status=status, compulsory_months=None).status, "ok")
        self.assertEqual(self.claim(deceased_status="risk_allowance", left_work=True).status, "ok")
        for loss, state in ((60, "ineligible"), (61, "ok")):
            r = self.claim(claim="monthly", deceased_status="risk_allowance", risk_impairment=loss,
                           compulsory_months=100)
            self.assertEqual(r.status, state)

    def test_monthly_benefits_keep_people_and_dates(self):
        r = self.claim(claim="monthly", relatives=(self.child, self.spouse))
        payments = [(v.person, v.amount) for v in r.values if v.key == "monthly_amount"]
        self.assertEqual(payments, [("con", 1_265_000), ("vợ", 1_771_000)])
        self.assertEqual(r.value("start_on"), date(2026, 11, 1))
        self.assertTrue(r.steps and r.sources)

    def test_age_eighteen_and_impairment_boundary(self):
        adult = replace(self.child, age_months=216, impairment=80)
        self.assertEqual(self.claim(claim="monthly", relatives=(adult,)).status, "ineligible")
        adult = replace(adult, impairment=81, salaried_and_compulsory=False, income_kind="none")
        self.assertEqual(self.claim(claim="monthly", relatives=(adult,)).status, "ok")

    def test_income_exclusion_only_for_designated_relations(self):
        for income, state in ((2_529_999, "ok"), (2_530_000, "ineligible")):
            spouse = replace(self.spouse, income_kind="pension", income_vnd=income)
            self.assertEqual(self.claim(claim="monthly", relatives=(spouse,)).status, state)
        for rel in (replace(self.child, salaried_and_compulsory=True),
                    replace(self.spouse, income_kind="merit", income_vnd=6_000_000)):
            self.assertEqual(self.claim(claim="monthly", relatives=(rel,)).status, "ok")

    def test_parent_dependency_and_spouse_below_retirement_age(self):
        parent = replace(self.spouse, relation="parent", maintenance_duty=False)
        self.assertEqual(self.claim(claim="monthly", relatives=(parent,)).status, "ineligible")
        spouse = replace(self.spouse, age_months=360, impairment=81)
        self.assertEqual(self.claim(claim="monthly", relatives=(spouse,)).status, "ok")

    def test_four_person_cap_requires_actual_selection(self):
        people = tuple(replace(self.child, person=str(i)) for i in range(5))
        r = self.claim(claim="monthly", relatives=people)
        self.assertEqual(r.status, "need_input")
        self.assertFalse(any(v.key == "monthly_amount" for v in r.values))
        r = self.claim(claim="monthly", relatives=people, selected_people=("4", "3", "2", "1"))
        self.assertEqual({v.person for v in r.values if v.key == "monthly_amount"}, set("1234"))

    def test_posthumous_child_and_qualified_deaths_per_relative(self):
        later = replace(self.child, birth=date(2027, 1, 3), age_months=None, qualifying_deaths=3)
        r = self.claim(claim="monthly", relatives=(later, self.spouse))
        self.assertEqual(r.value("monthly_amount"), 2_530_000)
        self.assertEqual(r.value("start_on"), date(2027, 1, 1))
        self.assertEqual([v.amount for v in r.values if v.key == "monthly_amount"][1], 1_771_000)

    def test_pension_lump_first_second_third_and_floor(self):
        for month, factor in ((1, 48), (2, 48), (3, 47.5), (92, 3), (300, 3)):
            r = self.claim(claim="lump_sum", deceased_status="pension", pension_vnd=4_000_000,
                           pension_month_index=month, wants_lump_sum=True)
            self.assertEqual(r.value("lump_sum"), int(factor * 4_000_000))

    def test_article_88_gate_and_scope(self):
        args = dict(claim="lump_sum", deceased_status="pension", pension_vnd=4_000_000,
                    pension_month_index=2)
        self.assertEqual(self.claim(**args).status, "need_input")
        self.assertEqual(self.claim(**args, wants_lump_sum=False).status, "ineligible")
        self.assertEqual(self.claim(**args, relatives=()).status, "out_of_scope")
        self.assertEqual(self.claim(claim="lump_sum").status, "out_of_scope")
        self.assertEqual(self.claim(regime="mixed").status, "out_of_scope")

    def test_missing_inputs_and_june_reference(self):
        self.assertEqual(self.claim(compulsory_months=None).status, "need_input")
        self.assertEqual(self.claim(claim="monthly", relatives=None).status, "need_input")
        self.assertEqual(self.claim(work_class="military").status, "out_of_scope")
        self.assertIn("base_before_july", self.claim(death_on=date(2026, 6, 30)).missing_params)
        self.assertEqual(self.claim(claim="monthly", death_on=date(2026, 6, 30)).value("monthly_amount"),
                         1_265_000)

    def test_posthumous_same_day_and_contradictory_income(self):
        child = replace(self.child, age_months=None, birth=date(2026, 10, 12), posthumous=True)
        self.assertEqual(self.claim(claim="monthly", relatives=(child,)).value("start_on"),
                         date(2026, 10, 1))
        spouse = replace(self.spouse, income_kind="none", income_vnd=4_000_000)
        self.assertEqual(self.claim(claim="monthly", relatives=(spouse,)).status, "need_input")

    def test_article_85_3_judicial_declaration_pays_relative(self):
        r = self.claim(court_declared=True, organizer="người lo mai táng",
                       family_recipient="thân nhân")
        self.assertEqual((r.values[-1].person, r.value("funeral_grant")), ("thân nhân", 25_300_000))
        self.assertTrue(any(s.article == "85" and s.clause == "3" for s in r.sources))

    def test_funeral_organizer_receives_the_grant_for_an_ordinary_death(self):
        result = self.claim(organizer="tổ chức lo mai táng", family_recipient="thân nhân")
        self.assertEqual(result.values[-1].person, "tổ chức lo mai táng")
        self.assertTrue(any(s.article == "85" and "tổ chức, cá nhân lo mai táng" in s.quote
                            for s in result.sources))
        self.assertFalse(any(s.article == "85" and s.clause == "3" for s in result.sources))

    def test_rejected_monthly_relatives_cite_article_86_2(self):
        for relatives in ((), (replace(self.child, relation="other"),)):
            result = self.claim(claim="monthly", relatives=relatives)
            self.assertEqual(result.status, "ineligible")
            self.assertTrue(any(s.article == "86" and s.paragraph == "2" for s in result.sources))

    def test_circular_12_cites_the_date_for_assessing_a_relatives_age(self):
        result = self.claim(claim="monthly", relatives=(self.spouse,))
        self.assertTrue(any(s.article == "18" and s.clause == "2.a" for s in result.sources))

    def test_r2_09_survivor_can_pay_missing_month(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 18.1. Luật-41-2024-QH15.docx |
        Điều 33.7, 86.1.a và 87.1. 179 tháng thiếu 1; nếu chọn đóng tiếp với
        lương 5.000.000 thì đóng 1.100.000, con có người nuôi hưởng 1.265.000/tháng.
        """
        child = Relative(person="con", relation="child", age_months=120, without_carer=False)
        result = calculate(SurvivorInput(
            claim="monthly", regime="compulsory", deceased_status="reserved",
            death_on=date(2026, 10, 1), compulsory_months=179, occupational_death=False,
            relatives=(child,)))
        self.assertEqual(result.status, "need_input", result.reason)

    def test_r2_10_relative_known_only_by_year(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 18.2.a,b. Luật-41-2024-QH15.docx |
        Điều 86.2.c và 87.1. Hồ sơ người vợ chỉ có năm 1950: lấy 01/01/1950;
        đến cuối T10/2026 đủ tuổi. 50% × 2.530.000 = 1.265.000.
        """
        wife = Relative(person="vợ", relation="spouse", sex="female",
                                 birth=DateRange.year(1950), salaried_and_compulsory=False,
                                 income_kind="none", without_carer=False)
        result = calculate(SurvivorInput(
            claim="monthly", regime="compulsory", deceased_status="pension",
            death_on=date(2026, 10, 12), relatives=(wife,)))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("monthly_amount"), 1_265_000)

    def test_r2_11_pensioner_lump_sum_elected(self):
        """Luật-41-2024-QH15.docx | Điều 88.1.b, 88.2.b,c và 89.2.b.
        Vợ là thân nhân duy nhất đã chọn một lần. Dù đủ hay không đủ tuất
        tháng thì (48 − 0,5) × 4.000.000 = 190.000.000.
        """
        wife = Relative(person="vợ", relation="spouse")
        result = calculate(SurvivorInput(
            claim="lump_sum", regime="compulsory", deceased_status="pension",
            death_on=date(2026, 10, 12), relatives=(wife,), wants_lump_sum=True,
            pension_vnd=4_000_000, pension_month_index=3))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("lump_sum"), 190_000_000)

    def test_r2_15_funeral_for_active_worker_on_injury_allowance(self):
        """Nghị-định-158-2025-NĐ-CP.docx | Điều 19.1.a. Luật-41-2024-QH15.docx |
        Điều 85.2. Đang đóng và đang hưởng trợ cấp TNLĐ tháng, chưa nghỉ việc.
        Dù chỉ có 9 tháng đóng và chết vì nguyên nhân khác, mai táng bằng
        10 × 2.530.000 = 25.300.000 đồng cho người lo mai táng.
        """
        result = calculate(SurvivorInput(
            claim="funeral", regime="compulsory", deceased_status="risk_allowance",
            death_on=date(2026, 10, 9), compulsory_months=9,
            occupational_death=False, left_work=False, organizer="chị gái"))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("funeral_grant"), 25_300_000)

    def test_r2_19_existing_two_survivor_awards(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 18.4. Luật-41-2024-QH15.docx |
        Điều 87.1,2. Bà có ba người con đã mất, tổng trợ cấp cũ 1.600.000.
        Nếu đây là hai suất tuất cũ, tổng thấp hơn 2.530.000 thì được xét
        thêm 1.265.000, thành 2.865.000 đồng. Trường thu nhập chỉ cho loại
        trợ cấp chung và tổng tiền, phải xác minh các suất cũ trước khi tính.
        """
        mother = Relative(
            person="mẹ", relation="parent", sex="female", birth=date(1940, 1, 1),
            maintenance_duty=True, salaried_and_compulsory=False, without_carer=False,
            income_kind="monthly_allowance", income_vnd=1_600_000, qualifying_deaths=3)
        result = calculate(SurvivorInput(
            claim="monthly", regime="compulsory", death_on=date(2026, 10, 9),
            deceased_status="pension", relatives=(mother,)))
        self.assertEqual(result.status, "need_input", result.values)
        self.assertNotIn("monthly_amount", {v.key for v in result.values if v.kind == "actual"})

    def test_r2_09_topup_cost_and_six_month_boundary(self):
        facts = dict(claim="monthly", deceased_status="reserved", last_insured_wage=5_000_000)
        for months, cost in ((179, 1_100_000), (174, 6_600_000)):
            r = self.claim(**facts, compulsory_months=months, shortfall_paid=True)
            self.assertEqual((r.value("topup_amount"), r.value("monthly_amount")), (cost, 1_265_000))
        self.assertEqual(self.claim(**facts, compulsory_months=173, shortfall_paid=True).status, "ineligible")
        self.assertEqual(self.claim(**facts, compulsory_months=179, shortfall_paid=False).status, "ineligible")

    def test_r2_09_topup_for_worker_receiving_injury_allowance(self):
        # TT 12 Điều 18.1 và NĐ 158 Điều 19.1.b. Các tháng đóng còn được tính dù đang hưởng trợ cấp.
        for status in ("risk_allowance", "suspended_risk_allowance"):
            with self.subTest(status=status):
                facts = dict(claim="monthly", deceased_status=status, left_work=False,
                             compulsory_months=179, risk_impairment=60, last_insured_wage=5_000_000)
                pending = self.claim(**facts)
                self.assertEqual(pending.status, "need_input", pending.reason)
                self.assertEqual(pending.value("shortfall_months"), 1)
                paid = self.claim(**facts, shortfall_paid=True)
                self.assertEqual((paid.value("topup_amount"), paid.value("monthly_amount")),
                                 (1_100_000, 1_265_000))

    def test_r2_10_official_year_and_uncertain_birth_at_age_boundary(self):
        wife = replace(self.spouse, age_months=None, birth=DateRange.year(1969), without_carer=False)
        facts = dict(claim="monthly", deceased_status="pension")
        pending = self.claim(**facts, relatives=(wife,))
        self.assertEqual((pending.status, pending.missing_slots[0].key), ("need_input", "vợ.birth"))
        official = self.claim(**facts, relatives=(replace(wife, incomplete_birth_record=True),))
        self.assertEqual(official.value("monthly_amount"), 1_265_000)

    def test_r2_11_lump_election_requires_a_statutory_relative(self):
        facts = dict(claim="lump_sum", deceased_status="pension", pension_vnd=4_000_000,
                     pension_month_index=3, wants_lump_sum=True)
        for relation, state in (("other", "out_of_scope"), ("unknown", "need_input")):
            self.assertEqual(self.claim(**facts, relatives=(Relative(person="A", relation=relation),)).status, state)

    def test_r2_15_active_and_suspended_injury_allowance(self):
        for status in ("risk_allowance", "suspended_risk_allowance"):
            r = self.claim(deceased_status=status, left_work=False, compulsory_months=1)
            self.assertEqual(r.value("funeral_grant"), 25_300_000)
            self.assertTrue(any(s.article == "19" and s.clause == "1.a" for s in r.sources))

    def test_r2_19_combine_existing_awards_with_new_entitlement(self):
        mother = replace(self.spouse, relation="parent", maintenance_duty=True, without_carer=False,
                         income_kind="monthly_allowance", income_vnd=1_600_000, qualifying_deaths=3,
                         prior_awards=2, prior_survivor_total=1_600_000)
        r = self.claim(claim="monthly", relatives=(mother,))
        self.assertEqual((r.value("additional_monthly_amount"), r.value("monthly_amount")), (1_265_000, 2_865_000))
        self.assertEqual(self.claim(claim="monthly", relatives=(replace(mother, prior_survivor_total=None),)).status,
                         "need_input")
        child = replace(self.child, qualifying_deaths=3, prior_awards=2, prior_survivor_total=2_530_000)
        r = self.claim(claim="monthly", relatives=(child,))
        self.assertEqual((r.value("additional_monthly_amount"), r.value("monthly_amount")), (0, 2_530_000))
