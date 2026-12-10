"""Chấm bộ đề RAG qua HTTP, kiểm tra nguồn Qdrant và so sánh các lần chạy."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import statistics
import sys
import time
import unicodedata

import requests

from refusal import is_refusal

BASE_DIR = Path(__file__).resolve().parent
GROUPS = ('tra_cuu', 'suy_luan', 'hoi_tiep', 'ngoai_pham_vi', 'chi_huong')
# Nhóm "trong phạm vi": phải trả lời (chi_huong = câu cần chỉ nơi hỏi, không được từ chối cứng).
IN_SCOPE = ('tra_cuu', 'suy_luan', 'hoi_tiep', 'chi_huong')
TOTAL = 'tong_trong_pham_vi'
METRICS = ('n', 'correct_pct', 'wrong_refusal_pct', 'cite_law_pct', 'p50_s', 'p90_s')
# "Theo khoản 5 Điều 33 Luật ... số 41/2024/QH15, người lao động ...": văn bản có số hiệu rồi tới nội dung (yêu cầu 28/11).
# "khoản 2.2" (Quyết định 366): dấu chấm giữa hai chữ số không phải hết câu (H019, 29/11).
_CITE = re.compile(r'(?:[Tt]heo|[Cc]ăn cứ|[Tt]ại)\s+(?:quy định tại\s+)?(?:điểm|khoản|Điều)(?:[^.]|(?<=\d)\.(?=\d)){0,120}?'
                   r'\bsố\s+\d+/(?:\d{4}/)?[A-ZĐ][\w-]*[^.,]{0,60}?,\s*\w')


def normalize(text: str) -> str:
    text = unicodedata.normalize('NFC', text).lower()
    text = re.sub(r'(?<![\w.])\d{1,3}(?:\.\d{3})+(?!\d|\.\d)',
                  lambda match: match.group().replace('.', ''), text)
    # "22 phần trăm" và "22%" cùng nghĩa (Gemini giữ chữ số nhưng có lúc viết chữ "phần trăm").
    text = re.sub(r'(?<![\w.,])(\d+(?:,\d+)?)\s*phần trăm', r'\1%', text)
    # "01 tháng 7", "06 tháng" và "1 tháng 7", "6 tháng" cùng nghĩa (T010, 28/11); giữ "0,03", "0.5".
    text = re.sub(r'(?<![\d.,])0(\d)(?![\d.,]\d|\d)', r'\1', text)
    return ' '.join(text.split())


NEGATIONS = ('không', 'chưa', 'chẳng', 'chả')
_NEGATED_BEFORE = re.compile(
    r'\b(?:' + '|'.join(NEGATIONS) + r')(?:\s+(?:phải|là|cần|đủ|đến|đóng|tham gia|'
    r'bảo hiểm(?: xã hội| thất nghiệp)?|bhxh|bhtn|được|bằng|mức|tối thiểu))*\s+$')
_REJECTED_AFTER = re.compile(
    r'(?:\s+(?:đóng|tham gia|bảo hiểm(?: xã hội| thất nghiệp)?|bhxh|bhtn))*'
    r'\s+(?:là\s+)?(?:sai\b|(?:chưa|không)\s+(?:đúng|chính xác)\b)')
_UNIVERSAL_RATE = re.compile(
    r'\b(?:(?:(?:áp dụng )?(?:cho|trong|với) )?(?:mọi|tất cả(?: các)?|bất kỳ) trường hợp|'
    r'luôn(?: luôn)? (?=là\b|được\b|hưởng\b)|bất kể\b|không phụ thuộc\b)')


def contains(text: str, option: str, skip_negated: bool = True) -> bool:
    """Đáp án có trong câu trả lời (text đã normalize) theo đúng biên từ và số.

    "15 năm" không khớp "115 năm"; "8 tháng" không khớp "18 tháng" hay "1,8 tháng".
    Cụm đứng ngay sau "không/chưa/chẳng/chả" không tính (trừ khi đáp án tự mở đầu bằng từ phủ định).
    """
    option = normalize(option)
    if not option:
        return False
    pattern = re.escape(option)
    if option[0].isalnum():
        pattern = r'(?<!\w)(?<!\d[.,])' + pattern
    if option[-1].isalnum():
        pattern += r'(?!\w)(?![.,]\d)'
    negated_option = option.split()[0] in NEGATIONS
    for match in re.finditer(pattern, text):
        if skip_negated:
            if not negated_option and _NEGATED_BEFORE.search(text, 0, match.start()):
                continue
            if _REJECTED_AFTER.match(text, match.end()):
                continue
        return True
    return False


def cites_law(answer: str) -> bool:
    return bool(_CITE.search(answer or ''))


def has_forbidden_content(item, text, forbidden):
    if any(contains(text, option, skip_negated=False) for option in forbidden):
        return True
    if item.get('ty_le_co_dieu_kien'):
        for sentence in re.split(r'[;?!]|\.(?!\d)', text):
            blanket = any(not _NEGATED_BEFORE.search(sentence, 0, m.start())
                          for m in _UNIVERSAL_RATE.finditer(sentence))
            if blanket and any(not _NEGATED_BEFORE.search(sentence, 0, m.start())
                               and not _REJECTED_AFTER.match(sentence, m.end())
                               for m in re.finditer(r'\d+(?:[.,]\d+)?\s*%', sentence)):
                return True
    return False


def score_item(item: dict, answer: str) -> dict:
    refused = is_refusal(answer)
    text = normalize(answer)
    if item['group'] == 'ngoai_pham_vi':
        correct = refused
    elif item['group'] == 'chi_huong':
        # Đạt khi chỉ đúng nơi hỏi; câu "chưa tìm thấy" đi kèm chỉ hướng không tính là từ chối.
        correct = bool(text) and all(
            any(contains(text, option) for option in alternatives)
            for alternatives in item.get('must_include', [])
        )
        refused = refused and not correct
    else:
        correct = bool(text) and not refused and all(
            any(contains(text, option) for option in alternatives)
            for alternatives in item.get('must_include', [])
        )
    correct = correct and not has_forbidden_content(item, text, item.get('must_not_include', []))
    return {'correct': correct, 'refused': refused, 'cites_law': cites_law(answer)}


def _cite_pct(rows: list[dict]) -> float:
    # Chỉ tính câu trong phạm vi có trả lời (không từ chối); chỉ hướng không bắt buộc nêu luật.
    answered = [row for row in rows if row['group'] in ('tra_cuu', 'suy_luan', 'hoi_tiep') and not row['refused']]
    return 100 * sum(bool(row.get('cites_law')) for row in answered) / len(answered) if answered else 0.0


def summarize(results: list[dict]) -> dict:
    groups = {group: [row for row in results if row['group'] == group]
              for group in GROUPS}
    groups[TOTAL] = [row for row in results if row['group'] in IN_SCOPE]
    for kieu in sorted({row['kieu'] for row in results if 'kieu' in row}):
        groups[f'kieu-{kieu}'] = [row for row in results if row.get('kieu') == kieu]
    summary = {}
    for group, rows in groups.items():
        n = len(rows)
        seconds = [row['seconds'] for row in rows]
        if n >= 2:
            quantiles = statistics.quantiles(seconds, n=100, method='inclusive')
            p50, p90 = quantiles[49], quantiles[89]
        else:
            p50 = p90 = seconds[0] if seconds else 0.0
        summary[group] = {
            'n': n,
            'correct_pct': 100 * sum(row['correct'] for row in rows) / n if n else 0.0,
            'wrong_refusal_pct': 100 * sum(
                row['refused'] and row['group'] in IN_SCOPE for row in rows
            ) / n if n else 0.0,
            'cite_law_pct': _cite_pct(rows),
            'p50_s': p50,
            'p90_s': p90,
        }
    return summary


def rescore(report: dict, items: list[dict]) -> dict:
    """Chấm lại câu trả lời đã lưu theo đáp án và bộ chấm hiện tại (để so các lần chạy công bằng)."""
    key = {item['id']: item for item in items}
    rows = []
    for row in report['items']:
        item = key.get(row['id'])
        rows.append({**row, **score_item(item, row['answer'])} if item else row)
    return {**report, 'items': rows, 'summary': summarize(rows)}


def compare(prev: dict, cur: dict) -> str:
    prev, cur = prev.get('summary', prev), cur.get('summary', cur)
    lines = ['nhóm | ' + ' | '.join(f'{key} (trước/sau/chênh)' for key in METRICS)]
    for group in (*GROUPS, TOTAL):
        cells = []
        for key in METRICS:
            before, after = prev.get(group, {}).get(key, 0), cur.get(group, {}).get(key, 0)
            cells.append(f'{before:.2f}/{after:.2f}/{after - before:+.2f}')
        lines.append(group + ' | ' + ' | '.join(cells))
    return '\n'.join(lines)


def check_data(items: list[dict]) -> int:
    failed = []
    for item in items:
        if not item.get('source'):
            continue
        try:
            source_file, article = (
                unicodedata.normalize('NFC', part.strip())
                for part in item['source'].rsplit('|', 1)
            )
            body = {
                'filter': {'must': [{'key': 'source_file', 'match': {'value': source_file}}]},
                'with_payload': ['text', 'raw_text', 'dieu'],
                'with_vector': False,
                'limit': 100,
            }
            chunks = []
            while True:
                response = requests.post(
                    'http://localhost:6333/collections/BHXH/points/scroll',
                    json=body, timeout=60,
                )
                response.raise_for_status()
                result = response.json()['result']
                for point in result['points']:
                    payload = point.get('payload') or {}
                    dieu = unicodedata.normalize('NFC', payload.get('dieu') or '').strip()
                    if dieu == article or dieu.startswith(article + '.'):
                        chunks.extend(payload.get(key) or '' for key in ('text', 'raw_text'))
                offset = result.get('next_page_offset')
                if offset is None:
                    break
                body['offset'] = offset
            text = normalize(' '.join(chunks))
            if not text or not all(
                any(normalize(option) in text for option in alternatives)
                for alternatives in (item.get('can_cu') or item.get('must_include', []))
            ):
                failed.append(item['id'])
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            failed.append(item['id'])
            print(f"{item['id']}: lỗi kiểm tra dữ liệu: {exc}", file=sys.stderr)
    for item_id in failed:
        print(f'{item_id}: không đạt')
    print(f'{len(failed)} câu không đạt')
    return int(bool(failed))


def ask(url: str, question: str, session: str, use_bank: bool = False) -> str:
    # Mặc định bỏ qua kho câu trả lời đã duyệt: câu đề trùng câu mẫu của kho sẽ không đo được RAG.
    try:
        response = requests.post(url, json={'text': question, 'session': session, 'bo_qua_kho': not use_bank},
                                 timeout=60)
        response.raise_for_status()
        data = response.json()
        answer = data.get('answer', '')
        return answer if data.get('success', True) and isinstance(answer, str) else ''
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f'{session}: lỗi request: {exc}', file=sys.stderr)
        return ''


def run_items(items: list[dict], url: str, label: str, delay: float,
              ask=ask, sleep=time.sleep) -> list[dict]:
    """Hỏi từng câu (kèm các lượt trước trong cùng phiên), chấm câu cuối."""
    results = []
    first = True
    for item in items:
        session = f"{label}-{item['id']}"
        history = item.get('history', [])
        questions = [*history, item['question']]
        for index, question in enumerate(questions):
            if not first:
                sleep(max(1.0, delay))
            first = False
            if index < len(history):
                ask(url, question, session)
                continue
            if item.get('cho_giay'):
                sleep(item['cho_giay'])
            start = time.perf_counter()
            answer = ask(url, question, session)
            seconds = time.perf_counter() - start
            row = {'id': item['id'], 'group': item['group'], 'question': question,
                   'answer': answer, 'seconds': seconds, **score_item(item, answer)}
            if 'kieu' in item:
                row['kieu'] = item['kieu']
            results.append(row)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:4040/api/chat')
    parser.add_argument('--label', help='tên lần chạy')
    parser.add_argument('--bo-de', type=Path, default=BASE_DIR / 'eval' / 'bo_de.json')
    parser.add_argument('--delay', type=float, default=1.0, help='nghỉ giữa request, tối thiểu 1 giây')
    parser.add_argument('--prev', type=Path, help='file kết quả lần trước')
    parser.add_argument('--check-data', action='store_true', help='kiểm tra đáp án với Qdrant')
    parser.add_argument('--dung-kho', action='store_true',
                        help='cho phép trả từ kho câu trả lời đã duyệt (mặc định bỏ qua để đo RAG)')
    parser.add_argument('--rescore', type=Path, nargs='+', help='chấm lại file kết quả theo --bo-de hiện tại')
    args = parser.parse_args()
    if args.rescore:
        items = json.loads(args.bo_de.read_text(encoding='utf-8'))
        for path in args.rescore:
            report = rescore(json.loads(path.read_text(encoding='utf-8')), items)
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(f"{path.name}: {report['summary'][TOTAL]['correct_pct']:.2f}%")
        return 0
    if not args.check_data and (
        not args.label or args.label in ('.', '..') or Path(args.label).name != args.label
    ):
        parser.error('--label phải là tên lần chạy, không chứa đường dẫn')
    items = json.loads(args.bo_de.read_text(encoding='utf-8'))
    if args.check_data:
        return check_data(items)

    results = run_items(items, args.url, args.label, args.delay,
                        ask=lambda url, question, session: ask(url, question, session, use_bank=args.dung_kho))

    summary = summarize(results)
    report = {
        'label': args.label, 'time': datetime.now(timezone.utc).isoformat(),
        'url': args.url, 'dung_kho': args.dung_kho, 'summary': summary, 'items': results,
    }
    output = BASE_DIR / '.runtime' / 'eval' / f'{args.label}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('nhóm | ' + ' | '.join(METRICS))
    for group, stats in summary.items():
        print(group + ' | ' + ' | '.join(f'{stats[key]:.2f}' for key in METRICS))
    if args.prev:
        print(compare(json.loads(args.prev.read_text(encoding='utf-8')), report))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
