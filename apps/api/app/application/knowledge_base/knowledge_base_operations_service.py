"""Authenticated Batch 7 operations for ChangeJobs and immutable Releases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.knowledge_base_release_service import (
    KnowledgeBaseReleaseActivationRequest,
)
from app.application.ingestion.index_rebuild_service import (
    CandidateIndexBuildError,
    KnowledgeBaseCandidateIndexArtifactReader,
    KnowledgeBaseCandidateIndexBuildResult,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    ProfileIndexBuildRequest,
)
from app.application.knowledge_base.knowledge_base_profile_suggester import (
    KnowledgeBaseProfileSuggestion,
    VectorStoreProfileEvidenceReader,
    suggest_document_topics,
)
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseDocumentModelTaskV1,
    KnowledgeBaseDocumentSourceBindingV1,
)
from app.domain.generation.generator import Generator
from app.domain.knowledge_base.change_jobs import (
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeJobLease,
)
from app.domain.knowledge_base.baseline import (
    BaselineImportPlanV1,
    KnowledgeBaseBaselineError,
)
from app.domain.knowledge_base.business_date_review import (
    DocumentBusinessDateReviewV1,
    DocumentTopicReviewV1,
    ReleaseBusinessDateReviewV1,
    ReleaseDocumentReviewV2,
    ReleaseDocumentReviewV3,
    ReleaseDocumentReviewV4,
    DocumentTitleAliasV1,
    ReviewedDocumentTitleV1,
    ValidityTerm,
)
from app.domain.knowledge_base.documents import (
    DocumentRevision,
    KnowledgeBaseContentVersion,
    is_live_document_revision_binding,
)
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.knowledge_base.errors import KnowledgeBaseActivationAuthorizationDenied
from app.domain.knowledge_base.index_registry import KnowledgeBaseDocumentIndexVersion
from app.domain.identity.models import StoredSession, StoredUser, UserStatus
from app.domain.knowledge_base.ports import (
    KnowledgeBaseChangeJobStore,
    KnowledgeBaseReleaseStore,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
    ProfileIndexMember,
    ProfileIndexFirstReleaseSource,
    ProfileIndexUpdatePrecondition,
    ReleaseCredentialKind,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class CreateKnowledgeBaseProfileDraftRequest(ContractModel):
    schema_version: Literal["create-knowledge-base-profile-draft.v1"] = (
        "create-knowledge-base-profile-draft.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4_000)
    routing_terms: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))) or any(not item.strip() for item in value):
            raise ValueError("profile fields must be non-empty, sorted, and unique")
        return value


class KnowledgeBaseProfileVersionPublishRequest(ContractModel):
    schema_version: Literal["knowledge-base-profile-version-publish.v1"] = (
        "knowledge-base-profile-version-publish.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    profile_draft_id: ContractId
    expected_profile_draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmation: Literal["human_approved"]
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)


class KnowledgeBaseCandidateIndexBuildOperationRequest(ContractModel):
    schema_version: Literal["knowledge-base-candidate-index-build-operation.v1"] = (
        "knowledge-base-candidate-index-build-operation.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    content_version_id: ContractId
    expected_content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_access_snapshot_id: ContractId
    network_mode: Literal["intranet", "connected"]
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)


class KnowledgeBaseReleaseBuildOperationRequest(ContractModel):
    schema_version: Literal["knowledge-base-release-build-operation.v1"] = (
        "knowledge-base-release-build-operation.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    content_version_id: ContractId
    document_index_version_id: ContractId
    table_fact_index_version_id: ContractId
    profile_version_id: ContractId
    profile_index_version_id: ContractId
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)


class KnowledgeBaseReleaseValidationResult(ContractModel):
    schema_version: Literal["knowledge-base-release-validation-result.v1"] = (
        "knowledge-base-release-validation-result.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    release_id: ContractId
    status: Literal["valid", "invalid"]
    reason_code: Literal["KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED"] | None = None


class KnowledgeBaseProfileIndexBuildOperationRequest(ContractModel):
    """Untrusted input: callers may select approved members and nothing global."""

    schema_version: Literal["knowledge-base-profile-index-build-operation.v2"] = (
        "knowledge-base-profile-index-build-operation.v2"
    )
    members: tuple[ProfileIndexMember, ...] = Field(min_length=1, max_length=10_000)
    model_access_snapshot_id: ContractId
    network_mode: Literal["intranet", "connected"]
    profile_update: ProfileIndexUpdatePrecondition | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def _single_profile_update(self) -> KnowledgeBaseProfileIndexBuildOperationRequest:
        if self.profile_update is not None and len(self.members) != 1:
            raise ValueError("profile update requires exactly one member")
        return self

    @field_validator("members")
    @classmethod
    def _members_are_sorted_unique(
        cls, value: tuple[ProfileIndexMember, ...]
    ) -> tuple[ProfileIndexMember, ...]:
        keys = tuple((item.kb_id, item.profile_version_id) for item in value)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("members must be sorted and unique")
        return value


class KnowledgeBaseFirstReleaseProfile(ContractModel):
    """Human-confirmed semantic profile used only for a KB's first Release."""

    schema_version: Literal["knowledge-base-first-release-profile.v1"] = (
        "knowledge-base-first-release-profile.v1"
    )
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4_000)
    routing_terms: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    human_confirmed: Literal[True]

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))) or any(not item.strip() for item in value):
            raise ValueError("profile fields must be non-empty, sorted, and unique")
        return value


class PublishDocumentBusinessDateV1(ContractModel):
    document_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    effective_date: date
    validity_term: ValidityTerm | None = None


class PublishDocumentTopicsV1(ContractModel):
    document_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    topics: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)

    @field_validator("topics")
    @classmethod
    def _topics_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))) or any(
            len(item) > 128 or item != item.strip() for item in value
        ):
            raise ValueError("reviewed topics must be sorted, unique, and bounded")
        return value


