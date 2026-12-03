import contextlib
import io
import json
import os
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.rag_env import skip_without_rag_venv

skip_without_rag_venv()

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'rag_system'))
with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}):
    import createDB
    import rebuild_kb

from clean_kb import plan
from tests.test_createdb_safety import collection_info


ARTICLE = 'Điều 5. Quyền lợi bảo hiểm xã hội'
BODY = 'Người lao động được hưởng các chế độ bảo hiểm theo quy định.'


def payload(source='old.doc', raw=None, kind='legal'):
    return dict(source_file=source, raw_text=raw or f'{ARTICLE}\n{BODY}',
                chuong='Chương I', dieu=ARTICLE, chunk_type=kind)


def chunk(source='old.doc', raw=None):
    return rebuild_kb.resplit_legacy(payload(source, raw))[0]


class LegacyTests(unittest.TestCase):
    def test_short_chunk_is_unchanged_with_stable_id(self):
        data = payload()
        first = rebuild_kb.resplit_legacy(data)
        second = rebuild_kb.resplit_legacy(data)
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].raw_text, data['raw_text'])
        self.assertEqual(first[0].id, second[0].id)
        self.assertEqual(first[0].khoan, '')
        self.assertEqual(first[0].text, f'[Nguồn: old.doc | Chương I | {ARTICLE}]\n{data["raw_text"]}')

    def test_long_legal_chunk_repeats_article_exactly_once(self):
        body = ' '.join(f'quyền{i}' for i in range(800))
        data = payload(raw=f'{ARTICLE}\n{body}')
        self.assertGreater(len(data['raw_text']), 5000)
        parts = rebuild_kb.resplit_legacy(data)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part.raw_text), 1200)
            self.assertTrue(part.raw_text.startswith(ARTICLE + '\n'))
            self.assertEqual(part.raw_text.count(ARTICLE), 1)
        self.assertEqual(' '.join(p.raw_text.split('\n', 1)[1] for p in parts), body)
        self.assertEqual([p.id for p in parts], [p.id for p in rebuild_kb.resplit_legacy(data)])

    def test_legal_without_leading_article_keeps_first_line(self):
        body = ' '.join(f'quyền{i}' for i in range(800))
        parts = rebuild_kb.resplit_legacy(payload(raw=body))
        self.assertTrue(parts[0].raw_text.startswith(ARTICLE + '\nquyền0'))

    def test_long_table_keeps_all_rows(self):
        rows = [f'Đối tượng {i}: Người lao động | Mức đóng: 8%' for i in range(160)]
        parts = rebuild_kb.resplit_legacy(payload(raw='[BẢNG]\n' + '\n'.join(rows), kind='table'))
        self.assertGreater(len(parts), 1)
        self.assertEqual([line for p in parts for line in p.raw_text.splitlines()[1:]], rows)
        self.assertTrue(all(p.raw_text.startswith('[BẢNG]\n') and len(p.raw_text) <= 1200 for p in parts))

    def test_too_short_is_dropped(self):
        self.assertEqual(rebuild_kb.resplit_legacy(payload(raw='short')), [])

    def test_original_names_use_nfc_and_are_case_sensitive(self):
        name = 'Luật bảo hiểm.doc'
        selected = rebuild_kb.select_legacy([
            payload(unicodedata.normalize('NFD', name)), payload(name.upper()), payload('missing.doc'),
        ], [name])
        self.assertEqual([c.source_file for c in selected], [name.upper(), 'missing.doc'])
        self.assertEqual(rebuild_kb.select_legacy([payload(name)],
                         [unicodedata.normalize('NFD', name)]), [])


