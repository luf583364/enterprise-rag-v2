"""Generic identifier-aware retrieval helpers.

Product grades, model numbers and standard identifiers are lexical anchors: a
semantic neighbour must not outrank a chunk that contains the exact governed
identifier.  The helpers are provider-neutral and deliberately know nothing
about a specific customer, product or document.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TypeVar

_STANDARD_RE = re.compile(r"(?i)(?:GB(?:/T)?|GBT)\s*\d{3,}(?:[-—]\d{2,4})?")
_MIXED_IDENTIFIER_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?=[A-Za-z0-9./_-]{2,32}(?![A-Za-z0-9]))"
    r"(?=[A-Za-z0-9./_-]*[A-Za-z])"
    r"(?=[A-Za-z0-9./_-]*\d)"
    r"[A-Za-z0-9]+(?:[./_-][A-Za-z0-9]+)*"
)
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")

T = TypeVar("T")

# Exact governed identifiers describe a bounded logical row set, not a semantic
# top-k sample. Keep the cap explicit so complete small tables remain complete
# without permitting an unbounded scan to enter answer context.
MAX_IDENTIFIER_MATCHES = 50
MAX_IDENTIFIER_CONTEXT_TOKENS = 16_000


def extract_identifiers(text: str) -> tuple[str, ...]:
    """Return normalized, ordered lexical anchors from an arbitrary query."""

    matches = [*(_STANDARD_RE.findall(text)), *(_MIXED_IDENTIFIER_RE.findall(text))]
    ordered: list[str] = []
    seen: set[str] = set()
    for value in matches:
        normalized = normalize_identifier(value)
        if len(normalized) < 3 or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return tuple(ordered)


def normalize_identifier(value: str) -> str:
    return _NON_ALNUM_RE.sub("", value).upper()


def identifier_match_fraction(query: str, text: str) -> float:
    identifiers = extract_identifiers(query)
    if not identifiers:
        return 0.0
    return len(matched_identifiers(query, text)) / len(identifiers)


def matched_identifiers(query: str, text: str) -> tuple[str, ...]:
    """Return each query identifier independently evidenced by ``text``.

    A comparison row normally contains one target, not every target in the
    question.  Keeping this projection separate prevents multi-entity coverage
    from being mistaken for an all-identifiers-in-one-row predicate.
    """

    identifiers = extract_identifiers(query)
    if not identifiers:
        return ()
    # A cheap negative check avoids tokenizing every unrelated passage. Whole-row
    # normalization alone joins cells and loses the boundaries of longer models.
    compact = normalize_identifier(text)
    if not any(identifier in compact for identifier in identifiers):
        return ()
    tokens = set(extract_identifiers(text))
    # A slash can also separate independently named grades.
    if "/" in text:
        tokens.update(extract_identifiers(text.replace("/", " ")))
    return tuple(identifier for identifier in identifiers if identifier in tokens)


def prioritize_identifier_matches(query: str, items: Iterable[T], *, text_of) -> list[T]:
    """Stable-partition items so exact identifier evidence survives reranking."""

    materialized = list(items)
    if not extract_identifiers(query):
        return materialized
    return sorted(
        materialized,
        key=lambda item: identifier_match_fraction(query, str(text_of(item))),
        reverse=True,
    )
