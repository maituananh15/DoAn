"""Kiểm trích dẫn trên lượt trả lời đã lưu, dùng tài liệu và payload luật cục bộ."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

from doc_names import document_name
from eval_truy_hoi import article_no, file_key, gold_sources, save_json

KB = Path(__file__).resolve().parents[2] / 'rag_system' / 'db_bhxh'


def fold(text):
    text = unicodedata.normalize('NFD', text.lower().replace('đ', 'd'))
    return ''.join(c for c in text if not unicodedata.combining(c)).translate(str.maketrans('–—‑', '---'))


def ident(value):
    return re.sub(r'\d+', lambda m: str(int(m[0])), value.lower())


TITLES = {
    '41/2024/qh15': ['luat bao hiem xa hoi', 'luat bhxh'],
    '45/2019/qh14': ['bo luat lao dong', 'blld'],
    '74/2025/qh15': ['luat viec lam', 'luat vl'],
    '84/2015/qh13': ['luat an toan, ve sinh lao dong', 'luat an toan ve sinh lao dong', 'luat atvsld'],
    '113/2025/qh15': ['luat dan so'],
    '40/vbhn-vpqh': ['luat bao hiem y te', 'luat bhyt'],
}
KINDS = {'nghi dinh':'nghi dinh', 'nd':'nghi dinh', 'thong tu':'thong tu', 'tt':'thong tu',
         'thong tu lien tich':'thong tu lien tich', 'ttlt':'thong tu lien tich', 'nghi quyet':'nghi quyet',
         'nq':'nghi quyet', 'quyet dinh':'quyet dinh', 'qd':'quyet dinh', 'cong van':'cong van',
         'cv':'cong van', 'van ban hop nhat':'van ban hop nhat', 'vbhn':'van ban hop nhat',
         'bo luat':'bo luat', 'luat':'luat'}
ALIASES = {name: code for code, names in TITLES.items() for name in names}
SUFFIX = r'[a-z]{2,}[a-z0-9]*(?:\s*-\s*[a-z0-9]+)*'
CODE = rf'\d+\s*/\s*(?:\d{{4}}\s*/\s*)?{SUFFIX}'
HEAD = '|'.join(re.escape(k).replace(r'\ ', r'\s+') for k in sorted([*ALIASES, *KINDS], key=len, reverse=True))
DOC = re.compile(rf'\b(?:(?P<head>{HEAD})\b'
                 r'(?:\s+(?:nam\s+)?(?P<year>(?:19|20)\d{2})(?![\d/]))?'
                 r'(?:,\s*van ban hop nhat)?'
                 rf'(?:\s*\(?\s*(?:so\s*)?(?P<code>{CODE}|\d+\s*/\s*\d{{4}}|\d+)(?!\w)\)?)?'
                 r'(?:\s+(?P<this>nay)\b)?'
                 rf'|(?P<bare>{CODE})(?!\w))')
CLAUSE_VALUE = r'\d+(?:\.\d+)*[a-z]?'
ARTICLE_VALUE = r'\d+[a-z]?'
POINT_VALUE = r'[a-z]'
VALUES = {'dieu': ARTICLE_VALUE, 'khoan': CLAUSE_VALUE, 'diem': POINT_VALUE}
LIST_SEP = r'(?:\s*,\s*(?:va\s+)?|\s+(?:va|hoac)\s+)'
POINTERS = {key: re.compile(rf'\b{key}\s+(?P<values>{val}(?!\w)(?:{LIST_SEP}{val}(?!\w))*)')
            for key, val in VALUES.items()}
GAP = re.compile(r'(?:(?:\s|[,*_():\[\]/-])|(?:cua|tai|cac|va|hoac|theo|cung|quy dinh|phan bang|muc trong)\b)*')
BOUNDARY = re.compile(r'[!?;\n]+|\.(?=\s|$)')
INTERNAL_LEAD = re.compile(r'\b(?:thuoc|quy dinh (?:tai|o)|dan chieu (?:tai|den))\s*$')
NUM = re.compile(r'(?<!\w)\d+(?:[.,]\d+)*(?!\w)')


@dataclass
class Token:
    start: int
    end: int
    kind: str
    values: tuple = ()
    file: str | None = None
    head: str = ''
    anaphor: bool = False


class Documents:
    def __init__(self, names):
        self.names = {file_key(n): n for n in names}
        self.codes = {}
        self.kinds = {}
        for name in self.names.values():
            title = fold(document_name(name))
            match = re.search(CODE, title)
            if match:
                self.codes[re.sub(r'\s+', '', match[0])] = name
            self.kinds[name] = fold(name).removeprefix('noi-dung-hop-nhat-').replace('-', ' ')

    def kind_ok(self, name, head):
        kind = KINDS.get(head, head) + ' '
        return (not head or head in ALIASES or self.kinds[name].startswith(kind)
                or fold(document_name(name)).startswith(kind))

    def mentions(self, text):
        for match in DOC.finditer(text):
            head = ' '.join((match['head'] or '').split())
            alias = ALIASES.get(head)
            code = re.sub(r'\s+', '', match['code'] or match['bare'] or '')
            year = match['year']
            if not (alias or code or match['this']):
                continue
            name = None
            if code:
                candidates = [n for c,n in self.codes.items()
                              if (c == code or c.startswith(code + '/')) and self.kind_ok(n, head)
                              and (not year or '/' + year + '/' in c)]
                if len(candidates) == 1:
                    name = candidates[0]
                if alias and self.codes.get(alias) != name:
                    name = None
            elif alias and (not year or '/' + year + '/' in alias):
                name = self.codes.get(alias)
            yield Token(match.start(), match.end(), 'doc', file=name, head=head,
                        anaphor=bool(match['this'] and not alias and not code))

    @lru_cache(maxsize=512)
    def resolve(self, text):
        if file_key(text) in self.names:
            return self.names[file_key(text)]
        return next((t.file for t in self.mentions(fold(text)) if t.file), None)


def pointer_tokens(text, original):
    for match in re.finditer(r'\bdieu\s+nay\b', text):
        yield Token(match.start(), match.end(), 'dieu', ('',), anaphor=True)
    for kind, pattern in POINTERS.items():
        for match in pattern.finditer(text):
            offset = match.start('values')
            values = []
            for val in re.finditer(rf'\b{VALUES[kind]}\b', match['values']):
                raw = original[offset + val.start():offset + val.end()]
                values.append(ident(raw))
            yield Token(match.start(), match.end(), kind, tuple(values))


def number_values(text):
    result = []
    for match in NUM.finditer(text):
        value = match[0]
        # Dấu chấm ngăn hàng nghìn. Dấu phẩy biểu diễn phần thập phân trong văn bản Việt.
        if re.fullmatch(r'\d{1,3}(?:\.\d{3})+(?:,\d+)?', value):
            value = value.replace('.', '')
        whole, dot, fraction = value.replace(',', '.').partition('.')
        value = str(int(whole)) + ('.' + fraction.rstrip('0') if dot and fraction.rstrip('0') else '')
        if value not in result:
            result.append(value)
    return result


def nearest_doc(article, docs, articles):
    if not docs:
        return None
    # “Luật A, Điều X … Luật B, Điều Y” hoặc “Điều X Luật A … Điều Y Luật B”.
    before = [t for t in docs if t.end <= article.start]
    after = [t for t in docs if t.start >= article.end]
    if docs[0].start < articles[0].start and before:
        return before[-1]
    return after[0] if after else before[-1]


def cluster_refs(tokens, folded, previous, registry, antecedent):
    docs = [t for t in tokens if t.kind == 'doc']
    for t in docs:
        if t.anaphor and previous and registry.kind_ok(previous, t.head):
            t.file = previous
        previous = t.file
    arts = [t for t in tokens if t.kind == 'dieu']
    lower = [t for t in tokens if t.kind in ('khoan','diem')]
    refs, used_docs = [], set()

    def add(doc, art='', clause='', point=''):
        if doc:
            used_docs.add(doc.start)
        binding = 'omitted' if not doc else ('anaphor' if doc.anaphor else 'explicit')
        refs.append({'file': doc.file if doc else None, 'article': art, 'clause': clause,
                     'point': point, 'document_binding': binding})

    if not arts and lower:
        arts = [Token(lower[-1].end, lower[-1].end, 'dieu', ('',))]
    specific = defaultdict(list)
    for token in lower:
        left = [t for t in arts if t.end <= token.start]
        right = [t for t in arts if t.start >= token.end]
        if left and right:
            between = folded[token.end:right[0].start]
            target = left[-1] if ',' in between or any(token.end <= d.start < right[0].start for d in docs) else right[0]
        else:
            target = right[0] if right else left[-1]
        specific[target.start].append(token)
    for art in arts:
        doc = nearest_doc(art, docs, arts)
        if art.anaphor and antecedent:
            prior_doc, prior_article = antecedent
            if doc is None or doc.file == prior_doc:
                art.values = (prior_article,)
                if doc is None:
                    doc = Token(art.start, art.end, 'doc', file=prior_doc, anaphor=True)
        parts = specific[art.start]
        clauses = [t for t in parts if t.kind == 'khoan']
        points = [t for t in parts if t.kind == 'diem']
        # Các điểm đứng trước khoản đi với khoản kế tiếp, hoặc đi sau khoản cuối.
        point_map = defaultdict(list)
        for pt in points:
            parent = next((c for c in clauses if c.start >= pt.end), clauses[-1] if clauses else None)
            point_map[parent.start if parent else -1].extend(pt.values)
        for a in art.values:
            for cl in clauses or [Token(-1,-1,'khoan',('',))]:
                for k in cl.values:
                    for p in point_map[cl.start] or ['']:
                        add(doc, a, k, p)
    for doc in docs:
        if doc.start not in used_docs:
            add(doc)
    return refs, previous


def extract(answer, registry):
    answer = unicodedata.normalize('NFC', answer)
    text = fold(answer)
    tokens = sorted([*registry.mentions(text), *pointer_tokens(text, answer)], key=lambda t: t.start)
    clusters = []
    for token in tokens:
        if clusters and GAP.fullmatch(text[clusters[-1][-1].end:token.start]):
            clusters[-1].append(token)
        elif (token.kind == 'dieu' and token.anaphor
              and not re.search(r'\b(?:tai|theo|cua|trong|thuoc|den)\s*$', text[:token.start])
              and not re.match(r'\s+cua\b', text[token.end:])):
            # Trong câu diễn giải, “Điều này có nghĩa là…” chỉ nhắc lại một ý.
            continue
        else:
            clusters.append([token])
    # Che địa chỉ trích dẫn nhưng giữ vị trí để tìm số thuộc nội dung phát biểu.
    masked = list(answer)
    for group in clusters:
        lo, hi = group[0].start, group[-1].end
        masked[lo:hi] = ' ' * (hi-lo)
    masked = ''.join(masked)
    breaks = [m.end() for m in BOUNDARY.finditer(masked)]
    result, previous, antecedent = [], None, None
    governing = []
    seen_articles = defaultdict(set)
    for i, group in enumerate(clusters):
        lo, hi = group[0].start, group[-1].end
        start = max((b for b in breaks if b <= lo), default=0)
        stop = next((b for b in breaks if b > hi), len(answer))
        if i+1 < len(clusters):
            stop = min(stop, clusters[i+1][0].start)
        prior = clusters[i-1][-1].end if i else -1
        same_sentence = prior >= start
        # Một dẫn chiếu trong mệnh đề điều kiện không mở phát biểu định lượng mới.
        internal = (same_sentence and not any(t.kind == 'doc' and not t.anaphor for t in group)
                    and (INTERNAL_LEAD.search(text[prior:lo]) or any(t.kind == 'dieu' and t.anaphor for t in group)))
        tail = masked[hi:stop].strip()
        if internal:
            for ref in governing:
                ref['claim'] = (ref['claim'] + ' […] ' + tail).strip()
                ref['numbers'] = number_values(ref['claim'])
            claim = ''
        elif prior <= start or not number_values(tail):
            claim = (masked[max(start, prior):lo] + ' ' + tail).strip()
        else:
            claim = tail
        refs, previous = cluster_refs(group, text, previous, registry, antecedent)
        for ref in refs:
            art = ref['article']
            if art and ref['document_binding'] == 'omitted':
                if same_sentence and previous:
                    ref['file'] = previous
                    ref['document_binding'] = 'same_sentence'
                elif len(seen_articles[art]) == 1:
                    ref['file'] = next(iter(seen_articles[art]))
                    ref['document_binding'] = 'same_article_in_answer'
            if art and ref['file']:
                seen_articles[art].add(ref['file'])
            ref.update({'surface': answer[lo:hi], 'span': [lo, hi], 'claim': claim,
                        'numbers': number_values(claim)})
        result.extend(refs)
        locations = {(ref['file'], ref['article']) for ref in refs}
        antecedent = next(iter(locations)) if len(locations) == 1 else None
        if not internal:
            governing = refs
    return result


CLAUSE_HEAD = re.compile(r'^\s*(?:khoản\s+)?(\d+(?:\.\d+)*[a-zđ]?)(?=[.)]\s|\s|[.)]?$)', re.I)
CLAUSE_LINE = re.compile(r'^\s*(\d+(?:\.\d+)*[a-zđ]?)[.)]\s+', re.I)
POINT_HEAD = re.compile(r'^\s*([a-zđ])[.)]\s+', re.I)
ENUMERATION = re.compile(r'^\s*(?:\d+(?:\.\d+)*[a-zđ]?|[a-zđ])[.)]\s+', re.I | re.M)


def clause_no(text):
    m = CLAUSE_HEAD.match(text or '')
    return ident(m[1]) if m else ''


@lru_cache(maxsize=12000)
def passage_numbers(text):
    text = fold(ENUMERATION.sub('', text))
    text = DOC.sub(' ', text)
    for pattern in POINTERS.values():
        text = pattern.sub(' ', text)
    text = re.sub(r'\bcot\s+\d+\s*:', ' ', text)
    return set(number_values(text))


def original_lines(path):
    if path.suffix.lower() == '.docx':
        w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        with ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read('word/document.xml'))
        for para in root.iter(w + 'p'):
            yield ''.join(e.text or '' if e.tag == w + 't' else '\n'
                          for e in para.iter() if e.tag in (w + 't', w + 'br'))
    elif path.suffix.lower() == '.doc':
        with tempfile.TemporaryDirectory() as tmp:
            profile = (Path(tmp) / 'profile').as_uri()
            subprocess.run(['libreoffice', '-env:UserInstallation=' + profile, '--headless', '--convert-to',
                            'txt:Text (encoded):UTF8', '--outdir', tmp, str(path)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
            yield from (Path(tmp) / (path.stem + '.txt')).read_text(encoding='utf-8-sig').splitlines()
    elif path.suffix.lower() == '.pdf':
        proc = subprocess.run(['pdftotext', '-layout', str(path), '-'], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=True, timeout=60)
        yield from proc.stdout.decode('utf-8-sig').splitlines()
    else:
        yield from path.read_text(encoding='utf-8-sig').splitlines()


class Knowledge:
    def __init__(self, docs, paths=None):
        self.docs = docs
        self.paths = paths or {}
        self.originals = {}
        self.passages = defaultdict(list)
        self.points_read = 0

    def add(self, uid, payload):
        self.points_read += 1
        file = self.docs.names.get(file_key(payload.get('source_file') or ''))
        art = article_no(payload.get('dieu'))
        raw = unicodedata.normalize('NFC', payload.get('raw_text') or '')
        if not file or not art or not raw.strip():
            return
        self.index_passage(file, art, uid, raw, clause_no(payload.get('khoan')))

    def index_passage(self, file, art, uid, raw, clause=''):
        self.passages[file, art, '', ''].append((uid, raw))
        point = ''
        parts = defaultdict(list)
        intros = defaultdict(list)
        for line in raw.splitlines():
            if article_no(line) or not line.strip():
                continue
            c = CLAUSE_LINE.match(line)
            p = POINT_HEAD.match(line)
            if c:
                clause, point = ident(c[1]), ''
            elif p:
                point = p[1].lower()
            if clause:
                parts[clause, ''].append(line)
                if not point:
                    intros[clause].append(line)
            if point:
                parts[clause, point].append(line)
        for (clause, point), lines in parts.items():
            text = '\n'.join((intros[clause] if point else []) + lines)
            self.passages[file, art, clause, point].append((uid, text))
            if point and clause:
                self.passages[file, art, '', point].append((uid, text))

    def add_original(self, file, paragraphs):
        article, lines, anchor = '', [], 0
        headings = set()
        for idx, paragraph in enumerate(paragraphs, 1):
            for line in paragraph.strip().splitlines():
                line = unicodedata.normalize('NFC', line.strip())
                head = re.match(r'^Điều\s+(\d+[a-zđ]?)\s*(?:[.:;]|$)', line, re.I)
                section = re.match(r'^(?:Chương|Mục|Phụ lục)\s+(?:[IVXLCDM]+\b|\d+\b)', line, re.I)
                if head or section or CLAUSE_LINE.match(line):
                    if article and lines:
                        self.index_passage(file, article, f'KB:{file}#p{anchor}', '\n'.join(lines))
                    lines, anchor = [], idx
                if head:
                    article = ident(head[1])
                    headings.add(article)
                elif section:
                    article = ''
                if article and line:
                    lines.append(line)
        if article and lines:
            self.index_passage(file, article, f'KB:{file}#p{anchor}', '\n'.join(lines))
        return len(headings)

    def load_original(self, file):
        if file in self.paths and file not in self.originals:
            try:
                self.originals[file] = {'articles_indexed': self.add_original(file, original_lines(self.paths[file]))}
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                self.originals[file] = {'error': type(exc).__name__}

    def read(self, url):
        offset = None
        while True:
            body = {'limit': 128, 'with_vector': False, 'with_payload': ['source_file','dieu','khoan','raw_text']}
            if offset is not None:
                body['offset'] = offset
            req = Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
            with urlopen(req, timeout=30) as response:
                page = json.load(response)['result']
            for p in page['points']:
                self.add(str(p['id']), p['payload'])
            offset = page['next_page_offset']
            if offset is None:
                break

    def check(self, citation, sources, gold):
        file, article, clause, point = (citation[k] for k in ('file','article','clause','point'))
        self.load_original(file)
        passages = sorted(self.passages.get((file, article, clause, point), ()),
                          key=lambda p: not p[0].startswith('KB:'))
        doc_only = not (article or clause or point)
        located = bool(file and (article or doc_only))
        exists = bool(file) if doc_only else bool(passages)
        from_turn = False
        for item in sources:
            if isinstance(item, str):
                name, _, a = item.partition('|')
                item = {'file': name, 'dieu': a}
            name = item.get('van_ban') or item.get('file') or item.get('source_file') or ''
            src_article = article_no(item.get('dieu'))
            src_clause = clause_no(item.get('khoan'))
            if located and file == self.docs.resolve(name) and (doc_only or article == src_article):
                if not clause or not src_clause or clause == src_clause:
                    from_turn = True
                    break
        from_gold = located and any(f == file_key(file) and (doc_only or a == article) for f,a in gold)
        values = set(citation['numbers'])
        evidence_id, evidence, found = None, '', set()
        if passages:
            evidence_id, evidence = passages[0]
            if values:
                for uid, passage in passages:
                    overlap = values & passage_numbers(passage)
                    if len(overlap) > len(found):
                        evidence_id, evidence, found = uid, passage, overlap
                    if values == found:
                        break
        number_match = (found == values) if values and not doc_only else None
        return {'exists': exists, 'relevant': from_turn or from_gold, 'from_turn': from_turn,
                'from_gold': from_gold, 'number_match': number_match, 'matched': sorted(found),
                'missing': sorted(values - found) if number_match is not None else [],
                'evidence_id': evidence_id, 'evidence_excerpt': evidence[:850],
                'number_evidence': {v: next((line for line in evidence.splitlines() if v in passage_numbers(line)), '')
                                    for v in sorted(found)}}


def iter_turns(path):
    if path.suffix.lower() == '.jsonl':
        with path.open(encoding='utf-8-sig') as stream:
            for line in stream:
                if line.strip():
                    yield from _turn_records(json.loads(line))
    else:
        yield from _turn_records(json.loads(path.read_text(encoding='utf-8-sig')))


def _turn_records(data):
    if isinstance(data, list):
        for row in data:
            yield from _turn_records(row)
    elif isinstance(data, dict):
        if 'turns' in data:
            for row in data['turns']:
                inherited = {k: data[k] for k in ('id','group') if k in data}
                if row.get('question') == data.get('question'):
                    inherited.update({k: data[k] for k in ('source','nguon_tuong_duong') if k in data})
                yield {**inherited, **row}
        elif 'results' in data:
            yield from _turn_records(data['results'])
        elif isinstance(data.get('answer'), str):
            yield data
        else:
            raise ValueError('Thiếu answer, turns hoặc results trong tệp đầu vào')
    else:
        raise ValueError('Lượt trả lời phải là một đối tượng JSON')


def question_key(text):
    return ' '.join(unicodedata.normalize('NFC', text or '').casefold().split())


def counts(turns):
    cites = [c for t in turns for c in t['citations']]
    numeric = [c for c in cites if c['number_match'] is not None]
    def fraction(key, items):
        n = sum(c[key] for c in items)
        return {'yes': n, 'n': len(items), 'rate': n / len(items) if items else None}
    return {'turns': len(turns), 'with_citation': sum(bool(t['citations']) for t in turns),
            'citations': len(cites), 'exists': fraction('exists', cites),
            'relevant': fraction('relevant', cites), 'number_match': fraction('number_match', numeric),
            'numeric_na': len(cites) - len(numeric),
            'doc_only': sum(not (c['article'] or c['clause'] or c['point']) for c in cites),
            'unresolved_document': sum(c['file'] is None for c in cites)}


def evaluate(turn_files, gold_files, out, mode=None, collection='BHXH', port=6333):
    if port in (4040,4041) or not re.fullmatch(r'[A-Za-z0-9_-]+', collection):
        raise ValueError('Địa chỉ bộ sưu tập Qdrant không hợp lệ')
    paths = {p.name: p for p in KB.rglob('*') if p.suffix.lower() in ('.doc','.docx','.pdf','.txt')}
    docs = Documents(paths)
    kb = Knowledge(docs, paths)
    kb.read(f'http://127.0.0.1:{port}/collections/{collection}/points/scroll')
    if not kb.passages:
        raise RuntimeError('Kho không trả về đoạn luật có định danh Điều')
    gold_index = defaultdict(list)
    for path in gold_files:
        for item in json.loads(path.read_text(encoding='utf-8-sig')):
            gold_index[question_key(item['question'])].append((item.get('id'), gold_sources(item)))
    output = []
    inputs = {}
    for path in turn_files:
        if path.name in inputs:
            raise ValueError(f'Tên tệp đầu vào bị trùng: {path.name}')
        inputs[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        inferred = re.match(r'^(?:turns-)?(legacy|off|on)(?:[-_.]|$)', path.name, re.I)
        group = mode or (inferred[1].lower() if inferred else path.stem)
        for idx, turn in enumerate(iter_turns(path), 1):
            question = turn.get('question', '')
            gold = gold_sources(turn)
            candidates = gold_index[question_key(question)]
            matched = [(i,g) for i,g in candidates if i and (i == turn.get('id') or
                       f'-{i}-' in turn.get('tag',''))]
            for _, keys in matched or candidates:
                gold.update(keys)
            sources = turn.get('sources') or []
            citations = extract(turn['answer'], docs)
            for c in citations:
                c.update(kb.check(c, sources, gold))
            output.append({'input': path.name, 'mode': group, 'row': idx, 'tag': turn.get('tag'),
                           'id': turn.get('id'), 'question': question, 'answer': turn['answer'],
                           'sources': sources, 'gold': sorted(gold), 'citations': citations})
    save_json(out, {'summary': {m: counts([t for t in output if t['mode'] == m])
                                for m in sorted({t['mode'] for t in output})},
                    'by_input': {p.name: counts([t for t in output if t['input'] == p.name]) for p in turn_files},
                    'kb': {'collection': collection, 'points_read': kb.points_read, 'files': len(docs.names),
                           'originals': kb.originals},
                    'sha256': inputs, 'gold_files': [str(p) for p in gold_files], 'turns': output})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--turns', type=Path, nargs='+', action='extend', required=True,
                        help='JSONL từng lượt hoặc JSON kết quả B6 có danh sách turns')
    parser.add_argument('--bo-de', type=Path, nargs='+', action='extend', default=[])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--mode', help='Gán tên chế độ cho tệp có tên riêng')
    parser.add_argument('--collection', default='BHXH')
    parser.add_argument('--port', type=int, default=6333)
    args = parser.parse_args()
    evaluate(args.turns, args.bo_de, args.out, args.mode, args.collection, args.port)


if __name__ == '__main__':
    main()
