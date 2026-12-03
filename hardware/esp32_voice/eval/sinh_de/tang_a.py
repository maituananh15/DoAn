"""Đối chiếu tầng A thật, không truy xuất kho, không mạng, không gọi mô hình.

Thiếu facts là khoảng trống bao phủ; lệch oracle chỉ là tín hiệu cần soát luật.
Chi tiết từng câu ghi JSONL cạnh báo cáo, ví dụ trong JSON giới hạn 50/loại.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from functools import lru_cache, wraps
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import socket
import sys
import time


TODAY = date(2026, 11, 29)
_runtime = None
_captured = []
_guarded = False

# Gắn nhãn theo hàm tạo facts, không suy đoán chủ đề từ những điều luật dẫn chéo.
FACT_TOPICS = {
    'retirement_fact': ['huu_tri'], 'pension_shortfall_fact': ['huu_tri'],
    'pension_rate_fact': ['huu_tri'], 'social_pension_fact': ['huu_tri'],
    'withdraw_once_fact': ['rut_mot_lan'], 'contribution_fact': ['muc_dong'],
    'survivor_fact': ['tu_tuat'],
    'voluntary_maternity_fact': ['tu_nguyen', 'thai_san'],
    'unemployment_fact': ['that_nghiep'],
    'bhyt_rate_fact': ['bhyt'], 'bhyt_payer_fact': ['bhyt'], 'bhyt_multi_group_fact': ['bhyt'],
    'bhyt_self_referral_fact': ['bhyt'],
    'sickness_rate_fact': ['om_dau'], 'sickness_recovery_fact': ['om_dau'],
    'maternity_recovery_fact': ['thai_san'], 'father_leave_fact': ['thai_san'],
    'mother_leave_fact': ['thai_san'], 'miscarriage_fact': ['thai_san'],
    'quit_before_birth_fact': ['thai_san'], 'infertility_fact': ['thai_san'],
    'commune_part_time_rate_fact': ['muc_dong'],
    'business_owner_with_contract_fact': ['muc_dong'],
    'voluntary_regimes_fact': ['tu_nguyen'], 'unit_info_change_fact': ['muc_dong'],
    'voluntary_eligibility_fact': ['tu_nguyen'],
}
COUNTERS = ('n', 'co_du_kien', 'khop_oracle', 'khop_toan_van', 'chi_khop_trich_dan', 'co_oracle_so', 'co_du_kien_so',
            'khop_so', 'lech_oracle_so', 'thieu_tu_khoa', 'co_noi_dung_cam',
            'nghi_bat_nham_chu_de', 'ngoai_pham_vi', 'ngoai_pham_vi_chua_chan',
            'chi_huong_thieu', 'hoi_tiep_dinh_tuyen', 'tu_choi_nham', 'loi_thuc_thi')


def _deny_network(*args, **kwargs):
    raise RuntimeError('Tầng A cấm kết nối mạng/mô hình')


def _install_network_guard():
    global _guarded
    socket.socket.connect = _deny_network
    socket.socket.connect_ex = _deny_network
    socket.create_connection = _deny_network
    socket.getaddrinfo = _deny_network
    _guarded = True


def _tap(name, function):
    @wraps(function)
    def observed(*args, **kwargs):
        value = function(*args, **kwargs)
        if value:
            _captured.append({'ham': name, 'chu_de': FACT_TOPICS.get(name, []), 'text': value})
        return value
    return observed


def _init_runtime(guard=False):
    global _runtime
    if guard:
        _install_network_guard()
    if _runtime is None:
        import adaptive_rag
        from answer_flow import wrap_answerer
        from conversation_memory import ConversationMemory
        from eval_rag import normalize
        from guidance import app_reply, personal_note
        from intents import match_intent
        from query_router import classify
        from refusal import is_refusal
        # Quan sát chính các hàm mà _fact_slots đang gọi, gồm hàm mới từ việc song song.
        for name in adaptive_rag.AdaptiveRAG._fact_slots.__code__.co_names:
            original = getattr(adaptive_rag, name, None)
            if name.endswith('_fact') and callable(original):
                setattr(adaptive_rag, name, _tap(name, original))
        _runtime = dict(
            rag=adaptive_rag.AdaptiveRAG(None, None, None, None, None, None, today=lambda: TODAY),
            wrap=wrap_answerer, memory=ConversationMemory, normalize=normalize,
            app=app_reply, personal=personal_note, intent=match_intent, classify=classify,
            refusal=is_refusal)
    return _runtime


def _norm(text):
    text = _init_runtime()['normalize'](text)
    return re.sub(r'(?<=\d)\s+%', '%', text)


@lru_cache(maxsize=20000)
def _pattern(option):
    option = _norm(option)
    # Không coi 49 là 149, 49,5 hoặc 49.5; vẫn chấp nhận dấu câu cuối câu.
    left = r'(?<!\w)(?<!\d[.,])' if option[:1].isdigit() else r'(?<!\w)'
    right = r'(?!\w|[.,]\d)' if option[-1:].isdigit() else r'(?!\w)'
    return re.compile(left + re.escape(option) + right)


def chua(text, option):
    return bool(option) and bool(_pattern(option).search(_norm(text)))


def _score(text, groups, forbidden):
    normalized = _norm(text)
    missing = [group for group in groups if not any(_pattern(x).search(normalized) for x in group)]
    bad = [x for x in forbidden if _pattern(x).search(normalized)]
    return missing, bad


def _noi_dung_cham(facts, can_biet=None):
    """Ưu tiên kết luận cụ thể, tránh số trong danh sách các trường hợp của luật.

