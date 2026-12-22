"""Corpus-aware lexical recall and local source passage overlap."""

import math
import re
from collections import Counter

from app.domain.retrieval.vector_store_port import ScoredRecord

_HAN_RUN = re.compile(r"[\u3400-\u9fff]+")
_WORDS = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", re.I)
# Remove request framing only from lexical scoring; never rewrite the execution query.
_REQUEST_PREFIX = re.compile(
    r"^(?:(?:请问|请帮我|帮我|麻烦你|麻烦|我想了解|我想知道|介绍一下|介绍下|了解一下|简单说说|请介绍|请说明)\s*)+"
)


def lexical_query_text(query: str) -> str:
    return _REQUEST_PREFIX.sub("", query.strip()) or query.strip()


_COMPARISON = re.compile(
    r"(?:请)?(?P<verb>对比|比较)?《(?P<first>[^《》]+)》[和与及、]《(?P<second>[^《》]+)》"
    r"(?:中|里)?的?[，,]?(?P<separate>分别)?(?:说|提到|记载|给出|标注)?"
    r"(?P<topic>[\u3400-\u9fff]{4,40}?)(?:的)?(?:有多(?P<adjective>[\u3400-\u9fff])|(?P<dimension>[\u3400-\u9fff])度)?"
    r"(?:分别)?(?:为多少|是多少|多少|是什么)?"
)
_EXCLUSION = re.compile(
    r"除|忽略|不|仅|只|无需|拒绝|舍弃|跳过|别用|放弃|勿|作废|无效|禁用|去掉|删掉|前者|后者"
)
_DOCUMENT_SUFFIX = re.compile(r"\.(?:docx?|xlsx?|pdf|pptx?|csv|txt|md)$", re.I)


def limit_recall_candidates(
    scored: list[ScoredRecord], query: str, top_k: int
) -> list[ScoredRecord]:
    """Keep one topical passage per explicitly compared source without changing scores."""
    ranked = sorted((hit for hit in scored if hit.score > 0), key=lambda hit: -hit.score)
    if top_k < 2 or query.count("《") != 2 or _EXCLUSION.search(query):
        return ranked[:top_k]
    match = _COMPARISON.fullmatch(re.split(r"[？?。]", query.strip(), maxsplit=1)[0])
    if not match or not (match["verb"] or match["separate"]) or match["first"] == match["second"]:
        return ranked[:top_k]
    titles = (match["first"], match["second"])
    qualifier = match["adjective"] or match["dimension"] or ""
    # Zero-score rows must participate in title and revision ambiguity checks.
    sources = {}
    preferred = {}
    for hit in scored:
        meta = hit.record.metadata
        title = _DOCUMENT_SUFFIX.sub("", str(meta.get("file_name", "")))
        if title not in titles:
            continue
        identity = (meta.get("kb_id"), meta.get("file_id"), meta.get("revision_id"))
        if (
            not identity[0]
            or not identity[1]
            or meta.get("enabled") is not True
            or sources.setdefault(title, identity) != identity
        ):
            return ranked[:top_k]
        if hit.score <= 0 or (title in preferred and hit.score <= preferred[title].score):
            continue
        if any(
            match["topic"] in clause
            and qualifier in clause
            and (not qualifier or re.search(r"\d", clause))
            for clause in re.split(r"[，,。！？；\n]", hit.record.text)
        ):
            preferred[title] = hit
    if len(preferred) != 2:
        return ranked[:top_k]
    left, right = sources.values()
    if left[0] != right[0] or left[1] == right[1]:
        return ranked[:top_k]
    pair = sorted(preferred.values(), key=lambda hit: -hit.score)
    return [*pair, *(hit for hit in ranked[:top_k] if hit not in pair)][:top_k]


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
