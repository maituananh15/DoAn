"""C11 – Điều 85–89 Luật 41, Điều 18 Thông tư 12."""
import unittest
from dataclasses import replace
from datetime import date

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
