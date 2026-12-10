"""Đo thứ hạng đoạn luật ở đầu ra Retriever của Emily trên câu hỏi gốc."""
import argparse
from collections import defaultdict
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

VOICE = Path(__file__).resolve().parent
MODES = ('hybrid', 'dense', 'sparse')
ARTICLE = re.compile(r'^\s*điều\s+(\d+[a-zđ]?)(?!\w)', re.I)


def article_no(text):
    match = ARTICLE.match(unicodedata.normalize('NFC', text or ''))
    return match[1].lower() if match else ''


def file_key(name):
    return unicodedata.normalize('NFC', Path(name.strip()).name).casefold()


def gold_sources(item):
    result = set()
    alternatives = item.get('nguon_tuong_duong') or []
    if isinstance(alternatives, str):
        alternatives = [alternatives]
    for label in [item.get('source'), *alternatives]:
        if isinstance(label, str) and '|' in label:
            name, article = label.split('|', 1)
            if name.strip() and article_no(article):
                result.add((file_key(name), article_no(article)))
    return result


def first_hit(chunks, gold):
    for rank, chunk in enumerate(chunks, 1):
        if (file_key(chunk['file']), article_no(chunk['dieu'])) in gold:
            return rank
    return None


def metrics(ranks, ks):
    n = len(ranks)
    result = {'n': n}
    for k in ks:
        result[f'recall@{k}'] = sum(r is not None and r <= k for r in ranks) / n if n else None
    result['mrr@10'] = sum(1/r for r in ranks if r is not None and r <= 10) / n if n else None
    return result


def summarize(rows, modes, ks):
    def score(group):
        out = {'questions': len(group), 'labelled': sum(bool(r['gold']) for r in group)}
        for mode in modes:
            out[mode] = metrics([r['ranking'][mode]['first_hit'] for r in group if mode in r['ranking']], ks)
        return out

    sets, groups = defaultdict(list), defaultdict(list)
    for row in rows:
        sets[row['dataset']].append(row)
        groups[row['group']].append(row)
    return {'total': score(rows), 'by_group': {k: score(v) for k, v in groups.items()},
            'by_dataset': {name: {**score(items), 'by_group': {
                g: score([r for r in items if r['group'] == g]) for g in sorted({r['group'] for r in items})}}
                           for name, items in sets.items()}}


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(value, out, ensure_ascii=False, allow_nan=False)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    temp.replace(path)


class ReadOnlySearch:
    """Giữ nguyên truy vấn RRF của Retriever, chọn nhánh ngay trước query_points."""
    def __init__(self, client):
        self.client = client
        self.mode = 'hybrid'
        self.error = None

    def query_points(self, *, prefetch, **kwargs):
        try:
            legs = [p for p in prefetch if self.mode == 'hybrid' or p.using == self.mode]
            expected = {'dense', 'sparse'} if self.mode == 'hybrid' else {self.mode}
            if {p.using for p in legs} != expected:
                raise RuntimeError('Thiếu nhánh truy hồi được yêu cầu')
            return self.client.query_points(prefetch=legs, **kwargs)
        except Exception as exc:
            self.error = exc
            raise

    def scroll(self, **kwargs):
        try:
            return self.client.scroll(**kwargs)
        except Exception as exc:
            self.error = exc
            raise


