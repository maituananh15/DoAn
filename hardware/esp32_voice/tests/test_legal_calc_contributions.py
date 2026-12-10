"""C5 – từng quỹ có căn cứ, chủ thể và trần riêng."""
import unittest
from datetime import date
from decimal import Decimal

from legal_calc.contributions import ContributionInput, calculate

ALL = ("social", "health", "unemployment", "risk")


class ContributionTests(unittest.TestCase):
    def premium(self, **changes):
        args = dict(kind="payroll", period=date(2026, 12, 1), party="employee",
                    covered_funds=ALL, insured_wage=5000000, region="I")
        return calculate(ContributionInput(**(args | changes)))

    def test_standard_employee_nd188_nd374_luat41(self):
        r = self.premium()
        self.assertEqual(r.value("employee_total"), 525000)
        self.assertEqual(r.value("employee_rate"), Decimal("10.5"))
        self.assertTrue(r.sources and all(s.quote for s in r.sources))

    def test_A21_reduced_risk_requires_approval(self):
        args = dict(party="employer", disability_hire_relief=False)
        self.assertEqual(self.premium(**args, risk_approval=True).value("employer_total"), 1065000)
        self.assertEqual(self.premium(**args, risk_approval=False).value("employer_total"), 1075000)
        self.assertEqual(self.premium(**args).status, "need_input")

    def test_distinct_caps_no_composite_percentage(self):
        r = self.premium(insured_wage=120000000, region="IV")
        self.assertEqual(r.value("employee_social"), 4048000)
        self.assertEqual(r.value("employee_health"), 759000)
        self.assertEqual(r.value("employee_unemployment"), 740000)
        self.assertNotIn("employee_rate", {v.key for v in r.values})

    def test_A22_june_no_assumed_reference_but_ui_independent(self):
        june = date(2026, 6, 30)
        r = self.premium(period=june, insured_wage=60000000)
        self.assertEqual(r.status, "no_authority")
        self.assertIn("base_before_july", r.missing_params)
        self.assertEqual(self.premium(period=june, covered_funds=("unemployment",))
                         .value("employee_unemployment"), 50000)
        self.assertEqual(self.premium(period=date(2026, 7, 1)).status, "ok")

    def test_unemployment_separate_declared_base_and_region(self):
        r = self.premium(unemployment_wage=3000000)
        self.assertEqual(r.value("employee_unemployment"), 30000)
        self.assertNotIn("employee_rate", {v.key for v in r.values})
        self.assertEqual(self.premium(region=None).value("employee_unemployment"), 50000)
        self.assertEqual(self.premium(region=None, insured_wage=100000000).status, "need_input")

    def test_disability_hire_registration_and_twelve_month_limit(self):
        args = dict(party="employer", covered_funds=("unemployment",), disability_hire_relief=True)
        self.assertEqual(self.premium(**args, hire_month_number=12).value("employer_total"), 0)
        self.assertEqual(self.premium(**args, hire_month_number=13).value("employer_total"), 50000)

    def test_social_fund_breakdown_and_X11_spoken_decimal(self):
        r = self.premium(party="employer", covered_funds=("social",))
        self.assertEqual(r.value("employer_sickness"), 150000)
        self.assertEqual(r.value("employer_pension"), 700000)
        r = self.premium(mode="rate", covered_funds=("health",))
        self.assertIn("1,5 phần trăm", r.steps[0].text)

    def test_employee_only_occupational_risk_has_explanation(self):
        r = self.premium(covered_funds=("risk",), mode="rate")
        self.assertEqual(r.status, "ineligible")
        self.assertTrue(r.reason and r.sources)

    def test_prepaid_household_uses_original_payment_month(self):
        # Một kỳ nộp trước hợp lệ theo Điều 7.8 NĐ 188.
        r = self.premium(kind="household", household_rank=1, months=3,
                         paid_on=date(2026, 6, 1), period=date(2026, 7, 1))
        self.assertEqual(r.status, "no_authority")
        self.assertIn("base_before_july", r.missing_params)
        self.assertTrue(any(s.article == "8" for s in r.sources))

    def test_household_unpaid_two_months_hits_june_gap(self):
        r = self.premium(kind="household", household_rank=1, months=2, period=date(2026, 6, 1))
        self.assertEqual(r.status, "no_authority")
        self.assertIn("base_before_july", r.missing_params)
        self.assertFalse(r.values)

    def test_unknown_payroll_month_across_july_asks_for_month(self):
        from legal_calc.dates import DateRange

        r = self.premium(period=DateRange.year(2026), covered_funds=("social",))
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "period")

    def test_historical_ui_does_not_borrow_wage_from_new_decree(self):
        r = self.premium(covered_funds=("unemployment",), period=date(2025, 12, 1))
        self.assertEqual(r.status, "no_authority")
        self.assertIn("min_wage_2025", r.missing_params)

    def test_individual_ui_query_with_final_social_base(self):
        r = self.premium(covered_funds=("unemployment",), wage_kind="final", insured_wage=50600000)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "unemployment_wage")

    def test_declared_base_below_floor_and_X1_negative(self):
        self.assertEqual(self.premium(insured_wage=2000000).status, "need_input")
        self.assertEqual(self.premium(insured_wage=-5000000).status, "need_input")
        self.assertEqual(self.premium(work_class="special_job").status, "out_of_scope")

    def test_known_wage_before_limits_uses_social_floor_but_not_ui_floor(self):
        r = self.premium(insured_wage=2000000, wage_kind="before_limits", person="wife")
        self.assertEqual(r.value("employee_social"), 202400)
        self.assertEqual(r.value("employee_unemployment"), 20000)
        self.assertTrue(all(v.person == "wife" and v.party == "employee" for v in r.values))

    def test_non_salaried_manager_and_commune(self):
        args = dict(covered_funds=("social",))
        self.assertEqual(self.premium(**args, kind="manager").value("employee_total"), 1250000)
        self.assertEqual(self.premium(**args, kind="commune").value("employee_total"), 400000)

    def test_voluntary_rate_and_block_missing_poverty_or_local_policy(self):
        r = self.premium(kind="voluntary", mode="rate")
        self.assertEqual(r.value("voluntary_rate"), 22)
        r = self.premium(kind="voluntary", chosen_income=5000000, support_classes=("other",),
                         used_support_months=0, province="Hà Nội")
        self.assertEqual(r.status, "no_authority")
        self.assertIn("rural_poverty_2026", r.missing_params)
        self.assertIn("local_voluntary_extra", r.missing_params)
        self.assertEqual(r.value("voluntary_rate"), 22)
        self.assertEqual(r.value("support_rate"), 20)

    def test_voluntary_highest_support_and_limit_nd159_article_5(self):
        args = dict(kind="voluntary", mode="rate", support_classes=("other", "poor"))
        self.assertEqual(self.premium(**args, used_support_months=119).value("support_rate"), 50)
        self.assertEqual(self.premium(**args, used_support_months=120).value("support_rate"), 0)

    def test_household_factors_same_fiscal_year(self):
        args = dict(kind="household", months=2, joint_fiscal_year=True, period=date(2026, 10, 1))
        for rank, total in ((1, 227700), (2, 159390), (3, 136620), (4, 113850), (6, 91080)):
            self.assertEqual(self.premium(**args, household_rank=rank).value("household_premium"), total)
        self.assertEqual(self.premium(**(args | {"joint_fiscal_year": False}), household_rank=3)
                         .value("household_premium"), 227700)
        self.assertEqual(self.premium(kind="household", months=1, household_rank=0).status,
                         "need_input")

    def test_r1_19_independent_funds_in_june(self):
        args = dict(period=date(2026, 6, 30), region="IV", insured_wage=5_000_000)
        for funds in (("social", "unemployment"), ("unemployment", "social")):
            r = self.premium(**args, covered_funds=funds)
            self.assertEqual(r.status, "no_authority")
            self.assertIn("base_before_july", r.missing_params)
            self.assertIn("employee_unemployment", {v.key for v in r.values})
            self.assertEqual(r.value("employee_unemployment"), 50_000)
            self.assertNotIn("employee_total", {v.key for v in r.values})

    def test_r1_20_household_single_payment_period(self):
        day = date(2026, 10, 1)
        r = self.premium(kind="household", household_rank=1, period=day, paid_on=day, months=13)
        self.assertEqual(r.status, "need_input")
        for months in (3, 6, 12):
            self.assertEqual(self.premium(kind="household", household_rank=1, period=day,
                                          paid_on=day, months=months).value("household_premium"),
                             months * 113_850)

    def test_r1_23_voluntary_income_outside_known_limits(self):
        args = dict(kind="voluntary", mode="gross", period=date(2026, 12, 10))
        self.assertIn("rural_poverty_2026", self.premium(**args, chosen_income=5_000_000).missing_params)
        for income in (-1, 0, 50_600_001):
            r = self.premium(**args, chosen_income=income)
            self.assertEqual(r.status, "need_input")
            self.assertEqual(r.missing_slots[0].key, "chosen_income")
