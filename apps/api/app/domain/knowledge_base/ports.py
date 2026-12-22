"""Framework-neutral storage ports for KB release/version control-plane data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.domain.knowledge_base.change_jobs import (
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeJobLease,
    SafeChangeJobError,
)
from app.domain.knowledge_base.access_grants import (
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
)
from app.domain.knowledge_base.documents import (
    DeletedKnowledgeBaseFile,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexCandidate,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
    KnowledgeBaseReleaseCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)


class KnowledgeBaseGovernanceStore(Protocol):
    def get_knowledge_base(self, kb_id: str) -> KnowledgeBase | None: ...

    def update_governance(
        self,
        kb_id: str,
        *,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBase: ...

    def list_grants(self, kb_id: str) -> tuple[KnowledgeBaseAccessGrant, ...]: ...

    def upsert_grant(
        self,
        kb_id: str,
        *,
        subject_type: GrantSubjectType,
        subject_id: str,
        status: GrantStatus,
        actor_id: str,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        grant_reason: str | None = None,
    ) -> KnowledgeBaseAccessGrant: ...

    def set_grant_status(
        self,
        kb_id: str,
        grant_id: str,
        *,
        status: GrantStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant: ...


class KnowledgeBaseVersionReader(Protocol):
    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None: ...

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None: ...

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None: ...

    def get_document_index_version(
        self, kb_id: str, document_index_version_id: str
    ) -> KnowledgeBaseDocumentIndexVersion | None: ...

    def get_table_fact_index_version(
        self, kb_id: str, table_fact_index_version_id: str
    ) -> KnowledgeBaseTableFactIndexVersion | None: ...

    def get_profile_draft(
        self, kb_id: str, profile_draft_id: str
    ) -> KnowledgeBaseProfileDraft | None: ...

    def get_profile_version(
        self, kb_id: str, profile_version_id: str
    ) -> KnowledgeBaseProfileVersion | None: ...

    def get_profile_index_version(
        self, profile_index_version_id: str
    ) -> KnowledgeBaseProfileIndexVersion | None: ...

    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None: ...


class KnowledgeBaseVersionWriter(Protocol):
    """Explicit ``kb_id`` must equal the DTO's ``kb_id`` or fail closed."""

    def add_document(self, kb_id: str, document: KnowledgeBaseDocument) -> None: ...

    def add_revision(self, kb_id: str, revision: DocumentRevision) -> None: ...

    def add_content_version(self, kb_id: str, version: KnowledgeBaseContentVersion) -> None: ...

    def add_document_index_version(
        self, kb_id: str, version: KnowledgeBaseDocumentIndexVersion
    ) -> None: ...

    def add_table_fact_index_version(
        self, kb_id: str, version: KnowledgeBaseTableFactIndexVersion
    ) -> None: ...

    def add_candidate_index_versions(
        self,
        kb_id: str,
        document_version: KnowledgeBaseDocumentIndexVersion,
        table_fact_version: KnowledgeBaseTableFactIndexVersion,
    ) -> None:
        """Persist the document/table terminal pair in one transaction."""

    def add_profile_draft(self, kb_id: str, draft: KnowledgeBaseProfileDraft) -> None: ...

    def add_profile_version(self, kb_id: str, version: KnowledgeBaseProfileVersion) -> None: ...

    def add_profile_index_version(
        self,
        candidate: KnowledgeBaseProfileIndexCandidate,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
    ) -> KnowledgeBaseProfileIndexVersion: ...

    def add_release(self, kb_id: str, release: KnowledgeBaseRelease) -> None: ...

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
        human_confirmed: bool,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseProfileVersion: ...

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> tuple[KnowledgeBaseDocumentIndexVersion, KnowledgeBaseTableFactIndexVersion]: ...

    def add_release_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseReleaseCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseRelease: ...


