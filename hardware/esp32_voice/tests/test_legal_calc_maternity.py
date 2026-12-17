"""C9 – Điều 50–59, 94–95 Luật 41 và Điều 29 Luật 113."""
import unittest
from datetime import date
from decimal import Decimal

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
        self.assertEqual(self.birth(event="loss", loss_kind="miscarriage", gestation_weeks=22, children_this_birth=0)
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

    def test_r2_06_qualified_single_fetal_loss(self):
        """Luật-41-2024-QH15.docx | Điều 52.2, 50.2, 53.1 và 59.1.
        Bộ-luật-45-2019-QH14.docx | Điều 139.1. Hồ sơ tháng 6/2026 có một
        thai chết 24 tuần, không có con sinh ra. 6 × 5.000.000 = 30.000.000.
        """
        result = calculate(MaternityInput(
            event_date=date(2026, 6, 18), event="loss", scheme="compulsory",
            role="mother", mode="amount", loss_kind="in_utero", gestation_weeks=24,
            children_this_birth=0, fetal_losses=(FetalLoss("in_utero", 24),),
            eligible_bb_months_12=6, total_bb=12, avg_insured_wage=5_000_000))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("amount"), 30_000_000)

    def test_r2_07_month_precision_same_eligibility(self):
        """Thông-tư-12-2025-TT-BNV.docx | Điều 8.2.a,b. Luật-41-2024-QH15.docx |
        Điều 50.2. Sinh tháng 7, đóng liên tục T1–T7. Trước 15 có 6 tháng,
        từ 15 có 7. Cả hai cùng đạt ít nhất 6/12.
        """
        result = calculate(MaternityInput(
            event_date=DateRange.month(2026, 7), event="birth", mode="eligibility",
            role="mother", scheme="compulsory", total_bb=7,
            contribution_months=tuple(date(2026, month, 1) for month in range(1, 8))))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("eligible"), "yes")

    def test_r2_08_father_more_spells_than_paid_days(self):
        """Luật-41-2024-QH15.docx | Điều 53.2.a và 53.3. Một con đủ tháng,
        lần đầu, sinh thường: tối đa 5 ngày. Sáu đợt làm việc riêng cần ít
        nhất 6 ngày. Phải đối chiếu lại trước khi chốt khoản 5 × 200.000.
        """
        result = calculate(MaternityInput(
            event_date=date(2026, 11, 2), event="birth", role="father",
            scheme="compulsory", mode="amount", current_bb=True, children_this_birth=1,
            prior_children=0, surgery=False, gestation_weeks=39, approved_days=5,
            avg_insured_wage=4_800_000,
            father_leave_starts=tuple(date(2026, 11, d) for d in (2, 4, 6, 9, 11, 13))))
        self.assertEqual(result.status, "need_input", result.reason)
        self.assertNotIn("amount", {v.key for v in result.values})

    def test_r2_14_fractional_gestational_age(self):
        """Luật-41-2024-QH15.docx | Điều 52.1.b, 52.3. Từ đủ 5 đến dưới
        13 tuần: 12,5 tuần nằm trong khoảng, tối đa 20 ngày lịch.
        integration.md cho phép so khoảng theo tuổi thai tuần thực.
        """
        result = calculate(MaternityInput(
            event="loss", loss_kind="miscarriage", event_date=date(2026, 10, 9),
            role="mother", scheme="compulsory", mode="leave", current_bb=True,
            gestation_weeks=Decimal("12.5")))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("max_days"), 20)

    def test_r2_21_multiple_birth_independent_extra_months(self):
        """Luật-113-2025-QH15.docx | Điều 29.1. Sinh ba: phần tăng do đa thai
        luôn bằng (3 − 1) × 1 = 2 tháng, kể cả khi chưa khai số con trước đó.
        Giữ phần độc lập trong khi chờ xác minh quyền sinh con thứ hai (B1/B2).
        """
        result = calculate(MaternityInput(
            event="birth", event_date=date(2026, 10, 9), role="mother",
            scheme="compulsory", mode="leave", children_this_birth=3, prior_children=None))
        extra = [v.amount for v in result.values if v.key == "extra_months" and v.kind == "independent"]
        self.assertEqual(extra, [2], result.reason)

    def test_r2_22_first_child_leave_across_july_cutoff(self):
        """Bộ-luật-45-2019-QH14.docx | Điều 139.1. Luật-113-2025-QH15.docx |
        Điều 29.1 và 30.1. Con đầu, đơn thai, chỉ hỏi quyền nghỉ của mẹ.
        Sinh trước hay từ 1/7/2026 đều nghỉ 6 tháng.
        """
        result = calculate(MaternityInput(
            event="birth", event_date=DateRange.year(2026), role="mother",
            scheme="compulsory", mode="leave", children_this_birth=1, prior_children=0))
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.value("leave_months"), 6)

    def test_r2_06_count_each_recorded_loss_once(self):
        facts = dict(event="loss", loss_kind="in_utero", event_date=date(2026, 6, 18),
                     mode="amount", avg_insured_wage=5_000_000, gestation_weeks=24)
        self.assertEqual(self.birth(**facts, children_this_birth=0,
                                    fetal_losses=(FetalLoss("in_utero", 24),) * 2).value("amount"), 35_000_000)
        self.assertEqual(self.birth(**facts, children_this_birth=1).value("amount"), 35_000_000)
        self.assertEqual(self.birth(**facts, children_this_birth=0,
                                    fetal_losses=(FetalLoss("in_utero", 21),)).status, "need_input")

    def test_r2_07_both_windows_can_fail_or_only_one_be_possible(self):
        args = dict(mode="eligibility", event_date=DateRange.month(2026, 7), eligible_bb_months_12=None)
        self.assertEqual(self.birth(**args, total_bb=3, contribution_months=tuple(
            date(2026, m, 1) for m in (5, 6, 7))).status, "ineligible")
        records = tuple(date(2026, m, 1) for m in range(2, 8))
        self.assertEqual(self.birth(**(args | {"eligible_bb_months_12": 6}), total_bb=6,
                                    contribution_months=records).value("eligible"), "yes")

    def test_r2_14_invalid_or_fractional_weeks_for_mother_and_father(self):
        for weeks in (Decimal("NaN"), Decimal("Infinity"), Decimal("-0.01"), True):
            self.assertEqual(self.birth(event="loss", loss_kind="ectopic", gestation_weeks=weeks).status, "need_input")
        self.assertEqual(self.birth(role="father", surgery=False, gestation_weeks=Decimal("32.1"))
                         .value("max_days"), 5)
        self.assertEqual(self.birth(gestation_weeks=32, event="loss", loss_kind="in_utero",
                                    fetal_losses=(FetalLoss("in_utero", Decimal("sNaN")),)).status, "need_input")

    def test_r2_22_decisive_date_only_and_sources_for_both_rules(self):
        r = self.birth(event_date=DateRange.year(2026), prior_children=2)
        self.assertEqual(r.value("leave_months"), 6)
        self.assertTrue({"mat_mother_old", "mat_mother_new"}.issubset({s.key for s in r.sources}))
        self.assertEqual(self.birth(event_date=DateRange.year(2026), prior_children=1).missing_slots[0].key,
                         "event_date")
