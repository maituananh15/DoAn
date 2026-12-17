#!/usr/bin/env python3
"""Nạp thêm văn bản mới vào collection đang chạy (mặc định BHXH), không xóa hay dựng lại kho.

Cắt đoạn và nhúng giống lần dựng kho 26/11/2026 (createDB, truro7/vn-law-embedding + Qdrant/bm25 từ cache).
Mặc định chỉ đọc và in kế hoạch; --apply mới ghi. Văn bản đã có trong collection thì dừng, không ghi đè.
Gỡ lại: xóa các point có source_file bằng tên file đã nạp.
"""
import argparse
import json
import sys
from pathlib import Path

from qdrant_client import QdrantClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / 'rag_system'))

import createDB  # noqa: E402

BM25_PATH = Path(__file__).resolve().parent / '.runtime/models/qdrant-bm25'


def plan_upload(chunks, existing_ids: set, existing_sources: set) -> dict:
    if not chunks:
        raise RuntimeError('Không đọc được đoạn nào từ văn bản.')
    sources = {chunk.source_file for chunk in chunks}
    clash = sources & existing_sources
    if clash:
        raise RuntimeError(f'Collection đã có văn bản: {", ".join(sorted(clash))}; không nạp đè.')
    pending, seen = [], set(existing_ids)
    for chunk in chunks:
        if chunk.id not in seen:
            pending.append(chunk)
            seen.add(chunk.id)
    return {'pending': pending, 'skipped_existing': sum(chunk.id in existing_ids for chunk in chunks),
            'sources': sorted(sources)}


def upload(client, collection, points, batch_size=256):
    """Ghi theo lô: Qdrant từ chối một yêu cầu lớn hơn 32 MB (vector dense + sparse của vài nghìn đoạn)."""
    for start in range(0, len(points), batch_size):
        client.upsert(collection_name=collection, points=points[start:start + batch_size], wait=True)


def existing(client, collection):
    ids, sources, offset = set(), set(), None
    while True:
        page, offset = client.scroll(collection_name=collection, limit=1000, offset=offset,
                                     with_payload=['source_file'], with_vectors=False)
        for point in page:
            ids.add(str(point.id))
            sources.add((point.payload or {}).get('source_file'))
        if offset is None:
            return ids, sources


def main(argv=None):
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('files', nargs='+', type=Path)
    args.add_argument('--collection', default='BHXH')
    args.add_argument('--apply', action='store_true')
    args = args.parse_args(argv)
    client = QdrantClient(host=createDB.config.QDRANT_HOST, port=createDB.config.QDRANT_PORT, timeout=600)
    try:
        chunks = [chunk for path in args.files for chunk in createDB.load_file_chunks(str(path))]
        ids, sources = existing(client, args.collection)
        plan = plan_upload(chunks, ids, sources)
        before = client.count(collection_name=args.collection, exact=True).count
        report = {'collection': args.collection, 'sources': plan['sources'], 'chunks': len(chunks),
                  'pending': len(plan['pending']), 'skipped_existing': plan['skipped_existing'],
                  'count_before': before, 'max_chars': max(len(c.raw_text) for c in chunks),
                  'dieu': sorted({c.dieu for c in chunks})[:40]}
        if args.apply and plan['pending']:
            dense = createDB.SentenceTransformer(createDB.DENSE_MODEL, device=createDB.embedding_device(),
                                                 local_files_only=True)
            sparse = createDB.SparseTextEmbedding(model_name=createDB.SPARSE_MODEL,
                                                  specific_model_path=str(BM25_PATH),
                                                  **createDB.SPARSE_OPTIONS)
            createDB.embed_chunks(plan['pending'], dense, sparse)
            points = [createDB.build_point(chunk, True) for chunk in plan['pending']]
            upload(client, args.collection, points)
            report['count_after'] = client.count(collection_name=args.collection, exact=True).count
            report['count_matches'] = report['count_after'] == before + len(plan['pending'])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get('count_matches', True) else 1
    except RuntimeError as error:
        print(f'Lỗi: {error}', file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
