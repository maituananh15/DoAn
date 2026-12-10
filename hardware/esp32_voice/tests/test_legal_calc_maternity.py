"""C9 – Điều 50–59, 94–95 Luật 41 và Điều 29 Luật 113."""
import unittest
from datetime import date

from legal_calc.dates import DateRange
from legal_calc.maternity import FetalLoss, MaternityInput, calculate


class MaternityTests(unittest.TestCase):
    def birth(self, **changes):
        facts = dict(event="birth", role="mother", scheme="compulsory", mode="leave",
                     event_date=date(2026, 7, 10), children_this_birth=1, prior_children=0,
                     current_bb=True, total_bb=24, eligible_bb_months_12=6,
                     prescribed_rest=False, infertility_leave=False, avg_insured_wage=7_200_000)
        return calculate(MaternityInput(**(facts | changes)))

    def test_A17_month_precision_before_after_and_spanning_cutoff(self):
        for month, months in ((6, 6), (7, 7)):
            r = self.birth(event_date=DateRange.month(2026, month), prior_children=1)
            self.assertEqual(r.value("leave_months"), months)
        self.assertEqual(self.birth(event_date=DateRange.year(2026), prior_children=1).status, "need_input")

    def test_A18_B3_single_birth_no_surgery(self):
        self.assertEqual(self.birth().value("leave_months"), 6)
        ordinary = self.birth(role="father", surgery=False, gestation_weeks=32)
        self.assertEqual(ordinary.value("max_days"), 5)
        self.assertEqual(self.birth(role="father", surgery=False, gestation_weeks=31).value("max_days"), 7)
        self.assertEqual(self.birth(role="father", prior_children=1, surgery=True).value("max_days"), 10)

    def test_multiple_births_and_ambiguous_second_child(self):
        old = self.birth(event_date=date(2026, 6, 1), children_this_birth=3)
        self.assertEqual(old.value("leave_months"), 8)
        unclear = self.birth(children_this_birth=2, prior_children=1, mode="all")
        self.assertEqual(unclear.status, "no_authority")
        self.assertEqual(unclear.value("extra_months"), 1)
        self.assertNotIn("amount", {v.key for v in unclear.values})
        self.assertEqual(unclear.value("birth_grant"), 10_120_000)
        self.assertEqual(self.birth(children_this_birth=2, prior_children=2).value("leave_months"), 7)

    def test_father_multiple_surgery_and_ordinary(self):
        for children, surgery, days in ((2, False, 10), (2, True, 14), (3, False, 13), (3, True, 17)):
            self.assertEqual(self.birth(role="father", children_this_birth=children, surgery=surgery)
                             .value("max_days"), days)

    def test_ordinary_mother_amount_separate_grant_and_days(self):
        r = self.birth(mode="all", prior_children=1, prenatal_months=2)
        self.assertEqual((r.value("amount"), r.value("birth_grant")), (50_400_000, 5_060_000))
        self.assertTrue(r.steps and r.sources)
        partial = self.birth(mode="amount", paid_full_months=1, approved_days=3)
        self.assertEqual(partial.value("amount"), 7_920_000)
        self.assertEqual(self.birth(prenatal_months=3).status, "need_input")

    def test_B11_B12_paid_right_and_leave_are_independent(self):
        no = self.birth(mode="amount", eligible_bb_months_12=5)
        self.assertEqual(no.status, "ineligible")
        self.assertEqual(self.birth(eligible_bb_months_12=0).value("leave_months"), 6)
        rest = self.birth(mode="eligibility", eligible_bb_months_12=3, total_bb=12,
                          prescribed_rest=True, current_bb=False)
        self.assertEqual(rest.status, "ok")
        self.assertEqual(self.birth(mode="eligibility", eligible_bb_months_12=2,
                                    infertility_leave=True, eligible_bb_months_24=6).status, "ok")

    def test_TT12_day_fifteen_and_paid_birth_month(self):
        history = tuple(date(2026, m, 1) for m in (2, 3, 4, 5, 6, 7))
        args = dict(mode="eligibility", total_bb=6, eligible_bb_months_12=None,
                    contribution_months=history)
        for day, state in ((14, "ineligible"), (15, "ok")):
            self.assertEqual(self.birth(**args, event_date=date(2026, 7, day)).status, state)
        self.assertEqual(self.birth(**args, event_date=DateRange.month(2026, 7)).status, "need_input")

    def test_missing_and_inconsistent_windows(self):
        for changes in (dict(eligible_bb_months_12=13), dict(eligible_bb_months_24=5),
                        dict(total_bb=5), dict(eligible_bb_months_12=None)):
            self.assertEqual(self.birth(mode="eligibility", **changes).status, "need_input")
        self.assertEqual(self.birth(children_this_birth=0).status, "need_input")
        self.assertEqual(self.birth(children_this_birth=-1).status, "need_input")
        self.assertEqual(self.birth(work_class="police").status, "out_of_scope")

    def test_father_current_cover_leave_window_and_actual_days(self):
        facts = dict(role="father", mode="amount", eligible_bb_months_12=1, total_bb=1,
                     surgery=False, gestation_weeks=39, approved_days=3,
                     father_leave_starts=(date(2026, 7, 11),))
        self.assertEqual(self.birth(**facts).value("amount"), 900_000)
        self.assertEqual(self.birth(**facts, eligible_bb_months_24=0).status, "need_input")
        self.assertEqual(self.birth(**facts, current_bb=False).status, "ineligible")
        self.assertEqual(self.birth(**(facts | dict(father_leave_starts=(date(2026, 10, 1),)))).status,
                         "ineligible")

    def test_father_one_time_grant_requires_own_six_and_mothers_right(self):
        args = dict(role="father", mode="grant", current_bb=False, other_parent_right="none")
        self.assertEqual(self.birth(**args).value("birth_grant"), 5_060_000)
        self.assertEqual(self.birth(**args, eligible_bb_months_12=5).status, "ineligible")
        self.assertEqual(self.birth(**(args | {"other_parent_right": "compulsory"})).status, "ineligible")

    def test_father_last_spell_may_start_on_sixtieth_calendar_day(self):
        facts = dict(event_date=date(2026, 7, 13), role="father", mode="amount",
                     surgery=False, gestation_weeks=39, approved_days=3)
        for start in (date(2026, 7, 13), date(2026, 9, 10)):
            result = self.birth(**facts, father_leave_starts=(start,))
            self.assertEqual((result.status, result.value("amount")), ("ok", 900_000))
            self.assertTrue(any(s.article == "53" and s.clause == "3" for s in result.sources))
        for starts in ((date(2026, 7, 12),), (date(2026, 7, 13), date(2026, 9, 11))):
            with self.subTest(starts=starts):
                result = self.birth(**facts, father_leave_starts=starts)
                self.assertEqual(result.status, "ineligible")
                self.assertNotIn("amount", {v.key for v in result.values})

    def test_father_eligibility_uses_the_start_of_a_declared_spell(self):
        result = self.birth(mode="eligibility", role="father", event_date=date(2026, 7, 13),
                            father_leave_starts=(date(2026, 9, 11),))
        self.assertEqual(result.status, "ineligible")
        self.assertNotIn("eligible", {v.key for v in result.values})

    def test_father_exclusions_cite_the_event_in_question(self):
        for changes, article, clause in ((dict(event="prenatal"), "51", "1"),
                                        (dict(event="iud"), "57", "1"),
                                        (dict(event="loss", loss_kind="ectopic", gestation_weeks=22), "52", "2")):
            with self.subTest(changes=changes):
                result = self.birth(role="father", **changes)
                self.assertEqual(result.status, "ineligible")
                self.assertTrue(any(s.article == article and s.clause.startswith(clause) for s in result.sources))

    def test_A16_loss_ectopic_and_other_subtypes(self):
        for weeks, days in ((4, 10), (5, 20), (12, 20), (13, 40), (21, 40), (22, 50)):
            r = self.birth(event="loss", loss_kind="ectopic", gestation_weeks=weeks)
            self.assertEqual(r.value("max_days"), days)
        r = self.birth(event="loss", loss_kind="ectopic", gestation_weeks=22,
                       mode="amount", approved_days=10)
        self.assertEqual(r.value("amount"), 2_400_000)
        self.assertEqual(self.birth(event="loss", loss_kind="miscarriage", gestation_weeks=22)
                         .value("leave_months"), 6)
        self.assertEqual(self.birth(event="loss", loss_kind="in_utero", gestation_weeks=22,
                                    eligible_bb_months_12=2).value("max_days"), 50)

    def test_article_53_multiple_including_fetal_death(self):
        r = self.birth(event_date=date(2026, 6, 1), fetal_losses=(FetalLoss("in_labor", 34),))
        self.assertEqual(r.value("leave_months"), 7)

    def test_prenatal_and_contraception_actual_against_maximum(self):
        r = self.birth(event="prenatal", visits_used=4, approved_days=2, mode="amount")
        self.assertEqual(r.value("amount"), 600_000)
        self.assertEqual(self.birth(event="prenatal", visits_used=5).status, "ineligible")
        for event, limit in (("iud", 7), ("sterilization", 15)):
            r = self.birth(event=event, approved_days=3, mode="amount")
            self.assertEqual((r.value("max_days"), r.value("amount")), (limit, 720_000))

    def test_A19_voluntary_live_and_eligible_fetal_death(self):
        facts = dict(scheme="voluntary", mode="grant", voluntary_or_mixed_12=6,
                     other_parent_right="none", fetal_losses=(FetalLoss("in_utero", 22),
                                                             FetalLoss("in_utero", 21)))
        self.assertEqual(self.birth(**facts).value("voluntary_grant"), 4_000_000)
        self.assertEqual(self.birth(**facts, children_this_birth=0).value("voluntary_grant"), 2_000_000)
        self.assertEqual(self.birth(**(facts | {"voluntary_or_mixed_12": 5})).status, "ineligible")

    def test_A19_one_recipient_or_different_schemes(self):
        facts = dict(scheme="voluntary", mode="grant", voluntary_or_mixed_12=6)
        self.assertEqual(self.birth(**facts, other_parent_right="voluntary").status, "need_input")
        self.assertEqual(self.birth(**facts, other_parent_right="voluntary", elected_parent="father").status,
                         "ineligible")
        self.assertEqual(self.birth(**facts, other_parent_right="compulsory").value("voluntary_grant"),
                         2_000_000)
        mixed = facts | dict(scheme="mixed", own_compulsory_right=True, other_parent_right="none")
        self.assertEqual(self.birth(**mixed).status, "ineligible")

    def test_scope_gap_and_salary_not_imputed(self):
        self.assertEqual(self.birth(event="adoption").status, "out_of_scope")
        self.assertEqual(self.birth(mode="amount", avg_insured_wage=None).status, "need_input")
        self.assertIn("base_before_july", self.birth(mode="grant", event_date=date(2026, 6, 30)).missing_params)

    def test_A19_single_fetal_loss_with_no_live_birth(self):
        facts = dict(event="loss", role="father", scheme="voluntary", mode="grant",
                     children_this_birth=0, voluntary_or_mixed_12=6, other_parent_right="none")
        r = self.birth(**facts, loss_kind="in_labor", gestation_weeks=22)
        self.assertEqual(r.value("voluntary_grant"), 2_000_000)
        self.assertIsNone(next(v.party for v in r.values if v.key == "voluntary_grant"))
        self.assertEqual(self.birth(**facts, loss_kind="ectopic", gestation_weeks=22).status,
                         "ineligible")

    def test_salary_average_of_actual_paid_months_article_59(self):
        facts = dict(event="prenatal", mode="amount", visits_used=0, approved_days=1,
                     total_bb=2, eligible_bb_months_12=2, avg_insured_wage=None,
                     insured_wages=(4_800_000, 9_600_000))
        self.assertEqual(self.birth(**facts).value("amount"), 300_000)
        self.assertEqual(self.birth(**(facts | {"total_bb": 7})).status, "need_input")

    def test_grant_gap_preserves_independent_pay_and_eligibility(self):
        r = self.birth(event_date=date(2026, 6, 5), mode="all")
        self.assertEqual((r.status, r.value("amount")), ("no_authority", 43_200_000))
        for role in ("mother", "father"):
            self.assertEqual(self.birth(mode="eligibility", role=role).value("eligible"), "yes")
