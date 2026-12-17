import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kho_api import DocumentList


class FakeQdrant:
    def __init__(self, payloads):
        self.payloads = payloads
        self.scrolls = 0

    def count(self, collection_name, exact):
        assert collection_name == 'BHXH' and exact
        return SimpleNamespace(count=len(self.payloads))

    def scroll(self, collection_name, limit, offset, with_payload, with_vectors):
        assert collection_name == 'BHXH' and not with_vectors
        self.scrolls += 1
        start = offset or 0
        page = [SimpleNamespace(payload=p) for p in self.payloads[start:start + limit]]
        following = start + limit
        return page, following if following < len(self.payloads) else None


def chunk(name, start=20250701, end=99991231, kind='van_ban'):
    return {'source_file': name, 'hl_tu': start, 'hl_den': end, 'loai_tl': kind}


class DocumentListTests(unittest.TestCase):
    def test_groups_chunks_by_document(self):
        client = FakeQdrant([chunk('Nghị-định-159-2025-NĐ-CP.docx')] * 1500
                            + [chunk('Luật-41-2024-QH15.docx')] * 2 + [chunk('Dự thảo.docx', 0, 0, 'du_thao')])
        result = DocumentList(client, 'BHXH').payload()
        self.assertEqual(result['total_chunks'], 1503)
        self.assertEqual(client.scrolls, 2)
        self.assertEqual(sorted(result['documents'], key=lambda d: -d['chunks']), [
            {'file': 'Nghị-định-159-2025-NĐ-CP.docx', 'name': 'Nghị định số 159/2025/NĐ-CP', 'chunks': 1500,
             'start': 20250701, 'end': 99991231, 'draft': False},
            {'file': 'Luật-41-2024-QH15.docx', 'name': 'Luật Bảo hiểm xã hội số 41/2024/QH15', 'chunks': 2,
             'start': 20250701, 'end': 99991231, 'draft': False},
            {'file': 'Dự thảo.docx', 'name': 'Dự thảo', 'chunks': 1, 'start': 0, 'end': 0, 'draft': True},
        ])

    def test_reads_again_only_when_the_count_changes(self):
        client = FakeQdrant([chunk('Luật-41-2024-QH15.docx')])
        documents = DocumentList(client, 'BHXH')
        documents.payload()
        documents.payload()
        self.assertEqual(client.scrolls, 1)
        client.payloads.append(chunk('Nghị-định-159-2025-NĐ-CP.docx'))
        self.assertEqual(len(documents.payload()['documents']), 2)
        self.assertEqual(client.scrolls, 2)

    def test_missing_fields(self):
        result = DocumentList(FakeQdrant([{'source_file': 'a.docx'}, None]), 'BHXH').payload()
        self.assertEqual([(d['file'], d['start'], d['end']) for d in result['documents']], [('a.docx', 0, 0), ('', 0, 0)])


class DocumentHandlerTests(unittest.TestCase):
    def setUp(self):
        # Chỉ biên dịch class: import rag_hybrid sẽ nạp mô hình và mở server.
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'rag_hybrid.py').read_text(encoding='utf-8'))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AdaptiveHandler')
        self.documents = Mock()
        self.log = Mock()
        namespace = {'rag': SimpleNamespace(RAGHandler=object, log=self.log), 'documents': self.documents}
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<handler>', 'exec'), namespace)
        self.handler = object.__new__(namespace['AdaptiveHandler'])
        self.handler._send_json = Mock()

    def get(self, path):
        self.handler.path = path
        self.handler.do_GET()
        return self.handler._send_json.call_args

    def test_returns_document_list(self):
        self.documents.payload.return_value = {'success': True, 'total_chunks': 0, 'documents': []}
        self.assertEqual(self.get('/api/kho').args, ({'success': True, 'total_chunks': 0, 'documents': []},))

    def test_database_error_is_503_without_details(self):
        self.documents.payload.side_effect = RuntimeError('http://127.0.0.1:6333 refused')
        call = self.get('/api/kho')
        self.assertEqual(call.kwargs, {'status': 503})
        self.assertEqual(call.args[0], {'success': False, 'error': 'Không đọc được kho văn bản'})
        self.log.exception.assert_called_once()

    def test_unknown_path_is_404(self):
        call = self.get('/api/khac')
        self.assertEqual(call.kwargs, {'status': 404})
        self.documents.payload.assert_not_called()


if __name__ == '__main__':
    unittest.main()
