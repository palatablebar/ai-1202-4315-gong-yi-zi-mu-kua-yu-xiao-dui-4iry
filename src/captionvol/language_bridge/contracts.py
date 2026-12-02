from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class Span:
    start: int
    stop: int
    surface: str
    replacement: str
    priority: int


@dataclass(frozen=True)
class SearchTerms:
    edition: int
    stamp: str
    original: str
    changed: str
    positive: tuple[str, ...]
    excluded: tuple[str, ...]
    rewrites: tuple[Span, ...]
    carried: bool
    facts: dict


def normalize_with_offsets(raw):
    if not raw:
        return '',()
    collected, points = [], []
    backward = len(raw)
    while backward:
        start = backward-1
        while start>0 and unicodedata.category(raw[start]).startswith('M'):
            start -= 1
        precomposed = unicodedata.normalize('NFKC',raw[start:backward]).casefold()
        collected.insert(0,precomposed)
        points.insert(0,((start,backward),)*len(precomposed))
        backward = start
    return ''.join(collected),tuple(point for each in points for point in each)


def normalized(raw):
    return normalize_with_offsets(raw)[0]