class KnowledgeBaseChangeJobStore(Protocol):
    def create(self, kb_id: str, job: KnowledgeBaseChangeJob) -> KnowledgeBaseChangeJob: ...

    def get(self, kb_id: str, change_job_id: str) -> KnowledgeBaseChangeJob | None: ...

    def get_by_idempotency_key(
        self, kb_id: str, idempotency_key: str
    ) -> KnowledgeBaseChangeJob | None: ...

    def list_jobs(
        self,
        *,
        kb_id: str | None,
        status: str | None,
        limit: int,
    ) -> tuple[KnowledgeBaseChangeJob, ...]: ...

    def claim_next(
        self,
        *,
        kb_id: str | None,
        worker_id: str,
        lease_id: str,
        claimed_at: datetime,
        expires_at: datetime,
        stale_before: datetime,
    ) -> KnowledgeBaseChangeJobLease | None: ...

    def release_for_retry(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        worker_id: str,
        lease_id: str,
        fencing_token: int,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeJob: ...

    def cancel_job(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        actor_id: str,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeJob: ...

    def recover_expired(
        self,
        *,
        kb_id: str | None,
        occurred_at: datetime,
        stale_before: datetime,
        limit: int,
    ) -> tuple[KnowledgeBaseChangeJob, ...]: ...


@dataclass(frozen=True)
class KnowledgeBaseChangeHead:
    kb_id: str
    migration_state: str
    has_legacy_documents: bool
    content_version: KnowledgeBaseContentVersion | None
    next_content_version_number: int


@dataclass(frozen=True)
class KnowledgeBaseAdmissionState:
    """Read-only KB kill-switch inputs; no Release pointer is exposed."""

    kb_id: str
    kb_status: str | None
    migration_state: str | None
    kb_emergency_disabled: bool


@dataclass(frozen=True)
class KnowledgeBaseDocumentAdmissionState:
    """Read-only inputs for a caller-owned, explicit allow decision.

    ``None`` means the knowledge base is missing. Unknown persisted status or
    migration strings are preserved so callers can allowlist known-safe values
    and fail closed without this persistence adapter inventing policy.
    """

    kb_id: str
    document_id: str
    kb_status: str | None
    migration_state: str | None
    kb_emergency_disabled: bool
    document_status: str
    document_emergency_disabled: bool


@dataclass(frozen=True)
class KnowledgeBaseChangeCommit:
    kb_id: str
    change_job_id: str
    expected_attempt_count: int
    expected_head_content_version_id: str | None
    document: KnowledgeBaseDocument | None
    revision: DocumentRevision | None
    content_version: KnowledgeBaseContentVersion
    tombstoned_at: datetime | None = None


class KnowledgeBaseAdmissionReader(Protocol):
    def inspect_knowledge_base_admission_state(self, kb_id: str) -> KnowledgeBaseAdmissionState: ...


class KnowledgeBaseDocumentAdmissionReader(KnowledgeBaseAdmissionReader, Protocol):
    def inspect_document_admission_state(
        self, kb_id: str, document_id: str
    ) -> KnowledgeBaseDocumentAdmissionState: ...


class KnowledgeBaseAtomicChangeStore(
    KnowledgeBaseChangeJobStore,
    KnowledgeBaseDocumentAdmissionReader,
    Protocol,
):
    """Atomic write boundary for one knowledge-base content change."""

    def inspect_head(self, kb_id: str) -> KnowledgeBaseChangeHead: ...

    def list_deleted_files(
        self,
        kb_id: str,
        *,
        offset: int,
        limit: int,
    ) -> tuple[DeletedKnowledgeBaseFile, ...]: ...

    def get_deleted_file(self, kb_id: str, document_id: str) -> DeletedKnowledgeBaseFile | None: ...

    def create_bound(
        self,
        kb_id: str,
        job: KnowledgeBaseChangeJob,
        *,
        request_fingerprint: str,
    ) -> KnowledgeBaseChangeJob: ...

    def get_request_fingerprint(self, kb_id: str, change_job_id: str) -> str | None: ...

    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None: ...

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None: ...

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None: ...

    def begin_attempt(
        self, kb_id: str, change_job_id: str, *, occurred_at: datetime
    ) -> KnowledgeBaseChangeJob: ...

    def commit_success(self, change: KnowledgeBaseChangeCommit) -> KnowledgeBaseChangeJob: ...

    def record_attempt_failure(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        expected_attempt_count: int,
        occurred_at: datetime,
        error: SafeChangeJobError,
        worker_id: str | None = None,
        lease_id: str | None = None,
        fencing_token: int | None = None,
    ) -> KnowledgeBaseChangeJob: ...


class KnowledgeBaseReleaseStore(KnowledgeBaseVersionReader, KnowledgeBaseVersionWriter, Protocol):
    """Persistence boundary with one atomic activation/event write entrypoint."""

    def get_active_release(self, kb_id: str) -> KnowledgeBaseRelease | None: ...

    def list_releases(self, kb_id: str, *, limit: int) -> tuple[KnowledgeBaseRelease, ...]: ...

    def list_activation_events(
        self, kb_id: str, *, limit: int
    ) -> tuple[KnowledgeBaseActivationEvent, ...]: ...

    def get_activation_event(
        self, kb_id: str, activation_event_id: str
    ) -> KnowledgeBaseActivationEvent | None: ...

    def activate_release_cas(
        self,
        kb_id: str,
        event: KnowledgeBaseActivationEvent,
        *,
        expected_active_release_id: str | None,
        authorization: KnowledgeBaseReleaseAuthorizationBinding,
    ) -> KnowledgeBaseActivationEvent:
        """Revalidate and atomically switch pointer, append event, and audit."""
