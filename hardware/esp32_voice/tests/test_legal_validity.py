import sys
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

IN_FORCE = 99991231


class ClassifyTests(unittest.TestCase):
    def check(self, name, **expected):
        from legal_validity import classify
        info = classify(name)
        self.assertEqual({k: info[k] for k in expected}, expected, (name, info))

    def test_drafts_comparisons_and_reports_are_drafts(self):
        for name in ('04-9-2014 Duthao Luat BHXH (GUI CAC DOAN DBQH).doc',
                     '04-9-2014 So sanh DT luat (Chinh phu trinh) - Du thao chinh lý 04-9 (gui Doan DBQH).doc',
                     'BC TONG HOP Y KIEN THAO LUAN CUA DBQH TAI KY HOP THU 7 VE LUAT BHXH.doc',
                     'Du thao TT sua  TT59.docx', '4-9-2014 du thao BC  ve tiep thu giai trinh Luat bhxh.doc'):
            self.check(name, loai_tl='du_thao')

    def test_old_social_insurance_documents_end_when_the_2024_law_starts(self):
        self.check('1.Luật BHXH số 58.doc', loai_tl='van_ban', hl_den=20250701, xac_dinh='uoc_tinh')
        self.check('ND 115- 2015 Luat BHXH.docx', loai_tl='van_ban', hl_tu=20150101, hl_den=20250701)

    def test_old_unemployment_rules_end_with_the_2025_employment_law(self):
        self.check('2. nghị định số 28 huong dan Luat VL - BHTN.doc', hl_den=20260101)

    def test_known_documents_still_in_force(self):
        self.check('BO LUA LAO DONG so 45-2019.docx', hl_tu=20210101, hl_den=IN_FORCE, xac_dinh='chinh_thuc')
        self.check('ND 135-20 Tuổi nghỉ hưu.docx', hl_tu=20210101, hl_den=IN_FORCE)

    def test_new_official_documents_have_exact_dates(self):
        self.check('03_ND-158-2025_BHXH-bat-buoc.doc', hl_tu=20250701, hl_den=IN_FORCE, xac_dinh='chinh_thuc')
        self.check('06_ND-274-2025_cham-dong-tron-dong.doc', hl_tu=20251130)
        self.check('09_Luat-74-2025-QH15_Viec-lam-BHTN.doc', hl_tu=20260101)
        # Bản gốc nhường chỗ cho bản hợp nhất để không trả hai bản trùng.
        self.check('02_Luat-41-2024-QH15_BHXH.doc', hl_tu=20250701, hl_den=20260212)
        self.check('01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx', hl_tu=20260212, hl_den=IN_FORCE)


class QuestionDateTests(unittest.TestCase):
    TODAY = date(2026, 11, 15)

    def as_of(self, text):
        from legal_validity import question_date
        return question_date(text, self.TODAY)

    def test_plain_question_uses_today(self):
        self.assertEqual(self.as_of('Mức đóng bảo hiểm xã hội tự nguyện là bao nhiêu?'), 20261115)

    def test_past_year_uses_end_of_that_year(self):
        self.assertEqual(self.as_of('Tuổi nghỉ hưu năm 2020 là bao nhiêu?'), 20201231)
        self.assertEqual(self.as_of('Vào năm 2019 thì mức đóng thế nào?'), 20191231)

    def test_current_or_future_year_uses_today(self):
        self.assertEqual(self.as_of('Tuổi nghỉ hưu năm 2026 là bao nhiêu?'), 20261115)
        self.assertEqual(self.as_of('Tuổi nghỉ hưu năm 2030 là bao nhiêu?'), 20261115)

    def test_year_in_a_document_name_is_not_a_date(self):
        self.assertEqual(self.as_of('Luật Bảo hiểm xã hội 2014 quy định gì về thai sản?'), 20261115)
        self.assertEqual(self.as_of('Nghị định 135/2020 nói gì?'), 20261115)


class FilterTests(unittest.TestCase):
    def test_filter_keeps_documents_valid_on_the_date_and_drops_drafts(self):
        from legal_validity import validity_conditions
        self.assertEqual(validity_conditions(20261115),
                         {'must': [('hl_tu', 'lte', 20261115), ('hl_den', 'gt', 20261115)],
                          'must_not': [('loai_tl', 'du_thao')]})

    def test_question_date_is_scoped_to_the_question(self):
        from legal_validity import current_as_of, use_as_of
        before = current_as_of()
        with use_as_of(20201231):
            self.assertEqual(current_as_of(), 20201231)
        self.assertEqual(current_as_of(), before)


class TagPlanTests(unittest.TestCase):
    def test_plan_has_one_payload_per_file_and_counts(self):
        from legal_validity import plan_tags
        plan = plan_tags({'1.Luật BHXH số 58.doc': 10, 'Du thao TT sua  TT59.docx': 2})
        self.assertEqual([p['source_file'] for p in plan], ['1.Luật BHXH số 58.doc', 'Du thao TT sua  TT59.docx'])
        self.assertEqual(plan[0]['payload'], {'loai_tl': 'van_ban', 'hl_tu': 0, 'hl_den': 20250701})
        self.assertEqual(plan[1]['chunks'], 2)


if __name__ == '__main__':
    unittest.main()
