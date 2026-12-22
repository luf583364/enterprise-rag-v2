"""Immutable profile, release, and activation contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.knowledge_base.documents import (
    KnowledgeBaseContentVersion,
    KnowledgeBaseId,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

KNOWLEDGE_BASE_RELEASE_SCHEMA_VERSION = "knowledge-base-release.v1"
ReleaseSwitchAction = Literal["activate", "rollback"]
ReleaseCredentialKind = Literal["auth_session", "legacy_api_key"]
ProfileIndexBuildAction = Literal["build_profile_index"]
KnowledgeBaseWorkflowAction = Literal[
    "create_profile_draft",
    "publish_profile_version",
    "build_candidate_indexes",
    "build_release",
]
ProfileTerm = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128),
]


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value


def _sorted_unique(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    if values != tuple(sorted(set(values))):
        raise ValueError(f"{label} must be sorted and unique")
    return values


class KnowledgeBaseReleaseAuthorizationBinding(ContractModel):
    """Server-minted, action-bound proof consumed only by the atomic CAS boundary."""

    schema_version: Literal["knowledge-base-release-authorization-binding.v1"] = (
        "knowledge-base-release-authorization-binding.v1"
    )
    actor_id: ContractId
    action: ReleaseSwitchAction
    credential_kind: ReleaseCredentialKind
    auth_session_id: ContractId | None = None

    @model_validator(mode="after")
    def _credential_shape_is_exact(self) -> "KnowledgeBaseReleaseAuthorizationBinding":
        if (self.credential_kind == "auth_session") != (self.auth_session_id is not None):
            raise ValueError("authorization binding credential shape is invalid")
        return self


class KnowledgeBaseProfileIndexAuthorizationBinding(ContractModel):
    """Server-minted session binding revalidated by the atomic profile-index write."""

    schema_version: Literal["knowledge-base-profile-index-authorization-binding.v1"] = (
        "knowledge-base-profile-index-authorization-binding.v1"
    )
    actor_id: ContractId
    action: ProfileIndexBuildAction
    credential_kind: ReleaseCredentialKind
    auth_session_id: ContractId | None = None

    @model_validator(mode="after")
    def _credential_shape_is_exact(self) -> "KnowledgeBaseProfileIndexAuthorizationBinding":
        if (self.credential_kind == "auth_session") != (self.auth_session_id is not None):
            raise ValueError("authorization binding credential shape is invalid")
        return self


class KnowledgeBaseWorkflowAuthorizationBinding(ContractModel):
    """Server-minted proof revalidated at one KB-scoped atomic write boundary."""

    schema_version: Literal["knowledge-base-workflow-authorization-binding.v1"] = (
        "knowledge-base-workflow-authorization-binding.v1"
    )
    actor_id: ContractId
    kb_id: KnowledgeBaseId
    action: KnowledgeBaseWorkflowAction
    credential_kind: ReleaseCredentialKind
    auth_session_id: ContractId | None = None

    @model_validator(mode="after")
    def _credential_shape_is_exact(self) -> "KnowledgeBaseWorkflowAuthorizationBinding":
        if (self.credential_kind == "auth_session") != (self.auth_session_id is not None):
            raise ValueError("authorization binding credential shape is invalid")
        return self


class KnowledgeBaseWorkflowExpectedState(ContractModel):
    """Caller-observed KB head that must still match while the write lock is held."""

    active_release_id: ContractId | None = None
    row_version: int = Field(ge=0)


class KnowledgeBaseProfileDraftCandidate(ContractModel):
    """Semantic draft input; identity, actor, and time are assigned by the store."""

    name: NonEmptyStr = Field(max_length=256)
    description: NonEmptyStr = Field(max_length=4_000)
    routing_terms: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _set_fields_are_sorted_unique(cls, value: tuple[str, ...], info: object) -> tuple[str, ...]:
        return _sorted_unique(value, getattr(info, "field_name", "profile field"))


class KnowledgeBaseProfileVersionPublication(ContractModel):
    """Exact human confirmation of one persisted draft."""

    profile_draft_id: ContractId
    expected_profile_draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    human_confirmed: Literal[True]


class KnowledgeBaseProfileDraft(ContractModel):
    """Unapproved suggestion; deliberately has no approval fields."""

    schema_version: Literal["knowledge-base-profile-draft.v1"] = "knowledge-base-profile-draft.v1"
    profile_draft_id: ContractId
    kb_id: KnowledgeBaseId
    name: NonEmptyStr = Field(max_length=256)
    description: NonEmptyStr = Field(max_length=4_000)
    routing_terms: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime
    created_by: NonEmptyStr = Field(max_length=256)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _set_fields_are_sorted_unique(cls, value: tuple[str, ...], info: object) -> tuple[str, ...]:
        return _sorted_unique(value, getattr(info, "field_name", "profile field"))

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        return _aware(value, "created_at")

    @property
    def draft_hash(self) -> str:
        return canonical_sha256(self)


class KnowledgeBaseProfileVersion(ContractModel):
    schema_version: Literal["knowledge-base-profile-version.v1"] = (
        "knowledge-base-profile-version.v1"
    )
    profile_version_id: ContractId
    kb_id: KnowledgeBaseId
    version: int = Field(ge=1)
    name: NonEmptyStr = Field(max_length=256)
    description: NonEmptyStr = Field(max_length=4_000)
    routing_terms: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[ProfileTerm, ...] = Field(default_factory=tuple, max_length=32)
    approved_by: NonEmptyStr = Field(max_length=256)
    approved_at: datetime
    retain_until: datetime

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _set_fields_are_sorted_unique(cls, value: tuple[str, ...], info: object) -> tuple[str, ...]:
        return _sorted_unique(value, getattr(info, "field_name", "profile field"))

    @field_validator("approved_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _retention_is_ordered(self) -> "KnowledgeBaseProfileVersion":
        if self.retain_until < self.approved_at:
            raise ValueError("retain_until cannot precede approved_at")
        return self

    @property
    def profile_hash(self) -> str:
        return canonical_sha256(self)


class ProfileIndexMember(ContractModel):
    kb_id: KnowledgeBaseId
    profile_version_id: ContractId


class ProfileIndexUpdatePrecondition(ContractModel):
    """Compare with the active release only. Never select content from the request."""

    expected_active_release_id: ContractId
    expected_row_version: int = Field(ge=0)
    expected_content_version_id: ContractId
    expected_content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ProfileIndexFirstReleaseSource(ContractModel):
    """Server-owned source closure for the publish workflow's first ProfileIndex.

    This is not a client request field. A first release has no active Release
    from which an embedding source can be resolved, so the workflow passes its
    already checked immutable candidate and optimistic head explicitly.
    """

    schema_version: Literal["profile-index-first-release-source.v1"] = (
        "profile-index-first-release-source.v1"
    )
    kb_id: KnowledgeBaseId
    profile_version_id: ContractId
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_row_version: int = Field(ge=0)


class KnowledgeBaseProfileIndexCandidate(ContractModel):
    """Unnumbered terminal candidate; the store assigns the global version atomically."""

    schema_version: Literal["knowledge-base-profile-index-candidate.v1"] = (
        "knowledge-base-profile-index-candidate.v1"
    )
    profile_index_version_id: ContractId
    status: Literal["ready", "failed"]
    members: tuple[ProfileIndexMember, ...] = Field(min_length=1, max_length=10_000)
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    embedding_fingerprint: NonEmptyStr = Field(max_length=256)
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("members")
    @classmethod
    def _members_are_sorted_unique(
        cls, value: tuple[ProfileIndexMember, ...]
    ) -> tuple[ProfileIndexMember, ...]:
        keys = tuple((item.kb_id, item.profile_version_id) for item in value)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("profile index members must be sorted and unique by kb/profile")
        return value

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseProfileIndexCandidate":
        if self.status == "ready":
            if self.ready_at is None or self.artifact_hash is None:
                raise ValueError("ready profile index requires ready_at and artifact_hash")
            if self.failure_code is not None:
                raise ValueError("ready profile index cannot carry failure_code")
        else:
            if self.failure_code is None:
                raise ValueError("failed profile index requires failure_code")
            if self.ready_at is not None:
                raise ValueError("failed profile index cannot carry ready_at")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the profile index baseline")
        return self


class KnowledgeBaseProfileIndexVersion(ContractModel):
    """Version of the shared cross-KB profile index."""

    schema_version: Literal["knowledge-base-profile-index-version.v1"] = (
        "knowledge-base-profile-index-version.v1"
    )
    profile_index_version_id: ContractId
    version: int = Field(ge=1)
    status: Literal["building", "ready", "failed"]
    members: tuple[ProfileIndexMember, ...] = Field(min_length=1, max_length=10_000)
    artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    embedding_fingerprint: NonEmptyStr = Field(max_length=256)
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("members")
    @classmethod
    def _members_are_sorted_unique(
        cls, value: tuple[ProfileIndexMember, ...]
    ) -> tuple[ProfileIndexMember, ...]:
        keys = tuple((item.kb_id, item.profile_version_id) for item in value)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("profile index members must be sorted and unique by kb/profile")
        return value

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseProfileIndexVersion":
        if self.status == "ready":
            if self.ready_at is None or self.artifact_hash is None:
                raise ValueError("ready profile index requires ready_at and artifact_hash")
            if self.failure_code is not None:
                raise ValueError("ready profile index cannot carry failure_code")
        elif self.status == "failed":
            if self.failure_code is None:
                raise ValueError("failed profile index requires failure_code")
            if self.ready_at is not None:
                raise ValueError("failed profile index cannot carry ready_at")
        elif self.ready_at is not None or self.failure_code is not None:
            raise ValueError("building profile index cannot be ready or failed")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the profile index baseline")
        return self

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)


class KnowledgeBaseCandidateIndexPairCandidate(ContractModel):
    """Unnumbered terminal index pair; the store allocates one per-KB version."""

    document_index_version_id: ContractId
    table_fact_index_version_id: ContractId
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    status: Literal["ready", "failed"]
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    embedding_fingerprint: NonEmptyStr = Field(max_length=256)
    chunk_count: int = Field(ge=0)
    table_fact_artifact_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    fact_count: int = Field(ge=0)
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _pair_is_terminal(self) -> "KnowledgeBaseCandidateIndexPairCandidate":
        if self.status == "ready":
            if (
                self.ready_at is None
                or self.document_artifact_hash is None
                or self.table_fact_artifact_hash is None
            ):
                raise ValueError("ready candidate index pair requires terminal artifacts")
            if self.failure_code is not None:
                raise ValueError("ready candidate index pair cannot carry failure_code")
        else:
            if self.failure_code is None:
                raise ValueError("failed candidate index pair requires failure_code")
            if (
                self.ready_at is not None
                or self.document_artifact_hash is not None
                or self.table_fact_artifact_hash is not None
            ):
                raise ValueError("failed candidate index pair cannot carry ready artifacts")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the candidate index baseline")
        return self


class KnowledgeBaseReleaseCandidate(ContractModel):
    """Unnumbered terminal Release; the store owns the per-KB release number."""

    release_id: ContractId
    kb_id: KnowledgeBaseId
    status: Literal["ready", "failed"]
    content_version_id: ContractId
    document_index_version_id: ContractId
    table_fact_index_version_id: ContractId
    profile_version_id: ContractId
    profile_index_version_id: ContractId
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseReleaseCandidate":
        if self.status == "ready":
            if self.ready_at is None or self.failure_code is not None:
                raise ValueError("ready release candidate requires ready_at only")
        elif self.failure_code is None or self.ready_at is not None:
            raise ValueError("failed release candidate requires failure_code only")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the release candidate baseline")
        return self

    def numbered(self, release_number: int) -> "KnowledgeBaseRelease":
        return KnowledgeBaseRelease(
            release_id=self.release_id,
            kb_id=self.kb_id,
            release_number=release_number,
            status=self.status,
            content_version_id=self.content_version_id,
            document_index_version_id=self.document_index_version_id,
            table_fact_index_version_id=self.table_fact_index_version_id,
            profile_version_id=self.profile_version_id,
            profile_index_version_id=self.profile_index_version_id,
            created_at=self.created_at,
            ready_at=self.ready_at,
            retain_until=self.retain_until,
            failure_code=self.failure_code,
        )


class KnowledgeBaseRelease(ContractModel):
    """Immutable release manifest; activation is not a property of this object."""

    schema_version: Literal[KNOWLEDGE_BASE_RELEASE_SCHEMA_VERSION] = (
        KNOWLEDGE_BASE_RELEASE_SCHEMA_VERSION
    )
    release_id: ContractId
    kb_id: KnowledgeBaseId
    release_number: int = Field(ge=1)
    status: Literal["building", "ready", "failed"]
    content_version_id: ContractId
    document_index_version_id: ContractId
    table_fact_index_version_id: ContractId
    profile_version_id: ContractId
    profile_index_version_id: ContractId
    created_at: datetime
    ready_at: datetime | None = None
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "ready_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _state_is_complete(self) -> "KnowledgeBaseRelease":
        if self.status == "ready":
            if self.ready_at is None:
                raise ValueError("ready release requires ready_at")
            if self.failure_code is not None:
                raise ValueError("ready release cannot carry failure_code")
        elif self.status == "failed":
            if self.failure_code is None:
                raise ValueError("failed release requires failure_code")
            if self.ready_at is not None:
                raise ValueError("failed release cannot carry ready_at")
        elif self.ready_at is not None or self.failure_code is not None:
            raise ValueError("building release cannot be ready or failed")
        baseline = self.ready_at or self.created_at
        if self.retain_until < baseline:
            raise ValueError("retain_until cannot precede the release baseline")
        return self

    @property
    def manifest_hash(self) -> str:
        return canonical_sha256(
            {
                "schema_version": self.schema_version,
                "release_id": self.release_id,
                "kb_id": self.kb_id,
                "release_number": self.release_number,
                "content_version_id": self.content_version_id,
                "document_index_version_id": self.document_index_version_id,
                "table_fact_index_version_id": self.table_fact_index_version_id,
                "profile_version_id": self.profile_version_id,
                "profile_index_version_id": self.profile_index_version_id,
            }
        )


class KnowledgeBaseActivationEvent(ContractModel):
    schema_version: Literal["knowledge-base-activation-event.v1"] = (
        "knowledge-base-activation-event.v1"
    )
    activation_event_id: ContractId
    kb_id: KnowledgeBaseId
    action: Literal["activate", "rollback"]
    previous_release_id: ContractId | None
    release_id: ContractId
    expected_row_version: int = Field(ge=0)
    resulting_row_version: int = Field(ge=1)
    actor_id: ContractId
    reason: NonEmptyStr = Field(max_length=512)
    occurred_at: datetime
    retain_until: datetime

    @field_validator("occurred_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        return _aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _cas_and_rollback_are_valid(self) -> "KnowledgeBaseActivationEvent":
        if self.resulting_row_version != self.expected_row_version + 1:
            raise ValueError("activation must advance row_version by exactly one")
        if self.action == "rollback" and self.previous_release_id is None:
            raise ValueError("rollback requires previous_release_id")
        if self.previous_release_id == self.release_id:
            raise ValueError("activation must change the active release")
        if self.retain_until < self.occurred_at:
            raise ValueError("retain_until cannot precede occurred_at")
        return self


def validate_release_bindings(
    *,
    release: KnowledgeBaseRelease,
    content_version: KnowledgeBaseContentVersion,
    document_index_version: KnowledgeBaseDocumentIndexVersion,
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion,
    profile_version: KnowledgeBaseProfileVersion,
    profile_index_version: KnowledgeBaseProfileIndexVersion,
) -> None:
    """Validate one candidate without touching stores or provider state."""

    validate_release_reference_bindings(
        release=release,
        content_version=content_version,
        document_index_version=document_index_version,
        table_fact_index_version=table_fact_index_version,
        profile_version=profile_version,
        profile_index_version=profile_index_version,
    )
    if release.status != "ready" or content_version.status != "ready":
        raise ValueError("release and content version must be ready")
    if (
        document_index_version.status != "ready"
        or table_fact_index_version.status != "ready"
        or profile_index_version.status != "ready"
    ):
        raise ValueError("document, table-fact, and profile indexes must be ready")


def validate_release_reference_bindings(
    *,
    release: KnowledgeBaseRelease,
    content_version: KnowledgeBaseContentVersion,
    document_index_version: KnowledgeBaseDocumentIndexVersion,
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion,
    profile_version: KnowledgeBaseProfileVersion,
    profile_index_version: KnowledgeBaseProfileIndexVersion,
) -> None:
    """Validate immutable lineage identities independently of build status."""

    if (
        len(
            {
                release.kb_id,
                content_version.kb_id,
                document_index_version.kb_id,
                table_fact_index_version.kb_id,
                profile_version.kb_id,
            }
        )
        != 1
    ):
        raise ValueError("release bindings must use the same kb_id")
    if release.content_version_id != content_version.content_version_id:
        raise ValueError("release content_version_id does not match")
    if release.document_index_version_id != document_index_version.document_index_version_id:
        raise ValueError("release document_index_version_id does not match")
    if document_index_version.content_version_id != content_version.content_version_id:
        raise ValueError("document index must bind the release content version")
    if document_index_version.content_manifest_hash != content_version.manifest_hash:
        raise ValueError("document index content manifest hash does not match")
    if release.table_fact_index_version_id != table_fact_index_version.table_fact_index_version_id:
        raise ValueError("release table_fact_index_version_id does not match")
    if table_fact_index_version.content_version_id != content_version.content_version_id:
        raise ValueError("table-fact index must bind the release content version")
    if table_fact_index_version.content_manifest_hash != content_version.manifest_hash:
        raise ValueError("table-fact index content manifest hash does not match")
    if release.profile_version_id != profile_version.profile_version_id:
        raise ValueError("release profile_version_id does not match")
    if release.profile_index_version_id != profile_index_version.profile_index_version_id:
        raise ValueError("release profile_index_version_id does not match")
    expected_profile_member = ProfileIndexMember(
        kb_id=release.kb_id,
        profile_version_id=profile_version.profile_version_id,
    )
    if expected_profile_member not in profile_index_version.members:
        raise ValueError("shared profile index does not contain the release kb/profile member")
