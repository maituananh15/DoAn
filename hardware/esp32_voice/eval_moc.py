"""Tầng C: hỏi Emily song song rồi chấm theo 7 tiêu chí câu trả lời mốc (duyệt 29/11/2026).

Quy tắc chấm được bằng code: đúng đáp án, mở đầu bằng điều luật có số hiệu, có câu "Như vậy,", ngắn (≤ 130 từ),
không markdown, kết thúc bằng đúng một câu hỏi lại. Giám khảo mô hình chấm phần cần hiểu nghĩa: trả lời thẳng điều
người hỏi muốn biết, áp vào hoàn cảnh của họ, gọn (chỉ phần luật liên quan điều được hỏi), không sai/bịa.
Người dùng 29/11: bỏ tiêu chí cũ "nói luôn điều họ sẽ hỏi tiếp"; không nói điều người ta không hỏi, cuối câu chỉ hỏi
lại dữ kiện còn thiếu hoặc hỏi người hỏi muốn biết thêm gì không.
Giám khảo: máy chủ chat kiểu OpenAI đặt qua MOC_JUDGE_URL, MOC_JUDGE_MODEL, MOC_JUDGE_KEY. Chưa đặt, hoặc thêm
--gemini-judge, thì dùng khóa Gemini trong .env, từ khóa cuối để không tranh lượt với Emily. Câu mốc để so: chọn trong eval/cau_moc.json câu cùng chủ đề nhất.

Dùng: .venv/bin/python eval_moc.py --in eval/bo_de.json .runtime/sinh/A.jsonl --sample 1000 --workers 4 --label C1
"""
import argparse
import json
import os
import random
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from eval_rag import ask, cites_law, contains, has_forbidden_content, normalize
from refusal import is_refusal

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / '.runtime' / 'eval'
MAX_WORDS = 130
# Robot đọc cho người nghe (29/11): câu dài hơn mức này hoặc có ngoặc là khó nghe.
MAX_SENTENCE_WORDS = 35
JUDGE_KEYS = ('thang', 'hoan_canh', 'gon', 'sai_bia')
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
_MARKDOWN = re.compile(r'\*\*|^\s*#|^\s*[-•*]\s|^\s*\d+[.)]\s', re.M)

JUDGE_PROMPT = """Bạn là giám khảo chấm câu trả lời của trợ lý giọng nói Emily về bảo hiểm xã hội Việt Nam.
Người hỏi là người dân thường. Câu trả lời tốt: nêu căn cứ luật có số hiệu cho đúng điều được hỏi, trả lời thẳng
điều họ hỏi (có con số nếu họ hỏi số), áp vào đúng hoàn cảnh họ kể (tuổi, giới, số năm, lương), không nói thêm những
điều họ không hỏi (thủ tục, hạn nộp, chế độ khác, các trường hợp khác không áp dụng cho họ), không sai, không bịa,
và kết thúc bằng một câu hỏi lại dữ kiện còn thiếu hoặc hỏi họ có muốn biết thêm gì không.

Câu trả lời mốc (điểm tối đa) để so sánh:
{moc}

Lịch sử hội thoại trước: {history}
Câu hỏi: {question}
Đáp án đúng phải có (theo luật): {phai_co}
Điều luật liên quan: {dieu}

Câu trả lời cần chấm:
{answer}

Chấm mỗi tiêu chí 0, 1 hoặc 2:
- thang: 2 = trả lời thẳng, đủ điều người hỏi muốn biết; 1 = có nhưng mơ hồ hoặc thiếu một phần; 0 = không trả lời.
- hoan_canh: 2 = áp đúng vào số liệu, hoàn cảnh người hỏi đã kể; 1 = chung chung; 0 = sai hoàn cảnh.
- gon: 2 = chỉ nêu phần luật và thông tin liên quan điều được hỏi; 1 = có thêm một ít điều không được hỏi; 0 = nói
  nhiều quy định, trường hợp hoặc thủ tục người hỏi không hỏi.
- sai_bia: 2 = không thấy sai hay bịa; 1 = có chỗ đáng ngờ; 0 = có thông tin sai rõ ràng.
Chỉ in một JSON: {{"thang": n, "hoan_canh": n, "gon": n, "sai_bia": n, "thieu": "điều người hỏi đã hỏi mà câu trả lời chưa trả lời, rỗng nếu đủ", "thua": "điều người hỏi không hỏi mà câu trả lời nói thêm, rỗng nếu không có", "ly_do": "một câu"}}"""

