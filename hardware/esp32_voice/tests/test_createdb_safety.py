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


class EmbeddingTests(unittest.TestCase):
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
