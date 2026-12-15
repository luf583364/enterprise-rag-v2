"""Typed, replay-safe change-job contracts for knowledge-base writes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, field_validator, model_validator

from app.domain.knowledge_base.documents import DocumentId, KnowledgeBaseId
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class AddDocumentChange(ContractModel):
    change_type: Literal["add_document"] = "add_document"
    document_id: DocumentId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    display_name: NonEmptyStr = Field(max_length=512)


class ReplaceDocumentChange(ContractModel):
    change_type: Literal["replace_document"] = "replace_document"
    document_id: DocumentId
    base_revision_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _revision_advances(self) -> "ReplaceDocumentChange":
        if self.base_revision_id == self.revision_id:
            raise ValueError("replacement revision must differ from base_revision_id")
        return self


class RenameDocumentChange(ContractModel):
    change_type: Literal["rename_document"] = "rename_document"
    document_id: DocumentId
    display_name: NonEmptyStr = Field(max_length=512)


class SetDocumentEnabledChange(ContractModel):
    change_type: Literal["set_document_enabled"] = "set_document_enabled"
    document_id: DocumentId
    enabled: bool


class DeleteDocumentChange(ContractModel):
    change_type: Literal["delete_document"] = "delete_document"
    document_id: DocumentId


class RestoreDocumentChange(ContractModel):
    change_type: Literal["restore_document"] = "restore_document"
    document_id: DocumentId
    source_content_version_id: ContractId


KnowledgeBaseChangeSpec: TypeAlias = Annotated[
    AddDocumentChange
    | ReplaceDocumentChange
    | RenameDocumentChange
    | SetDocumentEnabledChange
    | DeleteDocumentChange
    | RestoreDocumentChange,
    Field(discriminator="change_type"),
]


class SafeChangeJobError(ContractModel):
    code: NonEmptyStr = Field(max_length=128, pattern=r"^[A-Z][A-Z0-9_]*$")
    message_key: NonEmptyStr = Field(max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    retryable: bool = False
    internal_error_ref: ContractId | None = None


class KnowledgeBaseChangeJob(ContractModel):
    schema_version: Literal["knowledge-base-change-job.v1"] = "knowledge-base-change-job.v1"
    change_job_id: ContractId
    kb_id: KnowledgeBaseId
    idempotency_key: NonEmptyStr = Field(max_length=256)
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    change: KnowledgeBaseChangeSpec
    attempt_count: int = Field(ge=0)
    max_attempts: int = Field(ge=1, le=20)
    base_content_version_id: ContractId | None = None
    result_content_version_id: ContractId | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: SafeChangeJobError | None = None

    @field_validator("created_at", "updated_at", "started_at", "completed_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            field_name = getattr(info, "field_name", "timestamp")
            raise ValueError(f"{field_name} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_valid(self) -> "KnowledgeBaseChangeJob":
        if self.attempt_count > self.max_attempts:
            raise ValueError("attempt_count cannot exceed max_attempts")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if self.started_at is not None and self.started_at < self.created_at:
            raise ValueError("started_at cannot precede created_at")
        if self.started_at is not None and self.updated_at < self.started_at:
            raise ValueError("updated_at cannot precede started_at")
        if self.completed_at is not None and self.completed_at < self.created_at:
            raise ValueError("completed_at cannot precede created_at")
        if self.completed_at is not None and self.started_at is not None:
            if self.completed_at < self.started_at:
                raise ValueError("completed_at cannot precede started_at")
        if self.completed_at is not None and self.updated_at < self.completed_at:
            raise ValueError("updated_at cannot precede completed_at")
        if self.status != "succeeded" and self.result_content_version_id is not None:
            raise ValueError("only succeeded job can carry a result content version")
        if self.change.change_type == "add_document":
            if self.base_content_version_id is not None:
                raise ValueError("add_document cannot carry base_content_version_id")
        elif self.base_content_version_id is None:
            raise ValueError(
                "replace, rename, set-enabled, and delete require job.base_content_version_id"
            )
        if self.status == "queued":
            if (
                self.started_at is not None
                or self.completed_at is not None
                or self.error is not None
            ):
                raise ValueError("queued job cannot have execution state")
        elif self.status == "running":
            if self.started_at is None or self.completed_at is not None or self.error is not None:
                raise ValueError("running job requires only started_at")
        elif self.status == "succeeded":
            if self.started_at is None or self.completed_at is None:
                raise ValueError("succeeded job requires start and completion timestamps")
            if self.result_content_version_id is None or self.error is not None:
                raise ValueError("succeeded job requires a result and no error")
        elif self.status == "failed":
            if self.completed_at is None or self.error is None:
                raise ValueError("failed job requires completed_at and a safe error")
            if self.error.retryable and self.attempt_count < self.max_attempts:
                raise ValueError(
                    "retryable job cannot become failed before attempt_count reaches max_attempts"
                )
        else:
            if self.completed_at is None:
                raise ValueError("cancelled job requires completed_at")
            if self.error is not None:
                raise ValueError("cancelled job cannot carry an error")
        return self

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)


class KnowledgeBaseChangeJobLease(ContractModel):
    """One bounded worker claim; attempt_count is the fencing token."""

    schema_version: Literal["knowledge-base-change-job-lease.v1"] = (
        "knowledge-base-change-job-lease.v1"
    )
    lease_id: ContractId
    worker_id: ContractId
    job: KnowledgeBaseChangeJob
    fencing_token: int = Field(ge=1, le=20)
    claimed_at: datetime
    expires_at: datetime

    @field_validator("claimed_at", "expires_at")
    @classmethod
    def _lease_timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            field_name = getattr(info, "field_name", "timestamp")
            raise ValueError(f"{field_name} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _lease_matches_attempt(self) -> "KnowledgeBaseChangeJobLease":
        if self.job.status != "running":
            raise ValueError("leased job must be running")
        if self.fencing_token != self.job.attempt_count:
            raise ValueError("lease fencing token must equal job attempt_count")
        if self.expires_at <= self.claimed_at:
            raise ValueError("lease expiry must follow claim time")
        return self
