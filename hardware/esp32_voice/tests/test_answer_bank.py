import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

APPROVED = {'id': 'thai-san', 'cau_hoi_mau': ['Lao động nữ sinh con được nghỉ bao lâu?'],
            'tra_loi': 'Lao động nữ sinh con được nghỉ thai sản sáu tháng.',
            'can_cu': [{'van_ban': 'Luật BHXH 41/2024/QH15', 'dieu': ''}],
            'trang_thai': 'da_duyet', 'nguoi_duyet': 'Huy', 'ngay_duyet': '2026-11-14'}
DRAFT = dict(APPROVED, id='nhap', cau_hoi_mau=['Mức đóng tự nguyện bao nhiêu?'], tra_loi='Nháp.',
             trang_thai='nhap', nguoi_duyet='', ngay_duyet='')


def write_bank(path, entries):
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding='utf-8')


class AnswerBankTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'answers.json'
        write_bank(self.path, [APPROVED, DRAFT])

    def tearDown(self):
        self.dir.cleanup()

    def bank(self, embed=None, **kw):
        from answer_bank import AnswerBank
        return AnswerBank(self.path, embed=embed, **kw)

    def test_same_question_with_different_case_and_punctuation_matches(self):
        hit = self.bank().lookup('lao dong nu sinh con duoc nghi bao lau')
        self.assertEqual((hit.id, hit.answer, hit.score), ('thai-san', APPROVED['tra_loi'], 1.0))

    def test_unapproved_entries_are_never_served(self):
        self.assertIsNone(self.bank().lookup('Mức đóng tự nguyện bao nhiêu?'))

    def test_similar_meaning_is_served_only_above_the_safety_margin(self):
        vectors = {'Lao động nữ sinh con được nghỉ bao lâu?': [1.0, 0.0],
                   'Sinh con nghỉ mấy tháng?': [0.95, 0.312], 'Sinh non thì nghỉ thế nào?': [0.9, 0.436]}
        bank = self.bank(embed=lambda texts: [vectors[t] for t in texts])
        self.assertEqual(bank.lookup('Sinh con nghỉ mấy tháng?').id, 'thai-san')
        self.assertIsNone(bank.lookup('Sinh non thì nghỉ thế nào?'))

    def test_similar_question_with_different_numbers_is_not_served(self):
        from answer_bank import AnswerBank
        from tests.test_answer_bank import write_bank
        write_bank(self.path, [dict(APPROVED, cau_hoi_mau=['Tuổi nghỉ hưu năm 2026 là bao nhiêu?'])])
        vectors = {'Tuổi nghỉ hưu năm 2026 là bao nhiêu?': [1.0, 0.0], 'Tuổi nghỉ hưu năm 2030 là bao nhiêu?': [0.96, 0.28],
                   'Năm 2026 bao nhiêu tuổi được về hưu?': [0.94, 0.341]}
        bank = AnswerBank(self.path, embed=lambda texts: [vectors[t] for t in texts])
        self.assertIsNone(bank.lookup('Tuổi nghỉ hưu năm 2030 là bao nhiêu?'))
        self.assertEqual(bank.lookup('Năm 2026 bao nhiêu tuổi được về hưu?').id, 'thai-san')

    def test_edited_file_is_reloaded_without_restart(self):
        bank = self.bank()
        self.assertIsNone(bank.lookup('Mức đóng tự nguyện bao nhiêu?'))
        write_bank(self.path, [APPROVED, dict(DRAFT, trang_thai='da_duyet', nguoi_duyet='Huy', ngay_duyet='2026-11-15')])
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertEqual(bank.lookup('Mức đóng tự nguyện bao nhiêu?').id, 'nhap')

    def test_missing_file_means_empty_bank(self):
        from answer_bank import AnswerBank
        self.assertIsNone(AnswerBank(Path(self.dir.name) / 'none.json').lookup('Bất kỳ'))

    def test_invalid_entries_are_reported(self):
        from answer_bank import validate
        problems = validate([APPROVED, {'id': 'x', 'cau_hoi_mau': [], 'tra_loi': '', 'trang_thai': 'ok'},
                             dict(APPROVED, nguoi_duyet='')])
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any('x' in p for p in problems))

    def test_broken_file_keeps_last_good_bank(self):
        bank = self.bank()
        self.assertIsNotNone(bank.lookup('Lao động nữ sinh con được nghỉ bao lâu?'))
        self.path.write_text('{hỏng', encoding='utf-8')
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertEqual(bank.lookup('Lao động nữ sinh con được nghỉ bao lâu?').id, 'thai-san')


class PersonalCaseTests(unittest.TestCase):
    def test_own_numbers_make_a_personal_case(self):
        from question_text import is_personal_case
        self.assertTrue(is_personal_case('Tôi là nữ 56 tuổi, đóng 16 năm có được lương hưu không?'))
        self.assertTrue(is_personal_case('Mẹ tôi đóng mười lăm năm thì được bao nhiêu?'))
        self.assertTrue(is_personal_case('Lương em 8 triệu thì đóng bao nhiêu?'))

    def test_general_questions_with_a_year_are_not_personal(self):
        from question_text import is_personal_case
        self.assertFalse(is_personal_case('Tuổi nghỉ hưu của lao động nam năm 2026 là bao nhiêu?'))
        self.assertFalse(is_personal_case('Tôi muốn hỏi mức đóng bảo hiểm xã hội tự nguyện'))


if __name__ == '__main__':
    unittest.main()
