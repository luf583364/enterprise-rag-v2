"""Restart-safe semantic search over one immutable KB ProfileIndex version."""

from __future__ import annotations

import math
import re
from typing import Protocol

from pydantic import TypeAdapter, ValidationError

from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    OpenedProfileIndexArtifact,
)
from app.domain.knowledge_base.documents import KnowledgeBaseId
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.embedding.base import (
    EmbeddingProvider,
    cosine_similarity,
    embedding_fingerprint,
)


_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")
_MAX_QUERY_LENGTH = 8_000
_MAX_TOP_K = 3
_KB_ID_ADAPTER = TypeAdapter(KnowledgeBaseId)


class ProfileSemanticIndexError(ValueError):
    """Stable failure codes without artifact paths or provider payloads."""

    _SAFE_CODES = frozenset(
        {
            "PROFILE_SEMANTIC_ALLOWLIST_INVALID",
            "PROFILE_SEMANTIC_INDEX_INCOMPATIBLE",
            "PROFILE_SEMANTIC_INDEX_UNAVAILABLE",
            "PROFILE_SEMANTIC_QUERY_INVALID",
            "PROFILE_SEMANTIC_TOP_K_INVALID",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._SAFE_CODES else "PROFILE_SEMANTIC_INDEX_UNAVAILABLE"
        super().__init__(self.code)


class ProfileSemanticArtifactReader(Protocol):
    def open_semantic(
        self,
        *,
        profile_index_version_id: str,
    ) -> OpenedProfileIndexArtifact: ...


class KnowledgeBaseProfileSemanticIndex(Protocol):
    def search(
        self,
        *,
        profile_index_version_id: str,
        query: str,
        allowed_kb_ids: tuple[str, ...],
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]: ...

    def search_snapshot(
        self,
        *,
        profile_index_version_ids_by_kb: dict[str, str],
        expected_profile_version_ids_by_kb: dict[str, str],
        query: str,
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]: ...


class FileSystemKnowledgeBaseProfileSemanticIndex:
    """Search one named artifact after applying the caller's KB allowlist."""

    def __init__(
        self,
        *,
        artifact_store: ProfileSemanticArtifactReader,
        embedding_provider: EmbeddingProvider,
    ) -> None:
        self._artifact_store = artifact_store
        self._embedding_provider = embedding_provider

    def search(
        self,
        *,
        profile_index_version_id: str,
        query: str,
        allowed_kb_ids: tuple[str, ...],
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]:
        artifact_id = _validated_id(profile_index_version_id)
        normalized_query = _validated_query(query)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= _MAX_TOP_K:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_TOP_K_INVALID")
        allowed = _validated_allowlist(allowed_kb_ids)
        if not allowed:
            return ()

        try:
            artifact = self._artifact_store.open_semantic(profile_index_version_id=artifact_id)
        except Exception as exc:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_UNAVAILABLE") from exc
        provider_fingerprint = embedding_fingerprint(self._embedding_provider)
        if not provider_fingerprint or provider_fingerprint != artifact.embedding_fingerprint:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")

        records = tuple(record for record in artifact.records if record.document.kb_id in allowed)
        if not records:
            return ()
        try:
            query_embedding = _embedding_vector(
                self._embedding_provider.embed_query(normalized_query)
            )
        except (ProfileSemanticIndexError, EgressPolicyDenied):
            raise
        except Exception as exc:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_UNAVAILABLE") from exc
        if any(len(record.embedding) != len(query_embedding) for record in records):
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")

        matches = tuple(
            KnowledgeBaseProfileMatch.from_document(
                record.document,
                similarity_score=max(
                    -1.0,
                    min(
                        1.0,
                        cosine_similarity(
                            list(query_embedding),
                            list(record.embedding),
                        ),
                    ),
                ),
            )
            for record in records
        )
        ordered = sorted(
            matches,
            key=lambda match: (
                -match.similarity_score,
                match.kb_id,
                match.profile_version_id,
            ),
        )
        return tuple(ordered[: min(top_k, len(ordered))])

    def search_snapshot(
        self,
        *,
        profile_index_version_ids_by_kb: dict[str, str],
        expected_profile_version_ids_by_kb: dict[str, str],
        query: str,
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]:
        """Search exact per-KB snapshot artifacts in one compatible vector space."""

        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= _MAX_TOP_K:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_TOP_K_INVALID")
        return self.rank_snapshot(
            profile_index_version_ids_by_kb=profile_index_version_ids_by_kb,
            expected_profile_version_ids_by_kb=expected_profile_version_ids_by_kb,
            query=query,
        )[:top_k]

    def rank_snapshot(
        self,
        *,
        profile_index_version_ids_by_kb: dict[str, str],
        expected_profile_version_ids_by_kb: dict[str, str],
        query: str,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]:
        """Keep the authorized tail for uniqueness checks before candidate truncation."""
        normalized_query = _validated_query(query)
        bindings = _validated_snapshot_bindings(
            profile_index_version_ids_by_kb,
            expected_profile_version_ids_by_kb,
        )
        if not bindings:
            return ()

        provider_fingerprint = embedding_fingerprint(self._embedding_provider)
        if not provider_fingerprint:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
        opened_by_version: dict[str, OpenedProfileIndexArtifact] = {}
        try:
            for _kb_id, profile_index_version_id, _profile_version_id in bindings:
                if profile_index_version_id not in opened_by_version:
                    opened_by_version[profile_index_version_id] = (
                        self._artifact_store.open_semantic(
                            profile_index_version_id=profile_index_version_id
                        )
                    )
        except Exception as exc:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_UNAVAILABLE") from exc

        records = []
        for kb_id, profile_index_version_id, profile_version_id in bindings:
            artifact = opened_by_version[profile_index_version_id]
            if artifact.embedding_fingerprint != provider_fingerprint:
                raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
            exact = tuple(
                record
                for record in artifact.records
                if record.document.kb_id == kb_id
                and record.document.profile_version_id == profile_version_id
            )
            if len(exact) != 1:
                raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
            records.append(exact[0])

        try:
            query_embedding = _embedding_vector(
                self._embedding_provider.embed_query(normalized_query)
            )
        except (ProfileSemanticIndexError, EgressPolicyDenied):
            raise
        except Exception as exc:
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_UNAVAILABLE") from exc
        if any(len(record.embedding) != len(query_embedding) for record in records):
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")

        matches = tuple(
            KnowledgeBaseProfileMatch.from_document(
                record.document,
                similarity_score=max(
                    -1.0,
                    min(
                        1.0,
                        cosine_similarity(list(query_embedding), list(record.embedding)),
                    ),
                ),
            )
            for record in records
        )
        ordered = sorted(
            matches,
            key=lambda match: (
                -match.similarity_score,
                match.kb_id,
                match.profile_version_id,
            ),
        )
        return tuple(ordered)


def _validated_id(value: object) -> str:
    if not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_UNAVAILABLE")
    return value


def _validated_query(value: object) -> str:
    if not isinstance(value, str):
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_QUERY_INVALID")
    normalized = value.strip()
    if not normalized or len(normalized) > _MAX_QUERY_LENGTH:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_QUERY_INVALID")
    return normalized


def _validated_allowlist(values: object) -> frozenset[str]:
    if not isinstance(values, tuple) or len(values) > 10_000:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_ALLOWLIST_INVALID")
    return frozenset(_validated_kb_id(value) for value in values)


def _validated_kb_id(value: object) -> str:
    try:
        kb_id = _KB_ID_ADAPTER.validate_python(value)
    except ValidationError as exc:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_ALLOWLIST_INVALID") from exc
    if kb_id != value:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_ALLOWLIST_INVALID")
    return kb_id


def _validated_snapshot_bindings(
    profile_index_version_ids_by_kb: object,
    expected_profile_version_ids_by_kb: object,
) -> tuple[tuple[str, str, str], ...]:
    if (
        not isinstance(profile_index_version_ids_by_kb, dict)
        or not isinstance(expected_profile_version_ids_by_kb, dict)
        or set(profile_index_version_ids_by_kb) != set(expected_profile_version_ids_by_kb)
        or len(profile_index_version_ids_by_kb) > 10
    ):
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_ALLOWLIST_INVALID")
    bindings: list[tuple[str, str, str]] = []
    for kb_id in sorted(profile_index_version_ids_by_kb):
        profile_index_version_id = profile_index_version_ids_by_kb[kb_id]
        profile_version_id = expected_profile_version_ids_by_kb[kb_id]
        bindings.append(
            (
                _validated_kb_id(kb_id),
                _validated_id(profile_index_version_id),
                _validated_id(profile_version_id),
            )
        )
    return tuple(bindings)


def _embedding_vector(value: object) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 8192:
        raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
    result: list[float] = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
        number = float(component)
        if not math.isfinite(number):
            raise ProfileSemanticIndexError("PROFILE_SEMANTIC_INDEX_INCOMPATIBLE")
        result.append(number)
    return tuple(result)
