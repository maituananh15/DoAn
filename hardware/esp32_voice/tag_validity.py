#!/usr/bin/env python3
"""Gắn thông tin hiệu lực (loai_tl, hl_tu, hl_den) cho mọi đoạn luật trong Qdrant.

  tag_validity.py               # chỉ xuất báo cáo, không ghi gì vào Qdrant
  tag_validity.py --apply       # tạo snapshot trước, rồi ghi payload theo từng file

Chỉ thêm/ghi đè ba trường trên; vector và nội dung không đổi.
Khôi phục: dùng snapshot trong dashboard Qdrant (Collections → BHXH → Snapshots).
"""
import argparse
import csv
import json
from pathlib import Path
import urllib.request
from legal_validity import plan_tags

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / 'docs' / 'ai-eval-2026-11-14' / 'hieu_luc_van_ban.csv'


def call(base, method, path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)['result']


def file_counts(base, collection):
    counts, offset = {}, None
    while True:
        body = {'limit': 10000, 'with_payload': ['source_file'], 'with_vector': False}
        if offset is not None:
            body['offset'] = offset
        page = call(base, 'POST', f'/collections/{collection}/points/scroll', body)
        for point in page['points']:
            name = point['payload'].get('source_file') or ''
            counts[name] = counts.get(name, 0) + 1
        offset = page.get('next_page_offset')
        if offset is None:
            return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--qdrant', default='http://localhost:6333')
    parser.add_argument('--collection', default='BHXH')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    plan = plan_tags(file_counts(args.qdrant, args.collection))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['source_file', 'so_doan', 'loai_tl', 'hl_tu', 'hl_den', 'xac_dinh', 'ghi_chu'])
        for row in plan:
            p = row['payload']
            writer.writerow([row['source_file'], row['chunks'], p['loai_tl'], p['hl_tu'], p['hl_den'],
                             row['xac_dinh'], row['ghi_chu']])
    groups = {}
    for row in plan:
        key = (row['payload']['loai_tl'], row['payload']['hl_den'], row['xac_dinh'])
        files, chunks = groups.get(key, (0, 0))
        groups[key] = (files + 1, chunks + row['chunks'])
    for (kind, end, how), (files, chunks) in sorted(groups.items()):
        print(f'{kind:8} hết hiệu lực={end:<9} {how:10} {files:4} file {chunks:6} đoạn')
    print(f'Báo cáo: {REPORT}')
    if not args.apply:
        print('Chưa ghi vào Qdrant (thêm --apply để ghi).')
        return 0
    snapshot = call(args.qdrant, 'POST', f'/collections/{args.collection}/snapshots', timeout=1800)
    print('Đã tạo snapshot:', snapshot.get('name'))
    for field, kind in (('hl_tu', 'integer'), ('hl_den', 'integer'), ('loai_tl', 'keyword'), ('source_file', 'keyword')):
        call(args.qdrant, 'PUT', f'/collections/{args.collection}/index?wait=true',
             {'field_name': field, 'field_schema': kind})
    for row in plan:
        call(args.qdrant, 'POST', f'/collections/{args.collection}/points/payload?wait=true',
             {'payload': row['payload'],
              'filter': {'must': [{'key': 'source_file', 'match': {'value': row['source_file']}}]}})
    print(f'Đã gắn hiệu lực cho {len(plan)} file.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
