"""Authorized semantic narrowing over the immutable ProfileIndex reader."""

from __future__ import annotations

import math

from app.application.knowledge_base.knowledge_base_profile_semantic_index import (
    KnowledgeBaseProfileSemanticIndex,
)
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch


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
        try:
            if snapshot_mode:
                assert profile_index_version_ids_by_kb is not None
                assert expected_profile_version_ids_by_kb is not None
                matches = self._semantic_index.search_snapshot(
                    profile_index_version_ids_by_kb=profile_index_version_ids_by_kb,
                    expected_profile_version_ids_by_kb=expected_profile_version_ids_by_kb,
                    query=query,
                    top_k=bounded_top_k,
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
            len(matches) > bounded_top_k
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
        if len(exact_ids) != len(set(exact_ids)):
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
        for match in ordered[1:bounded_top_k]:
            if (
                match.similarity_score >= self._min_similarity_score
                and (top_score - match.similarity_score) <= self._max_score_drop
            ):
                selected.append(match)
        return tuple(selected)
