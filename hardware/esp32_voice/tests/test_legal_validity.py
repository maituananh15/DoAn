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

    def test_current_kb_documents_are_in_force_from_their_own_effect_clause(self):
        # Ngày lấy từ điều "Hiệu lực thi hành" của chính văn bản trong kho.
        self.check('Luật-41-2024-QH15.docx', loai_tl='van_ban', hl_tu=20250701, hl_den=IN_FORCE,
                   xac_dinh='chinh_thuc')
        self.check('Luật-74-2025-QH15.docx', hl_tu=20260101, hl_den=IN_FORCE)
        self.check('Bộ-luật-45-2019-QH14.docx', hl_tu=20210101, hl_den=IN_FORCE)
        self.check('Văn-bản-hợp-nhất-40-VBHN-VPQH.docx', hl_den=IN_FORCE)
        self.check('Nghị-định-158-2025-NĐ-CP.docx', hl_tu=20250701, hl_den=IN_FORCE)
        self.check('Nghị-định-188-2025-NĐ-CP.docx', hl_tu=20250815, hl_den=IN_FORCE)
        self.check('Nghị-định-283-2026-NĐ-CP.docx', hl_tu=20260910, hl_den=IN_FORCE)
        self.check('Nghị-định-164-2025-NĐ-CP-.docx', hl_tu=20250701)
        self.check('Thông-tư-88-2025-TT-BCA.docx', hl_tu=20251001)
        self.check('Nội-dung-hợp-nhất-Thông-tư-15-2016-TT-BYT.docx', hl_tu=20160701, hl_den=IN_FORCE)

    def test_every_document_in_the_kb_folder_is_in_force(self):
        from legal_validity import classify
        kb = Path(__file__).resolve().parents[3] / 'rag_system' / 'db_bhxh'
        names = [p.name for p in kb.rglob('*') if p.is_file()]
        self.assertGreater(len(names), 50)
        expired = [n for n in names if classify(n)['hl_den'] != IN_FORCE]
        self.assertEqual(expired, [])

    def test_unknown_document_is_unknown_not_expired(self):
        self.check('Công-văn-144-BHXH-QLT-PTNTG.docx', loai_tl='van_ban', hl_den=IN_FORCE, xac_dinh='chua_ro')
        self.check('Thông-tư-05-2007-TT-BLĐTBXH.doc', hl_tu=20070101, hl_den=IN_FORCE, xac_dinh='chua_ro')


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
        plan = plan_tags({'Luật-41-2024-QH15.docx': 10, 'Du thao TT sua  TT59.docx': 2})
        self.assertEqual([p['source_file'] for p in plan], ['Du thao TT sua  TT59.docx', 'Luật-41-2024-QH15.docx'])
        self.assertEqual(plan[1]['payload'], {'loai_tl': 'van_ban', 'hl_tu': 20250701, 'hl_den': IN_FORCE})
        self.assertEqual(plan[0]['chunks'], 2)


if __name__ == '__main__':
    unittest.main()


class NewDecreeTests(unittest.TestCase):
    def test_retirement_age_and_minimum_wage_decrees_have_verified_dates(self):
        from legal_validity import classify
        for name, start in (('Nghị-định-135-2020-NĐ-CP.docx', 20210101),
                            ('Nghị-định-293-2025-NĐ-CP.docx', 20260101)):
            with self.subTest(name=name):
                tags = classify(name)
                self.assertEqual((tags['hl_tu'], tags['xac_dinh']), (start, 'chinh_thuc'))
        self.assertIn('158/2025', classify('Nghị-định-135-2020-NĐ-CP.docx')['ghi_chu'])
