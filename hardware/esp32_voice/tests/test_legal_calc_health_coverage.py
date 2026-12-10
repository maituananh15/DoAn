"""C7 – Điều 12, 22 VBHN 40 và Điều 17–19 NĐ 188."""
import unittest
from datetime import date
from decimal import Decimal

from legal_calc.dates import DateRange
from legal_calc.health_coverage import HealthCoverageInput, calculate


class HealthCoverageTests(unittest.TestCase):
    def visit(self, **changes):
        values = dict(visit_on=date(2026, 7, 1), groups=("4.b",), active_card=True,
                      route="registered", tier="basic", old_tier="provincial", inpatient=False,
                      special_route="none", primary_facility=False, continuous_5y=False,
                      eligible_cost=1_000_000, mode="amount")
        return calculate(HealthCoverageInput(**(values | changes)))

    def test_A7_highest_rate_for_same_patient(self):
        for groups in (("3.k", "3.e"), ("3.e", "3.k"), ("3.r",)):
            self.assertEqual(self.visit(groups=groups).value("fund_payment"), 1_000_000)

    def test_A8_primary_including_outpatient_regional_clinic(self):
        self.assertEqual(self.visit(tier="primary").value("effective_rate"), 100)
        self.assertEqual(self.visit(primary_facility=True).value("fund_payment"), 1_000_000)

    def test_A9_old_province_and_effective_date(self):
        self.assertEqual(self.visit(route="self", tier="deep").value("fund_payment"), 400_000)
        before = self.visit(route="self", tier="deep", visit_on=date(2026, 6, 30))
        self.assertEqual(before.status, "no_authority")
        self.assertEqual(self.visit(route="self", tier="deep", visit_on=DateRange.year(2026)).status,
                         "need_input")
        self.assertEqual(self.visit(route="self", tier="deep", old_tier=None).status, "need_input")

    def test_A10_emergency_keeps_group_rate(self):
        r = self.visit(route="emergency", tier="deep")
        self.assertEqual((r.value("route_rate"), r.value("fund_payment")), (100, 800_000))
        pay_step = next(s for s in r.steps if s.result == 800_000)
        self.assertIn("health_emergency", pay_step.param_keys)
        self.assertIn("health_group_lower", pay_step.param_keys)

    def test_article_22_3_requires_a_basic_facility_at_temporary_residence(self):
        self.assertEqual(self.visit(route="temporary_residence").value("fund_payment"), 800_000)
        for tier, slot in ((None, "tier"), ("deep", "route")):
            with self.subTest(tier=tier):
                result = self.visit(route="temporary_residence", tier=tier)
                self.assertEqual(result.status, "need_input")
                self.assertEqual(result.missing_slots[0].key, slot)
                self.assertNotIn("fund_payment", {v.key for v in result.values})

    def test_A11_A12_B5_payer_procedures_and_inactive_card(self):
        for mode in ("payer", "card_procedure"):
            self.assertEqual(self.visit(mode=mode).status, "out_of_scope")
        inactive = self.visit(active_card=False)
        self.assertEqual(inactive.status, "ineligible")
        self.assertFalse(inactive.values)
        self.assertTrue(any(s.article == "16" and s.paragraph == "4" for s in inactive.sources))
        self.assertEqual(self.visit(active_card=None).status, "need_input")

    def test_B1_B2_B15_groups_belong_to_the_patient(self):
        mother = self.visit(person="mother")
        self.assertEqual(mother.value("fund_payment"), 800_000)
        self.assertTrue(all(v.person == "mother" for v in mother.values))
        self.assertEqual(self.visit(person="child", groups=("3.h",)).value("fund_payment"), 1_000_000)
        self.assertEqual(self.visit(person="grandmother", groups=("2.a",)).value("fund_payment"),
                         950_000)

    def test_low_cost_strict_boundary_and_amount_scope(self):
        for cost, expected in ((379_499, 379_499), (379_500, 303_600)):
            self.assertEqual(self.visit(eligible_cost=cost).value("fund_payment"), expected)
        self.assertEqual(self.visit(eligible_cost=None).status, "need_input")

    def test_self_referral_multiplies_low_cost_only_once(self):
        r = self.visit(route="self", tier="deep", eligible_cost=200_000)
        self.assertEqual(r.value("fund_payment"), 100_000)
        self.assertEqual(self.visit(route="self", groups=("3.k",)).value("effective_rate"),
                         Decimal("47.5"))

    def test_five_years_strict_threshold_and_confirmed_accumulation(self):
        self.assertEqual(self.visit(continuous_5y=True, copay_above_threshold=True)
                         .value("fund_payment"), 1_000_000)
        self.assertEqual(self.visit(continuous_5y=True, copay_ytd=16_000_000).status, "need_input")
        for paid, expected in ((15_180_000, 800_000), (15_180_001, 1_000_000)):
            self.assertEqual(self.visit(visit_on=date(2027, 1, 15), continuous_5y=True,
                                        copay_ytd=paid).value("fund_payment"), expected)
        r = self.visit(route="self", tier="deep", old_tier="central", inpatient=True,
                       continuous_5y=True, copay_above_threshold=True)
        self.assertEqual(r.value("fund_payment"), 320_000)

    def test_low_scoring_or_temporary_basic_and_district(self):
        for change in (dict(rating=49), dict(temporary_basic=True)):
            self.assertEqual(self.visit(route="self", old_tier="other", **change)
                             .value("effective_rate"), 80)
        self.assertEqual(self.visit(route="self", old_tier="other", rating=50)
                         .value("effective_rate"), 40)
        self.assertEqual(self.visit(route="self", old_tier="district", tier="deep")
                         .value("effective_rate"), 80)

    def test_article_22_special_routes_and_inpatient(self):
        for change in (dict(tier="basic", inpatient=True),
                       dict(tier="deep", inpatient=True, old_tier="provincial"),
                       dict(tier="deep", special_route="listed_illness"),
                       dict(tier="deep", inpatient=True, special_route="protected_inpatient")):
            self.assertEqual(self.visit(route="self", **change).value("effective_rate"), 80)

    def test_2026_special_groups_and_incomplete_group(self):
        for group in ("4.a", "3.t"):
            self.assertIn("health_special_2026", self.visit(groups=(group,), age_years=76).missing_params)
        self.assertEqual(self.visit(groups=("3.t",), age_years=None).status, "need_input")
        self.assertEqual(self.visit(groups=("unknown",)).status, "need_input")
        self.assertEqual(self.visit(groups=("3.a",)).status, "out_of_scope")

    def test_exemption_without_irrelevant_facts_or_wrong_group_source(self):
        r = self.visit(eligible_cost=200_000, continuous_5y=None)
        self.assertEqual(r.value("fund_payment"), 200_000)
        self.assertNotIn("health_group_full", {s.key for s in r.sources})
        self.assertTrue(any(step.result == 100 for step in r.steps))
        r = self.visit(continuous_5y=None, copay_above_threshold=False)
        self.assertEqual(r.value("effective_rate"), 80)

    def test_certified_low_cost_before_salary_change_and_poor_group_override(self):
        before = self.visit(visit_on=date(2026, 6, 30), low_cost=True)
        self.assertEqual(before.value("effective_rate"), 100)
        r = self.visit(groups=("4.a",), tier="primary", eligible_cost=None, mode="rate")
        self.assertEqual(r.value("effective_rate"), 100)

    def test_equivalent_provincial_basic_is_not_former_provincial_deep(self):
        facts = dict(route="self", old_tier="provincial_equivalent", rating=49)
        self.assertEqual(self.visit(**facts).value("effective_rate"), 40)
        self.assertEqual(self.visit(**facts, tier="deep", inpatient=True).value("effective_rate"), 32)

    def test_r1_21_health_existing_groups_from_january_2025(self):
        """Luật 51 Điều 3.3.a, VBHN 40 Điều 22.1 và TT 30/2019 Điều 2."""
        for day in (date(2025, 7, 1), date(2025, 1, 1), date(2025, 6, 30)):
            for code, expected in (("3.h", 100), ("4.a", 95), ("4.b", 80)):
                with self.subTest(day=day, group=code):
                    r = self.visit(visit_on=day, mode="group", groups=(code,))
                    self.assertEqual((r.status, [v.amount for v in r.values]), ("ok", [expected]))
        jan = date(2025, 1, 1)
        self.assertEqual(self.visit(visit_on=jan, mode="group", groups=("3.t",)).status, "no_authority")
        self.assertEqual(self.visit(visit_on=jan, mode="group", groups=("4.a", "3.t")).value("group_rate"), 95)
        self.assertEqual(self.visit(visit_on=date(2024, 12, 31), treatment_end=jan,
                                    mode="group", groups=("4.b",)).value("group_rate"), 80)
        self.assertEqual(self.visit(visit_on=date(2025, 6, 30), treatment_end=date(2025, 7, 1),
                                    mode="group", groups=("3.t",)).value("group_rate"), 80)
