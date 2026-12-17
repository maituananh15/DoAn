"""Tầng 2: kho câu trả lời đã duyệt. Chỉ trả nguyên văn câu có trạng thái da_duyet.

Khớp nguyên văn (sau chuẩn hoá) trước, rồi khớp theo nghĩa với biên an toàn.
File được đọc lại khi thay đổi; file hỏng thì giữ kho cũ.
"""
from dataclasses import dataclass
import json
import logging
import math
import re
from persona import normalized

LOG = logging.getLogger('astrobot.kho')
SERVE_AT = 0.92
STATUSES = ('nhap', 'da_duyet', 'can_soan_lai')


@dataclass
class Hit:
    id: str
    answer: str
    score: float


def validate(entries):
    """Một dòng lỗi cho mỗi mục sai; danh sách rỗng là hợp lệ."""
    if not isinstance(entries, list):
        return ['File kho phải là danh sách JSON']
    problems, seen = [], set()
    for index, entry in enumerate(entries):
        reasons = []
        if not isinstance(entry, dict):
            problems.append(f'Mục {index}: không phải object'); continue
        entry_id = entry.get('id')
        if not isinstance(entry_id, str) or not entry_id.strip():
            reasons.append('thiếu id')
        elif entry_id in seen:
            reasons.append('trùng id')
        seen.add(entry_id)
        samples = entry.get('cau_hoi_mau')
        if not isinstance(samples, list) or not samples or not all(isinstance(s, str) and s.strip() for s in samples):
            reasons.append('cau_hoi_mau phải là danh sách câu không rỗng')
        if not isinstance(entry.get('tra_loi'), str) or not entry['tra_loi'].strip():
            reasons.append('thiếu tra_loi')
        if entry.get('trang_thai') not in STATUSES:
            reasons.append(f'trang_thai phải là {"/".join(STATUSES)}')
        elif entry['trang_thai'] == 'da_duyet' and not (entry.get('nguoi_duyet') and entry.get('ngay_duyet')):
            reasons.append('da_duyet cần nguoi_duyet và ngay_duyet')
        if reasons:
            problems.append(f'Mục {index} ({entry_id}): ' + '; '.join(reasons))
    return problems


def _numbers(text):
    return frozenset(re.findall(r'\d+', text))


def _unit(vector):
    length = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / length for v in vector]


class AnswerBank:
    def __init__(self, path, embed=None, serve_at=SERVE_AT):
        self.path, self.embed, self.serve_at = path, embed, serve_at
        self._mtime = None
        self._exact, self._vectors = {}, []

    def _refresh(self):
        try:
            mtime = self.path.stat().st_mtime_ns
        except OSError:
            self._mtime, self._exact, self._vectors = None, {}, []
            return
        if mtime == self._mtime:
            return
        try:
            entries = json.loads(self.path.read_text(encoding='utf-8'))
            problems = validate(entries)
            if problems:
                raise ValueError('; '.join(problems))
        except ValueError as exc:
            LOG.warning('Kho câu trả lời lỗi, giữ bản cũ: %s', exc)
            self._mtime = mtime
            return
        approved = [e for e in entries if e['trang_thai'] == 'da_duyet']
        exact, pairs = {}, []
        for entry in approved:
            for sample in entry['cau_hoi_mau']:
                exact[normalized(sample)] = entry
                pairs.append((sample, entry))
        vectors = []
        if self.embed and pairs:
            embedded = self.embed([sample for sample, _ in pairs])
            vectors = [(_unit(list(v)), _numbers(sample), entry) for v, (sample, entry) in zip(embedded, pairs)]
        self._mtime, self._exact, self._vectors = mtime, exact, vectors
        LOG.info('Kho câu trả lời: %d mục đã duyệt / %d mục', len(approved), len(entries))

    def lookup(self, question, *, exact_only=False):
        self._refresh()
        entry = self._exact.get(normalized(question))
        if entry:
            return Hit(entry['id'], entry['tra_loi'], 1.0)
        if exact_only or not (self.embed and self._vectors):
            return None
        # Model embedding hiện tại chấm "năm 2030" gần như "năm 2026": số phải khớp tuyệt đối.
        numbers = _numbers(question)
        candidates = [(v, e) for v, n, e in self._vectors if n == numbers]
        if not candidates:
            return None
        query = _unit(list(self.embed([question])[0]))
        score, entry = max(((sum(a * b for a, b in zip(query, v)), e) for v, e in candidates),
                           key=lambda pair: pair[0])
        if score >= self.serve_at:
            return Hit(entry['id'], entry['tra_loi'], round(score, 4))
        return None
