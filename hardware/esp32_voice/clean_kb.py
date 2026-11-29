#!/usr/bin/env python3
"""Dọn kho Qdrant BHXH: bỏ đoạn trùng (trong file và giữa các file), dự thảo, file lạc đề
và tài liệu không phải văn bản pháp luật.

  clean_kb.py            # chỉ in kế hoạch xoá, không ghi gì
  clean_kb.py --apply    # tạo snapshot trước, rồi xoá theo kế hoạch

Vector và nội dung các điểm còn lại không đổi. Khôi phục: snapshot trong
Qdrant (Collections → BHXH → Snapshots) hoặc API /collections/BHXH/snapshots/recover.
"""
import argparse
import hashlib
import json
import re
import urllib.request

# Không phải BHXH hoặc không phải văn bản pháp luật: bài viết, sáng kiến, tóm tắt "điểm mới",
# tập huấn, bài giảng, hỏi đáp, nhật ký chat, hướng dẫn dùng phần mềm, danh mục, hồ sơ tự soạn.
OFF_TOPIC = {
    'LUAT HON NHÂN.docx', 'NĐ 158 ho tich.doc', 'ho khau.doc', 'bb giao thong.doc', 'gthong.doc',
    '5 điểm mới của Nghị định 161 về tuyển dụng công chức.docx', 'Hong dan so 37-Kiem tra Dang.doc',
    'THât nghiep và giai phap.docx', 'sáng kien giai quyet thât nghiep.docx',
    'Mục lục .doc', 'DMVBan.doc', 'KIỂM TRA CHÍNH SÁCH BHXH.docx', 'Truc tuyen BHXH.docx',
    'HDSD_XET_DUYET.docx', 'HDSD_ODTS.docx', 'HDSD_THATNGHIEP.docx', 'HDSD_CHITRA_HANGTHANG.docx',
    'Noi dung tap huan Luat BHXH - 01-2016.doc', 'TL tập huấn Quy trình chi trả theo 166 (Phòng KH-TC).docx',
    'tập huân BHXHWord Document.docx', 'Bài giảng CSXH, BHYT  2018.docx',
    'Tóm tắt NDINH218, 236.doc', '4.Tóm tắt NDINH218, 236.doc', '10.Tóm tắt NDINH218, 236.doc',
    'Những điểm mới theo QĐ 166 (CDBHXH).docx', 'Điểm mới Luât BHXH 2014.docx',
    'THONG BAO  luaatj moiDC.docx', 'THONG BAO DC_03102016.docx',
    'NHỮNG ĐIỂM CẦN LƯU Ý KHI GIẢI QUYẾT CHẾ ĐỘ BHXH.doc', 'NHỮNG ĐIỂM CẦN LƯU Ý KHI GIẢI QUYẾT CHẾ ĐỘ BHXH.docx',
    'luu y khi giai quyet che do.docx', 'Trả lời Đối thoạiLHPN tỉnh BHXH QLT,CĐCS,GĐ.docx',
    'Hoi thac mac voi Long.doc', 'Quyen loi tham gia BHXHTNguyen.docx', 'Chương trinh họi nghị.docx',
    'NGUyên tắc BHXH.docx', 'Hồ sơ om dau.docx', 'Ho so hương tiep, di chuyen.docx', 'Ho so TNLD-BNN.docx',
    'Ho so QD 52, QD 613.docx', 'Ho so 1 lần.docx', 'Bang ke ho so.docx', 'HD bang ke.docx',
}
NEAR_DUPLICATE = 0.9  # tỉ lệ đoạn trùng (theo file nhỏ hơn) để coi hai file là một
MIN_FILE_CHUNKS = 20  # bỏ qua file quá nhỏ khi so file trùng


def call(base, method, path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)['result']


def content_key(text):
    return hashlib.md5(re.sub(r'\s+', ' ', text or '').strip().lower().encode()).hexdigest()


def load_points(base, collection):
    points, offset = [], None
    while True:
        body = {'limit': 5000, 'with_payload': ['source_file', 'raw_text', 'loai_tl', 'hl_den'], 'with_vector': False}
        if offset is not None:
            body['offset'] = offset
        page = call(base, 'POST', f'/collections/{collection}/points/scroll', body)
        for point in page['points']:
            payload = point['payload']
            points.append((str(point['id']), payload.get('source_file') or '', content_key(payload.get('raw_text')),
                           payload.get('loai_tl'), payload.get('hl_den') or 0))
        offset = page.get('next_page_offset')
        if offset is None:
            return points


