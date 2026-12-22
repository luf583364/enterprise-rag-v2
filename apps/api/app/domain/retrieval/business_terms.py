"""Reviewed vocabulary is scoped to a KB; it supplies search hints, never facts."""

import json
import re
from functools import lru_cache
from importlib.resources import files


@lru_cache(maxsize=1)
def _catalog():
    return json.loads(files(__package__).joinpath("business_terms.json").read_text("utf-8"))


@lru_cache(maxsize=256)
def _term_pattern(term: str):
    # An acronym inside a model number or a longer identifier is not the same term.
    token = re.escape(term)
    if term.isascii():
        token = rf"(?<![a-zA-Z0-9_-]){token}(?![a-zA-Z0-9_-])"
    return re.compile(token, re.IGNORECASE)


def search_terms(query: str, kb_id: str) -> tuple[str, ...]:
    groups = _catalog().get(kb_id, {}).get("equivalents", ())
    query = mask_distinct_terms(query, kb_id)
    hits = {term for group in groups for term in group if _term_pattern(term).search(query)}
    # A shared alias with multiple meanings in this scope cannot choose either one.
    relevant = []
    for hit in sorted(hits):
        meanings = [group for group in groups if hit in group]
        if len(meanings) == 1:
            relevant.extend(meanings[0])
    return tuple(dict.fromkeys(relevant))


def mask_distinct_terms(text: str, kb_id: str) -> str:
    for term in _catalog().get(kb_id, {}).get("distinct", ()):
        text = _term_pattern(term).sub(" ", text)
    return text


def matches_term(text: str, terms: tuple[str, ...]) -> bool:
    return any(_term_pattern(term).search(text) for term in terms)


def query_qualifiers(query: str, terms: tuple[str, ...]) -> str:
    for term in sorted(terms, key=len, reverse=True):
        query = _term_pattern(term).sub(" ", query)
    return query


def qualifier_pairs(text: str) -> set[str]:
    return {pair for a, b in zip(text, text[1:]) if (pair := a + b).isalnum()}


def question_qualifiers(qualifiers: str) -> list[set[str]]:
    return [qualifier_pairs(part) for part in re.split(r"[?？]+", qualifiers) if part.strip()]


def complementary_term_hits(query: str, kb_id: str, left: str, right: str) -> bool:
    """Both passages must add distinct qualifiers to different explicit questions."""
    terms = search_terms(query, kb_id)
    if not terms:
        return False
    parts = question_qualifiers(query_qualifiers(query, terms).casefold())
    if len(parts) < 2:
        return False
    left, right = (mask_distinct_terms(t, kb_id).casefold() for t in (left, right))
    if not matches_term(left, terms) or not matches_term(right, terms):
        return False
    a, b = qualifier_pairs(left), qualifier_pairs(right)
    left_only, right_only = a - b, b - a
    left_question = right_question = False
    for part in parts:
        adds_left = not part.isdisjoint(left_only)
        adds_right = not part.isdisjoint(right_only)
        left_question |= adds_left and not adds_right
        right_question |= adds_right and not adds_left
    return left_question and right_question
