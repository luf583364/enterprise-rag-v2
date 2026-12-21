"""Private, versioned bindings for actor/session-owned chat attachments."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

TEMPORARY_ATTACHMENT_MANIFEST_BINDING_V1_SCHEMA_VERSION = "temporary-attachment-manifest-binding.v1"
TEMPORARY_ATTACHMENT_SCOPE_RESOLUTION_V1_SCHEMA_VERSION = "temporary-attachment-scope-resolution.v1"
TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL = "knowledge.attachment_full_text_analysis"
TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID = "attachment_full_text_analysis.v1"
TEMPORARY_ATTACHMENT_TARGETED_GOAL = "knowledge.attachment_targeted_question"
NATIVE_ATTACHMENT_OUTPUT_INTENTS = ("answer", "list", "summary")
TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID = "attachment_targeted_retrieval.v1"
TEMPORARY_ATTACHMENT_SOURCE_ID = "temporary-chat-attachment-store-v1"
ATTACHMENT_MANIFEST_SET_HASH_INPUT = "attachment_manifest_set_hash"
ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT = "attachment_execution_request_hash"
ATTACHMENT_ROUTE_PLAN_HASH_INPUT = "attachment_route_plan_hash"
ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT = "attachment_owner_session_binding_hash"
ATTACHMENT_CHUNKER_VERSION_INPUT = "attachment_chunker_version"
ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT = "attachment_chunk_target_tokens"
ATTACHMENT_FULL_TEXT_MAX_CALLS = 1
ATTACHMENT_FULL_TEXT_MAX_ELAPSED_MS = 60_000
ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS = 2_000
ATTACHMENT_TARGETED_MAX_CALLS = 1
ATTACHMENT_TARGETED_MAX_ELAPSED_MS = 60_000
ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS = 2_000
ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION = "attachment-targeted-retrieval-policy.v1"

TemporaryAttachmentScopeReasonCode = Literal[
    "TEMPORARY_ATTACHMENT_SCOPE_INVALID",
    "TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE",
    "TEMPORARY_ATTACHMENT_MANIFEST_INVALID",
]


class TemporaryAttachmentManifestBindingV1(ContractModel):
    """A content-versioned, ownership-opaque reference to one temporary attachment."""

    schema_version: Literal[TEMPORARY_ATTACHMENT_MANIFEST_BINDING_V1_SCHEMA_VERSION] = (
        TEMPORARY_ATTACHMENT_MANIFEST_BINDING_V1_SCHEMA_VERSION
    )
    attachment_ref: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_truncated: bool
    owner_session_binding_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class TemporaryAttachmentScopeResolutionV1(ContractModel):
    """The sealed, ordered attachment scope supplied to one execution plan."""

    schema_version: Literal[TEMPORARY_ATTACHMENT_SCOPE_RESOLUTION_V1_SCHEMA_VERSION] = (
        TEMPORARY_ATTACHMENT_SCOPE_RESOLUTION_V1_SCHEMA_VERSION
    )
    manifest_bindings: tuple[TemporaryAttachmentManifestBindingV1, ...] = Field(
        min_length=1,
        max_length=32,
    )
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("manifest_bindings")
    @classmethod
    def _bindings_are_sorted_and_unique(
        cls,
        value: tuple[TemporaryAttachmentManifestBindingV1, ...],
    ) -> tuple[TemporaryAttachmentManifestBindingV1, ...]:
        refs = tuple(binding.attachment_ref for binding in value)
        if refs != tuple(sorted(set(refs))):
            raise ValueError("temporary attachment bindings must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _manifest_set_hash_matches_bindings(self) -> "TemporaryAttachmentScopeResolutionV1":
        if self.manifest_set_hash != temporary_attachment_manifest_set_hash(self.manifest_bindings):
            raise ValueError("temporary attachment manifest set hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        manifest_bindings: tuple[TemporaryAttachmentManifestBindingV1, ...],
    ) -> "TemporaryAttachmentScopeResolutionV1":
        return cls(
            manifest_bindings=manifest_bindings,
            manifest_set_hash=temporary_attachment_manifest_set_hash(manifest_bindings),
        )


def owner_session_binding_hash(*, actor_id: str, session_id: str) -> str:
    """Derive a non-reversible plan binding without serializing either identity value."""

    return canonical_sha256(
        {
            "schema_version": "temporary-attachment-owner-session-binding.v1",
            "actor_id": actor_id,
            "session_id": session_id,
        }
    )


def temporary_attachment_manifest_set_hash(
    bindings: tuple[TemporaryAttachmentManifestBindingV1, ...],
) -> str:
    """Hash the complete ordered manifest set used by a single execution."""

    return canonical_sha256(
        {
            "schema_version": TEMPORARY_ATTACHMENT_SCOPE_RESOLUTION_V1_SCHEMA_VERSION,
            "manifest_bindings": tuple(binding.model_dump(mode="json") for binding in bindings),
        }
    )
