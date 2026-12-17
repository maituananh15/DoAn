"""Select diverse source chunks while retaining their ranked order."""
import re
import unicodedata
from collections import Counter

# Đo 10/12/2026 trên 206 câu có Điều gốc: giới hạn 2 đoạn/văn bản làm mất Điều thứ ba của Luật 41
# (81,6% câu có Điều đúng trong ngữ cảnh); 2 đoạn/Điều và 3 đoạn/văn bản: 84,0%.
MAX_PER_SOURCE = 3
MAX_PER_ARTICLE = 2


def named_sources(question: str, sources: list[str]) -> set[str]:
    numbers = set(re.findall(r'(?<!\d)\d+/\d{4}(?!\d)',
                             unicodedata.normalize('NFC', question)))
    return {
        source for source in sources
        if numbers.intersection(
            number.replace('-', '/')
            for number in re.findall(r'(?<!\d)\d+-\d{4}(?!\d)',
                                     unicodedata.normalize('NFC', source))
        )
    }


def _article(chunk) -> tuple:
    match = re.search(r'Điều\s+(\d+)', unicodedata.normalize('NFC', getattr(chunk, 'dieu', '') or ''))
    return (chunk.source_file, match.group(1) if match else ('đoạn', getattr(chunk, 'chunk_id', id(chunk))))


def diversify(chunks: list, k: int, question: str,
              max_per_source: int = MAX_PER_SOURCE, max_per_article: int = MAX_PER_ARTICLE) -> list:
    if k <= 0:
        return []
    originals = [getattr(chunk, 'original', chunk) for chunk in chunks]
    sources = [original.source_file for original in originals]
    uncapped = named_sources(question, sources)
    counts = Counter()
    per_article = Counter()
    selected = []
    skipped = []
    for index, (source, original) in enumerate(zip(sources, originals)):
        article = _article(original)
        if per_article[article] < max_per_article and (source in uncapped or counts[source] < max_per_source):
            selected.append(index)
            counts[source] += 1
            per_article[article] += 1
            if len(selected) == k:
                break
        else:
            skipped.append(index)

    # Fill from skipped candidates, then restore the input ranking.
    selected.extend(skipped[:k - len(selected)])
    return [chunks[index] for index in sorted(selected)]
