"""C3 – Điều 33.7 Luật 41 và Điều 7 NĐ 159."""
import unittest
from datetime import date

from legal_calc.pension_shortfall import ShortfallInput, calculate


class ShortfallTests(unittest.TestCase):
    def shortfall(self, **changes):
        args = dict(pay_month=date(2026, 12, 1), regime="compulsory", compulsory_months=174)
        return calculate(ShortfallInput(**(args | changes)))

    def test_real_months_and_redeemed_time(self):
        self.assertEqual(self.shortfall(compulsory_months=179).value("missing_months"), 1)
        self.assertEqual(self.shortfall(compulsory_months=190).value("missing_months"), 0)
        self.assertEqual(self.shortfall(compulsory_months=180, withdrawn_compulsory=6)
                         .value("missing_months"), 6)

    def test_compulsory_buyback_only_pension_fund(self):
        r = self.shortfall(mode="amount", age_qualified=True, stopped=True,
                           last_pension_contribution=1100000)
        self.assertEqual(r.value("payment"), 6600000)
        self.assertEqual(self.shortfall(mode="amount", age_qualified=True, stopped=True).status,
                         "need_input")

    def test_A23_only_voluntary_one_month_never_uses_compulsory_premium(self):
        r = self.shortfall(mode="amount", regime="voluntary", compulsory_months=0,
                           voluntary_months=179, age_qualified=True, chosen_income=5000000,
                           last_pension_contribution=1100000)
        self.assertEqual(r.status, "no_authority")
        self.assertIn("buyback_interest_2026", r.missing_params)
        self.assertEqual(r.value("missing_months"), 1)
        self.assertNotIn("payment", {v.key for v in r.values})

    def test_seven_sixty_and_sixty_one(self):
        for paid, method in ((173, "voluntary"), (120, "voluntary"), (119, "continue")):
            r = self.shortfall(mode="options", compulsory_months=paid, age_qualified=True, stopped=True)
            self.assertEqual(r.value("method"), method)

    def test_missing_age_and_scope_and_effective_date(self):
        self.assertEqual(self.shortfall(mode="options").status, "need_input")
        self.assertEqual(self.shortfall(work_class="cipher").status, "out_of_scope")
        self.assertEqual(self.shortfall(pay_month=date(2025, 6, 30)).status, "no_authority")

    def test_mixed_months_never_open_wrong_compulsory_buyback(self):
        r = self.shortfall(mode="options", regime="mixed", compulsory_months=100,
                           voluntary_months=79, age_qualified=True)
        self.assertEqual(r.value("missing_months"), 1)
        self.assertEqual(r.value("method"), "voluntary")

    def test_no_lump_payment_when_more_than_sixty_months_missing(self):
        r = self.shortfall(mode="amount", compulsory_months=119, age_qualified=True)
        self.assertEqual(r.status, "ineligible")
        self.assertEqual(r.value("missing_months"), 61)
