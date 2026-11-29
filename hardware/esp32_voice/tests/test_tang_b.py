"""Chấm chunk giả, không import torch, Qdrant hay mô hình."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from eval.sinh_de import tang_b
from eval.sinh_de.tang_b import cham_chunks, cung_cau_hinh, lay_mau, main, tong_hop


def chunk(dieu, score=0.8, source='luat.docx'):
    original = SimpleNamespace(dieu=dieu, source_file=source, rerank_score=score,
                               chunk_id=dieu)
    return SimpleNamespace(original=original)


class ChamChunksTests(unittest.TestCase):
    def test_trung_va_hang_dau_mot_based(self):
        result = cham_chunks([chunk('Điều 6. Khác', 0.95),
                              chunk('Điều 66. Mức hưởng', 0.7)], ['Điều 66'])
        self.assertTrue(result['trung_dieu'])
        self.assertEqual(result['hang_dau'], 2)
        self.assertEqual(result['diem_cao_nhat'], 0.95)

    def test_khong_nham_so_dieu_va_phai_co_dau_cham(self):
        for heading in ['Điều 660. Sai', 'Điều 6. Sai', 'Theo Điều 66. Sai',
                        'Điều 66a. Sai', 'Điều 66 không có dấu chấm']:
            with self.subTest(heading=heading):
                result = cham_chunks([chunk(heading)], ['Điều 66'])
                self.assertFalse(result['trung_dieu'])
                self.assertIsNone(result['hang_dau'])

    def test_nhan_khoan_va_nhieu_dieu(self):
        result = cham_chunks([chunk('Điều 67. Trợ cấp', 0.5)],
                             ['Khoản 1 Điều 66 Luật 41/2024/QH15',
                              'Điều 67 Luật 41/2024/QH15'])
        self.assertEqual(result['hang_dau'], 1)

    def test_payload_va_chunk_truc_tiep(self):
        payload = {'payload': {'dieu': 'Điều 66. Mức hưởng',
                               'source_file': '41.docx'}, 'rerank_score': 0.4}
        self.assertEqual(cham_chunks([payload], ['Điều 66'])['hang_dau'], 1)
        direct = chunk('Điều 66. Mức hưởng').original
        self.assertEqual(cham_chunks([direct], ['Điều 66'])['hang_dau'], 1)

    def test_nhan_gop_nhieu_so_dieu(self):
        result = cham_chunks([chunk('Điều 30. Hiệu lực thi hành')],
                             ['Khoản 1 Điều 53; Điều 139 BLLĐ; Điều 29,30 Luật 113/2025/QH15'])
        self.assertTrue(result['trung_dieu'])
        # Không được lấy 113, 2025 hay 15 trong số hiệu luật làm điều luật.
        for number in (113, 2025, 15):
            self.assertFalse(cham_chunks([chunk(f'Điều {number}. Khác')],
                                         ['Điều 29,30 Luật 113/2025/QH15'])['trung_dieu'])

    def test_rong_va_diem_am(self):
        result = cham_chunks([], ['Điều 66'])
        self.assertEqual(result, {'trung_dieu': False, 'hang_dau': None,
                                  'diem_cao_nhat': None})
        self.assertEqual(cham_chunks([chunk('Điều 1. A', -2)], [])
                         ['diem_cao_nhat'], -2)

    def test_tieu_chi_chi_so_dieu_khong_am_tham_cham_ten_van_ban(self):
        self.assertTrue(cham_chunks([chunk('Điều 66. Khác', source='khac.docx')],
                                   ['Điều 66 Luật 41/2024/QH15'])['trung_dieu'])


class SamplingAndSummaryTests(unittest.TestCase):
    def test_resume_khong_so_ghi_chu_nhung_phai_khop_thuat_toan_va_dtype(self):
        left = {'profile': 'gpu', 'reranker_device': 'cpu', 'reranker_dtype': 'float32',
                'ghi_chu': ['OOM khi predict']}
        right = dict(left, ghi_chu=['CPU do thiếu VRAM khi nạp'])
        self.assertTrue(cung_cau_hinh(left, right))
        self.assertFalse(cung_cau_hinh(left, dict(right, reranker_dtype='float16')))
        self.assertFalse(cung_cau_hinh(left, dict(right, profile='laptop')))

    def test_toan_history_va_resume_da_du_ket_qua_khong_nap_pipeline(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            source = Path(directory) / 'A.jsonl'
            output = Path(directory) / 'B.json'
            source.write_text(json.dumps({'id': '1', 'question': 'Còn tôi?', 'dieu': ['Điều 1'],
                                          'khung': 'a', 'history': [['hỏi', 'đáp']]}))
            argv = ['--in', str(source), '--out', str(output), '--n', '1']
            self.assertEqual(main(argv), 0)
            report = json.loads(output.read_text())
            self.assertEqual(report['n_bo_qua_history'], 1)
            self.assertEqual(report['n_da_chay'], 0)
            self.assertEqual(report['trang_thai'], 'hoan_tat')
            report['trang_thai'] = 'dang_chay'
            report['cau_hinh'] = {'profile': 'đã dựng trước đó'}
            output.write_text(json.dumps(report))
            self.assertEqual(main(argv + ['--resume']), 0)
            self.assertEqual(json.loads(output.read_text())['trang_thai'], 'hoan_tat')

    def test_can_bang_tai_lap_khong_trung_va_bu_khung_thieu(self):
        rows = [{'id': str(i), 'khung': str(i % 3)} for i in range(30)]
        sample = lay_mau(rows, 17, 1)
        counts = [sum(row['khung'] == str(i) for row in sample) for i in range(3)]
        self.assertLessEqual(max(counts) - min(counts), 1)
        self.assertEqual(sample, lay_mau(rows, 17, 1))
        self.assertNotEqual(sample, lay_mau(rows, 17, 2))
        self.assertEqual(len({r['id'] for r in sample}), 17)
        uneven = [{'id': 'short', 'khung': 'a'}] + rows[:10]
        self.assertEqual(len(lay_mau(uneven, 10, 1)), 10)
        self.assertEqual(lay_mau(rows, 0, 1), [])

    def test_top3_mau_so_va_bien_the_nhieu_nhan(self):
        rows = [dict(chu_de='a', khung='x', kieu=['khong_dau', 'viet_tat'],
                     question='q', chunks=[], trung_dieu=True, hang_dau=4,
                     diem_cao_nhat=0.8),
                dict(chu_de='a', khung='y', kieu=[], question='r', chunks=[],
                     trung_dieu=False, hang_dau=None, diem_cao_nhat=None)]
        result = tong_hop(rows)
        self.assertEqual(result['tong']['ty_le_trung_dieu'], 0.5)
        self.assertEqual(result['tong']['ty_le_top_3'], 0)
        self.assertEqual(result['theo_kieu']['khong_dau']['n'], 1)
        self.assertEqual(result['theo_kieu']['goc']['n'], 1)
        self.assertEqual(len(result['vi_du_truot']['a']), 1)


class HttpModeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / 'A.jsonl'
        self.output = Path(self.directory.name) / 'B.json'
        self.rows = [dict(id=str(i), question=f'Câu {i}?', dieu=['Điều 66'],
                          khung='a', chu_de='hưu', kieu=[]) for i in range(3)]
        self.source.write_text('\n'.join(json.dumps(row) for row in self.rows), encoding='utf-8')
        self.argv = ['--in', str(self.source), '--out', str(self.output), '--n', '3']
        local = patch.object(tang_b, 'dung_engine', side_effect=AssertionError('Không nạp mô hình'))
        self.local = local.start()
        self.addCleanup(local.stop)
        priority = patch.object(tang_b, 'ha_uu_tien')
        priority.start()
        self.addCleanup(priority.stop)

    def run_main(self, extra=()):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(self.argv + list(extra))

    def payload(self, text):
        return {'question': text, 'kind': 'lookup', 'chunks': [
            {'dieu': 'Điều 1. Khác', 'file': 'khac.docx', 'score': .95},
            {'dieu': 'Điều 66. Mức hưởng', 'file': '41.docx', 'score': .7}]}

    def test_url_mac_dinh_tuan_tu_cham_va_bao_cao(self):
        calls = []

        def send(url, text):
            calls.append((url, text))
            return self.payload(text)

        with patch.object(tang_b, 'gui_truy_xuat', side_effect=send, create=True):
            self.assertEqual(self.run_main(), 0)
        expected = lay_mau(self.rows, 3, 1)
        self.assertEqual(calls, [('http://127.0.0.1:4040/api/retrieve', row['question'])
                                 for row in expected])
        self.local.assert_not_called()
        report = json.loads(self.output.read_text())
        self.assertEqual(report['n_da_chay'], 3)
        self.assertEqual(report['trang_thai'], 'hoan_tat')
        self.assertEqual(report['tong']['ty_le_trung_dieu'], 1)
        self.assertEqual(report['tong']['ty_le_top_3'], 1)
        for result in report['ket_qua']:
            self.assertEqual(result['hang_dau'], 2)
            self.assertEqual(result['diem_cao_nhat'], .95)
            self.assertEqual(result['chunks'][1]['source_file'], '41.docx')
            self.assertEqual(result['chunks'][1]['diem'], .7)

    def test_url_tuy_chon_loi_http_checkpoint_va_resume(self):
        url = 'http://127.0.0.1:5050/api/retrieve'
        calls = []

        def send(address, text):
            self.assertEqual(address, url)
            calls.append(text)
            if len(calls) == 2:
                raise OSError('Dịch vụ chưa sẵn sàng')
            return self.payload(text)

        with patch.object(tang_b, 'gui_truy_xuat', side_effect=send, create=True):
            self.assertEqual(self.run_main(['--url', url]), 1)
        report = json.loads(self.output.read_text())
        self.assertEqual(report['n_da_chay'], 1)
        self.assertEqual(report['trang_thai'], 'loi')
        checkpoint = self.output.read_bytes()
        with patch.object(tang_b, 'gui_truy_xuat', side_effect=AssertionError('Không gửi HTTP')):
            with self.assertRaises(SystemExit) as exc:
                self.run_main(['--url', url + '/khac', '--resume'])
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(self.output.read_bytes(), checkpoint)
        resumed = []

        def resume_send(address, text):
            self.assertEqual(address, url)
            resumed.append(text)
            return {'question': text, 'kind': 'lookup', 'chunks': []}

        with patch.object(tang_b, 'gui_truy_xuat', side_effect=resume_send, create=True):
            self.assertEqual(self.run_main(['--url', url, '--resume']), 0)
        expected = lay_mau(self.rows, 3, 1)
        self.assertEqual(resumed, [row['question'] for row in expected[1:]])
        report = json.loads(self.output.read_text())
        self.assertEqual(report['n_da_chay'], 3)
        self.assertEqual(report['tong']['trung_dieu'], 1)
        self.assertNotIn('loi', report)
        self.assertEqual(report['ket_qua'][1]['chunks'], [])

    def test_ham_gui_dung_post_json_khong_goi_http_that(self):
        from urllib import request
        payload = self.payload('Hỏi?')
        response = io.BytesIO(json.dumps(payload).encode('utf-8'))
        with patch.object(request, 'urlopen', return_value=response) as open_url:
            result = tang_b.gui_truy_xuat('http://127.0.0.1:4040/api/retrieve', 'Hỏi?')
        self.assertEqual(result, payload)
        req = open_url.call_args.args[0]
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(req.get_header('Content-type'), 'application/json')
        self.assertEqual(json.loads(req.data), {'text': 'Hỏi?'})

    def test_local_chi_dung_khi_co_co_local(self):
        from query_router import classify
        engine = SimpleNamespace(_retrieve=lambda queries, k: SimpleNamespace(chunks=[
            chunk('Điều 66. Mức hưởng')]))
        self.local.side_effect = None
        self.local.return_value = (engine, {'ghi_chu': [], 'reranker_device': 'cpu'})
        with patch.object(tang_b, 'gui_truy_xuat', side_effect=AssertionError('Không gọi HTTP'),
                          create=True):
            self.assertEqual(self.run_main(['--local']), 0)
        self.local.assert_called_once_with(force_cpu=False)
        report = json.loads(self.output.read_text())
        self.assertEqual(report['tong']['trung_dieu'], 3)
        self.assertEqual(report['ket_qua'][0]['kind'], classify(self.rows[0]['question'], False))


if __name__ == '__main__':
    unittest.main()
