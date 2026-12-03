"""Đánh giá truy xuất điều luật của Emily; không import rag/rag_hybrid hay gọi Gemini.

Mặc định gọi tuần tự dịch vụ Emily qua --url; chỉ nạp mô hình riêng với --local.
Chạy từ hardware/esp32_voice với --in, --n, --seed, --out. Kết quả được
checkpoint sau mỗi 500 câu; --resume tiếp tục đúng mẫu và cấu hình đã lưu.
Tỷ lệ chỉ chấm số Điều theo yêu cầu M4, không xác nhận đúng văn bản/khoản.
"""
import argparse
from collections import defaultdict
from functools import partial
import hashlib
import json
import logging
import math
import os
from pathlib import Path
from random import Random
import re
import sys
import time
from types import SimpleNamespace
from urllib import request


ARTICLE = re.compile(r'\bĐiều\s+(\d+(?:\s*,\s*\d+)*)\b', re.I)


def _get(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def thong_tin_chunk(chunk):
    original = _get(chunk, 'original', chunk)
    payload = _get(original, 'payload', original) or {}
    score = _get(original, 'rerank_score', _get(original, 'score'))
    score = float(score) if score is not None else None
    return {'chunk_id': str(_get(original, 'chunk_id', _get(original, 'id', ''))),
            'dieu': _get(payload, 'dieu', '') or '',
            'source_file': _get(payload, 'source_file', '') or '',
            'diem': score if score is not None and math.isfinite(score) else None}


def cham_chunks(chunks, dieu):
    """Vị trí từ 1; chỉ khớp tiền tố payload 'Điều N.'; rỗng trả None."""
    numbers = {number.strip() for citation in dieu for match in ARTICLE.finditer(citation)
               for number in match.group(1).split(',')}
    headings = tuple(f'Điều {number}.' for number in numbers)
    info = [thong_tin_chunk(chunk) for chunk in chunks]
    rank = next((i for i, item in enumerate(info, 1)
                 if headings and item['dieu'].startswith(headings)), None)
    return {'trung_dieu': rank is not None, 'hang_dau': rank,
            'diem_cao_nhat': max((item['diem'] for item in info if item['diem'] is not None),
                                 default=None)}


def lay_mau(rows, n, seed):
    """Chia đều theo khung; khung hết câu được bù từ các khung còn lại."""
    if n < 0:
        raise ValueError('n không được âm')
    groups = defaultdict(list)
    for row in rows:
        groups[row['khung']].append(row)
    rng = Random(seed)
    keys = sorted(groups)
    for key in keys:
        rng.shuffle(groups[key])
    rng.shuffle(keys)
    sample = []
    while keys and len(sample) < n:
        active = []
        for key in keys:
            if len(sample) == n:
                break
            sample.append(groups[key].pop())
            if groups[key]:
                active.append(key)
        keys = active
    rng.shuffle(sample)
    return sample


def _distribution(values):
    values = sorted(value for value in values if value is not None)
    if not values:
        return {'n': 0, 'min': None, 'max': None, 'mean': None,
                'p10': None, 'p50': None, 'p90': None, 'histogram': {}}

    def percentile(p):
        index = (len(values) - 1) * p
        low, high = math.floor(index), math.ceil(index)
        return values[low] + (values[high] - values[low]) * (index - low)

    bounds = [-math.inf, 0, 0.25, 0.5, 0.75, 0.9, 1, math.inf]
    hist = {f'[{lo},{hi})': sum(lo <= value < hi for value in values)
            for lo, hi in zip(bounds, bounds[1:])}
    return {'n': len(values), 'min': values[0], 'max': values[-1],
            'mean': sum(values) / len(values), 'p10': percentile(0.1),
            'p50': percentile(0.5), 'p90': percentile(0.9), 'histogram': hist}


def _stats(rows):
    n = len(rows)
    hits = sum(row['trung_dieu'] for row in rows)
    top3 = sum(row['hang_dau'] is not None and row['hang_dau'] <= 3 for row in rows)
    return {'n': n, 'trung_dieu': hits, 'truot': n - hits, 'top_3': top3,
            'ty_le_trung_dieu': hits / n if n else None,
            'ty_le_top_3': top3 / n if n else None,
            'phan_bo_diem_cao_nhat': _distribution(row['diem_cao_nhat'] for row in rows),
            'phan_bo_diem_chunks': _distribution(c['diem'] for row in rows
                                                for c in row['chunks'])}


def _example(row):
    return {key: row.get(key) for key in ('id', 'question', 'khung', 'chu_de', 'kieu', 'dieu')} | {
        'top_5': row['chunks'][:5]}


def tong_hop(rows):
    summary = {'tong': _stats(rows)}
    for field in ('chu_de', 'khung', 'kieu'):
        groups = defaultdict(list)
        for row in rows:
            labels = (row.get('kieu') or ['goc']) if field == 'kieu' else [row[field]]
            for label in dict.fromkeys(labels):
                groups[label].append(row)
        summary['theo_' + field] = {key: _stats(group) for key, group in sorted(groups.items())}
    misses = defaultdict(list)
    frame_misses = defaultdict(list)
    for row in rows:
        if not row['trung_dieu']:
            if len(misses[row['chu_de']]) < 30:
                misses[row['chu_de']].append(_example(row))
            if len(frame_misses[row['khung']]) < 2:
                frame_misses[row['khung']].append(_example(row))
    summary['vi_du_truot'] = dict(misses)
    worst = sorted(summary['theo_khung'].items(),
                   key=lambda item: (-item[1]['truot'], -1 * (1 - (item[1]['ty_le_trung_dieu'] or 0)),
                                     item[0]))[:5]
    summary['5_nhom_truot_nhieu_nhat'] = [
        {'khung': key, **stats, 'vi_du': frame_misses[key]}
        for key, stats in worst if stats['truot']]
    return summary


def cung_cau_hinh(left, right):
    """Ghi chú chẩn đoán có thể đổi; profile, model, device/dtype phải khớp."""
    return ({key: value for key, value in left.items() if key != 'ghi_chu'} ==
            {key: value for key, value in right.items() if key != 'ghi_chu'})


# Máy dễ đơ (29/11): giới hạn số nhân CPU, tự hạ mức ưu tiên; dịch vụ Emily vẫn ưu tiên bình thường.
THREADS = int(os.getenv('TANG_B_THREADS', '3'))


def ha_uu_tien():
    """Nhường CPU/ổ đĩa cho người dùng: nice 15 và tokenizer không tự mở thêm luồng."""
    os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')
    try:
        os.nice(15)
    except OSError:
        pass


def dung_engine(force_cpu=False):
    """Dựng đúng phần tìm kiếm của rag.py + rag_hybrid.py, không mở server."""
    voice = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(voice))
    sys.path.insert(0, str(voice.parents[1] / 'rag_system'))
    import torch
    import config
    import retrieval
    import post_retrieval
    import scope_fix
    from adaptive_rag import AdaptiveRAG
    from backend_guard import choose_profile, guard_retrieve, qdrant_ping
    from complete_stream import use_thinking
    from pre_retrieval import PreRetrieval
    from qdrant_client import QdrantClient
    from sentence_transformers import SentenceTransformer

    if config.USE_COMPRESSION:
        raise RuntimeError('USE_COMPRESSION đang bật: không thể giữ đúng dịch vụ mà không gọi LLM')
    if not config.USE_RERANKER:
        raise RuntimeError('Cấu hình thử yêu cầu bật reranker, giống rag_hybrid.py')
    cuda = torch.cuda.is_available()
    profile = choose_profile(cuda, os.getenv('ASTROBOT_PROFILE', ''))
    torch.set_num_threads(THREADS)
    try:
        torch.set_num_interop_threads(1)
    except RuntimeError:
        pass
    notes = []
    # Luôn nạp trên CPU để tránh CrossEncoder tự chiếm GPU trước khi đặt giới hạn.
    client = QdrantClient(config.QDRANT_HOST, port=config.QDRANT_PORT)
    if config.COLLECTION_NAME not in [c.name for c in client.get_collections().collections]:
        raise RuntimeError('Collection luật chưa tồn tại')
    embedder = SentenceTransformer(config.DENSE_EMBED_MODEL, device='cpu')
    factory = retrieval.CrossEncoder
    try:
        retrieval.CrossEncoder = partial(factory, device='cpu')
        retriever = retrieval.Retriever(client, use_reranker=True,
                                        reranker_model=config.RERANKER_MODEL)
    finally:
        retrieval.CrossEncoder = factory
    reranker = retriever.reranker.model
    device = 'cpu'
    if cuda and not force_cpu:
        # Chừa ~512 MiB cho CUDA context; allocator bị chặn ở 1,5 GiB.
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1, 1.5 * 1024**3 / total), 0)
        free, _ = torch.cuda.mem_get_info(0)
        if free >= 2 * 1024**3:
            try:
                reranker.model.half().to('cuda:0')
                device = 'cuda:0'
            except torch.cuda.OutOfMemoryError:
                reranker.model.to('cpu').float()
                torch.cuda.empty_cache()
                notes.append('Thiếu VRAM khi nạp reranker: chuyển CPU; giữ nguyên profile.')
        else:
            notes.append('GPU trống dưới 2 GiB: reranker chạy CPU; giữ nguyên profile.')
    elif force_cpu and cuda:
        notes.append('Giữ reranker CPU theo checkpoint; profile vẫn chọn như dịch vụ.')
    else:
        notes.append('CUDA không khả dụng: embedding/reranker CPU FP32, thêm 0 VRAM.')
    reranker.model.eval()
    reranker.max_length = profile['rerank_max_length']
    retriever.candidate_mult = 3  # Dòng ghi đè cuối cùng trong rag_hybrid.py.
    retrieval.USE_ARTICLE_EXPANSION = profile['article_expansion']
    validity = os.getenv('ASTROBOT_VALIDITY_FILTER', '0') == '1'
    if validity:
        from legal_validity import current_as_of, validity_conditions
        from qdrant_client.models import FieldCondition, Filter, MatchValue, Range
        base_filter = retrieval.build_filter

        def filtered(**kwargs):
            base = base_filter(**kwargs)
            rules = validity_conditions(current_as_of())
            must = list(base.must or []) if base else []
            must += [FieldCondition(key=key, range=Range(**{op: value}))
                     for key, op, value in rules['must']]
            must_not = [FieldCondition(key=key, match=MatchValue(value=value))
                        for key, value in rules['must_not']]
            return Filter(must=must, must_not=must_not)

        retrieval.build_filter = filtered
    scope_fix.apply(post_retrieval)
    retriever.retrieve = guard_retrieve(retriever.retrieve, lambda: qdrant_ping(client))
    predict = reranker.predict

    def bounded_predict(*args, **kwargs):
        nonlocal device
        kwargs['batch_size'] = 1
        try:
            return predict(*args, **kwargs)
        except torch.cuda.OutOfMemoryError:
            if device == 'cpu':
                raise
            reranker.model.to('cpu').float()
            torch.cuda.empty_cache()
            device = 'cpu'
            details['reranker_device'] = device
            details['reranker_dtype'] = 'torch.float32'
            notes.append('Hết VRAM khi predict: chuyển reranker CPU, giữ nguyên profile.')
            return predict(*args, **kwargs)

    reranker.predict = bounded_predict
    rag = SimpleNamespace(
        pre_retriever=PreRetrieval(None, embedder, llm_model=config.GEMINI_MODEL),
        retriever=retriever,
        post_retriever=post_retrieval.PostRetriever(None, llm_model=config.GEMINI_MODEL,
                                                   use_compression=False,
                                                   mmr_lambda=config.MMR_LAMBDA))
    engine = AdaptiveRAG(rag.pre_retriever, rag.retriever, rag.post_retriever, None,
                         post_retrieval.assemble_context, use_thinking)
    details = {'profile': profile, 'candidate_mult_thuc_te': 3,
               'reranker_device': device, 'reranker_dtype': str(next(reranker.model.parameters()).dtype),
               'batch_size': 1, 'embedding_device': 'cpu', 'validity_filter': validity,
               'embedding_model': config.DENSE_EMBED_MODEL, 'reranker_model': config.RERANKER_MODEL,
               'ghi_chu': notes, 'gioi_han_vram_them_gib': 2}
    return engine, details