class FilteringTests(unittest.TestCase):
    def test_existing_plan_drops_drafts_and_keeps_in_force_copy(self):
        old = chunk('old-2014.doc')
        current = chunk('01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx')
        draft = chunk('Du thao.doc')
        with patch.object(rebuild_kb.clean_kb, 'plan', wraps=plan) as planner:
            kept, report = rebuild_kb.filter_chunks([old, current, draft])
        self.assertEqual([c.id for c in kept], [current.id])
        self.assertEqual(report['drafts'], {'Du thao.doc': 1})
        self.assertEqual(report['cross_file'], 1)
        self.assertEqual(planner.call_count, 1)

    def test_same_id_keeps_one_before_plan(self):
        kept, report = rebuild_kb.filter_chunks([chunk(), chunk()])
        self.assertEqual(len(kept), 1)
        self.assertEqual(report['same_id'], 1)

    def test_off_topic_is_dropped(self):
        kept, report = rebuild_kb.filter_chunks([chunk('LUAT HON NHÂN.docx'), chunk()])
        self.assertEqual([c.source_file for c in kept], ['old.doc'])
        self.assertEqual(report['off_topic'], {'LUAT HON NHÂN.docx': 1})

    def test_payload_contains_validity_clause_and_origin(self):
        item = chunk('01_VBHN-19-2026_Luat-BHXH-hop-nhat.docx')
        item.dense_vector = [0.1, 0.2]
        point = rebuild_kb.build_point(item, False, 'kho_cu')
        self.assertEqual(set(point.payload), {
            'text', 'raw_text', 'source_file', 'chuong', 'dieu', 'khoan', 'chunk_type',
            'loai_tl', 'hl_tu', 'hl_den', 'nguon',
        })
        self.assertEqual(point.payload['nguon'], 'kho_cu')
        self.assertEqual(point.payload['loai_tl'], 'van_ban')
        self.assertEqual(point.payload['hl_tu'], 20260212)
        self.assertEqual(point.payload['hl_den'], 99991231)


class SourceAndReportTests(unittest.TestCase):
    def test_read_errors_empty_files_and_skips_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('good.doc', 'empty.pdf', 'bad.docx', '~$lock.doc', 'ignored.txt'):
                (root / name).touch()

            def load(path):
                if path.name == 'bad.docx':
                    raise ValueError('broken input')
                return [chunk('good.doc')] if path.name == 'good.doc' else []

            with patch.object(createDB, 'load_file_chunks', side_effect=load):
                chunks, names, report = rebuild_kb.read_sources([root, root])
        self.assertEqual(len(chunks), 1)
        self.assertTrue({'good.doc', '~$lock.doc'} <= names)
        # Đọc lỗi/rỗng: không chặn bản cùng tên trong kho cũ.
        self.assertFalse({'empty.pdf', 'bad.docx'} & names)
        self.assertEqual(report['files_read'], 1)
        self.assertEqual(len(report['errors']), 2)
        self.assertEqual(len(report['skipped']), 1)

    def test_missing_source_directory_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                rebuild_kb.read_sources([Path(directory) / 'absent'])

    def test_statistics_cover_empty_and_long_chunks(self):
        self.assertEqual(rebuild_kb.length_stats([])['max'], 0)
        chunks = [chunk() for _ in range(5)]
        for item, size in zip(chunks, [100, 200, 300, 1300, 5000]):
            item.raw_text = 'x' * size
        stats = rebuild_kb.length_stats(chunks)
        self.assertEqual(stats['median'], 300)
        self.assertEqual(stats['max'], 5000)
        self.assertEqual(stats['over_1200'], 2)
        self.assertEqual(stats['over_4000'], 1)

    def test_token_sample_is_bounded_repeatable_and_untruncated(self):
        chunks = [chunk() for _ in range(3002)]
        for i, item in enumerate(chunks):
            item.raw_text = str(i)
        calls = []

        def tokenize(texts, **kwargs):
            self.assertFalse(kwargs['truncation'])
            calls.extend(texts)
            return {'input_ids': [[0] * 513 for _ in texts]}

        first = rebuild_kb.token_stats(chunks, tokenize)
        first_sample = list(calls)
        calls.clear()
        self.assertEqual(rebuild_kb.token_stats(chunks, tokenize), first)
        self.assertEqual(calls, first_sample)
        self.assertEqual(first['sample_size'], 3000)
        self.assertEqual(first['over_512'], 3000)


