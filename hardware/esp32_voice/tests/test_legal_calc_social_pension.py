"""C12 – Điều 2, 3 và 7 Nghị định 176/2025."""
import unittest
from datetime import date

from legal_calc.social_pension import SocialPensionInput, calculate


class SocialPensionTests(unittest.TestCase):
    def social(self, **changes):
        facts = dict(as_of=date(2026, 12, 1), person="grandmother", age_on_event=76, vn_citizen=True,
                     filing_state="filed", pension_or_monthly_bhxh=0, existing_social_allowance=0)
        return calculate(SocialPensionInput(**(facts | changes)))

    def test_A20_B14_low_pension_or_no_contributions(self):
        for pension in (0, 300_000, 499_999):
            r = self.social(pension_or_monthly_bhxh=pension)
            self.assertEqual(r.value("monthly_amount"), 500_000)
            self.assertEqual(r.values[-1].person, "grandmother")
            self.assertTrue(r.sources and r.steps)
        self.assertEqual(self.social(pension_or_monthly_bhxh=500_000).status, "ineligible")

    def test_A20_higher_social_benefit_only(self):
        r = self.social(existing_social_allowance=750_000)
        self.assertEqual((r.value("monthly_amount"), r.value("selected_scheme")),
                         (750_000, "social_allowance"))

    def test_boundaries_and_poverty(self):
        for age, poor, status in ((69, True, "ineligible"), (70, False, "ineligible"),
                                  (70, True, "ok"), (74, None, "need_input"), (75, None, "ok")):
            self.assertEqual(self.social(age_on_event=age, poor_or_near_poor=poor).status, status)

    def test_written_request_and_confirmed_transfer(self):
        self.assertEqual(self.social(filing_state=None).status, "need_input")
        self.assertEqual(self.social(filing_state="not_filed").status, "ineligible")
        r = self.social(filing_state="transferred")
        self.assertEqual(r.value("monthly_amount"), 500_000)
        self.assertTrue(any(s.article == "7" for s in r.sources))

    def test_missing_and_wrong_subject_B15(self):
        for change in (dict(existing_social_allowance=None), dict(pension_or_monthly_bhxh=None)):
            self.assertEqual(self.social(**change).status, "need_input")
        foreign = self.social(vn_citizen=False)
        self.assertEqual(foreign.status, "ineligible")
        self.assertTrue(any(s.article == "21" and s.paragraph == "1" for s in foreign.sources))
        self.assertEqual(self.social(mode="health_coverage").status, "out_of_scope")

    def test_provincial_supplement_and_date_gap(self):
        r = self.social(mode="local", province="Hà Nội")
        self.assertEqual(r.status, "no_authority")
        self.assertIn("local_social_extra", r.missing_params)
        self.assertEqual(r.value("national_amount"), 500_000)
        self.assertEqual(self.social(as_of=date(2025, 6, 30)).status, "no_authority")
