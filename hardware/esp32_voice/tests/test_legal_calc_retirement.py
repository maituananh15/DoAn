"""C1 – tuổi trong năm và thời điểm cuối tháng đủ tuổi."""
import unittest
from datetime import date

from legal_calc.dates import DateRange
from legal_calc.retirement_age import RetirementInput, calculate


class RetirementTests(unittest.TestCase):
    def run_case(self, **changes):
        args = dict(as_of=date(2026, 12, 1), sex="female")
        return calculate(RetirementInput(**(args | changes)))

    def test_schedule_both_sexes_nd135_article_4(self):
        r = self.run_case(sex="both")
        self.assertEqual(r.value("female_age_months"), 57 * 12)
        self.assertEqual(r.value("male_age_months"), 61 * 12 + 6)
        self.assertTrue(r.sources and r.steps)

    def test_schedule_cap_and_first_effective_year(self):
        for year, age in ((2021, 55 * 12 + 4), (2035, 720), (2050, 720)):
            with self.subTest(year=year):
                self.assertEqual(self.run_case(as_of=DateRange.year(year)).value("age_months"), age)
        self.assertEqual(self.run_case(as_of=date(2020, 12, 31)).status, "no_authority")

    def test_appendix_i_late_birth_crosses_schedule_step(self):
        r = self.run_case(mode="retirement_month", sex="male", birth=date(1961, 12, 22))
        self.assertEqual(r.value("retirement_on"), date(2022, 6, 30))
        self.assertEqual(r.value("age_months"), 60 * 12 + 6)

    def test_A3_B13_voluntary_transition_uses_entry_as_entry(self):
        args = dict(voluntary_start=date(2005, 2, 1), voluntary_months=240, elect_normal=False)
        self.assertEqual(self.run_case(**args).value("age_months"), 55 * 12)
        self.assertEqual(self.run_case(**(args | {"elect_normal": True})).value("age_months"), 57 * 12)
        self.assertEqual(self.run_case(**(args | {"elect_normal": None})).status, "need_input")

    def test_official_record_and_unstated_birth_month(self):
        args = dict(mode="retirement_month", birth=DateRange.year(1969))
        r = self.run_case(**args)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(self.run_case(**args, official_incomplete="chưa biết").status, "need_input")
        r = self.run_case(**args, official_incomplete=True)
        # Sinh tháng 1/1969, đủ 56 tuổi 8 tháng ngay trong năm 2025.
        self.assertEqual(r.value("retirement_on"), date(2025, 9, 30))

    def test_asks_for_required_slots(self):
        r = self.run_case(sex=None)
        self.assertTrue(r.needs_input and r.missing_slots[0].question.endswith("?"))

    def test_official_year_only_uses_nd135_before_luat41(self):
        r = self.run_case(as_of=date(2023, 12, 1), mode="retirement_month", sex="male",
                          birth=DateRange.year(1961), official_incomplete=True)
        self.assertEqual(r.value("retirement_on"), date(2021, 4, 30))
        self.assertTrue(any(s.article == "3" and s.clause == "3" for s in r.sources))

    def test_birth_outside_supported_calendar_asks_again(self):
        r = self.run_case(mode="retirement_month", birth=date.max)
        self.assertEqual(r.status, "need_input")

    def test_special_occupation_is_outside(self):
        for group in ("military", "police", "cipher", "special_job"):
            self.assertEqual(self.run_case(work_class=group).status, "out_of_scope")
