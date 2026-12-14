#!/usr/bin/env python3
"""Dựng kho BHXH mới từ file gốc và những file chỉ còn trong kho cũ.

Mặc định chỉ đọc dữ liệu và ghi báo cáo JSON. Chỉ --apply mới ghi collection
đích. Model luôn được mở từ cache cục bộ; không tải model mới.
"""

import argparse
import json
import math
import random
import statistics
import sys
import unicodedata
from pathlib import Path

from qdrant_client import QdrantClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / 'rag_system'))

import createDB
import clean_kb
from legal_validity import classify


def source_name(value):
    return createDB.clean_source_name(str(value))


def resplit_legacy(payload) -> list[createDB.Chunk]:
    source = payload.get('source_file') or ''
    raw = payload.get('raw_text') or ''
    chuong = payload.get('chuong') or 'Chưa xác định'
    dieu = payload.get('dieu') or 'Chưa xác định'
    kind = payload.get('chunk_type') or 'legal'
    parts = [raw]
    if len(raw) > createDB.CHUNK_MAX_CHARS:
        if kind == 'table':
            parts = createDB.split_long_table(raw)
        else:
            body_lines = raw.splitlines()
            if body_lines and body_lines[0].strip() == dieu.strip():
                body_lines = body_lines[1:]
            parts = createDB.split_long_legal_chunk(dieu, '', body_lines)
        # Phần đuôi quá ngắn sau khi cắt: gộp vào phần trước thay vì bỏ mất nội dung.
        merged = []
        for part in parts:
            if merged and len(part.strip()) < createDB.MIN_CHUNK_CHARS:
                merged[-1] = merged[-1] + '\n' + part.strip()
            else:
                merged.append(part)
        parts = merged
    return [
        createDB.Chunk(
            id=createDB.make_chunk_id(source, dieu, '', part),
            text=f'[Nguồn: {source} | {chuong} | {dieu}]\n{part}',
            raw_text=part, source_file=source, chuong=chuong, dieu=dieu,
            khoan='', chunk_type=kind,
        )
        for part in parts if len(part.strip()) >= createDB.MIN_CHUNK_CHARS
    ]


def select_legacy(payloads, source_files):
    originals = {source_name(name) for name in source_files}
    return [part for payload in payloads
            if source_name(payload.get('source_file') or '') not in originals
            for part in resplit_legacy(payload)]


def filter_chunks(chunks):
    # The cleaner removes by ID: duplicated IDs must be collapsed first.
    unique = {}
    for chunk in chunks:
        unique.setdefault(chunk.id, chunk)
    metadata = {c.source_file: classify(c.source_file) for c in unique.values()}
    drafts = {name for name, info in metadata.items() if info['loai_tl'] == 'du_thao'}
    valid_until = {name: info['hl_den'] for name, info in metadata.items()}
    remove, report = clean_kb.plan(
        [(c.id, c.source_file, clean_kb.content_key(c.raw_text)) for c in unique.values()],
        drafts, valid_until,
    )
    removed = set(remove)
    report['same_id'] = len(chunks) - len(unique)
    report['duplicate_file_chunks'] = (
        len(removed) - sum(report['off_topic'].values()) - sum(report['drafts'].values())
        - report['within_file'] - report['cross_file']
    )
    return [c for c in unique.values() if c.id not in removed], report


def build_point(chunk, use_sparse, origin):
    point = createDB.build_point(chunk, use_sparse)
    info = classify(chunk.source_file)
    point.payload.update({key: info[key] for key in ('loai_tl', 'hl_tu', 'hl_den')})
    point.payload['nguon'] = origin
    return point


def read_sources(directories):
    files = set()
    for directory in directories:
        root = Path(directory)
        if not root.is_dir():
            raise ValueError(f'Thư mục nguồn không tồn tại: {root}')
        files.update(path.resolve() for path in root.rglob('*')
                     if path.is_file() and path.suffix.lower() in createDB.SUPPORTED_EXT)
    chunks, names = [], set()
    report = {'files_found': len(files), 'files_read': 0, 'errors': [], 'skipped': []}
    for path in sorted(files):
        skip, reason = createDB.should_skip_file(path.name)
        if skip:
            # Dự thảo: loại luôn cả bản cùng tên trong kho cũ.
            names.add(source_name(path.name))
            report['skipped'].append({'path': str(path), 'reason': reason})
            continue
        try:
            loaded = createDB.load_file_chunks(path)
        except Exception as error:
            report['errors'].append({'path': str(path), 'reason': type(error).__name__})
            continue
        if not loaded:
            report['errors'].append({'path': str(path), 'reason': 'empty_or_unreadable'})
            continue
        # Chỉ file gốc đọc được mới thay bản trong kho cũ; đọc lỗi thì giữ đoạn kho cũ.
        names.add(source_name(path.name))
        chunks.extend(loaded)
        report['files_read'] += 1
    report['files_failed'] = len(report['errors'])
    return chunks, names, report