DEFAULT_MOC = ('Hỏi: "chào em, anh năm nay 58 tuổi, đóng bhxh được 22 năm thì sau này lương hưu được bao nhiêu phần trăm"\n'
               'Trả lời: "Theo điểm b khoản 1 Điều 66 Luật Bảo hiểm xã hội số 41/2024/QH15, lương hưu của lao động nam '
               'bằng 45% mức bình quân tiền lương đóng bảo hiểm xã hội khi đóng đủ 20 năm, mỗi năm đóng thêm được tính '
               'thêm 2%, tối đa 75%. Như vậy, với 22 năm đã đóng, anh được 49% mức bình quân tiền lương đóng bảo hiểm xã '
               'hội. Anh có muốn biết thêm khi nào đủ tuổi nghỉ hưu hoặc tỷ lệ nếu đóng tiếp không?"')


MOC_FILE = BASE_DIR / 'eval' / 'cau_moc.json'
_WORD = re.compile(r'[^\W\d_]+')
_FOLD = {'đẻ': 'sinh', 'lãnh': 'lĩnh', 'bhtn': 'thất nghiệp', 'bhyt': 'y tế', 'bhxh': 'bảo hiểm xã hội'}


def load_mocs(path: Path = MOC_FILE) -> list[dict]:
    """10 câu mốc đã đối chiếu nguyên văn kho luật (M2, 29/11/2026)."""
    return json.loads(path.read_text()) if path.exists() else []


def _words(text: str) -> set[str]:
    words = set()
    for word in _WORD.findall(normalize(text)):
        words.update(_FOLD.get(word, word).split())
    return words


def chon_moc(question: str, mocs: list[dict]) -> str:
    """Chọn câu mốc gần chủ đề câu hỏi nhất (trùng từ nhiều nhất) để giám khảo so cùng loại."""
    asked = _words(question)
    best = max(mocs, key=lambda moc: len(asked & _words(moc['cau_hoi'] + ' ' + moc['chu_de'])), default=None)
    if best is None:
        return DEFAULT_MOC
    return f'Hỏi: "{best["cau_hoi"]}"\nTrả lời: "{best["tra_loi"]}"'


def _must(item):
    return item.get('phai_co', item.get('must_include', [])), item.get('khong_duoc_co', item.get('must_not_include', []))


def longest_sentence(answer: str) -> int:
    from speech_text import split_citation_lead
    sentences = re.split(r'(?<=[.?!])\s+', split_citation_lead(answer.strip()))
    return max((len(sentence.split()) for sentence in sentences), default=0)


def rule_scores(item: dict, answer: str) -> dict:
    """Các tiêu chí chấm được bằng code."""
    answer = answer or ''
    text = normalize(answer)
    must, must_not = _must(item)
    refused = is_refusal(answer)
    if item.get('group') == 'ngoai_pham_vi':
        dung = refused
    else:
        dung = bool(text) and not refused and all(any(contains(text, o) for o in alts) for alts in must)
    dung = dung and not has_forbidden_content(item, text, must_not)
    return {
        'dung': dung,
        'tu_choi': refused,
        'mo_dau_luat': answer.lstrip().startswith(('Theo', 'Căn cứ')) and cites_law(answer),
        'nhu_vay': 'Như vậy,' in answer,
        'so_tu': len(answer.split()),
        'ngan': len(answer.split()) <= MAX_WORDS,
        'khong_markdown': not _MARKDOWN.search(answer),
        'hoi_lai_toi_da_1': answer.count('?') <= 1,
        'ket_cau_hoi': answer.count('?') == 1 and answer.rstrip().endswith('?'),
        'cau_dai_nhat': longest_sentence(answer),
        'de_nghe': longest_sentence(answer) <= MAX_SENTENCE_WORDS and '(' not in answer,
    }


