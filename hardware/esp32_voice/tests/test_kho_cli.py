import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def write_log(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


class KhoToolTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.bank, self.log = self.root / 'answers.json', self.root / 'log.jsonl'
        self.bank.write_text('[]', encoding='utf-8')
        write_log(self.log, [
            {'tier': 'ai', 'question': 'Mức đóng tự nguyện bao nhiêu?', 'answer': 'Cũ', 'time': '1'},
            {'tier': 'ai', 'question': 'mức đóng tự nguyện bao nhiêu', 'answer': 'Hai mươi hai phần trăm.', 'time': '2'},
            {'tier': 'ai', 'question': 'Sinh con nghỉ bao lâu?', 'answer': 'Sáu tháng.', 'time': '3'},
            {'tier': 'kho', 'question': 'Sinh con nghỉ mấy tháng?', 'kho_id': 'x', 'score': 1.0, 'time': '4'},
            'không phải object'])

    def tearDown(self):
        self.dir.cleanup()

    def run_cli(self, *args):
        from kho_cli import main
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(['--bank', str(self.bank), '--log', str(self.log), *args])
        return code, out.getvalue()

    def entries(self):
        return json.loads(self.bank.read_text(encoding='utf-8'))

    def test_log_groups_repeated_ai_questions_most_frequent_first(self):
        from kho_cli import log_summary
        rows = log_summary(self.log, [])
        self.assertEqual([(r['count'], r['answer']) for r in rows],
                         [(2, 'Hai mươi hai phần trăm.'), (1, 'Sáu tháng.')])

    def test_questions_already_in_the_bank_are_hidden(self):
        from kho_cli import log_summary
        rows = log_summary(self.log, [{'cau_hoi_mau': ['Sinh con nghỉ bao lâu?']}])
        self.assertEqual([r['question'] for r in rows], ['mức đóng tự nguyện bao nhiêu'])

    def test_draft_uses_latest_ai_answer_and_is_not_served(self):
        code, _ = self.run_cli('draft', 'Mức đóng tự nguyện bao nhiêu?')
        entry = self.entries()[0]
        self.assertEqual(code, 0)
        self.assertEqual((entry['trang_thai'], entry['tra_loi']), ('nhap', 'Hai mươi hai phần trăm.'))
        self.assertEqual(entry['id'], 'muc-dong-tu-nguyen-bao-nhieu')

    def test_approve_records_reviewer_and_date(self):
        self.run_cli('draft', 'Sinh con nghỉ bao lâu?')
        code, _ = self.run_cli('approve', 'sinh-con-nghi-bao-lau', '--by', 'Huy', '--date', '2026-11-15')
        entry = self.entries()[0]
        self.assertEqual(code, 0)
        self.assertEqual((entry['trang_thai'], entry['nguoi_duyet'], entry['ngay_duyet']),
                         ('da_duyet', 'Huy', '2026-11-15'))

    def test_unknown_id_fails_without_changing_the_file(self):
        code, out = self.run_cli('approve', 'khong-co', '--by', 'Huy')
        self.assertEqual((code, self.entries()), (1, []))
        self.assertIn('khong-co', out)

    def test_check_reports_invalid_bank(self):
        self.bank.write_text(json.dumps([{'id': 'x'}]), encoding='utf-8')
        code, out = self.run_cli('check')
        self.assertEqual(code, 1)
        self.assertIn('thiếu tra_loi', out)


if __name__ == '__main__':
    unittest.main()
