"""C8 – ngày làm việc và tiền theo Điều 42–45 Luật 41."""
import unittest
from datetime import date
from decimal import Decimal

from legal_calc.dates import DateRange

from legal_calc.sickness import SicknessInput, calculate


class SicknessTests(unittest.TestCase):
    def sick(self, **changes):
        facts = dict(leave_on=date(2026, 11, 2), kind="self", participant_group="employee",
                     eligible_event=True, overlapping=False, compulsory_months=179,
                     conditions="normal", year_days_used=0, salary_basis=8_000_000,
                     approved_work_days=4, mode="amount")
        return calculate(SicknessInput(**(facts | changes)))

    def test_normal_four_days_article_45(self):
        r = self.sick()
        self.assertEqual((r.value("annual_limit"), r.value("paid_days"), r.value("amount")),
                         (30, 4, 1_000_000))
        self.assertTrue(r.sources and r.steps)

    def test_A13_child_limit_is_per_child_and_parent(self):
        r = self.sick(kind="child", child_age_months=24, year_days_used=17)
        self.assertEqual((r.value("annual_limit"), r.value("paid_days"), r.value("amount")),
                         (20, 3, 750_000))
        for age, limit in ((35, 20), (36, 15), (83, 15)):
            self.assertEqual(self.sick(kind="child", child_age_months=age).value("annual_limit"), limit)
        self.assertEqual(self.sick(kind="child", child_age_months=84).status, "ineligible")

    def test_A14_officers_are_outside_this_release(self):
        for change in (dict(work_class="military"), dict(participant_group="officer")):
            r = self.sick(**change)
            self.assertEqual(r.status, "out_of_scope")
            self.assertFalse(r.values)

    def test_A15_long_illness_uses_compulsory_months_only(self):
        for months, used, rate in ((179, 30, 50), (180, 40, 55), (359, 40, 55), (360, 60, 65)):
            r = self.sick(kind="long", compulsory_months=months, year_days_used=used,
                          listed_long_illness=True, voluntary_months=360)
            self.assertEqual(r.value("rate"), rate)
        self.assertEqual(self.sick(kind="long", listed_long_illness=True, year_days_used=29)
                         .status, "ineligible")

    def test_list_or_other_leave_must_be_confirmed(self):
        self.assertEqual(self.sick(kind="long", year_days_used=30).status, "need_input")
        for change in (dict(overlapping=True, overlap_days=4), dict(eligible_event=False),
                       dict(participant_group="voluntary")):
            self.assertEqual(self.sick(**change).status, "ineligible")
        self.assertEqual(self.sick(overlapping=None).status, "need_input")

    def test_half_day_rounds_each_actual_day_before_adding(self):
        r = self.sick(approved_work_days=None, workday_fractions=(Decimal(".25"), Decimal(".5")))
        self.assertEqual((r.value("paid_days"), r.value("amount")), (Decimal("1.5"), 375_000))
        self.assertEqual(self.sick(approved_work_days=Decimal("1.5")).value("paid_days"), 2)

    def test_hardship_condition_and_limits(self):
        for months, limit in ((179, 40), (180, 50), (360, 70)):
            self.assertEqual(self.sick(mode="limit", conditions="hardship_area",
                                       compulsory_months=months, approved_work_days=None,
                                       salary_basis=None).value("annual_limit"), limit)

    def test_missing_salary_and_authority_and_exhaustion(self):
        self.assertEqual(self.sick(salary_basis=None).status, "need_input")
        self.assertEqual(self.sick(leave_on=date(2025, 6, 30)).status, "no_authority")
        self.assertEqual(self.sick(year_days_used=30, listed_long_illness=False).status, "ineligible")

    def test_TT12_split_annual_counters_and_X2_negative_months(self):
        r = self.sick(leave_on=DateRange(date(2026, 12, 31), date(2027, 1, 3)))
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "leave_on")
        self.assertEqual(self.sick(compulsory_months=-1).status, "need_input")

    def test_long_treatment_crossing_the_ordinary_limit(self):
        r = self.sick(year_days_used=28, listed_long_illness=True, salary_basis=9_600_000)
        self.assertEqual((r.value("ordinary_days"), r.value("long_days")), (2, 2))
        self.assertEqual(r.value("amount"), 1_000_000)

    def test_unknown_long_treatment_at_or_across_limit_needs_confirmation(self):
        for used in (28, 30):
            with self.subTest(used=used):
                result = self.sick(year_days_used=used)
                self.assertEqual(result.status, "need_input")
                self.assertEqual(result.missing_slots[0].key, "listed_long_illness")
                self.assertTrue(any(s.article == "43" and s.paragraph == "2" for s in result.sources))
                self.assertNotIn("amount", {v.key for v in result.values})

    def test_ordinary_limit_clips_only_when_continued_treatment_is_excluded(self):
        result = self.sick(year_days_used=28, listed_long_illness=False)
        self.assertEqual((result.value("paid_days"), result.value("amount")), (2, 500_000))
        self.assertTrue(any(s.article == "43" and s.paragraph == "2" for s in result.sources))
        self.assertEqual(self.sick(year_days_used=26).value("paid_days"), 4)

    def test_rate_for_a_split_spell_without_salary(self):
        result = self.sick(mode="rate", year_days_used=28, listed_long_illness=True, salary_basis=None)
        self.assertEqual((result.value("ordinary_days"), result.value("rate")), (2, 75))
        self.assertEqual((result.value("long_days"), result.value("long_rate")), (2, 50))
        self.assertNotIn("amount", {v.key for v in result.values})

    def test_r2_05_exclude_overlap_before_rounding_each_day(self):
        days = dict(overlapping=True, salary_basis=4_800_000, approved_work_days=5)
        self.assertEqual(self.sick(**days, overlap_days=2).value("amount"), 450_000)
        self.assertEqual(self.sick(**days, overlap_days=5).status, "ineligible")
        self.assertEqual(self.sick(**days, overlap_days=6).status, "need_input")
        part = self.sick(overlapping=True, approved_work_days=None, workday_fractions=(1, Decimal(".5")),
                         overlap_fractions=(Decimal(".75"), Decimal(".5")), salary_basis=4_800_000)
        self.assertEqual((part.value("paid_days"), part.value("amount")), (Decimal(".5"), 75_000))
        self.assertEqual(self.sick(overlap_days=False).status, "need_input")

    def test_r2_17_only_count_days_subject_to_the_2025_limit(self):
        facts = dict(leave_on=date(2025, 9, 8), year_days_used=30, salary_basis=4_800_000,
                     approved_work_days=1, listed_long_illness=True)
        for excluded, amount in ((30, 150_000), (0, 100_000)):
            self.assertEqual(self.sick(**facts, transition_long_days=excluded).value("amount"), amount)
        self.assertEqual(self.sick(**facts, transition_long_days=31).status, "need_input")

    def test_r2_05_partial_sickness_overlap(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 4 khoản 4, Điều 6 khoản 1.b.
        Năm ngày có phần trùng phép, số ngày trùng chưa khai. Phải hỏi để tách.
        Nếu trùng hai ngày thì 3 × 4.800.000 × 75% / 24 = 450.000.
        """
        result = calculate(SicknessInput(
            leave_on=date(2026, 11, 2), kind="self", mode="amount",
            participant_group="employee", eligible_event=True, overlapping=True,
            conditions="normal", compulsory_months=60, year_days_used=0,
            approved_work_days=5, salary_basis=4_800_000))
        self.assertEqual(result.status, "need_input", result.reason)

    def test_r2_17_sickness_days_in_transition_year(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 4.1. Luật-41-2024-QH15.docx |
        Điều 43.1.a, 45.2, 45.3.c, 45.5. Đợt đang xét bắt đầu tháng 9/2025.
        Đã hưởng 30 ngày. Nếu cả 30 thuộc đợt bệnh dài ngày trước 1/7 thì không
        trừ vào hạn thường: 4.800.000 × 75% / 24 = 150.000 đồng. Nếu cả 30
        phải trừ thì cùng ngày điều trị tiếp chỉ hưởng 50%, tức 100.000 đồng.
        """
        result = calculate(SicknessInput(
            leave_on=date(2025, 9, 8), kind="self", mode="amount",
            participant_group="employee", eligible_event=True, overlapping=False,
            conditions="normal", compulsory_months=60, year_days_used=30,
            listed_long_illness=True, approved_work_days=1, salary_basis=4_800_000))
        self.assertEqual(result.status, "need_input", result.values)
        self.assertNotIn("amount", {v.key for v in result.values})
