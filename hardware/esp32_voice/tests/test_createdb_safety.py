import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.rag_env import skip_without_rag_venv

skip_without_rag_venv()

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'rag_system'))
with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}):
    import createDB


def collection_info(size=384, sparse=True):
    return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(
        vectors={'dense': SimpleNamespace(size=size)},
        sparse_vectors={'sparse': SimpleNamespace()} if sparse else {},
    )))


def sample_chunks():
    return createDB.chunk_text(
        'Điều 5. Quyền của người tham gia bảo hiểm\n'
        '1. Người lao động được hưởng chế độ theo quy định.\n'
        'a) Được cung cấp thông tin đầy đủ về quyền lợi.\n'
        '2. Người tham gia được bảo lưu thời gian đóng bảo hiểm.',
        'sample.docx',
    )


class CollectionSafetyTests(unittest.TestCase):
    def client(self, existing=True, size=384, sparse=True):
        client = Mock()
        client.get_collections.return_value = SimpleNamespace(collections=(
            [SimpleNamespace(name=createDB.COLLECTION_NAME)] if existing else []
        ))
        client.get_collection.return_value = collection_info(size, sparse)
        return client

    def test_wrong_dimension_raises_without_deleting(self):
        client = self.client()
        with self.assertRaises(RuntimeError) as raised:
            createDB.ensure_collection(client, True, 768)
        for detail in (createDB.COLLECTION_NAME, '384', '768'):
            self.assertIn(detail, str(raised.exception))
        client.delete_collection.assert_not_called()
        client.create_collection.assert_not_called()

    def test_missing_sparse_raises_without_deleting(self):
        client = self.client(size=768, sparse=False)
        with self.assertRaises(RuntimeError):
            createDB.ensure_collection(client, True, 768)
        client.delete_collection.assert_not_called()
        client.create_collection.assert_not_called()

    def test_matching_collection_is_unchanged(self):
        client = self.client(size=768)
        createDB.ensure_collection(client, True, 768)
        client.delete_collection.assert_not_called()
        client.create_collection.assert_not_called()

    def test_new_collection_uses_model_dimension(self):
        client = self.client(existing=False)
        createDB.ensure_collection(client, True, 768)
        kwargs = client.create_collection.call_args.kwargs
        self.assertEqual(kwargs['vectors_config']['dense'].size, 768)
        self.assertEqual(kwargs['vectors_config']['dense'].distance.value, 'Cosine')
        self.assertIn('sparse', kwargs['sparse_vectors_config'])
        client.delete_collection.assert_not_called()


class ChunkTests(unittest.TestCase):
    def test_article_keeps_two_clauses_and_article_headers(self):
        chunks = sample_chunks()
        self.assertEqual(len(chunks), 2)
        self.assertEqual([c.khoan for c in chunks], [
            '1. Người lao động được hưởng chế độ theo quy định.',
            '2. Người tham gia được bảo lưu thời gian đóng bảo hiểm.',
        ])
        for chunk in chunks:
            self.assertTrue(chunk.raw_text.startswith('Điều 5.'))
        self.assertIn('a) Được cung cấp', chunks[0].raw_text)
        self.assertEqual(createDB.build_point(chunks[0], False).payload['khoan'], chunks[0].khoan)

    def test_load_file_chunks_uses_original_basename(self):
        with patch.object(createDB, 'read_file', return_value=sample_chunks()[0].raw_text):
            chunks = createDB.load_file_chunks(Path('/tmp/nested/original.doc'))
        self.assertEqual(chunks[0].source_file, 'original.doc')
        self.assertIn('[Nguồn: original.doc |', chunks[0].text)


