"""Authorized semantic narrowing over the immutable ProfileIndex reader."""

from __future__ import annotations

import math
import re

from app.application.knowledge_base.knowledge_base_profile_semantic_index import (
    KnowledgeBaseProfileSemanticIndex,
)
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.db.slots import extract_brand_identifiers


def _unique_routing_terms(
    query: str, matches: tuple[KnowledgeBaseProfileMatch, ...]
) -> tuple[str | None, set[str]]:
    """Protect one existing semantic candidate, never search outside the returned set."""
    if len(matches) < 2 or re.search(r"《|》|排除|忽略|不要查|不要用|不含|跳过|除外", query):
        return None, set()
    text = query.casefold()
    hits: dict[str, set[str]] = {}
    for match in matches:
        for value in match.routing_terms:
            term = value.casefold()
            if len(term) < 2 or term not in text:
                continue
            # A prefix/suffix of a longer product code is not an explicit routing term.
            if re.search(r"(?<![a-z0-9_.-])" + re.escape(term) + r"(?![a-z0-9_.-])", text):
                hits.setdefault(match.kb_id, set()).add(term)
    return next(iter(hits.items())) if len(hits) == 1 else (None, set())


class KnowledgeBaseSemanticSelectorError(ValueError):
    """Payload-free semantic selection failure."""

    _SAFE_CODES = frozenset(
        {
            "KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID",
            "KNOWLEDGE_BASE_SEMANTIC_SELECTION_OUT_OF_BOUNDS",
            "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = (
            code if code in self._SAFE_CODES else "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE"
        )
        super().__init__(self.code)


class KnowledgeBaseSemanticSelector:
    """Search exact snapshot-bound ProfileIndex versions within an authorized allowlist."""

    def __init__(
        self,
        semantic_index: KnowledgeBaseProfileSemanticIndex,
        *,
        min_similarity_score: float = 0.35,
        max_score_drop: float = 0.15,
    ) -> None:
        if not 0.0 <= min_similarity_score <= 1.0 or not 0.0 <= max_score_drop <= 2.0:
            raise ValueError("semantic selector threshold bounds are invalid")
        self._semantic_index = semantic_index
        self._min_similarity_score = min_similarity_score
        self._max_score_drop = max_score_drop

    def select(
        self,
        *,
        profile_index_version_id: str | None = None,
        profile_index_version_ids_by_kb: dict[str, str] | None = None,
        query: str,
        allowed_kb_ids: tuple[str, ...],
        top_k: int,
        expected_profile_version_ids_by_kb: dict[str, str] | None = None,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]:
        if not 1 <= top_k <= 3:
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        if any(not isinstance(kb_id, str) or not kb_id.strip() for kb_id in allowed_kb_ids):
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        if len(allowed_kb_ids) != len(set(allowed_kb_ids)):
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        if not allowed_kb_ids:
            return ()
        if expected_profile_version_ids_by_kb is not None and set(
            expected_profile_version_ids_by_kb
        ) != set(allowed_kb_ids):
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        snapshot_mode = profile_index_version_ids_by_kb is not None
        if snapshot_mode == (profile_index_version_id is not None):
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        if snapshot_mode and (
            expected_profile_version_ids_by_kb is None
            or set(profile_index_version_ids_by_kb or {}) != set(allowed_kb_ids)
        ):
            raise KnowledgeBaseSemanticSelectorError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID")
        bounded_top_k = (
            top_k
            if expected_profile_version_ids_by_kb is not None
            else min(top_k, len(allowed_kb_ids))
        )
        grades = (
            {g.casefold() for g in extract_brand_identifiers(query)} if snapshot_mode else set()
        )
        check_unique = len(grades) >= 2 and not re.search(
            r"[\r\n；;]|跨库|另外|同时|以及|排除|不要|不查|不看|除去|除了", query
        )
        rank = (
            getattr(self._semantic_index, "rank_snapshot", None)
            if check_unique and len(allowed_kb_ids) > bounded_top_k
            else None
        )
        try:
            if snapshot_mode:
                assert profile_index_version_ids_by_kb is not None
                assert expected_profile_version_ids_by_kb is not None
                search = rank or self._semantic_index.search_snapshot
                matches = search(
                    profile_index_version_ids_by_kb=profile_index_version_ids_by_kb,
                    expected_profile_version_ids_by_kb=expected_profile_version_ids_by_kb,
                    query=query,
                    **({} if rank else {"top_k": bounded_top_k}),
                )
            else:
                assert profile_index_version_id is not None
                matches = self._semantic_index.search(
                    profile_index_version_id=profile_index_version_id,
                    query=query,
                    allowed_kb_ids=allowed_kb_ids,
                    top_k=bounded_top_k,
                )
        except Exception as exc:
            raise KnowledgeBaseSemanticSelectorError(
                "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE"
            ) from exc

        allowed = set(allowed_kb_ids)
        result_ids = tuple(match.kb_id for match in matches)
        if (
            len(matches) > (len(allowed) if rank else bounded_top_k)
            or (rank and (len(set(result_ids)) != len(matches) or set(result_ids) != allowed))
            or not set(result_ids).issubset(allowed)
            or any(not math.isfinite(match.similarity_score) for match in matches)
        ):
            raise KnowledgeBaseSemanticSelectorError(
                "KNOWLEDGE_BASE_SEMANTIC_SELECTION_OUT_OF_BOUNDS"
            )
        exact_matches = (
            tuple(
                match
                for match in matches
                if match.profile_version_id == expected_profile_version_ids_by_kb.get(match.kb_id)
            )
            if expected_profile_version_ids_by_kb is not None
            else matches
        )
        exact_ids = tuple(match.kb_id for match in exact_matches)
        if len(exact_ids) != len(set(exact_ids)) or (rank and set(exact_ids) != allowed):
            raise KnowledgeBaseSemanticSelectorError(
                "KNOWLEDGE_BASE_SEMANTIC_SELECTION_OUT_OF_BOUNDS"
            )
        ordered = tuple(
            sorted(
                exact_matches,
                key=lambda match: (
                    -match.similarity_score,
                    match.kb_id,
                    match.profile_version_id,
                ),
            )
        )
        if not ordered:
            return ()
        top_score = ordered[0].similarity_score
        selected = [ordered[0]]
        candidates = ordered[:bounded_top_k]
        # The tail can disprove uniqueness, but cannot promote a new candidate.
        if check_unique and set(exact_ids) == allowed:
            unique, terms = _unique_routing_terms(query, ordered)
            if (
                unique
                and grades < terms
                and any(not any(g in term for g in grades) for term in terms - grades)
            ):
                for match in candidates:
                    if match.kb_id == unique and match.similarity_score > 0:
                        return (match,)
        retained = _unique_routing_terms(query, candidates)[0] if snapshot_mode else None
        for match in candidates[1:]:
            if (
                match.similarity_score >= self._min_similarity_score
                and (top_score - match.similarity_score) <= self._max_score_drop
            ) or (match.kb_id == retained and match.similarity_score > 0):
                selected.append(match)
        return tuple(selected)