def parse_judge(text: str) -> dict | None:
    match = re.search(r'\{.*\}', text or '', re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except ValueError:
        return None
    if not all(isinstance(data.get(key), int) for key in JUDGE_KEYS):
        return None
    return data


def _chat_backend(url: str, model: str, key: str | None):
    """Giám khảo qua API chat kiểu OpenAI (/v1/chat/completions)."""
    def call(prompt: str) -> str:
        response = requests.post(url, timeout=180, headers={'Authorization': f'Bearer {key}'} if key else {},
                                 json={'model': model, 'messages': [{'role': 'user', 'content': prompt}]})
        data = response.json()
        if 'error' in data:
            raise RuntimeError(str(data['error'])[:200])
        return data['choices'][0]['message']['content']
    return call


def _gemini_backend(key: str, model: str):
    def call(prompt: str) -> str:
        response = requests.post(GEMINI_URL.format(model=model), timeout=120, headers={'x-goog-api-key': key},
                                 json={'contents': [{'parts': [{'text': prompt}]}],
                                       'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'}})
        data = response.json()
        if 'error' in data:
            raise RuntimeError(str(data['error'].get('status', data['error']))[:200])
        return data['candidates'][0]['content']['parts'][0]['text']
    return call


def _load_env():
    env = BASE_DIR.parents[1] / '.env'
    values = {}
    if env.exists():
        for line in env.read_text().splitlines():
            name, sep, value = line.partition('=')
            if sep:
                values[name.strip()] = value.strip().strip('"\'')
    return values


def default_backends(gemini: bool = False) -> list:
    """Giám khảo đặt qua MOC_JUDGE_URL/MOC_JUDGE_MODEL; chưa đặt hoặc bật --gemini-judge thì thêm khóa Gemini."""
    url, model = os.getenv('MOC_JUDGE_URL'), os.getenv('MOC_JUDGE_MODEL')
    backends = [(model, _chat_backend(url, model, os.getenv('MOC_JUDGE_KEY')))] if url and model else []
    if backends and not gemini:
        return backends
    env = _load_env()
    model = os.getenv('MOC_JUDGE_GEMINI_MODEL', env.get('GEMINI_MODEL', 'gemini-3.5-flash-lite'))
    names = ['GEMINI_API_KEY'] + [f'GEMINI_API_KEY_{n}' for n in range(2, 21)]
    keys = [env[name] for name in names if env.get(name)]
    # Emily dùng từ khóa đầu; giám khảo dùng từ khóa cuối.
    backends += [(f'gemini-khoa-{len(keys) - index}', _gemini_backend(key, model))
                 for index, key in enumerate(reversed(keys))]
    return backends


class _Backends:
    """Bỏ qua giám khảo vừa lỗi (hết hạn mức) trong 10 phút để không gọi lại vô ích."""

    def __init__(self, backends):
        self.backends = backends
        self.down = {}

    def __iter__(self):
        now = time.time()
        return iter([(name, call) for name, call in self.backends if self.down.get(name, 0) <= now])

    def fail(self, name):
        self.down[name] = time.time() + 600


def judge(item: dict, answer: str, backends, moc: str = DEFAULT_MOC) -> dict | None:
    must, _ = _must(item)
    prompt = JUDGE_PROMPT.format(moc=moc, history=json.dumps(item.get('history', []), ensure_ascii=False),
                                 question=item['question'], phai_co=json.dumps(must, ensure_ascii=False),
                                 dieu=', '.join(item.get('dieu', [])) or item.get('source', ''), answer=answer)
    for name, call in backends:
        try:
            result = parse_judge(call(prompt))
        except Exception:
            if hasattr(backends, 'fail'):
                backends.fail(name)
            continue
        if result is not None:
            return {**result, 'giam_khao': name}
    return None


def passes_moc(item: dict, rules: dict, verdict: dict | None) -> bool:
    if item.get('group') == 'ngoai_pham_vi':
        return rules['dung']
    if verdict is None:
        return False
    return (all(rules[key] for key in ('dung', 'mo_dau_luat', 'nhu_vay', 'ngan', 'khong_markdown', 'ket_cau_hoi'))
            and verdict['thang'] == 2 and verdict['hoan_canh'] >= 1 and verdict['gon'] == 2 and verdict['sai_bia'] == 2)