class KnowledgeBasePublishOperationRequest(ContractModel):
    schema_version: Literal["knowledge-base-publish-operation.v1"] = (
        "knowledge-base-publish-operation.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)
    expected_content_version_id: ContractId
    expected_content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_access_snapshot_id: ContractId
    network_mode: Literal["intranet", "connected"]
    reason: str = Field(min_length=1, max_length=512)
    first_release_profile: KnowledgeBaseFirstReleaseProfile | None = None
    business_dates: tuple[PublishDocumentBusinessDateV1, ...] = ()
    document_title: DocumentTitleAliasV1 | None = None
    document_topics: tuple[PublishDocumentTopicsV1, ...] = ()

    @field_validator("business_dates", "document_topics")
    @classmethod
    def _review_entries_unique(cls, value):
        ids = tuple(item.document_id for item in value)
        if ids != tuple(sorted(set(ids))):
            raise ValueError("publication review entries must be sorted and unique by document_id")
        return value


class CandidateTopicReviewRequest(ContractModel):
    content_scope: Literal["parsed_full_text"]
    document_id: ContractId
    revision_id: ContractId
    confirmation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class CandidateTopicDisclosure(ContractModel):
    document_id: ContractId
    revision_id: ContractId
    model: str
    recipient: str
    full_text: str
    confirmation_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class KnowledgeBaseDocumentTopicSuggestions(ContractModel):
    content_version_id: ContractId
    content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_topics: tuple[PublishDocumentTopicsV1, ...] = Field(max_length=20)
    unapproved_document_ids: tuple[ContractId, ...] = Field(default=(), max_length=20)
    disclosure: CandidateTopicDisclosure | None = None
    next_offset: int | None = Field(default=None, ge=1, le=1_000)


class KnowledgeBasePublishReadiness(ContractModel):
    schema_version: Literal["knowledge-base-publish-readiness.v1"] = (
        "knowledge-base-publish-readiness.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    status: Literal["no_content", "profile_required", "ready", "up_to_date"]
    expected_active_release_id: ContractId | None
    expected_row_version: int = Field(ge=0)
    candidate_content_version_id: ContractId | None
    candidate_content_manifest_hash: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    candidate_document_count: int = Field(ge=0, le=1_000)
    active_document_count: int = Field(ge=0, le=1_000)
    profile_required: bool
    business_date_review_enabled: bool = False
    document_topic_review_enabled: bool = False
    document_topic_suggestion_enabled: bool = False
    document_topic_confirmation_enabled: bool = False


class KnowledgeBaseDocumentCatalogItem(ContractModel):
    schema_version: Literal["knowledge-base-document-catalog-item.v1"] = (
        "knowledge-base-document-catalog-item.v1"
    )
    document_id: ContractId
    revision_id: ContractId
    revision_number: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=512)
    media_type: str = Field(min_length=1, max_length=255)
    byte_size: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    enabled: bool
    status: Literal["active", "pending_activation"]
    chunk_count: int | None = Field(default=None, ge=0)
    created_at: datetime
    reviewed_effective_date: date | None = None
    reviewed_validity_term: ValidityTerm | None = None


class KnowledgeBaseDocumentCatalog(ContractModel):
    schema_version: Literal["knowledge-base-document-catalog.v1"] = (
        "knowledge-base-document-catalog.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    content_version_id: ContractId | None
    active_release_id: ContractId | None
    document_count: int = Field(ge=0, le=1_000)
    chunk_count: int | None = Field(default=None, ge=0)
    documents: tuple[KnowledgeBaseDocumentCatalogItem, ...]
    duplicate_content_groups: tuple[Annotated[tuple[ContractId, ...], Field(min_length=2)], ...] = (
        Field(
            default=(),
            max_length=500,
        )
    )


class KnowledgeBasePublishResult(ContractModel):
    schema_version: Literal["knowledge-base-publish-result.v1"] = "knowledge-base-publish-result.v1"
    kb_id: str = Field(min_length=1, max_length=64)
    document_count: int = Field(ge=1, le=1_000)
    profile_version_id: ContractId
    profile_index_version_id: ContractId
    candidate_indexes: KnowledgeBaseCandidateIndexBuildResult
    release: KnowledgeBaseRelease
    activation_event: KnowledgeBaseActivationEvent


class KnowledgeBaseLegacyImportPreview(ContractModel):
    """Safe preview for the temporary legacy-file migration entrypoint."""

    schema_version: Literal["knowledge-base-legacy-import-preview.v1"] = (
        "knowledge-base-legacy-import-preview.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    status: Literal["ready", "not_found", "already_imported", "blocked"]
    document_count: int = Field(ge=0, le=1_000)
    total_bytes: int = Field(ge=0)
    plan_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class KnowledgeBaseLegacyImportResult(ContractModel):
    schema_version: Literal["knowledge-base-legacy-import-result.v1"] = (
        "knowledge-base-legacy-import-result.v1"
    )
    kb_id: str = Field(min_length=1, max_length=64)
    content_version_id: ContractId
    document_count: int = Field(ge=1, le=1_000)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: Literal["ready"] = "ready"


class KnowledgeBaseOperationsAuthorizer(Protocol):
    def assert_can_operate(
        self,
        *,
        authorization: AuthorizationContext,
        kb_id: str | None,
        required_capability: str,
    ) -> None: ...


class KnowledgeBaseRegistryReader(Protocol):
    def get(self, kb_id: str) -> KnowledgeBase | None: ...


class CurrentIdentityReader(Protocol):
    def get_user(self, user_id: str) -> StoredUser | None: ...

    def get_session(self, session_id: str) -> StoredSession | None: ...


class RegistryKnowledgeBaseOperationsAuthorizer:
    """Require a formal capability and, for scoped writes, management scope."""

    def __init__(self, registry: KnowledgeBaseRegistryReader) -> None:
        self._registry = registry

    def assert_can_operate(
        self,
        *,
        authorization: AuthorizationContext,
        kb_id: str | None,
        required_capability: str,
    ) -> None:
        if authorization.user_status is not UserStatus.ACTIVE or not authorization.has_capability(
            required_capability
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
        if kb_id is None or authorization.has_capability("system.platform.manage"):
            return
        try:
            candidate = self._registry.get(kb_id)
            if not isinstance(candidate, KnowledgeBase) or candidate.kb_id != kb_id:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
            if (
                candidate.owner_actor_id is None
                or candidate.owner_actor_id != authorization.actor_id
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc


class RegistryIdentityKnowledgeBaseReleaseAuthorizer:
    """Re-open current identity and KB ownership before each pointer change."""

    def __init__(
        self,
        *,
        registry: KnowledgeBaseRegistryReader,
        identities: CurrentIdentityReader,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._registry = registry
        self._identities = identities
        self._clock = clock

    def assert_can_switch(
        self,
        *,
        kb_id: str,
        actor_id: str,
        action: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseReleaseAuthorizationBinding:
        if action not in {"activate", "rollback"}:
            raise KnowledgeBaseActivationAuthorizationDenied()
        try:
            self._current_session_user(
                actor_id=actor_id,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
            knowledge_base = self._registry.get(kb_id)
            if (
                not self._has_capability(actor_id, "knowledge.release.activate")
                or not isinstance(knowledge_base, KnowledgeBase)
                or knowledge_base.kb_id != kb_id
                or (
                    not self._has_capability(actor_id, "system.platform.manage")
                    and knowledge_base.owner_actor_id != actor_id
                )
            ):
                raise KnowledgeBaseActivationAuthorizationDenied()
            return KnowledgeBaseReleaseAuthorizationBinding(
                actor_id=actor_id,
                action=action,
                credential_kind="auth_session",
                auth_session_id=auth_session_id,
            )
        except KnowledgeBaseActivationAuthorizationDenied:
            raise
        except Exception as exc:
            raise KnowledgeBaseActivationAuthorizationDenied() from exc

    def assert_can_build_profile_index(
        self,
        *,
        actor_id: str,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        action: object,
    ) -> KnowledgeBaseProfileIndexAuthorizationBinding:
        if action != "build_profile_index":
            raise KnowledgeBaseActivationAuthorizationDenied()
        try:
            self._current_session_user(
                actor_id=actor_id,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
            if not self._has_capability(actor_id, "knowledge.release.manage"):
                raise KnowledgeBaseActivationAuthorizationDenied()
            return KnowledgeBaseProfileIndexAuthorizationBinding(
                actor_id=actor_id,
                action="build_profile_index",
                credential_kind="auth_session",
                auth_session_id=auth_session_id,
            )
        except KnowledgeBaseActivationAuthorizationDenied:
            raise
        except Exception as exc:
            raise KnowledgeBaseActivationAuthorizationDenied() from exc

    def authorize_workflow(
        self,
        *,
        actor_id: str,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        kb_id: str,
        action: object,
        expected_active_release_id: str | None,
        expected_row_version: int | None,
    ) -> KnowledgeBaseWorkflowAuthorizationBinding:
        if action not in {
            "create_profile_draft",
            "publish_profile_version",
            "build_candidate_indexes",
            "build_release",
        }:
            raise KnowledgeBaseActivationAuthorizationDenied()
        if expected_row_version is None:
            raise KnowledgeBaseActivationAuthorizationDenied()
        try:
            self._current_session_user(
                actor_id=actor_id,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
            knowledge_base = self._registry.get(kb_id)
            if (
                not isinstance(knowledge_base, KnowledgeBase)
                or knowledge_base.kb_id != kb_id
                or knowledge_base.emergency_disabled
                or knowledge_base.active_release_id != expected_active_release_id
                or knowledge_base.row_version != expected_row_version
                or not self._has_capability(actor_id, "knowledge.release.manage")
                or (
                    not self._has_capability(actor_id, "system.platform.manage")
                    and knowledge_base.owner_actor_id != actor_id
                )
            ):
                raise KnowledgeBaseActivationAuthorizationDenied()
            return KnowledgeBaseWorkflowAuthorizationBinding(
                actor_id=actor_id,
                kb_id=kb_id,
                action=action,
                credential_kind="auth_session",
                auth_session_id=auth_session_id,
            )
        except KnowledgeBaseActivationAuthorizationDenied:
            raise
        except Exception as exc:
            raise KnowledgeBaseActivationAuthorizationDenied() from exc

    def _current_session_user(
        self,
        *,
        actor_id: str,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> StoredUser:
        if credential_kind != "auth_session" or auth_session_id is None:
            raise KnowledgeBaseActivationAuthorizationDenied()
        user = self._identities.get_user(actor_id)
        auth_session = self._identities.get_session(auth_session_id)
        now = _aware(self._clock())
        if not isinstance(user, StoredUser) or user.user_id != actor_id or not user.is_active:
            raise KnowledgeBaseActivationAuthorizationDenied()
        if (
            not isinstance(auth_session, StoredSession)
            or auth_session.session_id != auth_session_id
            or auth_session.user_id != actor_id
            or auth_session.revoked_at is not None
            or auth_session.expires_at <= now
        ):
            raise KnowledgeBaseActivationAuthorizationDenied()
        return user

    def _has_capability(self, actor_id: str, capability_key: str) -> bool:
        roles = getattr(self._identities, "roles", None)
        resolve = getattr(roles, "resolve_user_authorization", None)
        if not callable(resolve):
            return False
        resolved = resolve(actor_id)
        return capability_key in getattr(resolved, "capability_keys", frozenset())


class ReleaseValidator(Protocol):
    def validate(self, release: KnowledgeBaseRelease) -> object: ...


class ReleaseSwitchService(Protocol):
    def activate(
        self, request: KnowledgeBaseReleaseActivationRequest
    ) -> KnowledgeBaseActivationEvent: ...

    def rollback(
        self, request: KnowledgeBaseReleaseActivationRequest
    ) -> KnowledgeBaseActivationEvent: ...


class ProfileIndexCandidateBuilder(Protocol):
    def build(
        self,
        request: ProfileIndexBuildRequest,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        before_persist: Callable[[], None] | None = None,
    ) -> KnowledgeBaseProfileIndexVersion: ...


class ProfileIndexBuildRuntime(Protocol):
    builder: ProfileIndexCandidateBuilder
    embedding_fingerprint: str
    revalidate: Callable[[], None]


class ProfileIndexCandidateBuilderFactory(Protocol):
    def create(
        self,
        *,
        model_access_snapshot_id: str,
        network_mode: Literal["intranet", "connected"],
        members: tuple[ProfileIndexMember, ...],
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        first_release_source: ProfileIndexFirstReleaseSource | None = None,
        profile_update: ProfileIndexUpdatePrecondition | None = None,
    ) -> ProfileIndexBuildRuntime: ...


class ProfileIndexBuildAuthorizer(Protocol):
    def assert_can_build_profile_index(
        self,
        *,
        actor_id: str,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        action: object,
    ) -> KnowledgeBaseProfileIndexAuthorizationBinding: ...


class KnowledgeBaseWorkflowAuthorizer(Protocol):
    def authorize_workflow(
        self,
        *,
        actor_id: str,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        kb_id: str,
        action: object,
        expected_active_release_id: str | None,
        expected_row_version: int | None,
    ) -> object: ...


class KnowledgeBaseProfileWorkflow(Protocol):
    def create_profile_draft(
        self,
        kb_id: str,
        *,
        name: str,
        description: str,
        routing_terms: tuple[str, ...],
        business_domains: tuple[str, ...],
        entity_types: tuple[str, ...],
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseProfileDraft: ...

    def publish_profile_version(
        self,
        kb_id: str,
        *,
        profile_draft_id: str,
        expected_profile_draft_hash: str,
        human_confirmed: Literal[True],
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseProfileVersion: ...


class CandidateIndexBuilder(Protocol):
    def build(self, **kwargs: object) -> Any: ...


class CandidateIndexBuilderFactory(Protocol):
    def create(
        self,
        *,
        model_access_snapshot_id: str,
        network_mode: Literal["intranet", "connected"],
    ) -> CandidateIndexBuilder: ...


class ReleaseCandidateBuilder(Protocol):
    def build(self, **kwargs: object) -> KnowledgeBaseRelease: ...


class LegacyBaselineImporter(Protocol):
    def inspect(self, kb_id: str) -> BaselineImportPlanV1: ...

    def apply(
        self,
        plan: BaselineImportPlanV1,
        *,
        expected_plan_hash: str,
    ) -> KnowledgeBaseContentVersion: ...


class KnowledgeBaseProfileSuggestionService(Protocol):
    def suggest(
        self,
        *,
        kb_id: str,
        kb_name: str,
        content_version: KnowledgeBaseContentVersion,
    ) -> KnowledgeBaseProfileSuggestion: ...


class BusinessDateReviewStore(Protocol):
    def publication_review(
        self, kb_id: str, release_id: str, release_hash: str, content_id: str, content_hash: str
    ) -> ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2 | None: ...

    def publication_topics(
        self, kb_id: str, release_id: str, release_hash: str, content_id: str, content_hash: str
    ) -> dict[tuple[str, str, str], tuple[str, ...]]: ...

    def save(self, review: ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2) -> None: ...

    def publication_dates(
        self,
        kb_id: str,
        release_id: str,
        release_hash: str,
        content_id: str,
        content_hash: str,
    ) -> dict[tuple[str, str, str], tuple[date, ValidityTerm | None]]: ...


class KnowledgeBaseOperationsService:
    """One bounded, fail-closed control plane over existing persistence contracts."""

    def __init__(
        self,
        *,
        change_store: KnowledgeBaseChangeJobStore,
        release_store: KnowledgeBaseReleaseStore,
        release_service: ReleaseSwitchService,
        release_validator: ReleaseValidator,
        authorizer: KnowledgeBaseOperationsAuthorizer,
        profile_index_builder: ProfileIndexCandidateBuilder | None = None,
        profile_index_builder_factory: ProfileIndexCandidateBuilderFactory | None = None,
        profile_index_authorizer: ProfileIndexBuildAuthorizer | None = None,
        profile_index_embedding_fingerprint: str | None = None,
        workflow_registry: KnowledgeBaseRegistryReader | None = None,
        workflow_authorizer: KnowledgeBaseWorkflowAuthorizer | None = None,
        profile_workflow: KnowledgeBaseProfileWorkflow | None = None,
        candidate_index_builder: CandidateIndexBuilder | None = None,
        candidate_index_builder_factory: CandidateIndexBuilderFactory | None = None,
        active_model_snapshot_validator: Callable[[str, Literal["intranet", "connected"]], bool]
        | None = None,
        release_builder: ReleaseCandidateBuilder | None = None,
        profile_suggester: KnowledgeBaseProfileSuggestionService | None = None,
        topic_evidence_reader: VectorStoreProfileEvidenceReader | None = None,
        topic_generator_factory: Callable[
            [
                KnowledgeBaseCandidateIndexBuildOperationRequest,
                tuple[KnowledgeBaseDocumentModelTaskV1, ...],
                Callable[[], bool],
            ],
            tuple[Generator, tuple[KnowledgeBaseDocumentModelTaskV1, ...]],
        ]
        | None = None,
        legacy_baseline_importer: LegacyBaselineImporter | None = None,
        confirmed_topic_generator: Callable[
            ..., CandidateTopicDisclosure | dict[str, tuple[str, ...]]
        ]
        | None = None,
        document_artifact_reader: KnowledgeBaseCandidateIndexArtifactReader | None = None,
        business_date_review_store: BusinessDateReviewStore | None = None,
        business_date_review_enabled: bool = False,
        document_topic_review_enabled: bool = False,
        candidate_embedding_fingerprint: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[], str],
        lease_seconds: int = 30,
    ) -> None:
        if not 1 <= lease_seconds <= 300:
            raise ValueError("lease_seconds must be between 1 and 300")
        self._changes = change_store
        self._releases = release_store
        self._release_service = release_service
        self._validator = release_validator
        self._authorizer = authorizer
        self._profile_index_builder = profile_index_builder
        self._profile_index_builder_factory = profile_index_builder_factory
        self._profile_index_authorizer = profile_index_authorizer
        self._profile_index_embedding_fingerprint = profile_index_embedding_fingerprint
        self._workflow_registry = workflow_registry
        self._workflow_authorizer = workflow_authorizer
        self._profile_workflow = profile_workflow
        self._candidate_index_builder = candidate_index_builder
        self._candidate_index_builder_factory = candidate_index_builder_factory
        self._active_model_snapshot_validator = active_model_snapshot_validator
        self._release_builder = release_builder
        self._profile_suggester = profile_suggester
        self._topic_evidence_reader = topic_evidence_reader
        self._topic_generator_factory = topic_generator_factory
        self._confirmed_topic_generator = confirmed_topic_generator
        self._legacy_baseline_importer = legacy_baseline_importer
        self._document_artifact_reader = document_artifact_reader
        self._business_date_reviews = business_date_review_store
        self._business_date_review_enabled = business_date_review_enabled
        self._document_topic_review_enabled = document_topic_review_enabled
        self._candidate_embedding_fingerprint = candidate_embedding_fingerprint
        self._clock = clock
        self._ids = id_factory
        self._lease_ttl = timedelta(seconds=lease_seconds)

    def get_change_job(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseChangeJob:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            job = self._changes.get(kb_id, change_job_id)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if not isinstance(job, KnowledgeBaseChangeJob):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND")
        if job.kb_id != kb_id or job.change_job_id != change_job_id:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return job

    def list_change_jobs(
        self,
        *,
        actor_id: str,
        role: object,
        kb_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> tuple[KnowledgeBaseChangeJob, ...]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        limit = _bounded_limit(limit)
        try:
            jobs = self._changes.list_jobs(kb_id=kb_id, status=status, limit=limit)
            if any(
                not isinstance(job, KnowledgeBaseChangeJob)
                or (kb_id is not None and job.kb_id != kb_id)
                or (status is not None and job.status != status)
                for job in jobs
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            return tuple(jobs)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def claim_change_jobs(
        self,
        *,
        actor_id: str,
        role: object,
        worker_id: str,
        kb_id: str,
        limit: int = 1,
    ) -> tuple[KnowledgeBaseChangeJobLease, ...]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        limit = _bounded_limit(limit, maximum=20)
        claimed_at = _aware(self._clock())
        expires_at = claimed_at + self._lease_ttl
        leases: list[KnowledgeBaseChangeJobLease] = []
        for _ in range(limit):
            try:
                lease = self._changes.claim_next(
                    kb_id=kb_id,
                    worker_id=worker_id,
                    lease_id=self._ids(),
                    claimed_at=claimed_at,
                    expires_at=expires_at,
                    stale_before=claimed_at - self._lease_ttl,
                )
            except KnowledgeBaseOperationsError:
                raise
            except Exception as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
            if lease is None:
                break
            if kb_id is not None and lease.job.kb_id != kb_id:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            leases.append(lease)
        return tuple(leases)

    def retry_change_job(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        actor_id: str,
        role: object,
        worker_id: str,
        lease_id: str,
        fencing_token: int,
    ) -> KnowledgeBaseChangeJob:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            return self._changes.release_for_retry(
                kb_id,
                change_job_id,
                worker_id=worker_id,
                lease_id=lease_id,
                fencing_token=fencing_token,
                occurred_at=_aware(self._clock()),
            )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def cancel_change_job(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseChangeJob:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            return self._changes.cancel_job(
                kb_id,
                change_job_id,
                actor_id=actor_id,
                occurred_at=_aware(self._clock()),
            )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def recover_expired_change_jobs(
        self,
        *,
        actor_id: str,
        role: object,
        kb_id: str,
        limit: int = 100,
    ) -> tuple[KnowledgeBaseChangeJob, ...]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        occurred_at = _aware(self._clock())
        try:
            return self._changes.recover_expired(
                kb_id=kb_id,
                occurred_at=occurred_at,
                stale_before=occurred_at - self._lease_ttl,
                limit=_bounded_limit(limit),
            )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def list_releases(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
        limit: int = 100,
    ) -> tuple[KnowledgeBaseRelease, ...]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            releases = self._releases.list_releases(kb_id, limit=_bounded_limit(limit))
            if any(release.kb_id != kb_id for release in releases):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            return tuple(releases)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def list_activation_events(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
        limit: int = 100,
    ) -> tuple[KnowledgeBaseActivationEvent, ...]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            events = self._releases.list_activation_events(kb_id, limit=_bounded_limit(limit))
            if any(event.kb_id != kb_id for event in events):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            return tuple(events)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def get_publish_readiness(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBasePublishReadiness:
        knowledge_base, content_version, active_release = self._read_publish_state(
            kb_id,
            actor_id=actor_id,
            role=role,
        )
        candidate_count = len(content_version.manifest) if content_version is not None else 0
        active_count = 0
        if active_release is not None:
            active_content = self._releases.get_content_version(
                kb_id,
                active_release.content_version_id,
            )
            if (
                not isinstance(active_content, KnowledgeBaseContentVersion)
                or active_content.kb_id != kb_id
                or active_content.content_version_id != active_release.content_version_id
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            active_count = len(active_content.manifest)

        if content_version is None or candidate_count == 0:
            status: Literal["no_content", "profile_required", "ready", "up_to_date"] = "no_content"
        elif active_release is None:
            status = "profile_required"
        elif active_release.content_version_id == content_version.content_version_id:
            status = "up_to_date"
        else:
            status = "ready"
        return KnowledgeBasePublishReadiness(
            kb_id=kb_id,
            status=status,
            expected_active_release_id=knowledge_base.active_release_id,
            expected_row_version=knowledge_base.row_version,
            candidate_content_version_id=(
                content_version.content_version_id if content_version is not None else None
            ),
            candidate_content_manifest_hash=(
                content_version.manifest_hash if content_version is not None else None
            ),
            candidate_document_count=candidate_count,
            active_document_count=active_count,
            profile_required=status == "profile_required",
            business_date_review_enabled=self._business_date_review_enabled,
            document_topic_review_enabled=self._document_topic_review_enabled,
            document_topic_suggestion_enabled=(
                self._document_topic_review_enabled
                and self._topic_evidence_reader is not None
                and self._topic_generator_factory is not None
            ),
            document_topic_confirmation_enabled=(
                self._document_topic_review_enabled
                and getattr(self, "_confirmed_topic_generator", None) is not None
            ),
        )

    def suggest_profile(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseProfileSuggestion:
        knowledge_base, content_version, active_release = self._read_publish_state(
            kb_id,
            actor_id=actor_id,
            role=role,
        )
        if active_release is not None or content_version is None or not content_version.manifest:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH")
        suggester = getattr(self, "_profile_suggester", None)
        if suggester is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE")
        try:
            suggestion = suggester.suggest(
                kb_id=kb_id,
                kb_name=knowledge_base.name,
                content_version=content_version,
            )
        except Exception as exc:
            raise KnowledgeBaseOperationsError(
                "KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE"
            ) from exc
        if (
            not isinstance(suggestion, KnowledgeBaseProfileSuggestion)
            or suggestion.kb_id != kb_id
            or suggestion.content_version_id != content_version.content_version_id
            or suggestion.content_manifest_hash != content_version.manifest_hash
            or suggestion.document_count
            != len(tuple(item for item in content_version.manifest if item.enabled))
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return suggestion

    def suggest_topics(
        self,
        request: KnowledgeBaseCandidateIndexBuildOperationRequest,
        *,
        offset: int,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        review: CandidateTopicReviewRequest | None = None,
    ) -> KnowledgeBaseDocumentTopicSuggestions:
        kb_id = request.kb_id
        authorization, expected_state = self._workflow_access(
            kb_id=kb_id,
            action="build_candidate_indexes",
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
        )
        if (
            not self._document_topic_review_enabled
            or self._topic_evidence_reader is None
            or self._topic_generator_factory is None
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE")
        _, content, release = self._read_publish_state(kb_id, actor_id=actor_id, role=role)
        if content is None or (content.content_version_id, content.manifest_hash) != (
            request.content_version_id,
            request.expected_content_manifest_hash,
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        items = tuple(item for item in content.manifest if item.enabled)
        batch = items[offset : offset + 20]
        if review is not None:
            if (
                getattr(self, "_confirmed_topic_generator", None) is None
                or credential_kind != "auth_session"
                or not isinstance(role, AuthorizationContext)
                or not role.has_capability("network.egress_grant.manage")
                or not role.has_capability("network.external_model.use")
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
            batch = tuple(
                item
                for item in items
                if (item.document_id, item.revision_id) == (review.document_id, review.revision_id)
            )
            if len(batch) != 1 or offset != 0:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        if any(
            not is_live_document_revision_binding(
                kb_id=kb_id,
                item=item,
                document=self._releases.get_document(kb_id, item.document_id),
                revision=self._releases.get_revision(kb_id, item.revision_id),
            )
            for item in batch
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")

        def candidate_is_current() -> bool:
            kb, current, _ = self._read_publish_state(kb_id, actor_id=actor_id, role=role)
            return (
                kb.row_version == expected_state.row_version
                and kb.active_release_id == expected_state.active_release_id
                and current == content
            )

        active_content = None
        collection = None
        if review is None and getattr(self, "_confirmed_topic_generator", None) is not None:
            saved = {}
            if release is not None and self._business_date_reviews is not None:
                active_content = self._releases.get_content_version(
                    kb_id, release.content_version_id
                )
                if active_content is None:
                    raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
                saved = self._business_date_reviews.publication_topics(
                    kb_id,
                    release.release_id,
                    release.manifest_hash,
                    active_content.content_version_id,
                    active_content.manifest_hash,
                )
            if not candidate_is_current():
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
            return KnowledgeBaseDocumentTopicSuggestions(
                content_version_id=content.content_version_id,
                content_manifest_hash=content.manifest_hash,
                document_topics=tuple(
                    PublishDocumentTopicsV1(
                        document_id=i.document_id,
                        revision_id=i.revision_id,
                        content_hash=i.content_hash,
                        topics=labels,
                    )
                    for i in batch
                    if (labels := saved.get((i.document_id, i.revision_id, i.content_hash)))
                ),
                next_offset=offset + len(batch) if offset + len(batch) < len(items) else None,
            )
        if review is None and release is not None and self._document_artifact_reader is not None:
            active_content = self._releases.get_content_version(kb_id, release.content_version_id)
            inspection, collection = self._document_artifact_reader.resolve_document_index_artifact(
                kb_id,
                release.document_index_version_id,
            )
            if (
                active_content is None
                or inspection.kb_id != kb_id
                or inspection.content_version_id != active_content.content_version_id
                or inspection.content_manifest_hash != active_content.manifest_hash
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        excerpts = (
            {}
            if review is not None
            else self._topic_evidence_reader.topic_excerpts(
                content,
                batch,
                active_content=active_content,
                release_collection=collection,
            )
        )
        tasks = tuple(
            KnowledgeBaseDocumentModelTaskV1(
                kb_id=kb_id,
                content_version_id=content.content_version_id,
                content_manifest_hash=content.manifest_hash,
                document_id=item.document_id,
                revision_id=item.revision_id,
                authorization=authorization,
                expected_state=expected_state,
                source=KnowledgeBaseDocumentSourceBindingV1(
                    "document", item.document_id, item.revision_id, item.content_hash
                ),
            )
            for item in batch
            if review is not None or item.document_id in excerpts
        )

        topics = {}
        unapproved = ()
        disclosure = None
        if review is not None and tasks:
            try:
                result = self._confirmed_topic_generator(
                    request,
                    tasks[0],
                    content,
                    batch[0],
                    candidate_is_current,
                    review.confirmation_id,
                )
            except KnowledgeBaseOperationsError:
                raise
            except Exception as exc:
                raise KnowledgeBaseOperationsError(
                    "KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE"
                ) from exc
            if isinstance(result, CandidateTopicDisclosure):
                disclosure = result
            else:
                topics = result
        elif tasks:
            try:
                generator, allowed_tasks = self._topic_generator_factory(
                    request, tasks, candidate_is_current
                )
                approved_excerpts = {
                    task.document_id: excerpts[task.document_id] for task in allowed_tasks
                }
                unapproved = tuple(
                    task.document_id for task in tasks if task.document_id not in approved_excerpts
                )
                if approved_excerpts:
                    topics = suggest_document_topics(generator, approved_excerpts)
            except Exception as exc:
                raise KnowledgeBaseOperationsError(
                    "KNOWLEDGE_BASE_PROFILE_SUGGESTION_UNAVAILABLE"
                ) from exc
        if not candidate_is_current():
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        return KnowledgeBaseDocumentTopicSuggestions(
            content_version_id=content.content_version_id,
            content_manifest_hash=content.manifest_hash,
            document_topics=tuple(
                PublishDocumentTopicsV1(
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    content_hash=item.content_hash,
                    topics=topics[item.document_id],
                )
                for item in batch
                if topics.get(item.document_id)
            ),
            unapproved_document_ids=unapproved,
            disclosure=disclosure,
            next_offset=offset + len(batch)
            if review is None and offset + len(batch) < len(items)
            else None,
        )

    def get_legacy_import_preview(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseLegacyImportPreview:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        importer = getattr(self, "_legacy_baseline_importer", None)
        if importer is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        try:
            plan = importer.inspect(kb_id)
        except KnowledgeBaseBaselineError as exc:
            status: Literal["not_found", "already_imported", "blocked"]
            if exc.code == "KNOWLEDGE_BASE_BASELINE_SOURCE_EMPTY":
                status = "not_found"
            elif exc.code == "KNOWLEDGE_BASE_BASELINE_ALREADY_VERSIONED":
                status = "already_imported"
            else:
                status = "blocked"
            return KnowledgeBaseLegacyImportPreview(
                kb_id=kb_id,
                status=status,
                document_count=0,
                total_bytes=0,
                plan_hash=None,
            )
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if not isinstance(plan, BaselineImportPlanV1) or plan.kb_id != kb_id:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return KnowledgeBaseLegacyImportPreview(
            kb_id=kb_id,
            status="ready",
            document_count=len(plan.items),
            total_bytes=sum(item.byte_size for item in plan.items),
            plan_hash=plan.plan_hash,
        )

    def import_legacy_files(
        self,
        kb_id: str,
        *,
        expected_plan_hash: str,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseLegacyImportResult:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        importer = getattr(self, "_legacy_baseline_importer", None)
        if importer is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        try:
            plan = importer.inspect(kb_id)
            if plan.plan_hash != expected_plan_hash:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT")
            content_version = importer.apply(plan, expected_plan_hash=expected_plan_hash)
        except KnowledgeBaseOperationsError:
            raise
        except KnowledgeBaseBaselineError as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT") from exc
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

        expected_manifest = tuple(
            (
                item.document_id,
                item.revision_id,
                1,
                item.content_hash,
                item.display_name,
                True,
            )
            for item in plan.items
        )
        actual_manifest = tuple(
            (
                item.document_id,
                item.revision_id,
                item.revision_number,
                item.content_hash,
                item.display_name,
                item.enabled,
            )
            for item in getattr(content_version, "manifest", ())
        )
        if (
            not isinstance(content_version, KnowledgeBaseContentVersion)
            or content_version.kb_id != kb_id
            or content_version.content_version_id != plan.content_version_id
            or content_version.status != "ready"
            or actual_manifest != expected_manifest
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return KnowledgeBaseLegacyImportResult(
            kb_id=kb_id,
            content_version_id=content_version.content_version_id,
            document_count=len(content_version.manifest),
            plan_hash=plan.plan_hash,
        )

    def get_document_catalog(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseDocumentCatalog:
        _, content_version, active_release = self._read_publish_state(
            kb_id,
            actor_id=actor_id,
            role=role,
        )
        if content_version is None:
            return KnowledgeBaseDocumentCatalog(
                kb_id=kb_id,
                content_version_id=None,
                active_release_id=(active_release.release_id if active_release else None),
                document_count=0,
                documents=(),
            )

        try:
            active_content = (
                self._releases.get_content_version(kb_id, active_release.content_version_id)
                if active_release is not None
                else None
            )
            if active_release is not None and (
                not isinstance(active_content, KnowledgeBaseContentVersion)
                or active_content.kb_id != kb_id
                or active_content.content_version_id != active_release.content_version_id
                or active_content.status != "ready"
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            active_items = {
                item.document_id: item
                for item in (active_content.manifest if active_content else ())
            }
            active_chunk_counts: dict[str, int] = {}
            reviewed_dates = {}
            chunk_count: int | None = None
            if active_release is not None:
                assert isinstance(active_content, KnowledgeBaseContentVersion)
                if self._business_date_review_enabled and self._business_date_reviews is not None:
                    reviewed_dates = self._business_date_reviews.publication_dates(
                        kb_id,
                        active_release.release_id,
                        active_release.manifest_hash,
                        active_content.content_version_id,
                        active_content.manifest_hash,
                    )
                document_index = self._releases.get_document_index_version(
                    kb_id,
                    active_release.document_index_version_id,
                )
                if not _catalog_index_binding_is_valid(
                    kb_id=kb_id,
                    content_version=active_content,
                    active_release=active_release,
                    document_index=document_index,
                ):
                    raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
                assert isinstance(document_index, KnowledgeBaseDocumentIndexVersion)
                artifact_reader = self._document_artifact_reader
                if artifact_reader is not None:
                    projected_counts = artifact_reader.get_document_chunk_counts(
                        kb_id,
                        active_release.document_index_version_id,
                    )
                    expected_document_ids = {
                        item.document_id for item in active_content.manifest if item.enabled
                    }
                    if (
                        set(projected_counts) != expected_document_ids
                        or any(
                            isinstance(value, bool) or not isinstance(value, int) or value < 0
                            for value in projected_counts.values()
                        )
                        or sum(projected_counts.values()) != document_index.chunk_count
                    ):
                        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
                    active_chunk_counts = dict(projected_counts)
                if active_release.content_version_id == content_version.content_version_id:
                    chunk_count = document_index.chunk_count

            documents: list[KnowledgeBaseDocumentCatalogItem] = []
            for item in content_version.manifest:
                document = self._releases.get_document(kb_id, item.document_id)
                revision = self._releases.get_revision(kb_id, item.revision_id)
                if not is_live_document_revision_binding(
                    kb_id=kb_id,
                    item=item,
                    document=document,
                    revision=revision,
                ):
                    raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
                assert isinstance(revision, DocumentRevision)
                status = (
                    "active" if active_items.get(item.document_id) == item else "pending_activation"
                )
                effective_date, validity_term = reviewed_dates.get(
                    (item.document_id, item.revision_id, item.content_hash), (None, None)
                )
                documents.append(
                    KnowledgeBaseDocumentCatalogItem(
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        revision_number=item.revision_number,
                        display_name=item.display_name,
                        media_type=revision.media_type,
                        byte_size=revision.byte_size,
                        content_hash=item.content_hash,
                        enabled=item.enabled,
                        status=status,
                        chunk_count=(
                            active_chunk_counts.get(item.document_id)
                            if status == "active"
                            else None
                        ),
                        created_at=revision.created_at,
                        reviewed_effective_date=effective_date,
                        reviewed_validity_term=validity_term,
                    )
                )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

        by_hash: dict[str, list[str]] = {}
        for document in documents:
            by_hash.setdefault(document.content_hash, []).append(document.document_id)
        duplicate_groups = tuple(
            tuple(sorted(ids)) for _, ids in sorted(by_hash.items()) if len(ids) > 1
        )
        return KnowledgeBaseDocumentCatalog(
            kb_id=kb_id,
            content_version_id=content_version.content_version_id,
            active_release_id=(active_release.release_id if active_release else None),
            document_count=len(documents),
            chunk_count=chunk_count,
            documents=tuple(documents),
            duplicate_content_groups=duplicate_groups,
        )

    def publish_pending_content(
        self,
        request: KnowledgeBasePublishOperationRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBasePublishResult:
        if request.business_dates and (
            not self._business_date_review_enabled or self._business_date_reviews is None
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        if (request.document_topics or request.document_title) and (
            not self._document_topic_review_enabled or self._business_date_reviews is None
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        readiness = self.get_publish_readiness(
            request.kb_id,
            actor_id=actor_id,
            role=role,
        )
        if (
            readiness.expected_active_release_id != request.expected_active_release_id
            or readiness.expected_row_version != request.expected_row_version
            or readiness.candidate_content_version_id != request.expected_content_version_id
            or readiness.candidate_content_manifest_hash != request.expected_content_manifest_hash
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        if readiness.status == "no_content":
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH")
        topics_only = readiness.status == "up_to_date"
        title = request.document_title
        if title and (not topics_only or request.business_dates or request.document_topics):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        if topics_only and not title and (not request.document_topics or request.business_dates):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH")

        kb, content_version, active_release = self._read_publish_state(
            request.kb_id,
            actor_id=actor_id,
            role=role,
        )
        if content_version is None or not content_version.manifest:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH")
        if (
            kb.row_version != request.expected_row_version
            or kb.active_release_id != request.expected_active_release_id
            or content_version.content_version_id != request.expected_content_version_id
            or content_version.manifest_hash != request.expected_content_manifest_hash
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        candidate_items = {item.document_id: item for item in content_version.manifest}
        if any(
            (
                item.document_id not in candidate_items
                or (topics_only and not candidate_items[item.document_id].enabled)
                or item.revision_id != candidate_items[item.document_id].revision_id
                or item.content_hash != candidate_items[item.document_id].content_hash
            )
            for item in ((title,) if title else (*request.business_dates, *request.document_topics))
        ) or (
            title
            and any(
                item.enabled
                and item.document_id != title.document_id
                and title.alias in (item.display_name, item.display_name.rsplit(".", 1)[0])
                for item in candidate_items.values()
            )
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")

        active_model_snapshot_validator = self._active_model_snapshot_validator
        if active_model_snapshot_validator is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        try:
            snapshot_is_active = active_model_snapshot_validator(
                request.model_access_snapshot_id,
                request.network_mode,
            )
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if not snapshot_is_active:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")

        if topics_only and (
            active_release is None
            or active_release.release_id != request.expected_active_release_id
            or active_release.content_version_id != content_version.content_version_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        if active_release is None:
            profile_input = request.first_release_profile
            if profile_input is None or not profile_input.human_confirmed:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_PROFILE_REQUIRED")
            profile_draft = self.create_profile_draft(
                CreateKnowledgeBaseProfileDraftRequest(
                    kb_id=request.kb_id,
                    name=profile_input.name,
                    description=profile_input.description,
                    routing_terms=profile_input.routing_terms,
                    business_domains=profile_input.business_domains,
                    entity_types=profile_input.entity_types,
                    expected_active_release_id=request.expected_active_release_id,
                    expected_row_version=request.expected_row_version,
                ),
                actor_id=actor_id,
                role=role,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
            profile_version = self.publish_profile_version(
                KnowledgeBaseProfileVersionPublishRequest(
                    kb_id=request.kb_id,
                    profile_draft_id=profile_draft.profile_draft_id,
                    expected_profile_draft_hash=profile_draft.draft_hash,
                    confirmation="human_approved",
                    expected_active_release_id=request.expected_active_release_id,
                    expected_row_version=request.expected_row_version,
                ),
                actor_id=actor_id,
                role=role,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
            profile_index = self.build_profile_index(
                KnowledgeBaseProfileIndexBuildOperationRequest(
                    members=(
                        ProfileIndexMember(
                            kb_id=request.kb_id,
                            profile_version_id=profile_version.profile_version_id,
                        ),
                    ),
                    model_access_snapshot_id=request.model_access_snapshot_id,
                    network_mode=request.network_mode,
                ),
                actor_id=actor_id,
                role=role,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
                first_release_source=ProfileIndexFirstReleaseSource(
                    kb_id=request.kb_id,
                    profile_version_id=profile_version.profile_version_id,
                    profile_hash=profile_version.profile_hash,
                    content_version_id=content_version.content_version_id,
                    content_manifest_hash=content_version.manifest_hash,
                    expected_row_version=request.expected_row_version,
                ),
            )
            profile_version_id = profile_version.profile_version_id
            profile_index_version_id = profile_index.profile_index_version_id
        else:
            if request.first_release_profile is not None:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
            profile_version_id = active_release.profile_version_id
            profile_index_version_id = active_release.profile_index_version_id

        if topics_only:
            assert active_release is not None
            candidate_indexes = self._indexes_for_topic_review(active_release, content_version)
        else:
            candidate_indexes = self.build_candidate_indexes(
                KnowledgeBaseCandidateIndexBuildOperationRequest(
                    kb_id=request.kb_id,
                    content_version_id=content_version.content_version_id,
                    expected_content_manifest_hash=content_version.manifest_hash,
                    model_access_snapshot_id=request.model_access_snapshot_id,
                    network_mode=request.network_mode,
                    expected_active_release_id=request.expected_active_release_id,
                    expected_row_version=request.expected_row_version,
                ),
                actor_id=actor_id,
                role=role,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
            )
        release = self.build_release_candidate(
            KnowledgeBaseReleaseBuildOperationRequest(
                kb_id=request.kb_id,
                content_version_id=content_version.content_version_id,
                document_index_version_id=(
                    candidate_indexes.document_index_version.document_index_version_id
                ),
                table_fact_index_version_id=(
                    candidate_indexes.table_fact_index_version.table_fact_index_version_id
                ),
                profile_version_id=profile_version_id,
                profile_index_version_id=profile_index_version_id,
                expected_active_release_id=request.expected_active_release_id,
                expected_row_version=request.expected_row_version,
            ),
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
        )
        if request.business_dates or request.document_topics or title:
            reviewed_at = self._clock()
            if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            review_values = dict(
                kb_id=request.kb_id,
                release_id=release.release_id,
                release_manifest_hash=release.manifest_hash,
                content_version_id=content_version.content_version_id,
                content_manifest_hash=content_version.manifest_hash,
                entries=tuple(
                    DocumentBusinessDateReviewV1(
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        content_hash=item.content_hash,
                        effective_date=item.effective_date,
                        reviewed_by=actor_id,
                        reviewed_at=reviewed_at,
                    )
                    for item in request.business_dates
                ),
            )
            if request.document_topics:
                review_values["topic_entries"] = tuple(
                    DocumentTopicReviewV1(
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        content_hash=item.content_hash,
                        topics=item.topics,
                        reviewed_by=actor_id,
                        reviewed_at=reviewed_at,
                    )
                    for item in request.document_topics
                )
            terms = {
                item.document_id: item.validity_term
                for item in request.business_dates
                if item.validity_term
            }
            if title:
                assert active_release is not None and self._business_date_reviews is not None
                review = ReleaseDocumentReviewV4(
                    **review_values,
                    title_entries=(
                        ReviewedDocumentTitleV1(
                            **title.model_dump(),
                            reviewed_by=actor_id,
                            reviewed_at=reviewed_at,
                        ),
                    ),
                )
            elif terms:
                review = ReleaseDocumentReviewV3(**review_values, validity_terms=terms)
            elif request.document_topics:
                review = ReleaseDocumentReviewV2(**review_values)
            else:
                review = ReleaseBusinessDateReviewV1(**review_values)
            try:
                assert self._business_date_reviews is not None
                self._business_date_reviews.save(review)
            except ValueError as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT") from exc
            except Exception as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        validation = self.validate_release(
            request.kb_id,
            release.release_id,
            actor_id=actor_id,
            role=role,
        )
        if validation.status != "valid":
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED")
        activation_event = self.switch_release(
            action="activate",
            kb_id=request.kb_id,
            release_id=release.release_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
            actor_id=actor_id,
            role=role,
            reason=request.reason,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
        )
        return KnowledgeBasePublishResult(
            kb_id=request.kb_id,
            document_count=len(content_version.manifest),
            profile_version_id=profile_version_id,
            profile_index_version_id=profile_index_version_id,
            candidate_indexes=candidate_indexes,
            release=release,
            activation_event=activation_event,
        )

    def _indexes_for_topic_review(
        self,
        release: KnowledgeBaseRelease,
        content: KnowledgeBaseContentVersion,
    ) -> KnowledgeBaseCandidateIndexBuildResult:
        """Reopen the exact active artifacts. A review never triggers re-ingestion."""
        reviews = self._business_date_reviews
        reader = self._document_artifact_reader
        if reviews is None or reader is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        kb_id = release.kb_id
        source = (
            kb_id,
            release.release_id,
            release.manifest_hash,
            content.content_version_id,
            content.manifest_hash,
        )
        doc_id = release.document_index_version_id
        table_id = release.table_fact_index_version_id
        try:
            # This workflow only seals the first review, never drops prior approvals.
            if reviews.publication_review(*source) is not None:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
            document = self._releases.get_document_index_version(kb_id, doc_id)
            table = self._releases.get_table_fact_index_version(kb_id, table_id)
            if (
                document is None
                or document.document_index_version_id != doc_id
                or table is None
                or table.table_fact_index_version_id != table_id
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
            return KnowledgeBaseCandidateIndexBuildResult(
                document_index_version=document,
                table_fact_index_version=table,
                document_artifact=reader.get_document_index_artifact(kb_id, doc_id),
                table_fact_artifact=reader.get_table_fact_index_artifact(kb_id, table_id),
            )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def create_profile_draft(
        self,
        request: CreateKnowledgeBaseProfileDraftRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseProfileDraft:
        authorization, expected_state = self._workflow_access(
            kb_id=request.kb_id,
            action="create_profile_draft",
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
        )
        workflow = self._profile_workflow
        if workflow is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_PROFILE_WORKFLOW_UNAVAILABLE")
        try:
            result = workflow.create_profile_draft(
                request.kb_id,
                name=request.name,
                description=request.description,
                routing_terms=request.routing_terms,
                business_domains=request.business_domains,
                entity_types=request.entity_types,
                authorization=authorization,
                expected_state=expected_state,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except Exception as exc:
            raise _workflow_failure(exc) from exc
        if (
            not isinstance(result, KnowledgeBaseProfileDraft)
            or result.kb_id != request.kb_id
            or result.name != request.name
            or result.description != request.description
            or result.routing_terms != request.routing_terms
            or result.business_domains != request.business_domains
            or result.entity_types != request.entity_types
            or result.created_by != actor_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return result

    def publish_profile_version(
        self,
        request: KnowledgeBaseProfileVersionPublishRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseProfileVersion:
        authorization, expected_state = self._workflow_access(
            kb_id=request.kb_id,
            action="publish_profile_version",
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
        )
        workflow = self._profile_workflow
        if workflow is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_PROFILE_WORKFLOW_UNAVAILABLE")
        try:
            result = workflow.publish_profile_version(
                request.kb_id,
                profile_draft_id=request.profile_draft_id,
                expected_profile_draft_hash=request.expected_profile_draft_hash,
                human_confirmed=True,
                authorization=authorization,
                expected_state=expected_state,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except Exception as exc:
            raise _workflow_failure(exc) from exc
        if (
            not isinstance(result, KnowledgeBaseProfileVersion)
            or result.kb_id != request.kb_id
            or result.approved_by != actor_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return result

    def build_candidate_indexes(
        self,
        request: KnowledgeBaseCandidateIndexBuildOperationRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseCandidateIndexBuildResult:
        authorization, expected_state = self._workflow_access(
            kb_id=request.kb_id,
            action="build_candidate_indexes",
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
        )
        factory = self._candidate_index_builder_factory
        try:
            builder = (
                factory.create(
                    model_access_snapshot_id=request.model_access_snapshot_id,
                    network_mode=request.network_mode,
                )
                if factory is not None
                else self._candidate_index_builder
            )
        except Exception as exc:
            raise _workflow_failure(exc) from exc
        if builder is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CANDIDATE_INDEX_BUILDER_UNAVAILABLE")
        try:
            result = builder.build(
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                expected_content_manifest_hash=request.expected_content_manifest_hash,
                authorization=authorization,
                expected_state=expected_state,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except Exception as exc:
            raise _workflow_failure(exc) from exc
        if (
            not isinstance(result, KnowledgeBaseCandidateIndexBuildResult)
            or result.document_index_version.kb_id != request.kb_id
            or result.table_fact_index_version.kb_id != request.kb_id
            or result.document_index_version.content_version_id != request.content_version_id
            or result.table_fact_index_version.content_version_id != request.content_version_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return result

    def build_release_candidate(
        self,
        request: KnowledgeBaseReleaseBuildOperationRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseRelease:
        authorization, expected_state = self._workflow_access(
            kb_id=request.kb_id,
            action="build_release",
            actor_id=actor_id,
            role=role,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
            expected_active_release_id=request.expected_active_release_id,
            expected_row_version=request.expected_row_version,
        )
        builder = self._release_builder
        if builder is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE")
        try:
            result = builder.build(
                kb_id=request.kb_id,
                content_version_id=request.content_version_id,
                document_index_version_id=request.document_index_version_id,
                table_fact_index_version_id=request.table_fact_index_version_id,
                profile_version_id=request.profile_version_id,
                profile_index_version_id=request.profile_index_version_id,
                authorization=authorization,
                expected_state=expected_state,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except Exception as exc:
            raise _workflow_failure(exc) from exc
        expected_refs = (
            request.kb_id,
            request.content_version_id,
            request.document_index_version_id,
            request.table_fact_index_version_id,
            request.profile_version_id,
            request.profile_index_version_id,
        )
        actual_refs = (
            getattr(result, "kb_id", None),
            getattr(result, "content_version_id", None),
            getattr(result, "document_index_version_id", None),
            getattr(result, "table_fact_index_version_id", None),
            getattr(result, "profile_version_id", None),
            getattr(result, "profile_index_version_id", None),
        )
        if not isinstance(result, KnowledgeBaseRelease) or actual_refs != expected_refs:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return result

    def validate_release(
        self,
        kb_id: str,
        release_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> KnowledgeBaseReleaseValidationResult:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        try:
            release = self._releases.get_release(kb_id, release_id)
            if not isinstance(release, KnowledgeBaseRelease):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_RELEASE_NOT_FOUND")
            if release.kb_id != kb_id or release.release_id != release_id:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
            self._validator.validate(release)
        except KnowledgeBaseOperationsError:
            raise
        except Exception:
            return KnowledgeBaseReleaseValidationResult(
                kb_id=kb_id,
                release_id=release_id,
                status="invalid",
                reason_code="KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED",
            )
        return KnowledgeBaseReleaseValidationResult(
            kb_id=kb_id,
            release_id=release_id,
            status="valid",
            reason_code=None,
        )

    def build_profile_index(
        self,
        request: KnowledgeBaseProfileIndexBuildOperationRequest,
        *,
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        first_release_source: ProfileIndexFirstReleaseSource | None = None,
    ) -> KnowledgeBaseProfileIndexVersion:
        builder = self._profile_index_builder
        builder_factory = self._profile_index_builder_factory
        profile_authorizer = self._profile_index_authorizer
        fingerprint = self._profile_index_embedding_fingerprint
        if (
            (builder is None and builder_factory is None)
            or (
                request.profile_update is not None
                and (builder_factory is None or first_release_source is not None)
            )
            or profile_authorizer is None
            or (
                builder_factory is None
                and (not isinstance(fingerprint, str) or not fingerprint.strip())
            )
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        if (
            not isinstance(role, AuthorizationContext)
            or role.actor_id != actor_id
            or role.user_status is not UserStatus.ACTIVE
            or not role.has_capability("knowledge.release.manage")
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")

        def reauthorize() -> KnowledgeBaseProfileIndexAuthorizationBinding:
            try:
                result = profile_authorizer.assert_can_build_profile_index(
                    actor_id=actor_id,
                    credential_kind=credential_kind,
                    auth_session_id=auth_session_id,
                    action="build_profile_index",
                )
            except KnowledgeBaseActivationAuthorizationDenied as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
            except Exception as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
            if (
                not isinstance(result, KnowledgeBaseProfileIndexAuthorizationBinding)
                or result.actor_id != actor_id
                or result.action != "build_profile_index"
                or result.credential_kind != "auth_session"
                or result.auth_session_id != auth_session_id
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
            return result

        authorization = reauthorize()
        runtime: ProfileIndexBuildRuntime | None = None
        if builder_factory is not None:
            try:
                runtime = builder_factory.create(
                    model_access_snapshot_id=request.model_access_snapshot_id,
                    network_mode=request.network_mode,
                    members=request.members,
                    authorization=authorization,
                    **(
                        {"first_release_source": first_release_source}
                        if first_release_source is not None
                        else {}
                    ),
                    **(
                        {"profile_update": request.profile_update}
                        if request.profile_update is not None
                        else {}
                    ),
                )
                builder = runtime.builder
                fingerprint = runtime.embedding_fingerprint
            except KnowledgeBaseOperationsError:
                raise
            except Exception as exc:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if builder is None or not isinstance(fingerprint, str) or not fingerprint.strip():
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")

        def reauthorize_and_revalidate() -> None:
            reauthorize()
            if runtime is not None:
                runtime.revalidate()

        started_at = _aware(self._clock())
        try:
            build_request = ProfileIndexBuildRequest(
                profile_index_version_id=f"profile-index-{self._ids()}",
                members=request.members,
                embedding_fingerprint=fingerprint,
                started_at=started_at,
                retain_until=started_at + timedelta(days=360, hours=4),
            )
            result = builder.build(
                build_request,
                authorization=authorization,
                before_persist=reauthorize_and_revalidate,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if (
            not isinstance(result, KnowledgeBaseProfileIndexVersion)
            or result.profile_index_version_id != build_request.profile_index_version_id
            or result.members != request.members
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return result

    def switch_release(
        self,
        *,
        action: Literal["activate", "rollback"],
        kb_id: str,
        release_id: str,
        expected_active_release_id: str | None,
        expected_row_version: int,
        actor_id: str,
        role: object,
        reason: str,
        credential_kind: ReleaseCredentialKind = "auth_session",
        auth_session_id: str | None = None,
    ) -> KnowledgeBaseActivationEvent:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        request = KnowledgeBaseReleaseActivationRequest(
            activation_event_id=self._ids(),
            kb_id=kb_id,
            release_id=release_id,
            expected_active_release_id=expected_active_release_id,
            expected_row_version=expected_row_version,
            actor_id=actor_id,
            reason=reason,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
        )
        try:
            if action == "activate":
                return self._release_service.activate(request)
            return self._release_service.rollback(request)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            code = getattr(exc, "code", "")
            if code == "KNOWLEDGE_BASE_RELEASE_NOT_FOUND":
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_RELEASE_NOT_FOUND") from exc
            if code in {
                "KNOWLEDGE_BASE_ACTIVATION_CONFLICT",
                "KNOWLEDGE_BASE_RELEASE_SWITCH_FORBIDDEN",
            }:
                mapped = (
                    "KNOWLEDGE_BASE_RELEASE_CONFLICT"
                    if code == "KNOWLEDGE_BASE_ACTIVATION_CONFLICT"
                    else "KNOWLEDGE_BASE_OPERATION_FORBIDDEN"
                )
                raise KnowledgeBaseOperationsError(mapped) from exc
            if code == "KNOWLEDGE_BASE_ACTIVATION_TEMPORARY_FAILURE":
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
            if isinstance(code, str) and code.startswith("KNOWLEDGE_BASE_"):
                raise KnowledgeBaseOperationsError(
                    "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED"
                ) from exc
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc

    def _read_publish_state(
        self,
        kb_id: str,
        *,
        actor_id: str,
        role: object,
    ) -> tuple[KnowledgeBase, KnowledgeBaseContentVersion | None, KnowledgeBaseRelease | None]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        registry = self._workflow_registry
        inspect_head = getattr(self._changes, "inspect_head", None)
        if registry is None or not callable(inspect_head):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        try:
            knowledge_base = registry.get(kb_id)
            head = inspect_head(kb_id)
            active_release = self._releases.get_active_release(kb_id)
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if (
            not isinstance(knowledge_base, KnowledgeBase)
            or knowledge_base.kb_id != kb_id
            or knowledge_base.emergency_disabled
            or getattr(head, "kb_id", None) != kb_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        content_version = getattr(head, "content_version", None)
        if content_version is not None and (
            not isinstance(content_version, KnowledgeBaseContentVersion)
            or content_version.kb_id != kb_id
            or content_version.status != "ready"
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        if knowledge_base.active_release_id is None:
            if active_release is not None:
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        elif (
            not isinstance(active_release, KnowledgeBaseRelease)
            or active_release.kb_id != kb_id
            or active_release.release_id != knowledge_base.active_release_id
            or active_release.status != "ready"
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        return knowledge_base, content_version, active_release

    def _workflow_access(
        self,
        *,
        kb_id: str,
        action: Literal[
            "create_profile_draft",
            "publish_profile_version",
            "build_candidate_indexes",
            "build_release",
        ],
        actor_id: str,
        role: object,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
        expected_active_release_id: str | None,
        expected_row_version: int,
    ) -> tuple[KnowledgeBaseWorkflowAuthorizationBinding, KnowledgeBaseWorkflowExpectedState]:
        self._authorize(actor_id=actor_id, role=role, kb_id=kb_id)
        registry = self._workflow_registry
        workflow_authorizer = self._workflow_authorizer
        if registry is None or workflow_authorizer is None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
        try:
            knowledge_base = registry.get(kb_id)
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if (
            not isinstance(knowledge_base, KnowledgeBase)
            or knowledge_base.kb_id != kb_id
            or knowledge_base.emergency_disabled
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        active_release_id = knowledge_base.active_release_id
        row_version = knowledge_base.row_version
        if expected_active_release_id != active_release_id:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        if expected_row_version != row_version:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
        try:
            authorization = workflow_authorizer.authorize_workflow(
                actor_id=actor_id,
                credential_kind=credential_kind,
                auth_session_id=auth_session_id,
                kb_id=kb_id,
                action=action,
                expected_active_release_id=active_release_id,
                expected_row_version=row_version,
            )
        except KnowledgeBaseActivationAuthorizationDenied as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN") from exc
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if (
            not isinstance(authorization, KnowledgeBaseWorkflowAuthorizationBinding)
            or authorization.actor_id != actor_id
            or authorization.kb_id != kb_id
            or authorization.action != action
            or authorization.credential_kind != "auth_session"
            or authorization.auth_session_id != auth_session_id
        ):
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
        return authorization, KnowledgeBaseWorkflowExpectedState(
            active_release_id=active_release_id,
            row_version=row_version,
        )

    def _authorize(
        self,
        *,
        actor_id: str,
        role: AuthorizationContext,
        kb_id: str | None,
    ) -> None:
        if role.actor_id != actor_id:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")
        try:
            result = self._authorizer.assert_can_operate(
                authorization=role,
                kb_id=kb_id,
                required_capability="knowledge.kb.manage",
            )
        except KnowledgeBaseOperationsError:
            raise
        except Exception as exc:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
        if result is not None:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_FORBIDDEN")


def _catalog_index_binding_is_valid(
    *,
    kb_id: str,
    content_version: KnowledgeBaseContentVersion,
    active_release: KnowledgeBaseRelease,
    document_index: object,
) -> bool:
    return bool(
        isinstance(document_index, KnowledgeBaseDocumentIndexVersion)
        and document_index.kb_id == kb_id
        and document_index.document_index_version_id == active_release.document_index_version_id
        and document_index.content_version_id == content_version.content_version_id
        and document_index.content_manifest_hash == content_version.manifest_hash
        and document_index.status == "ready"
    )


def _bounded_limit(value: int, *, maximum: int = 100) -> int:
    if not 1 <= value <= maximum:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    return value


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    return value


def _workflow_failure(exc: Exception) -> KnowledgeBaseOperationsError:
    if isinstance(exc, CandidateIndexBuildError) and exc.code == "DOCUMENT_INDEX_OCR_INCOMPLETE":
        return KnowledgeBaseOperationsError(
            "KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE",
            ocr_pages=exc.ocr_pages,
            document_name=exc.document_name,
            document_id=exc.document_id,
        )
    if isinstance(exc, CandidateIndexBuildError) and exc.code == "DOCUMENT_INDEX_INGESTION_FAILED":
        return KnowledgeBaseOperationsError(
            "KNOWLEDGE_BASE_CANDIDATE_DOCUMENT_PARSE_FAILED",
            document_name=exc.document_name,
            document_id=exc.document_id,
        )
    if (
        isinstance(exc, CandidateIndexBuildError)
        and exc.code == "DOCUMENT_INDEX_TEXT_DECODE_FAILED"
    ):
        return KnowledgeBaseOperationsError("KNOWLEDGE_BASE_TEXT_DECODE_FAILED")
    if (
        isinstance(exc, CandidateIndexBuildError)
        and exc.code == "DOCUMENT_INDEX_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED"
    ):
        return KnowledgeBaseOperationsError(
            "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED",
            xlsx_boundary_review=exc.xlsx_boundary_review,
        )
    code = str(getattr(exc, "code", "") or "")
    if isinstance(exc, ValueError) or code.startswith(("CONTENT_", "PROFILE_", "CANDIDATE_")):
        return KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
    return KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
