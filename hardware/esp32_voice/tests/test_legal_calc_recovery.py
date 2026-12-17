"""C10 – Điều 46, 60 Luật 41, Điều 7, 11 Thông tư 12."""
import unittest
from datetime import date, timedelta

from legal_calc.recovery import RecoveryInput, calculate


class RecoveryTests(unittest.TestCase):
    def recover(self, **changes):
        facts = dict(after="sickness", compulsory=True, still_unwell=True,
                     last_leave_end=date(2026, 11, 1), recovery_start=date(2026, 11, 3),
                     other_leave=False, eligible_event="sickness", sickness_days_in_year=30,
                     last_episode_kind="surgery", used_recovery_days=0, actual_days=3, mode="amount")
        return calculate(RecoveryInput(**(facts | changes)))

    def test_B7_last_sick_episode_and_actual_amount(self):
        r = self.recover()
        self.assertEqual((r.value("max_days"), r.value("paid_days"), r.value("amount")),
                         (7, 3, 2_277_000))
        self.assertTrue(r.steps and r.sources)

    def test_annual_cap_and_30_sick_days(self):
        self.assertEqual(self.recover(last_episode_kind="long_illness", used_recovery_days=8)
                         .value("paid_days"), 2)
        self.assertEqual(self.recover(sickness_days_in_year=29).status, "ineligible")
        self.assertEqual(self.recover(used_recovery_days=10).status, "ineligible")

    def test_thirtieth_day_and_outside_window(self):
        for gap, status in ((0, "ineligible"), (1, "ok"), (30, "ok"), (31, "ineligible")):
            self.assertEqual(self.recover(recovery_start=date(2026, 11, 1) + timedelta(days=gap)).status,
                             status)

    def test_B6_maternity_per_event_including_weekend(self):
        facts = dict(after="maternity", eligible_event="birth", returned_early=False,
                     children_this_birth=2, surgery=True, actual_days=7)
        r = self.recover(**facts)
        self.assertEqual((r.value("max_days"), r.value("amount")), (10, 5_313_000))
        self.assertEqual(self.recover(**(facts | dict(children_this_birth=1))).value("max_days"), 7)
        self.assertEqual(self.recover(**(facts | dict(returned_early=True))).status, "ineligible")

    def test_collision_with_voluntary_and_excluded_leave(self):
        for change in (dict(compulsory=False), dict(other_leave=True), dict(still_unwell=False),
                       dict(after="maternity", eligible_event="father_leave")):
            self.assertEqual(self.recover(**change).status, "ineligible")
        self.assertEqual(self.recover(work_class="cipher").status, "out_of_scope")

    def test_ceiling_alone_is_not_actual_payment(self):
        r = self.recover(actual_days=None)
        self.assertEqual(r.status, "need_input")
        self.assertEqual(r.value("max_days"), 7)
        self.assertNotIn("amount", [v.key for v in r.values])
        self.assertEqual(self.recover(mode="limit", actual_days=None).status, "ok")

    def test_each_payment_cites_its_own_window_limit_and_daily_rate(self):
        for after, event, article in (("sickness", "sickness", "46"), ("maternity", "loss", "60")):
            with self.subTest(after=after):
                result = self.recover(after=after, eligible_event=event)
                self.assertEqual(result.value("amount"), 2_277_000)
                self.assertTrue({"1", "2", "3"} <= {s.paragraph for s in result.sources if s.article == article})

    def test_across_reference_change_and_civil_year(self):
        self.assertEqual(self.recover(last_leave_end=date(2026, 6, 28), recovery_start=date(2026, 6, 30))
                         .status, "no_authority")
        r = self.recover(last_leave_end=date(2026, 12, 28), recovery_start=date(2026, 12, 31))
        self.assertEqual((r.value("benefit_year"), r.value("amount")), (2026, 2_277_000))

    def test_r2_13_surrogate_employment_before_birth(self):
        """Luật-41-2024-QH15.docx | Điều 54.3.b, 60.2.c, 60.3.
        Cùng tham gia bắt buộc khi xin dưỡng sức, nhưng chưa xác định có thôi
        việc trước sinh rồi ký hợp đồng mới hay không. Nếu có thì 0 đồng.
        Nếu không, 3 ngày sinh thường × 30% × 2.530.000 = 2.277.000 đồng.
        """
        result = calculate(RecoveryInput(
            after="maternity", mode="amount", compulsory=True, still_unwell=True,
            last_leave_end=date(2026, 11, 1), recovery_start=date(2026, 11, 2),
            eligible_event="surrogate_birth", other_leave=False, returned_early=False,
            children_this_birth=1, surgery=False, actual_days=3))
        self.assertEqual(result.status, "need_input", result.values)
        self.assertNotIn("amount", {v.key for v in result.values})

    def test_r2_13_surrogate_recovery_after_a_change_of_employer(self):
        facts = dict(after="maternity", eligible_event="surrogate_birth", returned_early=False,
                     children_this_birth=1, surgery=False)
        self.assertEqual(self.recover(**facts, employment_ended_before_birth=True).status, "ineligible")
        self.assertEqual(self.recover(**facts, employment_ended_before_birth=False).value("amount"), 2_277_000)