class AttachedFormTests(unittest.TestCase):
    """10/12/2026: mẫu biểu sau chữ ký mang nhãn Điều cuối ("Điều 2. Hiệu lực thi hành" của QĐ 688)."""

    SIGNED = ('Điều 2. Hiệu lực thi hành\n'
              '1. Quyết định này có hiệu lực thi hành từ ngày 01/7/2021.\n'
              '2. Trưởng Ban Quản lý Thu chịu trách nhiệm thi hành Quyết định này.\n'
              '[BẢNG]\n'
              'Cột 1: Nơi nhận: - Như Điều 2; - Lưu: VT | Cột 2: KT. TỔNG GIÁM ĐỐC\n')

    def test_form_table_after_signature_is_labelled_by_its_number(self):
        text = self.SIGNED + ('[BẢNG]\n'
                              'Cột 1: Mẫu số 01 (Ban hành kèm theo Quyết định số 688/QĐ-BHXH ngày 12/7/2021)\n'
                              'Số lao động không thuộc đối tượng phải tham gia BHXH, BHYT bắt buộc: người thử việc\n')
        chunks = createDB.chunk_text(text, 'qd.doc')
        form = [c for c in chunks if 'thử việc' in c.raw_text]
        self.assertEqual([c.dieu for c in form], ['Mẫu số 01'])
        self.assertIn('Ban hành kèm theo Quyết định số 688', form[0].raw_text)
        signature = [c for c in chunks if 'Nơi nhận' in c.raw_text]
        self.assertEqual([c.dieu for c in signature], ['Điều 2. Hiệu lực thi hành'])
        last = [c for c in chunks if 'Trưởng Ban Quản lý Thu' in c.raw_text]
        self.assertEqual([(c.dieu, c.khoan[:2]) for c in last], [('Điều 2. Hiệu lực thi hành', '2.')])

    def test_text_after_signature_takes_the_form_title(self):
        text = self.SIGNED + ('MẪU PHIẾU THANH TOÁN CHẾ ĐỘ TRỢ CẤP\n'
                              '(Ban hành kèm theo Thông tư liên tịch số 11/2014/TTLT-BQP-BNV-BLĐTBXH-BTC)\n'
                              'Tiền lương tháng bình quân 05 năm cuối là: ................\n')
        chunks = createDB.chunk_text(text, 'ttlt.doc')
        tail = [c for c in chunks if 'bình quân' in c.raw_text]
        self.assertEqual([c.dieu for c in tail], ['MẪU PHIẾU THANH TOÁN CHẾ ĐỘ TRỢ CẤP'])
        self.assertIn('MẪU PHIẾU THANH TOÁN', tail[0].raw_text)

    def test_one_row_form_title_table_joins_the_form_body(self):
        text = self.SIGNED + ('[BẢNG]\n'
                              'Cột 1: Mẫu số 02 (Ban hành kèm theo Quyết định số 688/QĐ-BHXH ngày 12/7/2021)\n'
                              '[BẢNG]\n'
                              'Tổng số lao động: 25 | Đang tham gia BHXH bắt buộc: 20 | Chưa tham gia: 5\n'
                              '[BẢNG]\n'
                              'Cột 1: Tên đơn vị: Công ty A | Cột 2: Mẫu số 03\n'
                              'Số tiền nợ BHXH, BHYT, BHTN của đơn vị: 120.000.000 đồng\n')
        chunks = createDB.chunk_text(text, 'qd.doc')
        body = [c for c in chunks if 'Tổng số lao động' in c.raw_text]
        self.assertEqual([c.dieu for c in body], ['Mẫu số 02'])
        self.assertIn('Ban hành kèm theo Quyết định số 688', body[0].raw_text)
        debt = [c for c in chunks if 'Số tiền nợ' in c.raw_text]
        self.assertEqual([c.dieu for c in debt], ['Mẫu số 03'])

    def test_untitled_content_after_signature_gets_neutral_label(self):
        text = self.SIGNED + ('[BẢNG]\n'
                              '3. Cá nhân: Gọi chung cho người lao động đề nghị giải quyết hưởng chế độ thai sản\n')
        chunks = createDB.chunk_text(text, 'qd.docx')
        tail = [c for c in chunks if 'Cá nhân' in c.raw_text]
        self.assertEqual([c.dieu for c in tail], [createDB.ATTACHED_LABEL])

    def test_attached_regulation_keeps_its_articles(self):
        text = self.SIGNED + ('QUY TRÌNH GIẢI QUYẾT HƯỞNG CÁC CHẾ ĐỘ BẢO HIỂM XÃ HỘI\n'
                              'Điều 1. Phạm vi áp dụng\n'
                              'Quy trình này hướng dẫn việc giải quyết hưởng các chế độ bảo hiểm xã hội.\n')
        chunks = createDB.chunk_text(text, 'qd.docx')
        scope = [c for c in chunks if 'Quy trình này hướng dẫn' in c.raw_text]
        self.assertEqual([c.dieu for c in scope], ['Điều 1. Phạm vi áp dụng'])

    def test_article_inside_appendix_form_stays_in_the_appendix(self):
        text = ('Điều 72. Trách nhiệm thi hành\n'
                'Các Bộ trưởng chịu trách nhiệm thi hành Nghị định này.\n'
                'Phụ lục II. MẪU HỢP ĐỒNG KHÁM BỆNH, CHỮA BỆNH BẢO HIỂM Y TẾ\n'
                'Điều 1. Thỏa thuận thanh lý Hợp đồng\n'
                'Hai bên thống nhất thanh lý hợp đồng khám bệnh, chữa bệnh bảo hiểm y tế số ....\n')
        chunks = createDB.chunk_text(text, 'nd.docx')
        form = [c for c in chunks if 'Hai bên thống nhất' in c.raw_text]
        self.assertEqual([c.dieu for c in form], ['Phụ lục II. MẪU HỢP ĐỒNG KHÁM BỆNH, CHỮA BỆNH BẢO HIỂM Y TẾ'])
        self.assertIn('Điều 1. Thỏa thuận thanh lý Hợp đồng', form[0].raw_text)

    def test_chapter_inside_appendix_restores_articles(self):
        text = ('Điều 5. Hiệu lực thi hành\n'
                'Nghị định này có hiệu lực từ ngày ký ban hành.\n'
                'Phụ lục. QUY CHẾ PHỐI HỢP\n'
                'Chương I. QUY ĐỊNH CHUNG\n'
                'Điều 1. Phạm vi điều chỉnh\n'
                'Quy chế này quy định việc phối hợp giữa các cơ quan.\n')
        chunks = createDB.chunk_text(text, 'nd.docx')
        rule = [c for c in chunks if 'Quy chế này quy định' in c.raw_text]
        self.assertEqual([c.dieu for c in rule], ['Điều 1. Phạm vi điều chỉnh'])


