"""Corpus-aware lexical recall and local source passage overlap."""

import math
import re
from collections import Counter

_HAN_RUN = re.compile(r"[\u3400-\u9fff]+")
_WORDS = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", re.I)
# Remove request framing only from lexical scoring; never rewrite the execution query.
_REQUEST_PREFIX = re.compile(
    r"^(?:(?:请问|请帮我|帮我|麻烦你|麻烦|我想了解|我想知道|介绍一下|介绍下|了解一下|简单说说|请介绍|请说明)\s*)+"
)


def lexical_query_text(query: str) -> str:
    return _REQUEST_PREFIX.sub("", query.strip()) or query.strip()


def _terms(text: str) -> list[str]:
    words = _WORDS.findall(text.lower())
    for run in _HAN_RUN.findall(text):
        words.extend(
            [run] if len(run) == 1 else [left + right for left, right in zip(run, run[1:])]
        )
    return words


def lexical_scores(query: str, texts: list[str]) -> list[float]:
    """BM25 over the already authorized candidate corpus, bounded to [0, 1)."""
    terms = set(_terms(lexical_query_text(query)))
    if not terms or not texts:
        return [0.0] * len(texts)
    documents = [Counter(_terms(text)) for text in texts]
    lengths = [sum(document.values()) for document in documents]
    average = sum(lengths) / len(lengths) or 1.0
    frequencies = Counter(term for document in documents for term in terms & document.keys())
    idf = {
        term: math.log(1 + (len(texts) - count + 0.5) / (count + 0.5))
        for term, count in frequencies.items()
    }
    scores = []
    for document, length in zip(documents, lengths, strict=True):
        matched = terms & document.keys()
        if _HAN_RUN.search(query) and len(terms) > 2 and len(matched) < 2:
            scores.append(0.0)
            continue
        score = sum(
            idf[term]
            * document[term]
            * 2.2
            / (document[term] + 1.2 * (0.25 + 0.75 * length / average))
            for term in sorted(matched)
        )
        scores.append(score / (1 + score))
    return scores


def _han_pairs(text: str) -> set[str]:
    return {left + right for run in _HAN_RUN.findall(text) for left, right in zip(run, run[1:])}


def lexical_overlap_score(query: str, text: str) -> float:
    query = lexical_query_text(query)
    if _HAN_RUN.search(query):
        if query in text:
            return 1.0
        pairs = _han_pairs(query)
        shared = len(pairs & _han_pairs(text))
        # A lone shared pair in a longer question is often just a generic word.
        minimum = 2 if len(pairs) > 2 else 1
        return shared / len(pairs) if shared >= minimum else 0.0

    q, t = set(query.lower().split()), set(text.lower().split())
    if not q or not t:
        return 1.0 if query and query in text else 0.0
    score = len(q & t) / len(q)
    if score == 0.0 and query and query in text:
        return 1.0
    if score == 0.0 and any(qt in tt or tt in qt for qt in q for tt in t):
        return 1.0 / len(q)
    return score
