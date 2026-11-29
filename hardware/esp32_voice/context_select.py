"""Select diverse source chunks while retaining their ranked order."""
import re
import unicodedata
from collections import Counter

MAX_PER_SOURCE = 2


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


def diversify(chunks: list, k: int, question: str,
              max_per_source: int = MAX_PER_SOURCE) -> list:
    if k <= 0:
        return []
    sources = [getattr(chunk, 'original', chunk).source_file for chunk in chunks]
    uncapped = named_sources(question, sources)
    counts = Counter()
    selected = []
    skipped = []
    for index, source in enumerate(sources):
        if source in uncapped or counts[source] < max_per_source:
            selected.append(index)
            counts[source] += 1
            if len(selected) == k:
                break
        else:
            skipped.append(index)

    # Fill from skipped candidates, then restore the input ranking.
    selected.extend(skipped[:k - len(selected)])
    return [chunks[index] for index in sorted(selected)]