def scroll_points(client, collection, with_payload=True):
    offset = None
    while True:
        page, offset = client.scroll(
            collection_name=collection, limit=1000, offset=offset,
            with_payload=with_payload, with_vectors=False,
        )
        yield from page
        if offset is None:
            break


def length_stats(chunks):
    lengths = sorted(len(c.raw_text) for c in chunks)

    def percentile(fraction):
        return lengths[max(0, math.ceil(len(lengths) * fraction) - 1)] if lengths else 0

    return {
        'median': statistics.median(lengths) if lengths else 0,
        'p90': percentile(0.90), 'p95': percentile(0.95),
        'max': lengths[-1] if lengths else 0,
        'over_1200': sum(size > 1200 for size in lengths),
        'over_4000': sum(size > 4000 for size in lengths),
    }


def token_stats(chunks, tokenizer):
    sample = random.Random(0).sample(chunks, min(3000, len(chunks)))
    over = 0
    for start in range(0, len(sample), 64):
        tokens = tokenizer(
            [c.raw_text for c in sample[start:start + 64]],
            truncation=False, padding=False, add_special_tokens=True,
        )
        over += sum(len(ids) > 512 for ids in tokens['input_ids'])
    return {
        'status': 'ok', 'sample_size': len(sample), 'seed': 0, 'over_512': over,
        'estimated_over_512': round(over * len(chunks) / len(sample)) if sample else 0,
    }


def estimate_tokens(chunks, model_name):
    try:
        model = createDB.SentenceTransformer(model_name, device='cpu', local_files_only=True)
        return token_stats(chunks, model.tokenizer)
    except Exception as error:
        return {'status': 'skipped', 'reason': type(error).__name__}


def check_target(client, legacy, target, resume):
    if target == legacy:
        raise ValueError('Collection đích phải khác collection nguồn.')
    aliases = {alias.alias_name: alias.collection_name for alias in client.get_aliases().aliases}
    if target in aliases or target == aliases.get(legacy):
        raise RuntimeError('Đích phải là collection riêng, không được trỏ vào collection nguồn qua alias.')
    exists = client.collection_exists(target)
    if exists and not resume:
        raise RuntimeError(f"Collection '{target}' đã tồn tại; cần --resume để nạp tiếp.")
    return exists


def apply_chunks(client, chunks, origins, legacy, target, resume, dense_model, sparse_model):
    exists = check_target(client, legacy, target, resume)
    dim = dense_model.get_sentence_embedding_dimension()
    use_sparse = sparse_model is not None
    # Kiểm tra (hoặc tạo) cấu hình đích trước, rồi mới đọc ID đã có.
    createDB.ensure_collection(client, use_sparse, dim, collection_name=target)
    existing_ids = {str(p.id) for p in scroll_points(client, target, False)} if exists else set()
    expected_ids = {c.id for c in chunks}
    if existing_ids - expected_ids:
        raise RuntimeError('Đích có ID ngoài kế hoạch hiện tại; hãy chọn collection đích mới.')
    pending = [c for c in chunks if c.id not in existing_ids]
    for start in range(0, len(pending), createDB.BATCH_SIZE):
        batch = pending[start:start + createDB.BATCH_SIZE]
        createDB.embed_chunks(batch, dense_model, sparse_model)
        points = [build_point(c, use_sparse, origins.get(c.id, 'goc')) for c in batch]
        client.upsert(collection_name=target, points=points, wait=True)
        print(f'Đã nạp {start + len(batch)}/{len(pending)} đoạn mới vào {target}.', flush=True)
        for chunk in batch:
            chunk.dense_vector = []
            chunk.sparse_indices = []
            chunk.sparse_values = []
    actual = client.count(collection_name=target, exact=True).count
    return {
        'expected_count': len(expected_ids), 'actual_count': actual,
        'count_matches': actual == len(expected_ids),
        'skipped_existing': len(existing_ids), 'uploaded': len(pending),
    }


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--apply', action='store_true', help='Tạo và nạp collection đích.')
    result.add_argument('--sources', action='append', type=Path,
                        help='Thư mục nguồn, có thể lặp lại; mặc định rag_system/data_bhxh.')
    result.add_argument('--legacy', default='BHXH', help='Collection nguồn chỉ đọc.')
    result.add_argument('--target', default='BHXH_v2', help='Collection đích riêng biệt.')
    result.add_argument('--resume', action='store_true', help='Chỉ nạp ID chưa có ở đích.')
    result.add_argument('--model', default='truro7/vn-law-embedding', help='Model đã có trong cache.')
    result.add_argument('--bm25-path', type=Path,
                        default=Path(__file__).resolve().parent / '.runtime/models/qdrant-bm25',
                        help='Thư mục mô hình Qdrant/bm25 đã có (stopword + cấu hình).')
    result.add_argument('--report', type=Path,
                        default=Path(__file__).resolve().parent / '.runtime/rebuild-kb-report.json',
                        help='Đường dẫn báo cáo JSON.')
    return result