def _write(path, report):
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                         encoding='utf-8')
    temporary.replace(path)


def gui_truy_xuat(url, text):
    """Gửi một câu, đợi kết quả trước khi xử lý câu kế tiếp."""
    body = json.dumps({'text': text}, ensure_ascii=False).encode('utf-8')
    req = request.Request(url, data=body, headers={'Content-Type': 'application/json'},
                          method='POST')
    with request.urlopen(req, timeout=120) as response:
        return json.loads(response.read().decode('utf-8'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--in', dest='input', type=Path, required=True)
    parser.add_argument('--n', type=int, default=15000)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--resume', action='store_true', help='Tiếp tục checkpoint cùng mẫu/cấu hình')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--url', default='http://127.0.0.1:4040/api/retrieve',
                      help='API truy xuất của dịch vụ Emily (mặc định)')
    mode.add_argument('--local', action='store_true', help='Nạp mô hình riêng thay vì gọi dịch vụ')
    args = parser.parse_args(argv)
    ha_uu_tien()
    if args.n < 0:
        parser.error('--n phải không âm')
    if args.out.exists() and not args.resume:
        parser.error('File kết quả đã tồn tại; dùng --resume hoặc chọn --out khác')
    start = time.perf_counter()
    raw = args.input.read_bytes()
    rows = [json.loads(line) for line in raw.decode('utf-8').splitlines() if line.strip()]
    for index, row in enumerate(rows, 1):
        if not isinstance(row.get('question'), str) or not isinstance(row.get('dieu'), list):
            parser.error(f'Dòng {index} thiếu question/dieu hợp lệ')
    sample = lay_mau(rows, args.n, args.seed)
    skipped = [row for row in sample if row.get('history')]
    eligible = [row for row in sample if not row.get('history')]
    identity = {'input_sha256': hashlib.sha256(raw).hexdigest(), 'n_yeu_cau': args.n,
                'seed': args.seed, 'mau_ids': [row.get('id') for row in sample]}
    report = {**identity, 'input': str(args.input), 'n_dau_vao': len(rows),
              'n_chon': len(sample), 'n_bo_qua_history': len(skipped),
              'bo_qua_ids': [row.get('id') for row in skipped],
              'n_du_kien_chay': len(eligible), 'n_da_chay': 0, 'ket_qua': [],
              'trang_thai': 'dang_chay', 'thoi_gian_giay': 0,
              'tieu_chi': 'Khớp tiền tố Điều N.; chỉ chấm số điều, không chấm văn bản/khoản.',
              'ghi_chu_kieu': 'Một câu nhiều nhãn được tính trong từng nhãn; không nhãn = goc.',
              'ghi_chu_mau': '--n lấy mẫu trước khi bỏ history; không thay thế câu đã bỏ.'}
    previous = 0
    if args.resume:
        saved = json.loads(args.out.read_text(encoding='utf-8'))
        if any(saved.get(key) != value for key, value in identity.items()):
            parser.error('Checkpoint không khớp input/seed/n/mẫu')
        report = saved
        report.pop('loi', None)
        previous = saved['thoi_gian_giay']
        if saved['trang_thai'] == 'hoan_tat':
            print(f"Đã hoàn tất {saved['n_da_chay']} câu: {args.out}", flush=True)
            return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.WARNING)
    results = report['ket_qua']

    def save(state):
        report.update(tong_hop(results))
        report.update(trang_thai=state, n_da_chay=len(results),
                      thoi_gian_giay=round(previous + time.perf_counter() - start, 3))
        _write(args.out, report)

    try:
        if len(results) >= len(eligible):
            save('hoan_tat')
            print(f"Đã hoàn tất {len(results)} câu; bỏ history {len(skipped)}: {args.out}", flush=True)
            return 0
        if args.local:
            engine, details = dung_engine(force_cpu=(args.resume and
                                                      report.get('cau_hinh', {}).get('reranker_device') == 'cpu'))
        else:
            details = {'mode': 'http', 'url': args.url, 'ghi_chu': []}
        if args.resume and not cung_cau_hinh(report.get('cau_hinh', {}), details):
            parser.error('Cấu hình runtime khác checkpoint; chọn file kết quả mới')
        if args.resume:
            details['ghi_chu'] = list(dict.fromkeys(report.get('cau_hinh', {}).get('ghi_chu', []) +
                                                   details['ghi_chu']))
        report['cau_hinh'] = details
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from adaptive_rag import K_BY_KIND
        from query_router import classify, expand_terms
        save('dang_chay')
        print(f"Chọn {len(sample)}; bỏ history {len(skipped)}; chạy {len(eligible)}; "
              f"chế độ={'local' if args.local else 'HTTP'}; "
              f"reranker={details.get('reranker_device')}; profile={details.get('profile')}", flush=True)
        last_save = time.perf_counter()
        for row in eligible[len(results):]:
            question = row['question']
            kind = classify(question, False)
            queries = [expand_terms(question)]
            final_k = K_BY_KIND[kind]
            tick = time.perf_counter()
            if args.local:
                found = engine._retrieve(queries, final_k)
                chunks = found.chunks if found is not None else []
            else:
                payload = gui_truy_xuat(args.url, question)
                kind = payload['kind']
                queries = [expand_terms(payload['question'])]
                final_k = K_BY_KIND[kind]
                chunks = [{'payload': {'dieu': item['dieu'], 'source_file': item['file']},
                           'rerank_score': item['score']} for item in payload['chunks']]
            results.append({key: row.get(key) for key in
                            ('id', 'question', 'chu_de', 'khung', 'kieu', 'dieu', 'slots')} | {
                'kind': kind, 'queries': queries, 'final_k': final_k,
                'chunks': [thong_tin_chunk(chunk) for chunk in chunks],
                **cham_chunks(chunks, row['dieu']),
                'thoi_gian_giay': round(time.perf_counter() - tick, 3)})
            if len(results) % 500 == 0:
                save('dang_chay')
                last_save = time.perf_counter()
                print(f"Tiến độ {len(results)}/{len(eligible)}, "
                      f"trúng {report['tong']['ty_le_trung_dieu']:.2%}, "
                      f"{report['thoi_gian_giay']:.1f} giây", flush=True)
            elif len(results) == 1 or time.perf_counter() - last_save >= 60:
                # CPU có thể rất chậm: vẫn lưu dữ liệu giữa các mốc 500 câu.
                save('dang_chay')
                last_save = time.perf_counter()
        save('hoan_tat')
    except KeyboardInterrupt:
        save('bi_ngat')
        print(f"Đã lưu {len(results)} câu; tiếp tục bằng --resume: {args.out}", flush=True)
        return 130
    except Exception as exc:
        report['loi'] = type(exc).__name__
        save('loi')
        # Không in URL/credential có thể xuất hiện trong thông báo thư viện.
        print(f"Dừng do {type(exc).__name__}; lưu {len(results)} câu tại {args.out}", file=sys.stderr)
        return 1
    print(json.dumps({key: report[key] for key in
                      ('n_da_chay', 'n_bo_qua_history', 'thoi_gian_giay', 'tong')},
                     ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
