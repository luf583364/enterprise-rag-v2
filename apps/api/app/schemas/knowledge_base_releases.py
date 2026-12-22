"""Request-only schemas for authenticated knowledge-base operations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.knowledge_base.change_jobs import (
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeJobLease,
)
from app.domain.knowledge_base.releases import KnowledgeBaseProfileDraft
from app.domain.knowledge_base.business_date_review import DocumentTitleAliasV1, ValidityTerm
from app.domain.query_routing.query_envelope import ContractModel


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimChangeJobsRequest(_Request):
    kb_id: str = Field(min_length=1, max_length=64)
    worker_id: str = Field(min_length=1, max_length=256)
    limit: int = Field(default=1, ge=1, le=20)


class RetryChangeJobRequest(_Request):
    worker_id: str = Field(min_length=1, max_length=256)
    lease_id: str = Field(min_length=1, max_length=256)
    fencing_token: int = Field(ge=1, le=20)


class RecoverChangeJobsRequest(_Request):
    kb_id: str = Field(min_length=1, max_length=64)
    limit: int = Field(default=100, ge=1, le=100)


class ReleaseSwitchRequest(_Request):
    release_id: str = Field(min_length=1, max_length=256)
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=512)


class CreateKnowledgeBaseProfileDraftBody(_Request):
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4_000)
    routing_terms: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)


class KnowledgeBaseProfileDraftResponse(ContractModel):
    """Safe operator projection with the exact hash required for publication."""

    schema_version: Literal["knowledge-base-profile-draft-response.v1"] = (
        "knowledge-base-profile-draft-response.v1"
    )
    profile_draft_id: str = Field(min_length=1, max_length=256)
    kb_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4_000)
    routing_terms: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime
    created_by: str = Field(min_length=1, max_length=256)
    draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_domain(cls, draft: KnowledgeBaseProfileDraft) -> "KnowledgeBaseProfileDraftResponse":
        return cls(
            profile_draft_id=draft.profile_draft_id,
            kb_id=draft.kb_id,
            name=draft.name,
            description=draft.description,
            routing_terms=draft.routing_terms,
            business_domains=draft.business_domains,
            entity_types=draft.entity_types,
            created_at=draft.created_at,
            created_by=draft.created_by,
            draft_hash=draft.draft_hash,
        )


class PublishKnowledgeBaseProfileVersionBody(_Request):
    profile_draft_id: str = Field(min_length=1, max_length=256)
    expected_profile_draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    human_confirmed: Literal[True]
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)


class BuildKnowledgeBaseCandidateIndexesBody(_Request):
    content_version_id: str = Field(min_length=1, max_length=256)
    expected_content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_access_snapshot_id: str = Field(min_length=1, max_length=256)
    network_mode: Literal["intranet", "connected"]
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)


class BuildKnowledgeBaseReleaseBody(_Request):
    content_version_id: str = Field(min_length=1, max_length=256)
    document_index_version_id: str = Field(min_length=1, max_length=256)
    table_fact_index_version_id: str = Field(min_length=1, max_length=256)
    profile_version_id: str = Field(min_length=1, max_length=256)
    profile_index_version_id: str = Field(min_length=1, max_length=256)
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)


class FirstReleaseProfileBody(_Request):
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


class PublishDocumentBusinessDateBody(_Request):
    document_id: str = Field(min_length=1, max_length=256)
    revision_id: str = Field(min_length=1, max_length=256)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    effective_date: date
    validity_term: ValidityTerm | None = None


class PublishDocumentTopicsBody(_Request):
    document_id: str = Field(min_length=1, max_length=256)
    revision_id: str = Field(min_length=1, max_length=256)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    topics: tuple[str, ...] = Field(min_length=1, max_length=32)


class PublishKnowledgeBaseBody(_Request):
    expected_active_release_id: str | None = Field(max_length=256)
    expected_row_version: int = Field(ge=0)
    expected_content_version_id: str = Field(min_length=1, max_length=256)
    expected_content_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_access_snapshot_id: str = Field(min_length=1, max_length=256)
    network_mode: Literal["intranet", "connected"]
    reason: str = Field(min_length=1, max_length=512)
    first_release_profile: FirstReleaseProfileBody | None = None
    business_dates: tuple[PublishDocumentBusinessDateBody, ...] = Field(
        default_factory=tuple, max_length=1_000
    )
    document_title: DocumentTitleAliasV1 | None = None
    document_topics: tuple[PublishDocumentTopicsBody, ...] = Field(
        default_factory=tuple, max_length=1_000
    )


class ImportLegacyKnowledgeBaseFilesBody(_Request):
    expected_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class SafeChangeJobErrorResponse(ContractModel):
    code: str = Field(min_length=1, max_length=128)
    message_key: str = Field(min_length=1, max_length=256)
    retryable: bool


class KnowledgeBaseChangeJobResponse(ContractModel):
    """Safe operations projection; request payload and idempotency data stay server-side."""

    schema_version: Literal["knowledge-base-change-job-response.v1"] = (
        "knowledge-base-change-job-response.v1"
    )
    change_job_id: str = Field(min_length=1, max_length=256)
    kb_id: str = Field(min_length=1, max_length=64)
    target_document_id: str = Field(min_length=1, max_length=256)
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    change_type: Literal[
        "add_document",
        "replace_document",
        "rename_document",
        "set_document_enabled",
        "delete_document",
        "restore_document",
    ]
    attempt_count: int = Field(ge=0, le=20)
    max_attempts: int = Field(ge=1, le=20)
    base_content_version_id: str | None = Field(default=None, max_length=256)
    result_content_version_id: str | None = Field(default=None, max_length=256)
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: SafeChangeJobErrorResponse | None = None

    @classmethod
    def from_domain(cls, job: KnowledgeBaseChangeJob) -> "KnowledgeBaseChangeJobResponse":
        return cls(
            change_job_id=job.change_job_id,
            kb_id=job.kb_id,
            target_document_id=job.change.document_id,
            status=job.status,
            change_type=job.change.change_type,
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            base_content_version_id=job.base_content_version_id,
            result_content_version_id=job.result_content_version_id,
            created_at=job.created_at,
            updated_at=job.updated_at,
            started_at=job.started_at,
            completed_at=job.completed_at,
            error=(
                SafeChangeJobErrorResponse(
                    code=job.error.code,
                    message_key=job.error.message_key,
                    retryable=job.error.retryable,
                )
                if job.error is not None
                else None
            ),
        )


class KnowledgeBaseChangeJobLeaseResponse(ContractModel):
    schema_version: Literal["knowledge-base-change-job-lease-response.v1"] = (
        "knowledge-base-change-job-lease-response.v1"
    )
    lease_id: str = Field(min_length=1, max_length=256)
    worker_id: str = Field(min_length=1, max_length=256)
    job: KnowledgeBaseChangeJobResponse
    fencing_token: int = Field(ge=1, le=20)
    claimed_at: datetime
    expires_at: datetime

    @classmethod
    def from_domain(
        cls, lease: KnowledgeBaseChangeJobLease
    ) -> "KnowledgeBaseChangeJobLeaseResponse":
        return cls(
            lease_id=lease.lease_id,
            worker_id=lease.worker_id,
            job=KnowledgeBaseChangeJobResponse.from_domain(lease.job),
            fencing_token=lease.fencing_token,
            claimed_at=lease.claimed_at,
            expires_at=lease.expires_at,
        )