def evaluate(paths, ks, out, modes, resume=False):
    from unittest.mock import patch

    for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_HUB_DISABLE_TELEMETRY'):
        os.environ[key] = '1'
    # config dùng chung yêu cầu một chuỗi khác rỗng cả khi chỉ nhập Retriever.
    os.environ['GEMINI_API_KEY'] = 'offline-evaluation'
    import torch
    import fastembed
    from fastembed.common.utils import define_cache_dir
    from huggingface_hub import snapshot_download
    from qdrant_client import QdrantClient
    from backend_guard import choose_profile
    from eval_rag_layers import TextModel
    from query_router import expand_terms
    from question_text import clean_question
    sys.path.insert(0, str(VOICE.parents[1] / 'rag_system'))
    import config
    from pre_retrieval import normalize_query, PreRetrievalResult

    torch.set_num_threads(2)
    dense_path = Path(snapshot_download('truro7/vn-law-embedding', local_files_only=True))
    rerank_path = Path(snapshot_download(config.RERANKER_MODEL, local_files_only=True))
    sparse_path = Path(snapshot_download('Qdrant/bm25', cache_dir=define_cache_dir(None), local_files_only=True))
    if not all((p / 'model.safetensors').is_file() for p in (dense_path, rerank_path)):
        raise FileNotFoundError('Thiếu trọng số mô hình trong cache cục bộ')
    offline_bm25 = partial(fastembed.SparseTextEmbedding, local_files_only=True, specific_model_path=str(sparse_path))
    with patch.object(fastembed, 'SparseTextEmbedding', offline_bm25):
        import retrieval

    gpu = torch.cuda.is_available()
    profile = choose_profile(gpu, os.getenv('ASTROBOT_PROFILE', ''))
    if max(*ks, 10) > profile['retrieve_top_k']:
        raise ValueError('k vượt số đoạn Retriever giữ lại')
    if config.QDRANT_HOST not in ('127.0.0.1', 'localhost', '::1') or config.QDRANT_PORT in (4040, 4041):
        raise ValueError('Cần Qdrant cục bộ ở cổng dành cho CSDL')
    client = QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT, timeout=30)
    info = client.get_collection(config.COLLECTION_NAME)
    proxy = ReadOnlySearch(client)
    engine = retrieval.Retriever(proxy, use_reranker=False, candidate_mult=profile['candidate_mult'])
    retrieval.USE_ARTICLE_EXPANSION = profile['article_expansion']
    rank_model = TextModel(rerank_path, 'cuda:0' if gpu else 'cpu', classifier=True,
                           max_length=profile['rerank_max_length'], batch_size=profile['rerank_batch'])
    engine.reranker = object.__new__(retrieval.Reranker)
    engine.reranker.model = rank_model

    rows, hashes = [], {}
    for path in paths:
        if path.name in hashes:
            raise ValueError(f'Trùng tên bộ đề: {path.name}')
        data = path.read_bytes()
        hashes[path.name] = hashlib.sha256(data).hexdigest()
        for item in json.loads(data):
            gold = sorted(gold_sources(item))
            text = normalize_query(expand_terms(clean_question(item['question'])))
            rows.append({'dataset': path.name, 'id': item['id'], 'group': item['group'],
                         'question': item['question'], 'query': text, 'gold': [list(p) for p in gold],
                         'ranking': {}})
    settings = {'profile': profile, 'checkpoints': {'dense': dense_path.name, 'sparse': sparse_path.name,
                'reranker': rerank_path.name}, 'reranker_model': config.RERANKER_MODEL,
                'embedding_model': 'truro7/vn-law-embedding', 'collection': config.COLLECTION_NAME,
                'points': info.points_count, 'modes': list(modes), 'k': ks, 'dataset_sha256': hashes,
                'embedding_device': 'cpu', 'reranker_device': rank_model.encoder.device,
                'retrieval_stage': 'Retriever.retrieve', 'query_processing': 'clean_question / expand_terms / normalize_query'}
    if resume and out.is_file():
        old = json.loads(out.read_text())
        if settings != old['settings'] or len(old['questions']) != len(rows):
            raise ValueError('Dữ liệu hoặc cấu hình checkpoint khác lần chạy hiện tại')
        for row, prev in zip(rows, old['questions']):
            if {k:v for k,v in prev.items() if k != 'ranking'} != {k:v for k,v in row.items() if k != 'ranking'}:
                raise ValueError('Các câu hỏi đã thay đổi')
            row['ranking'] = prev['ranking']

    def checkpoint(complete):
        save_json(out, {'complete': complete, 'settings': settings,
                        'summary': summarize(rows, modes, ks), 'questions': rows})

    checkpoint(False)
    needed = list(dict.fromkeys(r['query'] for r in rows if r['gold'] and set(modes) - r['ranking'].keys()))
    if needed:
        dense = TextModel(dense_path, 'cpu', classifier=False, max_length=512, batch_size=8)
        vectors = dict(zip(needed, dense.predict(needed)))
        del dense
    for i, row in enumerate(rows, 1):
        missing = [mode for mode in modes if mode not in row['ranking']]
        if not row['gold'] or not missing:
            continue
        query = row['query']
        pr = PreRetrievalResult(row['question'], query, [vectors[query]], [query])
        rank_model.cache.clear()
        for mode in missing:
            proxy.mode = mode
            result = engine.retrieve(pr_result=pr, top_k=profile['retrieve_top_k'])
            if proxy.error is not None:
                raise RuntimeError('Phép đọc Qdrant thất bại') from proxy.error
            top = [{'id': c.chunk_id, 'file': c.source_file, 'dieu': c.dieu, 'score': c.rerank_score}
                   for c in result.chunks[:max(*ks, 10)]]
            row['ranking'][mode] = {'first_hit': first_hit(top, {tuple(p) for p in row['gold']}),
                                    'n_candidates': result.n_candidates, 'chunks': top}
        checkpoint(False)
        print(f"{i}/{len(rows)} {row['dataset']} {row['id']}", flush=True)
    checkpoint(True)
    client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bo-de', type=Path, nargs='+', action='extend', required=True)
    parser.add_argument('--k', nargs='+', default=['1', '3', '5', '10'])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--modes', nargs='+', choices=MODES, default=list(MODES))
    parser.add_argument('--resume', action='store_true', help='Tiếp tục từ kết quả cùng dữ liệu và cấu hình')
    args = parser.parse_args()
    ks = sorted({int(k) for group in args.k for k in group.split(',')})
    if min(ks) < 1:
        parser.error('k phải lớn hơn 0')
    evaluate(args.bo_de, ks, args.out, args.modes, args.resume)


if __name__ == '__main__':
    main()
