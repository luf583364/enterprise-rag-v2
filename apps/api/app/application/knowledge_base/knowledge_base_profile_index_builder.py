"""Build immutable shared profile-index candidates from approved profiles only."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from typing import Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexCandidate,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    ProfileIndexMember,
)
from app.domain.knowledge_base.profile_routing import (
    KnowledgeBaseProfileRoutingDocument,
    build_profile_routing_document,
    canonical_profile_text,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.embedding.base import EmbeddingProvider, embedding_fingerprint


_BUILD_DEADLINE = timedelta(hours=4)


class ProfileIndexBuildRequest(ContractModel):
    profile_index_version_id: ContractId
    members: tuple[ProfileIndexMember, ...] = Field(min_length=1, max_length=10_000)
    embedding_fingerprint: NonEmptyStr = Field(max_length=256)
    started_at: datetime
    retain_until: datetime

    @field_validator("started_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{getattr(info, 'field_name', 'timestamp')} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _members_and_retention_are_valid(self) -> "ProfileIndexBuildRequest":
        keys = tuple((item.kb_id, item.profile_version_id) for item in self.members)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("profile index members must be sorted and unique by kb/profile")
        if self.retain_until < self.started_at:
            raise ValueError("retain_until cannot precede started_at")
        if self.retain_until < self.started_at + timedelta(days=360):
            raise ValueError("retain_until must preserve profile index for at least 360 days")
        return self


@dataclass(frozen=True, slots=True)
class ProfileIndexArtifactMember:
    kb_id: str
    profile_version_id: str
    profile_hash: str


@dataclass(frozen=True, slots=True)
class ProfileIndexSemanticRecord:
    document: KnowledgeBaseProfileRoutingDocument
    embedding: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class PublishedProfileIndexArtifact:
    """Infrastructure-only publication receipt; ``backend_ref`` never enters the DTO."""

    artifact_hash: str
    embedded_member_count: int
    members: tuple[ProfileIndexArtifactMember, ...]
    embedding_fingerprint: str
    backend_ref: str


@dataclass(frozen=True, slots=True)
class OpenedProfileIndexArtifact:
    artifact_hash: str
    embedding_fingerprint: str
    records: tuple[ProfileIndexSemanticRecord, ...]


class ProfileIndexArtifactPublisher(Protocol):
    def publish(
        self,
        *,
        profile_index_version_id: str,
        embedding_fingerprint: str,
        profiles: tuple[KnowledgeBaseProfileVersion, ...],
        semantic_records: tuple[ProfileIndexSemanticRecord, ...] | None = None,
    ) -> PublishedProfileIndexArtifact: ...

    def inspect(self, *, profile_index_version_id: str) -> PublishedProfileIndexArtifact: ...


class ProfileIndexVersionStore(Protocol):
    def get_profile_version(
        self, kb_id: str, profile_version_id: str
    ) -> KnowledgeBaseProfileVersion | None: ...

    def add_profile_index_version(
        self,
        candidate: KnowledgeBaseProfileIndexCandidate,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
    ) -> KnowledgeBaseProfileIndexVersion: ...

    def get_profile_index_version(
        self, profile_index_version_id: str
    ) -> KnowledgeBaseProfileIndexVersion | None: ...


class KnowledgeBaseProfileIndexBuilder:
    """Produces a candidate artifact without approval, activation, or model calls."""

    def __init__(
        self,
        *,
        store: ProfileIndexVersionStore,
        publisher: ProfileIndexArtifactPublisher,
        embedding_provider: EmbeddingProvider | None = None,
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._publisher = publisher
        self._embedding_provider = embedding_provider
        self._now = now

    def build(
        self,
        request: ProfileIndexBuildRequest,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        before_persist: Callable[[], None] | None = None,
    ) -> KnowledgeBaseProfileIndexVersion:
        profiles = self._approved_profiles(request.members)
        if self._embedding_provider is not None:
            kb_ids = tuple(profile.kb_id for profile in profiles)
            if len(kb_ids) != len(set(kb_ids)):
                raise ValueError("PROFILE_INDEX_DUPLICATE_KB")
        existing = self._store.get_profile_index_version(request.profile_index_version_id)
        if existing is not None:
            return self._resolve_existing(request, existing)
        completed_at = self._now()
        if completed_at.tzinfo is None or completed_at.utcoffset() is None:
            raise ValueError("profile index build clock must be timezone-aware")
        if completed_at < request.started_at:
            raise ValueError("profile index build clock cannot precede started_at")
        if request.retain_until < completed_at:
            raise ValueError("retain_until cannot precede profile index completion")
        if completed_at - request.started_at > _BUILD_DEADLINE:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_BUILD_DEADLINE_EXCEEDED",
                authorization=authorization,
                before_persist=before_persist,
            )

        try:
            semantic_records = self._semantic_records(request, profiles)
            publish_values: dict[str, object] = {
                "profile_index_version_id": request.profile_index_version_id,
                "embedding_fingerprint": request.embedding_fingerprint,
                "profiles": profiles,
            }
            if semantic_records is not None:
                publish_values["semantic_records"] = semantic_records
            artifact = self._publisher.publish(**publish_values)
        except EgressPolicyDenied:
            raise
        except Exception:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_BUILD_FAILED",
                authorization=authorization,
                before_persist=before_persist,
            )

        if artifact.embedded_member_count != len(profiles):
            return self._persist_failed(
                request,
                "PROFILE_INDEX_EMBEDDING_INCOMPLETE",
                authorization=authorization,
                before_persist=before_persist,
            )
        expected_members = tuple(
            ProfileIndexArtifactMember(
                kb_id=profile.kb_id,
                profile_version_id=profile.profile_version_id,
                profile_hash=profile.profile_hash,
            )
            for profile in profiles
        )
        if artifact.members != expected_members:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_MEMBER_BINDING_MISMATCH",
                authorization=authorization,
                before_persist=before_persist,
            )
        if artifact.embedding_fingerprint != request.embedding_fingerprint:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_MEMBER_BINDING_MISMATCH",
                authorization=authorization,
                before_persist=before_persist,
            )
        if not _is_sha256(artifact.artifact_hash):
            return self._persist_failed(
                request,
                "PROFILE_INDEX_ARTIFACT_INVALID",
                authorization=authorization,
                before_persist=before_persist,
            )
        if not isinstance(artifact.backend_ref, str) or not artifact.backend_ref.strip():
            return self._persist_failed(
                request,
                "PROFILE_INDEX_ARTIFACT_INVALID",
                authorization=authorization,
                before_persist=before_persist,
            )
        try:
            inspected = self._publisher.inspect(
                profile_index_version_id=request.profile_index_version_id
            )
        except Exception:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_ARTIFACT_DRIFT",
                authorization=authorization,
                before_persist=before_persist,
            )
        if inspected != artifact:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_ARTIFACT_DRIFT",
                authorization=authorization,
                before_persist=before_persist,
            )

        completed_at = self._now()
        if completed_at.tzinfo is None or completed_at.utcoffset() is None:
            raise ValueError("profile index build clock must be timezone-aware")
        if completed_at < request.started_at:
            raise ValueError("profile index build clock cannot precede started_at")
        if completed_at - request.started_at > _BUILD_DEADLINE:
            return self._persist_failed(
                request,
                "PROFILE_INDEX_BUILD_DEADLINE_EXCEEDED",
                authorization=authorization,
                before_persist=before_persist,
            )
        if request.retain_until < completed_at + timedelta(days=360):
            raise ValueError("retain_until must preserve profile index for at least 360 days")

        ready = KnowledgeBaseProfileIndexCandidate(
            profile_index_version_id=request.profile_index_version_id,
            status="ready",
            members=request.members,
            artifact_hash=artifact.artifact_hash,
            embedding_fingerprint=request.embedding_fingerprint,
            created_at=request.started_at,
            ready_at=completed_at,
            retain_until=request.retain_until,
        )
        if before_persist is not None:
            before_persist()
        return self._store.add_profile_index_version(ready, authorization=authorization)

    def _semantic_records(
        self,
        request: ProfileIndexBuildRequest,
        profiles: tuple[KnowledgeBaseProfileVersion, ...],
    ) -> tuple[ProfileIndexSemanticRecord, ...] | None:
        provider = self._embedding_provider
        if provider is None:
            return None
        if embedding_fingerprint(provider) != request.embedding_fingerprint:
            raise ValueError("PROFILE_INDEX_EMBEDDING_FINGERPRINT_MISMATCH")
        documents = tuple(build_profile_routing_document(profile) for profile in profiles)
        texts = [canonical_profile_text(document) for document in documents]
        embeddings = provider.embed_documents(texts)
        if len(embeddings) != len(documents):
            raise ValueError("PROFILE_INDEX_EMBEDDING_INCOMPLETE")
        vectors = tuple(_embedding_vector(value) for value in embeddings)
        dimensions = {len(vector) for vector in vectors}
        if len(dimensions) != 1:
            raise ValueError("PROFILE_INDEX_EMBEDDING_INVALID")
        return tuple(
            ProfileIndexSemanticRecord(document=document, embedding=embedding)
            for document, embedding in zip(documents, vectors, strict=True)
        )

    def _resolve_existing(
        self,
        request: ProfileIndexBuildRequest,
        existing: KnowledgeBaseProfileIndexVersion,
    ) -> KnowledgeBaseProfileIndexVersion:
        if (
            existing.members != request.members
            or existing.embedding_fingerprint != request.embedding_fingerprint
            or existing.created_at != request.started_at
            or existing.retain_until != request.retain_until
        ):
            raise ValueError("PROFILE_INDEX_VERSION_CONFLICT")
        if existing.status != "ready":
            return existing
        try:
            inspected = self._publisher.inspect(
                profile_index_version_id=request.profile_index_version_id
            )
        except Exception as exc:
            raise ValueError("PROFILE_INDEX_ARTIFACT_DRIFT") from exc
        if (
            inspected.artifact_hash != existing.artifact_hash
            or inspected.embedded_member_count != len(existing.members)
            or inspected.members
            != tuple(
                ProfileIndexArtifactMember(
                    kb_id=profile.kb_id,
                    profile_version_id=profile.profile_version_id,
                    profile_hash=profile.profile_hash,
                )
                for profile in self._approved_profiles(existing.members)
            )
            or inspected.embedding_fingerprint != existing.embedding_fingerprint
            or not isinstance(inspected.backend_ref, str)
            or not inspected.backend_ref.strip()
        ):
            raise ValueError("PROFILE_INDEX_ARTIFACT_DRIFT")
        return existing

    def _approved_profiles(
        self, members: tuple[ProfileIndexMember, ...]
    ) -> tuple[KnowledgeBaseProfileVersion, ...]:
        profiles: list[KnowledgeBaseProfileVersion] = []
        for member in members:
            profile = self._store.get_profile_version(member.kb_id, member.profile_version_id)
            if not isinstance(profile, KnowledgeBaseProfileVersion):
                raise ValueError("PROFILE_VERSION_NOT_APPROVED")
            if (
                profile.kb_id != member.kb_id
                or profile.profile_version_id != member.profile_version_id
                or not profile.approved_by.strip()
            ):
                raise ValueError("PROFILE_VERSION_NOT_APPROVED")
            profiles.append(profile)
        return tuple(profiles)

    def _persist_failed(
        self,
        request: ProfileIndexBuildRequest,
        failure_code: str,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        before_persist: Callable[[], None] | None,
    ) -> KnowledgeBaseProfileIndexVersion:
        failed = KnowledgeBaseProfileIndexCandidate(
            profile_index_version_id=request.profile_index_version_id,
            status="failed",
            members=request.members,
            artifact_hash=None,
            embedding_fingerprint=request.embedding_fingerprint,
            created_at=request.started_at,
            ready_at=None,
            retain_until=request.retain_until,
            failure_code=failure_code,
        )
        if before_persist is not None:
            before_persist()
        return self._store.add_profile_index_version(failed, authorization=authorization)


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and value == value.lower()
        and all(character in "0123456789abcdef" for character in value)
    )


def _embedding_vector(value: object) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 8192:
        raise ValueError("PROFILE_INDEX_EMBEDDING_INVALID")
    vector: list[float] = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise ValueError("PROFILE_INDEX_EMBEDDING_INVALID")
        number = float(component)
        if not math.isfinite(number):
            raise ValueError("PROFILE_INDEX_EMBEDDING_INVALID")
        vector.append(number)
    return tuple(vector)