class RebuildSafetyTests(unittest.TestCase):
    def client(self, exists=False, ids=()):
        client = Mock()
        client.collection_exists.return_value = exists
        client.get_collections.return_value = SimpleNamespace(collections=(
            [SimpleNamespace(name='BHXH_v2')] if exists else []
        ))
        client.get_collection.return_value = collection_info(size=768)
        client.get_aliases.return_value = SimpleNamespace(aliases=[])
        client.scroll.return_value = ([SimpleNamespace(id=i) for i in ids], None)
        client.count.return_value = SimpleNamespace(count=1)
        return client

    def model(self):
        model = Mock()
        model.get_sentence_embedding_dimension.return_value = 768
        return model

    def test_target_must_not_equal_source_even_with_resume(self):
        client = self.client(exists=True)
        with self.assertRaises(ValueError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH', True, self.model(), Mock())
        client.upsert.assert_not_called()
        client.create_collection.assert_not_called()

    def test_existing_target_requires_resume(self):
        client = self.client(exists=True)
        with self.assertRaises(RuntimeError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2', False, self.model(), Mock())
        client.upsert.assert_not_called()
        client.delete_collection.assert_not_called()

    def test_alias_target_is_rejected(self):
        client = self.client(exists=True)
        client.get_aliases.return_value = SimpleNamespace(aliases=[
            SimpleNamespace(alias_name='BHXH_v2', collection_name='BHXH'),
        ])
        with self.assertRaises(RuntimeError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2', True, self.model(), Mock())
        client.upsert.assert_not_called()

    def test_source_alias_cannot_be_used_to_write_its_collection(self):
        client = self.client(exists=True)
        client.get_aliases.return_value = SimpleNamespace(aliases=[
            SimpleNamespace(alias_name='BHXH', collection_name='BHXH_v2'),
        ])
        with self.assertRaises(RuntimeError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2', True, self.model(), Mock())
        client.upsert.assert_not_called()
        client.create_collection.assert_not_called()

    def test_resume_rejects_unexpected_ids_without_mutation(self):
        client = self.client(exists=True, ids=['unrelated-id'])
        with self.assertRaises(RuntimeError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2', True, self.model(), Mock())
        client.upsert.assert_not_called()
        client.delete_collection.assert_not_called()

    def test_uploads_wait_for_each_batch_of_256(self):
        chunks = [chunk(f'file-{i}.doc') for i in range(257)]
        client = self.client()
        client.count.return_value = SimpleNamespace(count=257)
        with patch.object(createDB, 'embed_chunks', side_effect=lambda chunks, *_: chunks):
            result = rebuild_kb.apply_chunks(client, chunks, {}, 'BHXH', 'BHXH_v2',
                                            False, self.model(), Mock())
        self.assertEqual([len(call.kwargs['points']) for call in client.upsert.call_args_list], [256, 1])
        self.assertTrue(all(call.kwargs['wait'] for call in client.upsert.call_args_list))
        self.assertTrue(result['count_matches'])

    def test_scroll_reads_all_pages_without_vectors(self):
        client = self.client()
        first, second = SimpleNamespace(id='a'), SimpleNamespace(id='b')
        client.scroll.side_effect = [([first], 'next'), ([second], None)]
        self.assertEqual(list(rebuild_kb.scroll_points(client, 'BHXH')), [first, second])
        self.assertEqual([call.kwargs['offset'] for call in client.scroll.call_args_list], [None, 'next'])
        self.assertTrue(all(not call.kwargs['with_vectors'] for call in client.scroll.call_args_list))

    def test_resume_only_embeds_and_upserts_missing_ids(self):
        existing, missing = chunk(), chunk('other.doc')
        client = self.client(exists=True, ids=[existing.id])
        client.count.return_value = SimpleNamespace(count=2)
        with patch.object(createDB, 'embed_chunks', side_effect=lambda chunks, *_: chunks) as embed:
            result = rebuild_kb.apply_chunks(client, [existing, missing], {missing.id: 'kho_cu'},
                                            'BHXH', 'BHXH_v2', True, self.model(), Mock())
        self.assertEqual(result['actual_count'], 2)
        self.assertTrue(result['count_matches'])
        self.assertEqual(embed.call_args.args[0], [missing])
        kwargs = client.upsert.call_args.kwargs
        self.assertEqual(kwargs['collection_name'], 'BHXH_v2')
        self.assertTrue(kwargs['wait'])
        self.assertEqual([p.id for p in kwargs['points']], [missing.id])
        self.assertEqual(kwargs['points'][0].payload['nguon'], 'kho_cu')
        self.assertFalse(client.scroll.call_args.kwargs['with_payload'])
        self.assertFalse(client.scroll.call_args.kwargs['with_vectors'])
        client.count.assert_called_once_with(collection_name='BHXH_v2', exact=True)
        client.create_collection.assert_not_called()
        client.delete_collection.assert_not_called()

    def test_count_mismatch_is_reported(self):
        client = self.client()
        client.count.return_value = SimpleNamespace(count=0)
        with patch.object(createDB, 'embed_chunks', side_effect=lambda chunks, *_: chunks):
            result = rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2',
                                            False, self.model(), Mock())
        self.assertFalse(result['count_matches'])
        self.assertEqual(client.create_collection.call_args.kwargs['vectors_config']['dense'].size, 768)
        client.delete_collection.assert_not_called()

    def test_resume_rejects_schema_mismatch_before_upsert(self):
        client = self.client(exists=True)
        client.get_collection.return_value = collection_info(size=384)
        with self.assertRaises(RuntimeError):
            rebuild_kb.apply_chunks(client, [chunk()], {}, 'BHXH', 'BHXH_v2', True, self.model(), Mock())
        client.upsert.assert_not_called()
        client.delete_collection.assert_not_called()

    def test_dry_run_does_not_embed_or_write_qdrant_when_tokenizer_is_missing(self):
        client = self.client()
        client.scroll.return_value = ([SimpleNamespace(id='legacy', payload=payload())], None)
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / 'report.json'
            with patch.object(rebuild_kb, 'QdrantClient', return_value=client), \
                    patch.object(createDB, 'SentenceTransformer', side_effect=OSError('cache missing')), \
                    patch.object(createDB, 'embed_chunks') as embed, \
                    contextlib.redirect_stdout(io.StringIO()):
                result = rebuild_kb.main(['--sources', directory, '--report', str(report_path)])
            report = json.loads(report_path.read_text())
        self.assertEqual(result, 0)
        self.assertEqual(report['total_remaining'], 1)
        self.assertEqual(report['legacy_files'], 1)
        self.assertEqual(report['token_estimate']['status'], 'skipped')
        embed.assert_not_called()
        client.create_collection.assert_not_called()
        client.upsert.assert_not_called()
        client.delete_collection.assert_not_called()

    def test_main_returns_one_for_exact_count_mismatch(self):
        client = self.client()
        client.scroll.return_value = ([SimpleNamespace(id='legacy', payload=payload())], None)
        client.count.return_value = SimpleNamespace(count=0)
        with tempfile.TemporaryDirectory() as directory:
            args = rebuild_kb.parser().parse_args(['--sources', directory,
                                                 '--report', str(Path(directory) / 'report.json')])
            args.apply = True
            with patch.object(rebuild_kb, 'parser') as parser, \
                    patch.object(rebuild_kb, 'QdrantClient', return_value=client), \
                    patch.object(rebuild_kb, 'estimate_tokens', return_value={'status': 'skipped'}), \
                    patch.object(createDB, 'SentenceTransformer', return_value=self.model()) as dense, \
                    patch.object(createDB, 'SparseTextEmbedding') as sparse, \
                    patch.object(createDB, 'SPARSE_AVAILABLE', True), \
                    patch.object(createDB, 'embed_chunks', side_effect=lambda chunks, *_: chunks), \
                    contextlib.redirect_stdout(io.StringIO()):
                parser.return_value.parse_args.return_value = args
                result = rebuild_kb.main([])
            report = json.loads(args.report.read_text())
        self.assertEqual(result, 1)
        self.assertFalse(report['apply']['count_matches'])
        self.assertTrue(dense.call_args.kwargs['local_files_only'])
        self.assertTrue(sparse.call_args.kwargs['specific_model_path'].endswith('qdrant-bm25'))



class TailMergeTests(unittest.TestCase):
    def test_short_tail_merged_not_dropped(self):
        import createDB
        dieu = 'Điều 9. Hiệu lực'
        body = 'x ' * 590 + '\nNgắn.'
        with patch.object(createDB, 'split_long_legal_chunk', return_value=[dieu + '\n' + 'x ' * 590, 'Ngắn.']):
            parts = rebuild_kb.resplit_legacy({'source_file': 'A.doc', 'raw_text': dieu + '\n' + body,
                                               'dieu': dieu, 'chunk_type': 'legal'})
        self.assertEqual(len(parts), 1)
        self.assertTrue(parts[0].raw_text.endswith('Ngắn.'))


class SourceNameTests(unittest.TestCase):
    def test_hash_prefix_stripped(self):
        import createDB
        name = '75b0e2eecb14__75b0e2eecb14__75b0e2eecb14__Lu\u00e2t BHXH 07.doc'
        self.assertEqual(createDB.clean_source_name('/x/BHXH/' + name), 'Lu\u00e2t BHXH 07.doc')
        self.assertEqual(rebuild_kb.source_name(name), 'Lu\u00e2t BHXH 07.doc')

    def test_plain_name_and_nfd_normalized(self):
        import createDB
        nfd = unicodedata.normalize('NFD', 'Lu\u1eadt BHXH.doc')
        self.assertEqual(createDB.clean_source_name(nfd), unicodedata.normalize('NFC', nfd))
        self.assertEqual(createDB.clean_source_name('abc__Luat.doc'), 'abc__Luat.doc')


if __name__ == '__main__':
    unittest.main()