def plan(points, drafts=(), valid_until=None):
    """Trả về (danh sách id cần xoá, báo cáo). Thuần dữ liệu để test được.

    points: (id, source_file, content_key); drafts: tên file là dự thảo (loai_tl = du_thao);
    valid_until: {source_file: hl_den}. Khi trùng, giữ bản ở văn bản còn hiệu lực lâu hơn.
    """
    valid_until = valid_until or {}
    drop_files = OFF_TOPIC | set(drafts)
    by_file = {}
    for point_id, source, key in points:
        by_file.setdefault(source, {}).setdefault(key, []).append(point_id)
    remove, report = set(), {'off_topic': {}, 'drafts': {}, 'duplicate_files': [],
                             'within_file': 0, 'cross_file': 0}
    for source in sorted(by_file):
        if source in drop_files:
            ids = [i for group in by_file[source].values() for i in group]
            remove.update(ids)
            report['off_topic' if source in OFF_TOPIC else 'drafts'][source] = len(ids)
    # Thứ tự ưu tiên giữ: còn hiệu lực lâu hơn, rồi nhiều đoạn khác nhau hơn, rồi tên đứng trước.
    names = sorted((s for s in by_file if s not in drop_files),
                   key=lambda s: (-valid_until.get(s, 0), -len(by_file[s]), s))
    dropped = set()
    for i, keep in enumerate(names):
        if keep in dropped or len(by_file[keep]) < MIN_FILE_CHUNKS:
            continue
        for other in names[i + 1:]:
            if other in dropped or len(by_file[other]) < MIN_FILE_CHUNKS:
                continue
            a, b = set(by_file[keep]), set(by_file[other])
            if len(a & b) / min(len(a), len(b)) >= NEAR_DUPLICATE:
                dropped.add(other)
                # Chỉ bỏ đoạn đã có ở file được giữ; đoạn riêng của file kia vẫn giữ.
                for key in a & b:
                    remove.update(by_file[other][key])
                report['duplicate_files'].append((other, keep))
    # Trùng trong cùng file: giữ id nhỏ nhất của mỗi nội dung.
    for source, groups in by_file.items():
        if source in drop_files:
            continue
        for ids in groups.values():
            if remove.issuperset(ids):
                continue
            extra = sorted(ids)[1:]
            remove.update(extra)
            report['within_file'] += len(extra)
    # Trùng giữa các file: giữ bản ở file đứng trước theo thứ tự ưu tiên ở trên.
    rank = {name: i for i, name in enumerate(names)}
    holders = {}
    for source in names:
        for key, ids in by_file[source].items():
            alive = [i for i in ids if i not in remove]
            if alive:
                holders.setdefault(key, []).append((rank[source], alive))
    for groups in holders.values():
        for _, ids in sorted(groups)[1:]:
            remove.update(ids)
            report['cross_file'] += len(ids)
    return sorted(remove), report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--qdrant', default='http://127.0.0.1:6333')
    parser.add_argument('--collection', default='BHXH')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    loaded = load_points(args.qdrant, args.collection)
    drafts = {source for _, source, _, kind, _ in loaded if kind == 'du_thao'}
    valid_until = {source: until for _, source, _, _, until in loaded}
    points = [row[:3] for row in loaded]
    remove, report = plan(points, drafts, valid_until)
    print(f'Tổng điểm: {len(points)}')
    print(f'Lạc đề: {sum(report["off_topic"].values())} điểm trong {len(report["off_topic"])} file')
    for name, count in report['off_topic'].items():
        print(f'  - {name}: {count}')
    print(f'Dự thảo: {sum(report["drafts"].values())} điểm trong {len(report["drafts"])} file')
    for name, count in report['drafts'].items():
        print(f'  - {name}: {count}')
    print(f'File trùng gần hoàn toàn: {len(report["duplicate_files"])}')
    for other, keep in report['duplicate_files']:
        print(f'  - bỏ "{other}"  (giữ "{keep}")')
    print(f'Đoạn trùng trong cùng file: {report["within_file"]}')
    print(f'Đoạn trùng giữa các file: {report["cross_file"]}')
    print(f'Sẽ xoá: {len(remove)} → còn lại {len(points) - len(remove)}')
    if not args.apply:
        print('Chưa xoá gì (thêm --apply để thực hiện).')
        return 0
    snapshot = call(args.qdrant, 'POST', f'/collections/{args.collection}/snapshots?wait=true')
    print(f'Snapshot: {snapshot["name"]}')
    for start in range(0, len(remove), 1000):
        call(args.qdrant, 'POST', f'/collections/{args.collection}/points/delete?wait=true',
             {'points': remove[start:start + 1000]})
    remaining = call(args.qdrant, 'POST', f'/collections/{args.collection}/points/count', {'exact': True})['count']
    print(f'Đã xoá. Còn lại {remaining} điểm.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
