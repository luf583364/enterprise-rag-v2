"""Typed, content-bound request for targeted temporary-attachment retrieval."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.context.attachment_analysis import CHUNKER_VERSION
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS,
    ATTACHMENT_TARGETED_MAX_CALLS,
    ATTACHMENT_TARGETED_MAX_ELAPSED_MS,
    ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ATTACHMENT_TARGETED_EXECUTION_REQUEST_V1_SCHEMA_VERSION = (
    "attachment-targeted-execution-request.v1"
)


class _AttachmentTargetedExecutionRequestPayloadV1(ContractModel):
    schema_version: Literal["attachment-targeted-execution-request.v1"] = (
        ATTACHMENT_TARGETED_EXECUTION_REQUEST_V1_SCHEMA_VERSION
    )
    request_ref: RequestRef
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    goal_id: ContractId
    original_query: NonEmptyStr
    requirement_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    owner_session_binding_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunker_version: Literal["attachment-structural-chunker.v1"] = CHUNKER_VERSION
    chunk_target_tokens: Literal[2000] = ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS
    retrieval_policy_version: Literal["attachment-targeted-retrieval-policy.v1"] = (
        ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION
    )
    max_calls: Literal[1] = ATTACHMENT_TARGETED_MAX_CALLS
    max_elapsed_ms: Literal[60000] = ATTACHMENT_TARGETED_MAX_ELAPSED_MS
    max_parallel_nodes: Literal[1] = 1

    @field_validator("attachment_refs")
    @classmethod
    def _attachment_refs_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("targeted attachment execution refs must be sorted and unique")
        return value

    @field_validator("requirement_ids")
    @classmethod
    def _requirement_ids_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("targeted attachment execution requirement ids must be unique")
        return value


class AttachmentTargetedExecutionRequestV1(_AttachmentTargetedExecutionRequestPayloadV1):
    """Self-verifying request without attachment text or raw actor/session identity."""

    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AttachmentTargetedExecutionRequestV1":
        values.pop("content_hash", None)
        payload = _AttachmentTargetedExecutionRequestPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_matches_payload(self) -> "AttachmentTargetedExecutionRequestV1":
        payload = _AttachmentTargetedExecutionRequestPayloadV1.model_validate(
            self.model_dump(exclude={"content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("targeted attachment execution request content hash mismatch")
        return self


__all__ = [
    "ATTACHMENT_TARGETED_EXECUTION_REQUEST_V1_SCHEMA_VERSION",
    "AttachmentTargetedExecutionRequestV1",
]
