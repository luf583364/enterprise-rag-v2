"""Authorized semantic narrowing over the immutable ProfileIndex reader."""

from __future__ import annotations

import math

from app.application.knowledge_base_profile_semantic_index import (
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
    """Search one exact ProfileIndex version within a caller-supplied allowlist."""

    def __init__(self, semantic_index: KnowledgeBaseProfileSemanticIndex) -> None:
        self._semantic_index = semantic_index

    def select(
        self,
        *,
        profile_index_version_id: str,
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
        bounded_top_k = (
            top_k
            if expected_profile_version_ids_by_kb is not None
            else min(top_k, len(allowed_kb_ids))
        )
        try:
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
        return tuple(
            sorted(
                exact_matches,
                key=lambda match: (
                    -match.similarity_score,
                    match.kb_id,
                    match.profile_version_id,
                ),
            )
        )