def write_report(report, path):
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialized + '\n', encoding='utf-8')
    print(serialized)


def main(argv=None):
    args = parser().parse_args(argv)
    client = None
    try:
        if args.target == args.legacy:
            raise ValueError('Collection đích phải khác collection nguồn.')
        client = QdrantClient(host=createDB.config.QDRANT_HOST,
                              port=createDB.config.QDRANT_PORT, timeout=600)
        if args.apply:
            check_target(client, args.legacy, args.target, args.resume)
        originals, names, source_report = read_sources(
            args.sources if args.sources is not None else [REPO_ROOT / 'rag_system/data_bhxh']
        )
        legacy = select_legacy(
            (point.payload or {} for point in scroll_points(client, args.legacy)), names,
        )
        chunks, filter_report = filter_chunks(originals + legacy)
        origins = {c.id: 'kho_cu' for c in legacy}
        origins.update({c.id: 'goc' for c in originals})
        report = {
            'mode': 'apply' if args.apply else 'dry_run',
            'legacy': args.legacy, 'target': args.target, 'model': args.model,
            'sources': source_report, 'original_chunks': len(originals),
            'legacy_chunks': len(legacy), 'legacy_files': len({c.source_file for c in legacy}),
            'filter': filter_report,
            'removed_by_reason': {
                'off_topic': sum(filter_report['off_topic'].values()),
                'drafts': sum(filter_report['drafts'].values()),
                **{key: filter_report[key] for key in
                   ('same_id', 'duplicate_file_chunks', 'within_file', 'cross_file')},
            },
            'total_remaining': len(chunks), 'raw_text_lengths': length_stats(chunks),
            'without_dieu': sum(not c.dieu or c.dieu == 'Chưa xác định' for c in chunks),
            'with_khoan': sum(bool(c.khoan) for c in chunks),
            'token_estimate': estimate_tokens(chunks, args.model),
        }
        write_report(report, args.report)
        if not args.apply:
            return 0
        if not chunks:
            raise RuntimeError('Không có đoạn hợp lệ để nạp; collection đích chưa được tạo.')
        if not createDB.SPARSE_AVAILABLE:
            raise RuntimeError('Thiếu fastembed để dựng sparse BM25.')
        dense_model = createDB.SentenceTransformer(
            args.model, device=createDB.embedding_device(), local_files_only=True,
        )
        sparse_model = createDB.SparseTextEmbedding(
            model_name=createDB.SPARSE_MODEL, specific_model_path=str(args.bm25_path),
            **createDB.SPARSE_OPTIONS,
        )
        report['apply'] = apply_chunks(client, chunks, origins, args.legacy, args.target,
                                       args.resume, dense_model, sparse_model)
        write_report(report, args.report)
        return 0 if report['apply']['count_matches'] else 1
    except (ValueError, RuntimeError) as error:
        print(f'Lỗi: {error}', file=sys.stderr)
        return 1
    except Exception as error:
        print(f'Không thể hoàn tất rebuild ({type(error).__name__}).', file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()


if __name__ == '__main__':
    raise SystemExit(main())
