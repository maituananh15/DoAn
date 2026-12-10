"""C4 – tách căn cứ hưởng, giai đoạn đóng và hỗ trợ đã nhận."""
import unittest
from datetime import date

from legal_calc.lump_sum import LumpSumInput, calculate


class LumpSumTests(unittest.TestCase):
    def lump(self, **changes):
        args = dict(regime="compulsory", claim_reason="listed_disease", requested=True,
                    stopped=True, decision_on=date(2026, 12, 10), months_pre2014=0,
                    months_since2014=60, adjusted_average=5000000)
        return calculate(LumpSumInput(**(args | changes)))

    def test_A5_cancer_no_twelve_month_wait(self):
        self.assertEqual(self.lump(gap_months=2).value("lump_sum"), 50000000)
        self.assertEqual(self.lump(claim_reason="emigration", gap_months=0).value("lump_sum"),
                         50000000)

    def test_A5_multiple_independent_reasons_keep_disease_subsidy(self):
        r = self.lump(regime="voluntary", claim_reason=("waiting", "emigration", "listed_disease"),
                      has_pre_reform=False, state_support=500000)
        self.assertEqual(r.value("lump_sum"), 50000000)

    def test_partial_split_cannot_exceed_declared_total(self):
        r = self.lump(claim_reason="old_age", mode="eligibility", age_qualified=True,
                      total_months=119, months_pre2014=None, months_since2014=145)
        self.assertEqual(r.status, "need_input")

    def test_A6_under_one_year_paid_and_cap(self):
        for paid, amount in ((6600000, 6600000), (11000000, 10000000)):
            self.assertEqual(self.lump(months_since2014=6, paid_amount=paid).value("lump_sum"), amount)
        self.assertEqual(self.lump(months_since2014=11).status, "need_input")
        self.assertEqual(self.lump(months_since2014=12).value("lump_sum"), 10000000)

    def test_X3_transfer_remainder_only_when_both_periods_exist(self):
        for pre, post, expected in ((18, 6, 17500000), (18, 0, 11250000), (19, 0, 15000000)):
            with self.subTest(pre=pre, post=post):
                self.assertEqual(self.lump(months_pre2014=pre, months_since2014=post)
                                 .value("lump_sum"), expected)

    def test_wait_requires_preserved_period_and_inactive_at_filing(self):
        args = dict(claim_reason="waiting", has_pre_reform=True, gap_months=12,
                    currently_compulsory=False, currently_voluntary=False)
        self.assertEqual(self.lump(**args).status, "ok")
        for change in (dict(has_pre_reform=False), dict(gap_months=11),
                       dict(months_since2014=240), dict(currently_voluntary=True)):
            self.assertEqual(self.lump(**(args | change)).status, "ineligible")
        self.assertEqual(self.lump(claim_reason="waiting").status, "need_input")

    def test_old_age_and_disability(self):
        self.assertEqual(self.lump(claim_reason="old_age", age_qualified=True,
                                   months_since2014=180).status, "ineligible")
        self.assertEqual(self.lump(claim_reason="disability", impairment_pct=80,
                                   severe_disability=False).status, "ineligible")
        self.assertEqual(self.lump(claim_reason="disability", impairment_pct=81).status, "ok")

    def test_voluntary_subsidy_exceptions(self):
        args = dict(regime="voluntary", state_support=1000000)
        self.assertEqual(self.lump(**args).value("lump_sum"), 50000000)
        self.assertEqual(self.lump(**args, claim_reason="emigration").value("lump_sum"), 49000000)
        self.assertEqual(self.lump(regime="voluntary", claim_reason="emigration").status, "need_input")
        self.assertEqual(self.lump(**args, claim_reason="emigration", months_since2014=6,
                                   paid_amount=5600000, paid_net_support=True).value("lump_sum"), 5600000)

    def test_refuses_removed_period_and_outside_or_missing(self):
        self.assertEqual(self.lump(confirmed_preserved=False).status, "need_input")
        self.assertEqual(self.lump(work_class="military").status, "out_of_scope")
        self.assertEqual(self.lump(claim_reason=None).status, "need_input")
        self.assertEqual(self.lump(requested=False).status, "ineligible")
        self.assertEqual(self.lump(decision_on=date(2025, 6, 30)).status, "no_authority")

    def test_eligibility_checks_declared_preserved_months(self):
        # Điều 70.1. Có lý do hưởng vẫn cần thời gian đóng còn bảo lưu.
        r = self.lump(mode="eligibility", months_pre2014=0, months_since2014=0)
        self.assertEqual(r.status, "ineligible")
        self.assertFalse(r.values)
        self.assertEqual(self.lump(mode="eligibility", confirmed_preserved=False).status, "need_input")

    def test_short_voluntary_payment_needs_gross_or_net_when_subsidized(self):
        # Điều 9 NĐ 159. Số tiền trước và sau hỗ trợ cho hai kết quả khác nhau.
        r = self.lump(regime="voluntary", claim_reason="emigration", months_since2014=6,
                      paid_amount=5600000, state_support=1000000, paid_net_support=None)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.missing_slots[0].key, "paid_net_support")

    def test_r1_14_mixed_currently_subject_to_compulsory(self):
        r = self.lump(regime="mixed", stopped=False, currently_compulsory=True,
                      currently_voluntary=False)
        self.assertEqual(r.status, "ineligible")
        self.assertNotIn("lump_sum", {v.key for v in r.values})

    def test_r1_15_pre2014_months_contradict_pre_reform_flag(self):
        args = dict(mode="eligibility", claim_reason="waiting", months_pre2014=12, months_since2014=0,
                    currently_compulsory=False, currently_voluntary=False, gap_months=12)
        self.assertEqual(self.lump(**args, has_pre_reform=False).status, "need_input")
        self.assertIs(self.lump(**args).value("eligible"), True)

    def test_r1_16_split_inferable_from_total(self):
        for pre, post in ((18, None), (None, 6)):
            r = self.lump(total_months=24, months_pre2014=pre, months_since2014=post)
            self.assertEqual(r.status, "ok")
            self.assertEqual(r.value("lump_sum"), 17_500_000)

    def test_r1_17_eligibility_without_any_preserved_month_count(self):
        args = dict(mode="eligibility", months_since2014=None, total_months=None)
        self.assertEqual(self.lump(**args, months_pre2014=0).status, "need_input")
        self.assertIs(self.lump(**args, months_pre2014=1).value("eligible"), True)

    def test_r1_18_unspecified_net_or_gross_subsidised_payment(self):
        args = dict(regime="voluntary", claim_reason="emigration", months_since2014=6,
                    paid_amount=6_204_000, state_support=396_000)
        for net, value in ((True, 6_204_000), (False, 5_808_000)):
            self.assertEqual(self.lump(**args, paid_net_support=net).value("lump_sum"), value)
        self.assertEqual(self.lump(**args).status, "need_input")
