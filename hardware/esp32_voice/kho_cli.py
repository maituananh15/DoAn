#!/usr/bin/env python3
"""Duyệt kho câu trả lời Emily.

  kho_cli.py log            # câu hỏi AI đã trả lời, hỏi nhiều nhất trước, chưa có trong kho
  kho_cli.py draft "<câu>"  # tạo mục nháp từ câu trả lời AI mới nhất (hoặc --answer)
  kho_cli.py approve <id> --by <tên>
  kho_cli.py list | check

Sửa nội dung/căn cứ trực tiếp trong kho/answers.json; chỉ mục da_duyet mới được Emily dùng.
"""
import argparse
from collections import OrderedDict
from datetime import date
import json
from pathlib import Path
from answer_bank import validate
from persona import normalized

ROOT = Path(__file__).resolve().parent
DEFAULT_BANK = ROOT / 'kho' / 'answers.json'
DEFAULT_LOG = ROOT / '.runtime' / 'nhat_ky_cau_hoi.jsonl'


def read_log(path):
    rows = []
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get('tier') == 'ai' and row.get('question'):
            rows.append(row)
    return rows


def log_summary(log_path, entries):
    known = {normalized(q) for e in entries for q in e.get('cau_hoi_mau', [])}
    groups = OrderedDict()
    for row in read_log(log_path):
        key = normalized(row['question'])
        if key in known:
            continue
        group = groups.setdefault(key, {'count': 0})
        group.update(count=group['count'] + 1, question=row['question'], answer=row.get('answer', ''))
    return sorted(groups.values(), key=lambda g: -g['count'])


def load(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []


def save(path, entries):
    problems = validate(entries)
    if problems:
        raise ValueError('; '.join(problems))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def make_id(question, entries):
    base = '-'.join(normalized(question).split())[:60].strip('-') or 'cau-hoi'
    taken = {e.get('id') for e in entries}
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f'{base}-{n}', n + 1
    return candidate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--bank', type=Path, default=DEFAULT_BANK)
    parser.add_argument('--log', type=Path, default=DEFAULT_LOG)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list'); sub.add_parser('check')
    log_cmd = sub.add_parser('log'); log_cmd.add_argument('--limit', type=int, default=30)
    draft = sub.add_parser('draft'); draft.add_argument('question'); draft.add_argument('--answer')
    approve = sub.add_parser('approve'); approve.add_argument('id'); approve.add_argument('--by', required=True)
    approve.add_argument('--date', default=date.today().isoformat())
    args = parser.parse_args(argv)
    entries = load(args.bank)

    if args.command == 'check':
        problems = validate(entries)
        for problem in problems:
            print('LỖI', problem)
        if problems:
            return 1
        approved = sum(e['trang_thai'] == 'da_duyet' for e in entries)
        print(f'Kho hợp lệ: {approved} đã duyệt / {len(entries)} mục.')
        return 0
    if args.command == 'list':
        for e in entries:
            print(f"{e.get('trang_thai', '?'):13} {e.get('id')}: {(e.get('cau_hoi_mau') or ['?'])[0]}")
        return 0
    if args.command == 'log':
        for row in log_summary(args.log, entries)[:args.limit]:
            print(f"{row['count']:3}× {row['question']}\n     → {row['answer'][:160]}")
        return 0
    if args.command == 'draft':
        answer = args.answer
        if answer is None:
            key = normalized(args.question)
            matches = [r for r in read_log(args.log) if normalized(r['question']) == key]
            answer = matches[-1].get('answer') if matches else None
        if not answer:
            print('Không có câu trả lời AI cho câu này trong nhật ký; hãy thêm --answer.')
            return 1
        entry = {'id': make_id(args.question, entries), 'cau_hoi_mau': [args.question], 'tra_loi': answer,
                 'can_cu': [], 'trang_thai': 'nhap', 'nguoi_duyet': '', 'ngay_duyet': '',
                 'ghi_chu': 'Kiểm tra nội dung và căn cứ còn hiệu lực trước khi duyệt.'}
        save(args.bank, entries + [entry])
        print(f"Đã tạo nháp {entry['id']}. Sửa nội dung/căn cứ trong {args.bank} rồi chạy approve.")
        return 0
    if args.command == 'approve':
        entry = next((e for e in entries if e.get('id') == args.id), None)
        if entry is None:
            print(f'Không có mục {args.id} trong kho.')
            return 1
        entry.update(trang_thai='da_duyet', nguoi_duyet=args.by, ngay_duyet=args.date)
        save(args.bank, entries)
        print(f'Đã duyệt {args.id}. Emily dùng ngay, không cần khởi động lại.')
        return 0
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
