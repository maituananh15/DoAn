"""C2 – các mốc Điều 5, 64–66, 98–99 và 141 Luật 41."""
import unittest
from datetime import date
from decimal import Decimal

from legal_calc.dates import DateRange
from legal_calc.pension import PensionInput, calculate


class PensionTests(unittest.TestCase):
    def pension(self, **changes):
        args = dict(mode="rate", sex="female", regime="compulsory",
                    compulsory_months=240, retire_on=date(2026, 12, 1))
        return calculate(PensionInput(**(args | changes)))

    def test_X5_X6_round_only_for_amount(self):
        for sex, months, expected in (("female", 246, 56), ("male", 247, 47),
                                      ("male", 246, 46), ("male", 235, 45),
                                      ("male", 186, Decimal("40.5")), ("female", 444, 75)):
            with self.subTest(sex=sex, months=months):
                r = self.pension(sex=sex, compulsory_months=months)
                self.assertEqual(r.value("rate"), expected)
                self.assertEqual(r.values[0].kind, "conditional")

    def test_B10_actual_months_required_and_X2_negative(self):
        for months in (None, -240, True):
            self.assertEqual(self.pension(compulsory_months=months).status, "need_input")
        self.assertEqual(self.pension(compulsory_months=179).status, "ineligible")
        self.assertEqual(self.pension(compulsory_months=180).value("rate"), 45)

    def test_A1_compulsory_floor_only_for_qualified_months(self):
        args = dict(mode="amount", age_qualified=True, stopped=True, adjusted_average=3000000,
                    start_before_reform=True, floor_group_months=240)
        r = self.pension(**args)
        self.assertEqual(r.value("pension"), 2530000)
        self.assertIn("base_2026", {s.key for s in r.sources})
        self.assertEqual(self.pension(**(args | {"floor_group_months": 239})).value("pension"),
                         1650000)
        # TT 12 Điều 15.1. Nghỉ tháng 5 thì hưởng tháng 6, trước mốc đổi sàn.
        self.assertEqual(self.pension(**(args | {"retire_on": date(2026, 5, 31)})).status,
                         "no_authority")

    def test_X8_no_actual_money_if_ineligible(self):
        r = self.pension(mode="amount", age_qualified=False, stopped=True, adjusted_average=5000000)
        self.assertEqual(r.status, "ineligible")
        self.assertFalse(r.values)

    def test_A2_only_voluntary_cannot_retire_early(self):
        r = self.pension(regime="voluntary", compulsory_months=0, voluntary_months=300,
                         early=True, impairment_pct=81)
        self.assertEqual(r.status, "ineligible")
        self.assertFalse(r.values)

    def test_unknown_early_retirement_needs_confirmation(self):
        r = self.pension(mode="amount", stopped=True, age_qualified=True, early=None,
                         adjusted_average=5000000, start_before_reform=False)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "early")
        self.assertFalse(r.values)

    def test_A4_uses_retirement_year_for_early_penalty(self):
        r = self.pension(sex="male", compulsory_months=300, retire_on=date(2028, 4, 30),
                         early=True, impairment_pct=61, birth=date(1968, 4, 1))
        self.assertEqual(r.value("rate"), 51)

    def test_A4_exact_age_at_retirement_independent_of_as_of(self):
        r = self.pension(sex="male", compulsory_months=300, age_at_retirement_months=720,
                         as_of=date(2026, 12, 1), retire_on=DateRange.year(2028),
                         early=True, impairment_pct=61)
        self.assertEqual(r.value("rate"), 51)

    def test_X7_rate_belongs_to_the_named_person(self):
        r = self.pension(person="mother")
        self.assertEqual(r.values[0].person, "mother")
        self.assertEqual(r.values[0].period, date(2026, 12, 1))

    def test_age_at_normal_retirement_can_be_calculated_from_birth(self):
        args = dict(mode="amount", stopped=True, compulsory_months=180, adjusted_average=5000000)
        self.assertEqual(self.pension(**args, birth=date(1969, 12, 1)).value("pension"), 2250000)
        self.assertEqual(self.pension(**args, birth=date(1970, 3, 1)).status, "ineligible")

    def test_mixed_uses_compulsory_law_at_fifteen_compulsory_years(self):
        for bb, key in ((179, "voluntary_pension_rates"), (180, "pension_rate_f")):
            r = self.pension(regime="mixed", compulsory_months=bb, voluntary_months=12)
            self.assertIn(key, {s.key for s in r.sources})

    def test_mixed_fraction_keeps_exact_money_until_final_division(self):
        # Điều 11 NĐ 159. 360 tháng hưởng 75%, 181 tháng hưởng 46%.
        # Ở ca sau, 10 tháng có thêm 1 đồng, nên phần tăng là 4,6 / 181 đồng.
        for bb, tn, expected in ((120, 240, Decimal("3750000.25")),
                                 (10, 171, Decimal("416300004.6") / 181)):
            with self.subTest(bb=bb, tn=tn):
                r = self.pension(mode="amount", regime="mixed", compulsory_months=bb, voluntary_months=tn,
                                 stopped=True, age_qualified=True, avg_compulsory=5000001, avg_voluntary=5000000)
                self.assertEqual(r.value("pension"), expected)
                self.assertNotRegex(" ".join(step.text for step in r.steps), r",\d{6,}")

    def test_floor_flag_must_be_an_actual_confirmation(self):
        r = self.pension(mode="amount", age_qualified=True, stopped=True, adjusted_average=3000000,
                         start_before_reform="chưa biết", floor_group_months=240)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "start_before_reform")

    def test_months_in_special_occupation_go_to_rag(self):
        self.assertEqual(self.pension(early=True, special_job_months=180).status, "out_of_scope")

    def test_early_penalty_after_cap_at_six_month_boundary(self):
        args = dict(compulsory_months=440, retire_on=date(2026, 1, 31), early=True, impairment_pct=81)
        for month, rate in ((6, 75), (7, 74)):
            self.assertEqual(self.pension(**args, birth=date(1969, month, 1)).value("rate"), rate)
        self.assertEqual(self.pension(**args, birth=DateRange.year(1969)).status, "need_input")

    def test_disability_window_and_work_class(self):
        args = dict(early=True, birth=date(1977, 12, 1))
        self.assertEqual(self.pension(**args, impairment_pct=61).status, "ineligible")
        self.assertEqual(self.pension(**args, impairment_pct=81).value("rate"), 39)
        self.assertEqual(self.pension(work_class="police").status, "out_of_scope")

    def test_mixed_adjusted_average_and_real_preserved_months(self):
        r = self.pension(mode="amount", regime="mixed", compulsory_months=126,
                         withdrawn_compulsory=6, voluntary_months=60, stopped=True,
                         age_qualified=True, avg_compulsory=6000000, avg_voluntary=3000000)
        self.assertEqual(r.value("pension"), 2250000)
        self.assertEqual(self.pension(regime="mixed", voluntary_months=60,
                                     overlap_months=1).status, "need_input")

    def test_projection_keeps_two_conditional_rates(self):
        r = self.pension(mode="projection", additional_months=60, continue_paying=True)
        self.assertEqual(r.value("preserved_rate"), 55)
        self.assertEqual(r.value("projected_rate"), 65)
        self.assertTrue(all(v.kind == "projection" for v in r.values))
        self.assertEqual(self.pension(mode="projection").status, "need_input")

    def test_adjust_existing_nd162_and_pre1995_topup(self):
        args = dict(mode="adjustment", started_pension=date(1994, 1, 1), adjustment_group="a")
        for june, expected in ((3000000, 3540000), (3400000, 3800000), (4000000, 4320000)):
            self.assertEqual(self.pension(**args, june_pension=june).value("adjusted_pension"), expected)
        self.assertEqual(self.pension(**(args | {"started_pension": date(2026, 12, 1)}),
                                      june_pension=3000000).status, "ineligible")
        self.assertEqual(self.pension(**(args | {"adjustment_group": "h"}),
                                      june_pension=3000000).value("adjusted_pension"), 3240000)

    def test_conflicting_or_missing_data(self):
        self.assertEqual(self.pension(total_months=300).status, "need_input")
        self.assertEqual(self.pension(mode="amount", stopped=True, age_qualified=True,
                                     adjusted_average=-5000000).status, "need_input")
        self.assertEqual(self.pension(retire_on=date(2025, 6, 30)).status, "no_authority")

    def test_r1_05_retirement_month_and_first_pension_month(self):
        """TT 12 Điều 15.1 và NĐ 161 Điều 3.2. Cả hai bắt đầu hưởng từ tháng 7."""
        args = dict(mode="amount", stopped=True, age_qualified=True)
        reform = self.pension(**args, retire_on=date(2025, 6, 30), birth=date(1968, 10, 1),
                              as_of=date(2025, 7, 1), compulsory_months=180, adjusted_average=5_000_000)
        floor = self.pension(**args, retire_on=date(2026, 6, 30), birth=date(1969, 6, 1),
                             as_of=date(2026, 7, 1), adjusted_average=3_000_000,
                             start_before_reform=True, floor_group_months=240)
        self.assertEqual((reform.status, floor.status), ("ok", "ok"))
        self.assertEqual((reform.value("pension"), floor.value("pension")), (2_250_000, 2_530_000))
        self.assertEqual(floor.values[-1].period, date(2026, 7, 1))
        rate = self.pension(retire_on=None, as_of=date(2025, 6, 30), started_pension=date(2025, 7, 1))
        self.assertEqual(rate.value("rate"), 55)
        self.assertEqual(self.pension(mode="amount", start_basis="buyback", stopped=True,
                                     age_qualified=True).missing_slots[0].key, "started_pension")

    def test_r1_06_one_historical_special_job_month(self):
        r = self.pension(special_job_months=1, early=False, work_class="normal")
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.value("rate"), 55)

    def test_r1_07_zero_weight_after_withdrawal(self):
        r = self.pension(mode="amount", regime="mixed", stopped=True, age_qualified=True,
                         compulsory_months=180, voluntary_months=12, withdrawn_voluntary=12,
                         avg_compulsory=5_000_000)
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.value("pension"), 2_250_000)

    def test_r1_08_conflicting_single_scheme_averages(self):
        r = self.pension(mode="amount", stopped=True, age_qualified=True, compulsory_months=180,
                         adjusted_average=3_000_000, avg_compulsory=8_000_000)
        self.assertEqual(r.status, "need_input")
        self.assertNotIn("pension", {v.key for v in r.values})

    def test_r1_10_original_loss_of_capacity_allowance_before_1995(self):
        """NĐ 162 Điều 1.2 kể cả người tiếp tục hưởng theo QĐ 91/613."""
        args = dict(mode="adjustment", started_pension=date(2010, 10, 1),
                    adjustment_group="c", june_pension=3_000_000)
        self.assertEqual(self.pension(**args).status, "need_input")
        for qualified, amount in ((True, 3_540_000), (False, 3_240_000)):
            self.assertEqual(self.pension(**args, continued_pre1995=qualified)
                             .value("adjusted_pension"), amount)
