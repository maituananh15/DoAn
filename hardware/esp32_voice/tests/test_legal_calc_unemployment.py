"""C6 – Điều 38, 39, 55 Luật Việc làm 74/2025."""
import unittest
from datetime import date

from legal_calc.dates import DateRange
from legal_calc.unemployment import UnemploymentInput, calculate


class UnemploymentTests(unittest.TestCase):
    def claim(self, **changes):
        values = dict(mode="amount", end_on=date(2026, 8, 31), contract_kind="regular",
                      lawful_end=True, pension_eligible=False, insured_at_end=True,
                      recent_window_paid=12, unapplied_months=48, filing_on=date(2026, 9, 1),
                      exclusion_in_wait=False, avg_last_six=10_000_000, last_region="IV",
                      last_contrib_month=DateRange.month(2026, 8))
        return calculate(UnemploymentInput(**(values | changes)))

    def test_article_39_normal_amount_and_cap_at_last_month(self):
        self.assertEqual(self.claim().value("monthly_amount"), 6_000_000)
        capped = self.claim(avg_last_six=40_000_000)
        self.assertEqual(capped.value("monthly_amount"), 18_500_000)
        self.assertEqual(capped.value("monthly_cap"), 18_500_000)
        cap_step = next(s for s in capped.steps if s.value_key == "monthly_cap")
        self.assertEqual(cap_step.result, capped.value("monthly_cap"))
        self.assertIn("unemployment_amount", cap_step.param_keys)
        self.assertTrue(capped.steps and capped.sources)

    def test_six_actually_paid_months(self):
        r = self.claim(avg_last_six=None, paid_wages=(5_000_000,) * 5 + (11_000_000,))
        self.assertEqual(r.value("monthly_amount"), 3_600_000)
        self.assertEqual(self.claim(avg_last_six=None, paid_wages=(10,) * 5).status, "need_input")

    def test_full_wage_history_uses_the_latest_paid_months(self):
        wages = (3_000_000, 4_000_000, 5_000_000, 6_000_000, 7_000_000, 8_000_000, 9_000_000)
        result = self.claim(avg_last_six=None, paid_wages=wages)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.value("monthly_amount"), 3_900_000)

    def test_A24_never_pay_with_eleven_months(self):
        for key in ("recent_window_paid", "unapplied_months"):
            r = self.claim(**{key: 11}, avg_last_six=None)
            self.assertEqual(r.status, "ineligible")
            self.assertFalse(any(v.key == "monthly_amount" for v in r.values))

    def test_article_39_month_boundaries(self):
        for paid, expected in ((12, 3), (36, 3), (47, 3), (48, 4), (144, 12), (300, 12)):
            with self.subTest(paid=paid):
                self.assertEqual(self.claim(mode="duration", unapplied_months=paid).value("months"),
                                 expected)

    def test_short_contract_window_and_missing_facts(self):
        self.assertEqual(self.claim(mode="eligibility", contract_kind="short",
                                    recent_window_paid=30).value("window_months"), 36)
        for change in (dict(recent_window_paid=25), dict(recent_window_paid=None),
                       dict(insured_at_end=None), dict(exclusion_in_wait=None)):
            self.assertEqual(self.claim(**change).status, "need_input")

    def test_disqualifying_facts_and_special_occupation(self):
        for change in (dict(lawful_end=False), dict(pension_eligible=True),
                       dict(insured_at_end=False), dict(exclusion_in_wait=True)):
            self.assertEqual(self.claim(**change).status, "ineligible")
        self.assertEqual(self.claim(work_class="police").status, "out_of_scope")

    def test_X4_calendar_months_and_invalid_civil_date(self):
        r = calculate(UnemploymentInput(mode="deadline", end_on=date(2026, 8, 31)))
        self.assertEqual(r.value("nominal_deadline"), date(2026, 11, 30))
        self.assertEqual(calculate(UnemploymentInput(mode="deadline", end_on="31/2")).status,
                         "need_input")

    def test_official_deadline_and_workday_start(self):
        r = self.claim(mode="eligibility", filing_on=date(2026, 12, 1))
        self.assertEqual(r.status, "need_input")
        self.assertEqual(self.claim(filing_on=date(2026, 12, 1), filing_timely=False).status,
                         "ineligible")
        self.assertEqual(self.claim(mode="eligibility").value("start_workday"), 11)

    def test_transition_and_gap_in_prior_regional_wage(self):
        facts = dict(end_on=date(2025, 12, 25), filing_on=date(2025, 12, 26),
                     last_contrib_month=date(2025, 12, 1))
        self.assertEqual(self.claim(**facts).status, "need_input")
        self.assertEqual(self.claim(**facts, pending_at_transition=False).status, "no_authority")
        self.assertIn("min_wage_2025", self.claim(**facts, pending_at_transition=True).missing_params)
        self.assertEqual(self.claim(**facts, pending_at_transition=True, mode="duration").status,
                         "ok")

    def test_impossible_input_and_negative_wage_X1(self):
        for change in (dict(avg_last_six=-1), dict(last_contrib_month=date(2026, 10, 1)),
                       dict(filing_on=date(2026, 8, 1))):
            self.assertEqual(self.claim(**change).status, "need_input")

    def test_old_end_needs_filing_to_select_transition(self):
        r = self.claim(mode="duration", end_on=date(2025, 12, 29), filing_on=None)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "filing_on")
        self.assertEqual(self.claim(mode="duration", end_on=date(2025, 12, 29),
                                    filing_on=date(2026, 1, 5)).value("months"), 4)

    def test_eleventh_workday_uses_complete_calendar_from_day_after_filing(self):
        calendar = (False, False) + (True,) * 5 + (False, False) + (True,) * 6
        r = self.claim(mode="eligibility", workday_calendar=calendar)
        self.assertEqual(r.value("start_on"), date(2026, 9, 16))
        partial = self.claim(mode="eligibility", workday_calendar=calendar[:-1])
        self.assertEqual(partial.value("start_workday"), 11)
        self.assertNotIn("start_on", {v.key for v in partial.values})

    def test_workday_count_and_statutory_start_cite_their_rules(self):
        full = (True,) * 4 + (False,) * 2 + (True,) * 5 + (False,) * 2 + (True,) * 2
        for calendar in (None, full[:-1], full):
            with self.subTest(calendar=calendar):
                result = self.claim(mode="eligibility", filing_on=date(2026, 9, 7),
                                    workday_calendar=calendar)
                self.assertEqual(result.value("start_workday"), 11)
                sources = {(s.article, s.clause) for s in result.sources
                           if s.key == "unemployment_start"}
                self.assertIn(("39", "3"), sources)
                if calendar == full:
                    self.assertEqual(result.value("start_on"), date(2026, 9, 22))
                    self.assertIn(("45", "3"), sources)

    def test_decree_374_article_14_confirmation_of_insolvent_employer(self):
        r = self.claim(mode="deadline", employer_unable_to_pay=True,
                       employer_confirmation_on=date(2026, 10, 15), filing_on=None)
        self.assertEqual(r.value("nominal_deadline"), date(2027, 1, 15))
        self.assertTrue(any(s.key == "unemployment_filing" and s.article == "14"
                            and s.clause == "2.a" for s in r.sources))
        r = self.claim(mode="deadline", employer_unable_to_pay=True, filing_on=None)
        self.assertEqual(r.missing_slots[0].key, "employer_confirmation_on")

    def test_decree_374_confirmation_after_change_of_law_starts_filing_period(self):
        result = self.claim(mode="deadline", end_on=date(2025, 12, 20), filing_on=None,
                            employer_unable_to_pay=True, employer_confirmation_on=date(2026, 1, 20))
        self.assertEqual((result.status, result.value("nominal_deadline")), ("ok", date(2026, 4, 20)))

    def test_r2_01_confirmed_insolvent_employer(self):
        """Nghị-định-374-2025-NĐ-CP.docx | Điều 3 khoản 6, Điều 14 khoản 2.a.
        Luật-74-2025-QH15.docx | Điều 38.1, 39.2. Đã xác nhận thuộc khoản 6,
        nên thỏa điều kiện đang đóng. 24 tháng chưa dùng cho 3 tháng trợ cấp.
        """
        result = calculate(UnemploymentInput(
            mode="duration", end_on=date(2026, 4, 30), filing_on=date(2026, 9, 2),
            employer_unable_to_pay=True, employer_confirmation_on=date(2026, 9, 1),
            lawful_end=True, pension_eligible=False, contract_kind="regular",
            recent_window_paid=18, unapplied_months=24, exclusion_in_wait=False))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("months"), 3)

    def test_r2_01_conflicting_insurance_status(self):
        r = self.claim(employer_unable_to_pay=True, employer_confirmation_on=date(2026, 9, 1),
                       insured_at_end=False)
        self.assertEqual((r.status, r.missing_slots[0].key), ("need_input", "insured_at_end"))