def sample_items(items: list[dict], n: int, seed: int = 1) -> list[dict]:
    """Chọn đều theo chủ đề: chủ đề ít câu lấy hết, phần còn lại chia đều cho chủ đề khác."""
    rng = random.Random(seed)
    groups = {}
    for item in items:
        groups.setdefault(item.get('chu_de') or item.get('group') or 'khac', []).append(item)
    for rows in groups.values():
        rng.shuffle(rows)
    chosen, remaining = [], n
    for index, topic in enumerate(sorted(groups, key=lambda name: len(groups[name]))):
        share = remaining // (len(groups) - index)
        take = groups[topic][:share]
        chosen += take
        remaining -= len(take)
    return chosen


def summarize(rows: list[dict]) -> dict:
    def stats(group):
        seconds = sorted(row['seconds'] for row in group)
        return {'n': len(group),
                'dung_pct': round(100 * sum(row['dung'] for row in group) / len(group), 2),
                'dat_moc_pct': round(100 * sum(row['dat_moc'] for row in group) / len(group), 2),
                'de_nghe_pct': round(100 * sum(row.get('de_nghe', False) for row in group) / len(group), 2),
                'cau_dai_nhat_p50': statistics.median(row.get('cau_dai_nhat', 0) for row in group),
                'p50_s': round(statistics.median(seconds), 2),
                'p90_s': round(seconds[int(0.9 * (len(seconds) - 1))], 2)}
    topics = {}
    for row in rows:
        topics.setdefault(row.get('chu_de') or row.get('group') or 'khac', []).append(row)
    summary = {topic: stats(group) for topic, group in sorted(topics.items())}
    summary['tong'] = stats(rows)
    return summary


def _load(paths: list[Path]) -> list[dict]:
    items = []
    for path in paths:
        text = path.read_text()
        rows = [json.loads(line) for line in text.splitlines() if line.strip()] if path.suffix == '.jsonl' \
            else json.loads(text)
        for row in rows:
            row.setdefault('chu_de', row.get('group'))
            row.setdefault('group', 'suy_luan')
            row['nguon_de'] = path.name
        items += rows
    return items


MOCS = load_mocs()


def run_one(item, url, label, backends, use_judge):
    session = f"{label}-{item['id']}"
    for message in item.get('history') or []:
        if isinstance(message, str):
            question = message
        elif isinstance(message, dict) and message.get('role') == 'user' and isinstance(message.get('content'), str):
            question = message['content']
        else:
            continue
        ask(url, question, session)
    start = time.perf_counter()
    answer = ask(url, item['question'], session)
    seconds = time.perf_counter() - start
    rules = rule_scores(item, answer)
    verdict = judge(item, answer, backends, chon_moc(item['question'], MOCS)) if use_judge and item.get('group') != 'ngoai_pham_vi' else None
    return {'id': item['id'], 'chu_de': item.get('chu_de'), 'group': item.get('group'), 'kieu': item.get('kieu'),
            'question': item['question'], 'history': item.get('history', []), 'answer': answer, 'seconds': seconds,
            **rules, 'giam_khao': verdict, 'dat_moc': passes_moc(item, rules, verdict)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--in', dest='inputs', type=Path, nargs='+', required=True)
    parser.add_argument('--sample', type=int, default=0)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--label', required=True)
    parser.add_argument('--url', default='http://127.0.0.1:4040/api/chat')
    parser.add_argument('--no-judge', action='store_true')
    parser.add_argument('--gemini-judge', action='store_true',
                        help='thêm khóa Gemini làm giám khảo dự phòng (mặc định tắt để dành hạn mức cho Emily)')
    args = parser.parse_args()
    items = _load(args.inputs)
    if args.sample:
        items = sample_items(items, args.sample, args.seed)
    backends = _Backends(default_backends(args.gemini_judge))
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(lambda item: run_one(item, args.url, args.label, backends, not args.no_judge), items))
    summary = summarize(rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f'{args.label}.json'
    out.write_text(json.dumps({'label': args.label, 'summary': summary, 'items': rows}, ensure_ascii=False, indent=1))
    for topic, stats in summary.items():
        print(f"{topic} | n={stats['n']} | đúng {stats['dung_pct']}% | đạt mốc {stats['dat_moc_pct']}% | "
              f"p50 {stats['p50_s']}s | p90 {stats['p90_s']}s")
    print(f'Kết quả: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
