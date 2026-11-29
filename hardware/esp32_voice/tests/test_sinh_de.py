"""Kiểm thử bộ đề M3, không dùng đáp án tính sẵn của Emily làm oracle."""
import importlib
import importlib.util
import json
from pathlib import Path
from random import Random
import re
import subprocess
import sys
import tempfile
import unittest


class SinhDeTests(unittest.TestCase):
    def module(self, name):
        try:
            spec = importlib.util.find_spec('eval.sinh_de.' + name)
        except ModuleNotFoundError:
            spec = None
        self.assertIsNotNone(spec, 'Chưa triển khai module ' + name)
        return importlib.import_module('eval.sinh_de.' + name)

    def test_bien_the_giu_nguyen_so(self):
        mod = self.module('bien_the')
        text = ('Chị 32 tuổi, đóng bảo hiểm xã hội 22 năm, lương 12.500.000 đồng, '
                'nghỉ từ 01/07/2026, tỷ lệ 49%, con 3 tuổi có được không?')
        for seed in range(200):
            for operation in (mod.viet_tat, mod.sai_chinh_ta):
                result = operation(text, Random(seed))
                self.assertEqual(re.findall(r'\d+', text), re.findall(r'\d+', result))
            result, kinds = mod.bien_the(text, Random(seed), 'chị')
            self.assertEqual(re.findall(r'\d+', text), re.findall(r'\d+', result))
            self.assertTrue(set(kinds) <= {'khong_dau', 'viet_tat', 'sai_chinh_ta', 'chao_hoi'})
        self.assertEqual(mod.bo_dau('Đóng bảo hiểm, được chứ?'), 'Dong bao hiem, duoc chu?')

    def test_oracle_ty_le_huu(self):
        mod = self.module('khung_huu_tri')
        for sex, years, expected in [('nam', 22, 49), ('nữ', 25, 65), ('nam', 17, 42),
                                     ('nam', 40, 75), ('nữ', 40, 75)]:
            with self.subTest(sex=sex, years=years):
                self.assertEqual(mod.ty_le_huu(sex, years), expected)

    def test_oracle_cac_moc_luat(self):
        huu = self.module('khung_huu_tri')
        che_do = self.module('khung_che_do')
        # Điều 169.2: 2021 nam 60t3, mỗi năm +3 tháng => 2026 là 61t6.
        self.assertEqual(huu.tuoi_huu_thang('nam', 2026), 738)
        self.assertEqual(huu.tuoi_huu_thang('nam', 2027), 741)
        self.assertEqual(huu.tuoi_huu_thang('nữ', 2026), 684)
        self.assertEqual(huu.tuoi_huu_thang('nam', 2028), 744)
        self.assertEqual(huu.tuoi_huu_thang('nữ', 2035), 720)
        for months, expected in [(12, 3), (36, 3), (47, 3), (48, 4), (200, 12)]:
            self.assertEqual(huu.thang_that_nghiep(months), expected)
        for birth, order, expected in [('2026-06-30', 2, 6), ('2026-07-01', 2, 7),
                                       ('2027-01-01', 1, 6), ('2027-01-01', 3, 6)]:
            self.assertEqual(che_do.thang_nghi_sinh(birth, order), expected)
        for years, heavy, expected in [(14, False, 30), (15, False, 40),
                                        (30, False, 60), (29, True, 50), (30, True, 70)]:
            self.assertEqual(che_do.ngay_om(years, heavy), expected)
        self.assertEqual(che_do.tien_om(12000000, 8), 3000000)

    def test_cha_nghi_sinh_va_ngay_hieu_luc(self):
        mod = self.module('khung_che_do')
        for birth, order, count, surgery, premature, expected in [
            ('2026-06-30', 2, 1, False, False, 5),
            ('2026-07-01', 2, 1, False, False, 10),
            ('2026-07-01', 1, 1, True, False, 7),
            ('2027-01-01', 1, 1, False, True, 7),
            ('2026-06-30', 1, 2, False, False, 10),
            ('2026-07-01', 1, 2, True, False, 14),
            ('2027-01-01', 1, 3, False, False, 13),
            ('2027-01-01', 1, 3, True, False, 17),
        ]:
            with self.subTest(birth=birth, count=count, order=order):
                self.assertEqual(mod.ngay_cha(birth, order, count, surgery, premature), expected)

    def test_chan_mang_thuc_su_trong_tien_trinh_runner(self):
        code = ("from eval.sinh_de.tang_a import _install_network_guard; "
                "import socket; _install_network_guard(); "
                "socket.create_connection(('example.com',443))")
        proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('Tầng A cấm kết nối mạng/mô hình', proc.stderr)

    def test_lich_su_giu_noi_dung_trong_memory_that(self):
        runner = self.module('tang_a')
        history = [{'role': 'user', 'content': 'Tôi là nam, đóng BHXH 22 năm.'},
                   {'role': 'assistant', 'content': 'Bạn hỏi tỷ lệ lương hưu?'}]
        memory = runner._memory_from_history(history)
        self.assertEqual(memory.get('m3'), [('Tôi là nam, đóng BHXH 22 năm.',
                                           'Bạn hỏi tỷ lệ lương hưu?')])

    def test_ngay_thai_san_trong_hieu_luc_nguon_oracle(self):
        frames = self.module('khung_che_do').KHUNG
        for frame in frames:
            if frame.chu_de == 'thai_san':
                for seed in range(50):
                    self.assertGreaterEqual(frame.sinh(Random(seed))['ngay_sinh'], '2025-07-01')

    def test_oracle_doc_lap_voi_emily(self):
        code = ("import sys; import eval.sinh_de.khung; "
                "bad=[n for n in sys.modules if n.endswith('_facts') "
                "or n in ('adaptive_rag','retirement_age','unemployment_fact')]; "
                "assert not bad, bad")
        proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_moi_khung_co_cau_va_dap_an(self):
        frames = self.module('khung').KHUNG
        self.assertGreaterEqual(len(frames), 40)
        self.assertEqual(len(frames), len({frame.id for frame in frames}))
        for frame in frames:
            with self.subTest(frame=frame.id):
                self.assertTrue(3 <= len(frame.mau) <= 8)
                for seed in range(5):
                    slots = frame.sinh(Random(seed))
                    for template in frame.mau:
                        self.assertTrue(template.format(**slots).strip())
                    oracle = frame.dap_an(slots)
                    self.assertTrue(oracle['phai_co'])
                    self.assertTrue(all(group and all(isinstance(x, str) and x for x in group)
                                        for group in oracle['phai_co']))
                    self.assertIsInstance(oracle['khong_duoc_co'], list)
                    self.assertTrue(oracle['dieu'])
                    self.assertTrue(oracle['can_biet'])

    def test_sinh_2000_cau_tai_lap_can_bang(self):
        mod = self.module('sinh')
        rows = list(mod.sinh_cau(2000, seed=13))
        self.assertEqual(rows, list(mod.sinh_cau(2000, seed=13)))
        self.assertEqual(len(rows), 2000)
        self.assertEqual(len({row['question'] for row in rows}), 2000)
        counts = {}
        for row in rows:
            self.assertTrue({'id', 'khung', 'chu_de', 'question', 'history', 'kieu',
                             'slots', 'phai_co', 'khong_duoc_co', 'dieu', 'can_biet'} <= row.keys())
            counts[row['khung']] = counts.get(row['khung'], 0) + 1
        self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)
        self.assertTrue(any(row['history'] for row in rows))

    def test_cham_so_co_bien(self):
        mod = self.module('tang_a')
        self.assertTrue(mod.chua('Trợ cấp 1.200.000 đồng, tỷ lệ 49 phần trăm', '1200000'))
        self.assertTrue(mod.chua('Tỷ lệ 49 %', '49%'))
        self.assertFalse(mod.chua('Tỷ lệ 149%', '49%'))
        self.assertFalse(mod.chua('Tỷ lệ 49,5%', '49%'))
        self.assertFalse(mod.chua('Tỷ lệ 149%', '49'))
        self.assertFalse(mod.chua('Tỷ lệ 49,5%', '49'))
        self.assertFalse(mod.chua('Trợ cấp 11200000 đồng', '1200000'))

    def test_so_trong_trich_luat_khong_che_ket_luan_sai(self):
        mod = self.module('tang_a')
        fact = ('Theo Điều 53: sinh thường 05 ngày; sinh dưới 32 tuần 07 ngày. '
                'Như vậy, người chồng được nghỉ 05 ngày làm việc vì vợ sinh thường.')
        missing, _ = mod._score(mod._noi_dung_cham([fact]), [['7 ngày', '07 ngày']], [])
        self.assertTrue(missing)
        missing, _ = mod._score(mod._noi_dung_cham([fact]), [['5 ngày', '05 ngày']], [])
        self.assertFalse(missing)
        self.assertTrue(mod.chua(fact, '07 ngày'))  # Vẫn lưu chỉ số toàn văn riêng.

    def test_han_nop_giu_quy_tac_ba_thang_khi_ket_luan_la_ngay(self):
        mod = self.module('tang_a')
        fact = ('Theo Điều 38, hồ sơ phải nộp trong 03 tháng kể từ nghỉ việc. '
                'Như vậy, nghỉ việc ngày 11/9/2027 thì nộp đến hết ngày 11/12/2027.')
        missing, _ = mod._score(mod._noi_dung_cham([fact], 'han_nop'), [['3 tháng']], [])
        self.assertFalse(missing)

    def test_tang_a_200_cau_khong_goi_mang(self):
        mod = self.module('sinh')
        runner = self.module('tang_a')
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'de.jsonl'
            dest = Path(tmp) / 'ket_qua.json'
            source.write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n'
                                      for x in mod.sinh_cau(200, seed=1)), encoding='utf-8')
            proc = subprocess.run([sys.executable, '-m', 'eval.sinh_de.tang_a',
                                   '--in', str(source), '--out', str(dest), '--workers', '1'],
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(dest.read_text())
            self.assertEqual(report['tong']['n'], 200)
            self.assertEqual(report['tong']['loi_thuc_thi'], 0)
            self.assertTrue(report['meta']['khong_goi_mo_hinh'])
            self.assertTrue(report['meta']['chan_mang'])
            self.assertEqual(sum(x['n'] for x in report['theo_khung'].values()), 200)
            self.assertTrue(all(len(x) <= 50 for x in report['vi_du'].values()))

    def test_ngoai_pham_vi_khong_gia_lap_tu_choi_tu_rag(self):
        runner = self.module('tang_a')
        row = dict(id='probe', khung='probe', chu_de='ngoai_pham_vi',
                   question='Giải phương trình bậc hai giúp tôi', history=[], kieu=[], slots={},
                   phai_co=[['ngoài phạm vi', 'chỉ hỗ trợ']], khong_duoc_co=[], dieu=['Phạm vi'],
                   can_biet='tu_choi')
        result = runner.danh_gia(row)
        self.assertTrue(result['goi_rag'])
        self.assertFalse(result['tu_choi'])

    def test_quan_sat_du_moi_nguon_facts_ke_ca_tu_tuat(self):
        runner = self.module('tang_a')
        row = dict(id='tu_tuat', khung='probe', chu_de='tu_tuat',
                   question='Người đang hưởng lương hưu mất, trợ cấp mai táng bao nhiêu?',
                   history=[], kieu=[], slots={}, phai_co=[['10 lần']], khong_duoc_co=[],
                   dieu=['Điều 85'], can_biet='bao_nhieu_tien')
        result = runner.danh_gia(row)
        self.assertIsNone(result['loi_thuc_thi'])
        self.assertEqual(len(result['facts']), len(result['nguon_facts']))


if __name__ == '__main__':
    unittest.main()
