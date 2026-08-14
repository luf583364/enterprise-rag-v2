"""Deterministic matching for an already-published Entity Registry snapshot."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.domain.entity_registry.models import EntityMatch, EntityRegistrySnapshot

_WHITESPACE = re.compile(r"\s+")
_CONNECTORS = re.compile(r"[-_—–－]+")


def normalize_entity_text(value: str) -> str:
    """Normalize case, whitespace and full-/half-width connector variants."""

    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold().strip()
    normalized = _WHITESPACE.sub("", normalized)
    # Whitespace has already been removed, so connector variants must be
    # removed as well: ``PPH-Y40`` and ``PPH Y40`` denote the same alias.
    return _CONNECTORS.sub("", normalized)


class PublishedEntityMatcher:
    """Longest, non-overlapping approved alias matching with exact precedence."""

    def __init__(self, snapshot: EntityRegistrySnapshot) -> None:
        self._snapshot = snapshot
        self._aliases = _build_aliases(snapshot)

    def match(self, query: str) -> tuple[EntityMatch, ...]:
        normalized_query = normalize_entity_text(query)
        if not normalized_query:
            return ()

        exact = [candidate for candidate in self._aliases if candidate.alias == normalized_query]
        if exact:
            return _deduplicate_matches(exact) if _unambiguous(exact) else ()

        candidates: list[_AliasMatch] = []
        for alias in self._aliases:
            start = normalized_query.find(alias.alias)
            while start >= 0:
                end = start + len(alias.alias)
                if _has_token_boundaries(normalized_query, start, end, alias.alias):
                    candidates.append(_AliasMatch(alias=alias, start=start, end=end))
                start = normalized_query.find(alias.alias, start + 1)
        return _select_longest_non_overlapping(candidates)


@dataclass(frozen=True)
class _Alias:
    alias: str
    entity_id: str
    display_name: str
    entity_type: str

    def as_match(self) -> EntityMatch:
        return EntityMatch(
            entity_id=self.entity_id,
            display_name=self.display_name,
            entity_type=self.entity_type,
            matched_alias=self.alias,
        )


@dataclass(frozen=True)
class _AliasMatch:
    alias: _Alias
    start: int
    end: int


def _build_aliases(snapshot: EntityRegistrySnapshot) -> tuple[_Alias, ...]:
    aliases: list[_Alias] = []
    for entity in snapshot.entities:
        if not entity.enabled:
            continue
        for raw_alias in (entity.canonical_name, *(item.value for item in entity.aliases)):
            normalized = normalize_entity_text(raw_alias)
            if normalized:
                aliases.append(
                    _Alias(
                        alias=normalized,
                        entity_id=entity.entity_id,
                        display_name=entity.canonical_name,
                        entity_type=entity.entity_type,
                    )
                )
    return tuple(aliases)


def _has_token_boundaries(query: str, start: int, end: int, alias: str) -> bool:
    """Do not resolve an ASCII product code from inside a longer ASCII token."""

    if not alias.isascii() or not alias.isalnum():
        return True
    before = query[start - 1] if start else ""
    after = query[end] if end < len(query) else ""
    return not ((before.isascii() and before.isalnum()) or (after.isascii() and after.isalnum()))


def _select_longest_non_overlapping(candidates: list[_AliasMatch]) -> tuple[EntityMatch, ...]:
    spans: dict[tuple[int, int], list[_Alias]] = {}
    for candidate in candidates:
        spans.setdefault((candidate.start, candidate.end), []).append(candidate.alias)
    if any(not _unambiguous(aliases) for aliases in spans.values()):
        return ()
    selected: list[_AliasMatch] = []
    for candidate in sorted(
        candidates,
        key=lambda item: (
            -(item.end - item.start),
            item.start,
            item.alias.entity_id,
            item.alias.alias,
        ),
    ):
        if any(
            candidate.start < chosen.end and chosen.start < candidate.end for chosen in selected
        ):
            continue
        selected.append(candidate)
    selected.sort(key=lambda item: (item.start, item.end, item.alias.entity_id))
    return _deduplicate_matches([item.alias for item in selected])


def _unambiguous(aliases: list[_Alias]) -> bool:
    return len({alias.entity_id for alias in aliases}) <= 1


def _deduplicate_matches(aliases: list[_Alias]) -> tuple[EntityMatch, ...]:
    unique: dict[str, EntityMatch] = {}
    for alias in aliases:
        unique.setdefault(alias.entity_id, alias.as_match())
    return tuple(unique.values())