class AppendixAndTableHeaderTests(unittest.TestCase):
    def test_appendix_gets_its_own_heading(self):
        text = ('Điều 9. Trách nhiệm hướng dẫn thi hành\n'
                'Các Bộ trưởng chịu trách nhiệm thi hành Nghị định này và hướng dẫn cụ thể.\n'
                'Phụ lục I\n'
                'THỜI ĐIỂM HƯỞNG   LƯƠNG HƯU THEO THÁNG NĂM SINH \t \n'
                '[BẢNG]\n'
                'Tháng sinh: 1 | Năm sinh: 1961 | Tuổi nghỉ hưu: 60 tuổi 3 tháng | Tháng hưởng: 5\n')
        chunks = createDB.chunk_text(text, 'nd.docx')
        table = [c for c in chunks if c.chunk_type == 'table']
        self.assertEqual(len(table), 1)
        self.assertEqual(table[0].dieu, 'Phụ lục I. THỜI ĐIỂM HƯỞNG LƯƠNG HƯU THEO THÁNG NĂM SINH')
        self.assertEqual({c.dieu for c in chunks if c.chunk_type == 'legal'},
                         {'Điều 9. Trách nhiệm hướng dẫn thi hành'})

    def test_appendix_right_after_a_table_starts_a_new_section(self):
        text = ('Điều 9. Trách nhiệm hướng dẫn thi hành\n'
                'Các Bộ trưởng chịu trách nhiệm thi hành Nghị định này và hướng dẫn cụ thể.\n'
                '[BẢNG]\n'
                'Cột 1: Nơi nhận: Ban Bí thư Trung ương Đảng | Cột 2: TM. CHÍNH PHỦ\n'
                'Phụ lục I\n'
                'LỘ TRÌNH TUỔI NGHỈ HƯU\n'
                '[BẢNG]\n'
                'Năm nghỉ hưu: 2026 | Tuổi nghỉ hưu: 61 tuổi 6 tháng | Lao động nữ: 56 tuổi 8 tháng\n')
        tables = [c for c in createDB.chunk_text(text, 'nd.docx') if c.chunk_type == 'table']
        self.assertEqual([c.dieu for c in tables],
                         ['Điều 9. Trách nhiệm hướng dẫn thi hành', 'Phụ lục I. LỘ TRÌNH TUỔI NGHỈ HƯU'])
        self.assertNotIn('Phụ lục', tables[0].raw_text)

    def test_appendix_reference_in_a_sentence_is_not_a_heading(self):
        text = ('Điều 3. Mức lương tối thiểu\n'
                'Phụ lục I ban hành kèm theo Nghị định này quy định danh mục địa bàn các vùng.\n')
        chunks = createDB.chunk_text(text, 'nd.docx')
        self.assertEqual({c.dieu for c in chunks}, {'Điều 3. Mức lương tối thiểu'})

    @staticmethod
    def table(rows):
        doc = __import__('docx').Document()
        table = doc.add_table(rows=len(rows), cols=len(rows[0]))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                table.cell(r, c).text = value
        return table

    def test_multi_row_header_is_combined(self):
        text = createDB.serialize_table(self.table([
            ['Lao động nam', 'Lao động nam', 'Lao động nam'],
            ['Thời điểm sinh', 'Thời điểm sinh', 'Tuổi nghỉ hưu'],
            ['Tháng', 'Năm', 'Tuổi nghỉ hưu'],
            ['1', '1961', '60 tuổi 3 tháng'],
        ]))
        self.assertEqual(text.splitlines(), [
            '[BẢNG]',
            'Lao động nam - Thời điểm sinh - Tháng: 1 | Lao động nam - Thời điểm sinh - Năm: 1961'
            ' | Lao động nam - Tuổi nghỉ hưu: 60 tuổi 3 tháng',
        ])

    def test_single_header_and_text_tables_are_unchanged(self):
        self.assertEqual(createDB.serialize_table(self.table([
            ['Vùng', 'Mức lương tối thiểu tháng'], ['Vùng I', '5.310.000']])).splitlines(),
            ['[BẢNG]', 'Vùng: Vùng I | Mức lương tối thiểu tháng: 5.310.000'])
        self.assertEqual(createDB.serialize_table(self.table([
            ['Tỉnh', 'Địa bàn'], ['Hà Nội', 'Vùng I gồm các phường'], ['Huế', 'Vùng II gồm']])).splitlines(),
            ['[BẢNG]', 'Tỉnh: Hà Nội | Địa bàn: Vùng I gồm các phường', 'Tỉnh: Huế | Địa bàn: Vùng II gồm'])


