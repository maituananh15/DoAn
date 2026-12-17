"""Nạp thêm văn bản mới vào collection đang chạy, không dựng lại cả kho (28/11/2026: Luật Dân số 113/2025/QH15)."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.rag_env import skip_without_rag_venv

skip_without_rag_venv()

from add_kb_source import plan_upload, upload  # noqa: E402


def chunk(cid, source='Luật-113-2025-QH15.docx'):
    return SimpleNamespace(id=cid, source_file=source, raw_text='x' * 100)


class PlanUploadTests(unittest.TestCase):
    def test_only_new_ids_are_uploaded(self):
        plan = plan_upload([chunk('a'), chunk('b'), chunk('b')], existing_ids={'a'}, existing_sources=set())
        self.assertEqual([c.id for c in plan['pending']], ['b'])
        self.assertEqual(plan['skipped_existing'], 1)

    def test_refuses_source_already_in_collection(self):
        with self.assertRaises(RuntimeError):
            plan_upload([chunk('a')], existing_ids=set(), existing_sources={'Luật-113-2025-QH15.docx'})

    def test_refuses_empty_file(self):
        with self.assertRaises(RuntimeError):
            plan_upload([], existing_ids=set(), existing_sources=set())



class UploadTests(unittest.TestCase):
    def test_points_are_sent_in_small_batches(self):
        # 10/12/2026: 3.731 điểm trong một yêu cầu là 77 MB, Qdrant từ chối (giới hạn 32 MB).
        calls = []
        client = SimpleNamespace(upsert=lambda **kw: calls.append(kw))
        upload(client, 'BHXH', list(range(600)), batch_size=256)
        self.assertEqual([len(c['points']) for c in calls], [256, 256, 88])
        self.assertTrue(all(c['wait'] and c['collection_name'] == 'BHXH' for c in calls))
        self.assertEqual(sum((c['points'] for c in calls), []), list(range(600)))

if __name__ == '__main__':
    unittest.main()