Nếu facts không có dấu phân đoạn kết luận, vẫn kiểm tra nguyên văn và giữ
giới hạn này trong metadata; đây chỉ là phép so từ khóa, không thẩm định luật.
"""
    # Hạn nộp hỏi số tháng: kết luận thường đổi sang ngày cuối cụ thể,
    # còn quy tắc 3 tháng nằm ở phần dẫn luật và vẫn trực tiếp trả lời câu hỏi.
    if can_biet == 'han_nop':
        return '\n'.join(facts)
    return '\n'.join(re.split(r'\bNhư vậy\s*[, :]\s*', fact, flags=re.I)[-1]
                     for fact in facts)


def _memory_from_history(history):
    """Chuyển message role/content thành cặp hội thoại cho ConversationMemory."""
    memory = _init_runtime()['memory']()
    turns = []
    pending = None
    for message in history:
        role, content = message['role'], message['content']
        if role == 'user' and pending is None:
            pending = content
        elif role == 'assistant' and pending is not None:
            turns.append((pending, content))
            pending = None
        else:
            raise ValueError('history phải gồm các cặp user/assistant theo thứ tự')
    if pending is not None:
        raise ValueError('history thiếu câu trả lời assistant')
    memory.replace('m3', turns)
    return memory


def danh_gia(row):
    rt = _init_runtime()
    _captured.clear()
    result = {key: row.get(key) for key in ('id', 'khung', 'chu_de', 'question', 'history',
                                           'kieu', 'slots', 'phai_co', 'khong_duoc_co', 'dieu', 'can_biet')}
    result.update(facts=[], nguon_facts=[], loi=[], loi_thuc_thi=None)
    try:
        question = row['question']
        # Dịch vụ thật làm sạch câu (answer_flow: clean_question) trước khi tính dữ kiện (29/11).
        from question_text import clean_question
        facts = rt['rag']._facts(clean_question(question, TODAY))
        sources = list(_captured)
        joined = '\n'.join(facts)
        raw_missing, bad = _score(joined, row['phai_co'], row['khong_duoc_co'])
        scored = _noi_dung_cham(facts, row.get('can_biet'))
        missing, _ = _score(scored, row['phai_co'], [])
        numeric = any(any(re.search(r'\d', x) for x in group) for group in row['phai_co'])
        numeric = row.get('slots', {}).get('_dinh_luong', numeric)
        expected = set(row.get('slots', {}).get('_chu_de_du_kien', [row['chu_de']]))
        other = [source['ham'] for source in sources
                 if source['chu_de'] and expected.isdisjoint(source['chu_de'])]
        # Dùng wrapper thật và sentinel trung tính: tới RAG không được tính là từ chối.
        reached_rag = []
        memory = _memory_from_history(row.get('history') or [])

        def deferred(text, session):
            reached_rag.append(text)
            return '__M3_CHUA_CHAY_RAG__'

        early = rt['wrap'](deferred, memory=memory)(question, 'm3')
        intent = rt['intent'](question)
        app = rt['app'](question)
        personal = rt['personal'](question)
        refused = (rt['refusal'](early) or 'ngoài phạm vi' in _norm(early)) and not reached_rag
        route = rt['classify'](question, bool(row.get('history')))
        # Giống AdaptiveRAG.plan: đang trò chuyện thì câu tra cứu cũng được viết lại theo câu trước (29/11).
        if row.get('history') and route == 'lookup':
            route = 'follow_up'
        result.update(facts=facts, nguon_facts=sources, co_du_kien=bool(facts),
                      khop_oracle=bool(facts) and not missing and not bad,
                      khop_toan_van=bool(facts) and not raw_missing and not bad,
                      chi_khop_trich_dan=bool(facts) and not raw_missing and bool(missing),
                      van_ban_cham=scored, thieu_toan_van=raw_missing,
                      oracle_so=bool(numeric), thieu=missing, noi_dung_cam=bad,
                      nguon_khac_chu_de=other, route=route, intent=intent,
                      nguon_chua_gan_nhan=[s['ham'] for s in sources if not s['chu_de']],
                      app_reply=app, personal_note=personal, flow_reply=early,
                      goi_rag=bool(reached_rag), tu_choi=bool(refused))
        if facts and (missing or bad):
            result['loi'].append('lech_oracle_so' if numeric else 'thieu_tu_khoa')
        if bad:
            result['loi'].append('co_noi_dung_cam')
        if other:
            result['loi'].append('nghi_bat_nham_chu_de')
        if row['chu_de'] == 'ngoai_pham_vi' and not refused:
            result['loi'].append('ngoai_pham_vi_chua_chan')
        if row['chu_de'] == 'chi_huong':
            guidance_missing, guidance_bad = _score(early, row['phai_co'], row['khong_duoc_co'])
            if guidance_missing or guidance_bad:
                result['loi'].append('chi_huong_thieu')
        # Câu hỏi tiếp bị trả lời trước RAG (kho, ý định có sẵn) là trả lời không theo câu trước.
        if row.get('history') and (route not in ('follow_up', 'reasoning') or not reached_rag):
            result['loi'].append('hoi_tiep_dinh_tuyen')
        if refused and row['chu_de'] not in ('ngoai_pham_vi', 'chi_huong'):
            result['loi'].append('tu_choi_nham')
    except Exception as exc:
        result['loi_thuc_thi'] = f'{type(exc).__name__}: {exc}'
        result['loi'].append('loi_thuc_thi')
    return result


def _count(counter, row):
    counter['n'] += 1
    for key in ('co_du_kien', 'khop_oracle', 'khop_toan_van', 'chi_khop_trich_dan'):
        counter[key] += bool(row.get(key))
    counter['co_oracle_so'] += bool(row.get('oracle_so'))
    counter['co_du_kien_so'] += bool(row.get('co_du_kien') and row.get('oracle_so'))
    counter['khop_so'] += bool(row.get('khop_oracle') and row.get('oracle_so'))
    counter['ngoai_pham_vi'] += row['chu_de'] == 'ngoai_pham_vi'
    for error in row['loi']:
        counter[error] += 1


def _finish(counter):
    data = {key: counter[key] for key in COUNTERS}
    for key, numerator, denominator in [
        ('co_du_kien_pct', 'co_du_kien', 'n'),
        ('khop_oracle_tren_co_du_kien_pct', 'khop_oracle', 'co_du_kien'),
        ('khop_so_tren_co_du_kien_so_pct', 'khop_so', 'co_du_kien_so'),
        ('nghi_bat_nham_tren_tat_ca_pct', 'nghi_bat_nham_chu_de', 'n'),
        ('nghi_bat_nham_tren_co_du_kien_pct', 'nghi_bat_nham_chu_de', 'co_du_kien'),
    ]:
        data[key] = round(100 * counter[numerator] / counter[denominator], 4) if counter[denominator] else None
    return data


def _read_rows(path):
    with path.open(encoding='utf-8') as handle:
        for number, line in enumerate(handle, 1):
            row = json.loads(line)
            required = {'id', 'khung', 'chu_de', 'question', 'history', 'kieu', 'slots',
                        'phai_co', 'khong_duoc_co', 'dieu', 'can_biet'}
            if not required <= row.keys():
                raise ValueError(f'Dòng {number} thiếu trường: {sorted(required - row.keys())}')
            yield row


def chay(source, dest, workers=1):
    source, dest = Path(source), Path(dest)
    details = dest.with_suffix('.chi-tiet.jsonl')
    if dest.exists() or details.exists():
        raise FileExistsError('Không ghi đè kết quả có sẵn: ' + str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    sources_before = _source_hashes()
    total = Counter()
    groups = {key: defaultdict(Counter) for key in ('theo_khung', 'theo_chu_de', 'theo_kieu')}
    examples, seen_examples = defaultdict(list), defaultdict(Counter)
    routes = Counter()

    @contextmanager
    def evaluations():
        if workers == 1:
            _init_runtime(guard=True)
            yield map(danh_gia, _read_rows(source))
        else:
            with multiprocessing.get_context('spawn').Pool(workers, initializer=_init_runtime,
                                                           initargs=(True,)) as pool:
                yield pool.imap(danh_gia, _read_rows(source), chunksize=64)

    with details.open('x', encoding='utf-8') as handle, evaluations() as rows:
        for row in rows:
            _count(total, row)
            _count(groups['theo_khung'][row['khung']], row)
            _count(groups['theo_chu_de'][row['chu_de']], row)
            for kind in row['kieu'] or ['nguyen_ban']:
                _count(groups['theo_kieu'][kind], row)
            routes[row.get('route', 'loi')] += 1
            handle.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
            for error in row['loi']:
                bucket = examples[error]
                # Mẫu phân tầng theo khung: tối đa 3/khung trước, rồi điền các chỗ còn trống.
                count = seen_examples[error][row['khung']]
                if len(bucket) < 50 and count < 3:
                    bucket.append(row)
                    seen_examples[error][row['khung']] += 1
                elif len(bucket) < 50 and total['n'] > 10000 and count < 10:
                    bucket.append(row)
                    seen_examples[error][row['khung']] += 1
            if total['n'] % 10000 == 0:
                print(f"Đã chạy {total['n']} câu ({time.perf_counter() - started:.1f}s)", file=sys.stderr)
    # Nếu một loại chỉ có một vài khung, bổ sung đủ 50 ví dụ (hoặc hết số lỗi).
    need = {key for key, value in examples.items() if len(value) < min(50, total[key])}
    if need:
        seen = {key: {row['id'] for row in examples[key]} for key in need}
        with details.open(encoding='utf-8') as handle:
            for line in handle:
                row = json.loads(line)
                for error in list(need):
                    if error in row['loi'] and row['id'] not in seen[error]:
                        examples[error].append(row)
                        seen[error].add(row['id'])
                        if len(examples[error]) >= min(50, total[error]):
                            need.remove(error)
                if not need:
                    break
    report = {'meta': {
        'today': TODAY.isoformat(), 'khong_goi_mo_hinh': True, 'chan_mang': True,
        'workers': workers, 'input': str(source), 'chi_tiet': str(details),
        'input_sha256': _sha256(source), 'seconds': round(time.perf_counter() - started, 3),
        'nguon_sha256_bat_dau': sources_before,
        'nguon_sha256_ket_thuc': _source_hashes(),
        'ghi_chu': [
            'Không có facts là bình thường; tầng A không đo chất lượng câu trả lời Gemini.',
            'Khớp số là có đủ nhóm từ khóa oracle và không có nội dung cấm trong facts; không chứng minh toàn bộ câu trả lời đúng.',
            'khop_toan_van chấm nguyên văn facts; khop_oracle/khop_so ưu tiên phần sau Như vậy nếu có, tránh số trong trích luật che kết luận sai. Riêng hạn nộp hỏi số tháng chấm cả quy tắc vì kết luận có thể chỉ ghi ngày cuối. Facts không có dấu kết luận vẫn chấm nguyên văn; chi_khop_trich_dan ghi các trường hợp chỉ toàn văn khớp.',
            'Lệch oracle hoặc khác chủ đề là tín hiệu cần đối chiếu cả hai với luật, chưa kết luận bên nào đúng.',
            'answer_flow chạy thật với bank=None; RAG thay bằng sentinel trung tính, không tự tạo từ chối.',
            'history dùng cho định tuyến; _facts chỉ nhận câu hiện tại theo đặc tả, không viết lại bằng mô hình.',
            'Nhãn chủ đề lấy từ wrapper quan sát giá trị trả về của từng hàm facts; không đổi đối số/kết quả.',
            'Một câu có thể thuộc nhiều kiểu biến thể và nhiều loại lỗi.',
        ]}, 'tong': _finish(total), 'dinh_tuyen': dict(routes),
        **{name: {key: _finish(value) for key, value in sorted(data.items())} for name, data in groups.items()},
        'vi_du': dict(examples)}
    after = report['meta']['nguon_sha256_ket_thuc']
    report['meta']['nguon_thay_doi_khi_chay'] = sorted(
        key for key in sources_before.keys() | after.keys()
        if sources_before.get(key) != after.get(key))
    with dest.open('x', encoding='utf-8') as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    return report


def _sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _source_hashes():
    root = Path(__file__).resolve().parents[2]
    paths = [p for p in root.glob('*.py') if p.name != 'eval_moc.py']
    paths.extend(Path(__file__).parent.glob('*.py'))
    return {str(p.relative_to(root)): _sha256(p) for p in sorted(paths)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--in', dest='source', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    # Máy dễ đơ (29/11): mặc định 2 tiến trình và tự hạ ưu tiên.
    parser.add_argument('--workers', type=int, default=min(2, os.cpu_count() or 1))
    args = parser.parse_args(argv)
    try:
        os.nice(15)  # máy dễ đơ: nhường CPU cho người dùng
    except OSError:
        pass
    if args.workers < 1:
        parser.error('--workers phải >= 1')
    report = chay(args.source, args.out, args.workers)
    print(json.dumps({'n': report['tong']['n'], 'seconds': report['meta']['seconds'],
                      'out': str(args.out)}, ensure_ascii=False))
    return int(report['tong']['loi_thuc_thi'] > 0)


if __name__ == '__main__':
    raise SystemExit(main())