class EmbeddingTests(unittest.TestCase):
    def test_sparse_document_encoding_normalizes_only_the_model_input(self):
        import unicodedata
        chunk = sample_chunks()[0]
        chunk.raw_text = unicodedata.normalize('NFD', 'bảo hiểm xã hội')
        dense, sparse = Mock(), Mock()
        dense.encode.return_value = np.array([[1., 2.]])
        sparse.embed.return_value = [SimpleNamespace(indices=np.array([2]), values=np.array([1.]))]
        with patch.dict(os.environ, {'EMBED_DEVICE': 'cpu'}):
            createDB.embed_chunks([chunk], dense, sparse)
        self.assertEqual(list(sparse.embed.call_args.args[0]), ['bảo hiểm xã hội'])
        self.assertEqual(dense.encode.call_args.args[0], [chunk.raw_text])

    def test_cuda_oom_retries_batch_and_later_calls_on_cpu(self):
        chunks = sample_chunks()
        model = Mock()
        model.encode.side_effect = [
            torch.OutOfMemoryError('test CUDA OOM'),
            np.array([[1., 2.]]), np.array([[3., 4.]]), np.array([[5., 6.]]),
        ]
        sparse = Mock()
        sparse.embed.return_value = [
            SimpleNamespace(indices=np.array([2]), values=np.array([0.5])),
            SimpleNamespace(indices=np.array([3]), values=np.array([0.6])),
        ]
        with patch.dict(os.environ, {'EMBED_DEVICE': 'cuda', 'EMBED_BATCH_SIZE': '1'}), \
                patch.object(torch.cuda, 'empty_cache') as empty_cache:
            createDB.embed_chunks(chunks, model, sparse)
            createDB.embed_chunks(sample_chunks()[:1], model, None)
        self.assertEqual([call.kwargs['device'] for call in model.encode.call_args_list],
                         ['cuda', 'cpu', 'cpu', 'cpu'])
        self.assertTrue(all(call.kwargs['batch_size'] == 1 for call in model.encode.call_args_list))
        self.assertTrue(all(call.kwargs['normalize_embeddings'] for call in model.encode.call_args_list))
        self.assertEqual([c.dense_vector for c in chunks], [[1., 2.], [3., 4.]])
        self.assertEqual(chunks[0].sparse_indices, [2])
        self.assertEqual(chunks[1].sparse_values, [0.6])
        self.assertEqual(sparse.embed.call_args.args[0], [c.raw_text for c in chunks])
        model.to.assert_called_with('cpu')
        empty_cache.assert_called_once()

    def test_cpu_oom_propagates(self):
        model = Mock()
        model.encode.side_effect = torch.OutOfMemoryError('test CPU OOM')
        with patch.dict(os.environ, {'EMBED_DEVICE': 'cpu'}), \
                patch.object(torch.cuda, 'empty_cache') as empty_cache:
            with self.assertRaises(torch.OutOfMemoryError):
                createDB.embed_chunks(sample_chunks(), model, None)
        empty_cache.assert_not_called()

    def test_default_batch_size_and_device(self):
        model = Mock()
        model.encode.return_value = np.zeros((2, 3))
        with patch.dict(os.environ, {}, clear=True), patch.object(torch.cuda, 'is_available', return_value=False):
            createDB.embed_chunks(sample_chunks(), model, None)
        self.assertEqual(model.encode.call_args.kwargs['batch_size'], 16)
        self.assertEqual(model.encode.call_args.kwargs['device'], 'cpu')


if __name__ == '__main__':
    unittest.main()
