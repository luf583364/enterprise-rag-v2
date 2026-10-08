"""Pure provenance verification for normalized Evidence candidates."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import SourceKind
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    AttachmentRetrievedChunkSupportContentV1,
    DocumentSupportContent,
    EvidenceCandidate,
    EvidenceCandidateKind,
    PublicWebSupportContentV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

PROVENANCE_ASSESSMENT_SCHEMA_VERSION = "evidence-provenance-assessment.v1"
PROVENANCE_POLICY_SCHEMA_VERSION = "evidence-provenance-policy.v1"


class ProvenanceRule(ContractModel):
    candidate_kind: EvidenceCandidateKind
    allowed_source_kinds: tuple[SourceKind, ...] = Field(min_length=1)
    require_snapshot_id: bool = False
    require_index_version: bool = False

    @field_validator("allowed_source_kinds")
    @classmethod
    def _source_kinds_are_unique(cls, value: tuple[SourceKind, ...]) -> tuple[SourceKind, ...]:
        if len(value) != len(set(value)):
            raise ValueError("provenance source kinds must be unique")
        return value


class EvidenceProvenancePolicy(ContractModel):
    schema_version: Literal[PROVENANCE_POLICY_SCHEMA_VERSION] = PROVENANCE_POLICY_SCHEMA_VERSION
    policy_id: ContractId
    policy_version: NonEmptyStr
    rules: tuple[ProvenanceRule, ...] = Field(min_length=1)
    max_future_skew_seconds: int = Field(default=30, ge=0, le=300)

    @model_validator(mode="after")
    def _rule_kinds_are_unique(self) -> "EvidenceProvenancePolicy":
        kinds = [rule.candidate_kind for rule in self.rules]
        if len(kinds) != len(set(kinds)):
            raise ValueError("provenance policy candidate kinds must be unique")
        return self

    @property
    def policy_hash(self) -> str:
        return canonical_sha256(self)


class ProvenanceAssessment(ContractModel):
    schema_version: Literal[PROVENANCE_ASSESSMENT_SCHEMA_VERSION] = (
        PROVENANCE_ASSESSMENT_SCHEMA_VERSION
    )
    assessment_id: ContractId
    candidate_id: ContractId
    status: Literal["verified", "rejected"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    provenance_hashes: tuple[str, ...] = Field(min_length=1)
    source_refs: tuple[NonEmptyStr, ...] = Field(min_length=1)
    policy_id: ContractId
    policy_version: NonEmptyStr
    assessed_at: datetime

    @field_validator("assessed_at")
    @classmethod
    def _assessed_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("provenance assessed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _assessment_sets_are_unique(self) -> "ProvenanceAssessment":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("provenance reason codes must be unique")
        if len(self.provenance_hashes) != len(set(self.provenance_hashes)):
            raise ValueError("provenance hashes must be unique")
        if len(self.source_refs) != len(set(self.source_refs)):
            raise ValueError("provenance source refs must be unique")
        return self

    @property
    def assessment_hash(self) -> str:
        return canonical_sha256(self)


def default_provenance_policy() -> EvidenceProvenancePolicy:
    """Return current contract-compatible source rules, not customer bindings."""

    return EvidenceProvenancePolicy(
        policy_id="evidence-provenance-default",
        policy_version="v1",
        rules=(
            ProvenanceRule(
                candidate_kind="business_record",
                allowed_source_kinds=("governed_database", "governed_api"),
                require_snapshot_id=True,
            ),
            ProvenanceRule(
                candidate_kind="metric_observation",
                allowed_source_kinds=(
                    "analytics_snapshot",
                    "governed_database",
                    "governed_api",
                ),
                require_snapshot_id=True,
            ),
            ProvenanceRule(
                candidate_kind="document_support",
                allowed_source_kinds=("knowledge_document", "vector_index"),
                require_index_version=True,
            ),
            ProvenanceRule(
                candidate_kind="public_web_support",
                allowed_source_kinds=("public_web",),
            ),
            ProvenanceRule(
                candidate_kind="attachment_chunk_support",
                allowed_source_kinds=("temporary_attachment",),
            ),
            ProvenanceRule(
                candidate_kind="attachment_retrieved_chunk_support",
                allowed_source_kinds=("temporary_attachment",),
            ),
            ProvenanceRule(
                candidate_kind="context_reference",
                allowed_source_kinds=("context_packet",),
                require_snapshot_id=True,
            ),
        ),
    )


def assess_provenance(
    candidate: EvidenceCandidate,
    policy: EvidenceProvenancePolicy,
    *,
    assessed_at: datetime,
) -> ProvenanceAssessment:
    _require_aware(assessed_at)
    rule = next(
        (item for item in policy.rules if item.candidate_kind == candidate.candidate_kind),
        None,
    )
    reasons: list[str] = []
    if rule is None:
        reasons.append("PROVENANCE_RULE_MISSING")
    for provenance in candidate.provenance:
        if provenance.release_id != candidate.runtime_ref.release_id:
            reasons.append("PROVENANCE_RELEASE_MISMATCH")
        if provenance.data_profile_id != candidate.runtime_ref.runtime_data_profile_id:
            reasons.append("PROVENANCE_DATA_PROFILE_MISMATCH")
        if provenance.data_profile_version != candidate.runtime_ref.runtime_data_profile_version:
            reasons.append("PROVENANCE_DATA_PROFILE_VERSION_MISMATCH")
        if rule is not None and provenance.source_kind not in rule.allowed_source_kinds:
            reasons.append("PROVENANCE_SOURCE_KIND_NOT_ALLOWED")
        if rule is not None and rule.require_snapshot_id and provenance.snapshot_id is None:
            reasons.append("PROVENANCE_SNAPSHOT_REQUIRED")
        if rule is not None and rule.require_index_version and provenance.index_version is None:
            reasons.append("PROVENANCE_INDEX_VERSION_REQUIRED")
        if provenance.retrieved_at > assessed_at + timedelta(
            seconds=policy.max_future_skew_seconds
        ):
            reasons.append("PROVENANCE_RETRIEVED_AT_IN_FUTURE")
    if isinstance(candidate.content, DocumentSupportContent):
        lineage = candidate.content.knowledge_base_lineage
        if lineage is not None:
            expected_index_version = (
                lineage.document_index_version_id
                if lineage.source_kind == "chunk"
                else lineage.table_fact_index_version_id
            )
            if not any(
                provenance.index_version == expected_index_version
                and provenance.document_id == lineage.document_id
                for provenance in candidate.provenance
            ):
                reasons.append("KNOWLEDGE_BASE_LINEAGE_PROVENANCE_MISMATCH")
    if isinstance(candidate.content, PublicWebSupportContentV1):
        public_web_sources = tuple(
            item for item in candidate.provenance if item.source_kind == "public_web"
        )
        fetched_at = candidate.content.fetched_at
        if fetched_at is not None:
            if fetched_at > assessed_at + timedelta(seconds=policy.max_future_skew_seconds):
                reasons.append("PUBLIC_WEB_FETCHED_AT_IN_FUTURE")
            if public_web_sources and all(
                fetched_at > item.retrieved_at + timedelta(seconds=policy.max_future_skew_seconds)
                for item in public_web_sources
            ):
                reasons.append("PUBLIC_WEB_FETCH_AFTER_PROVENANCE_RETRIEVAL")
    if isinstance(candidate.content, AttachmentChunkSupportContentV1):
        source_versions = {item.source_version for item in candidate.provenance}
        if candidate.content.manifest_set_hash not in source_versions:
            reasons.append("ATTACHMENT_MANIFEST_SET_PROVENANCE_MISMATCH")
        if candidate.content.chunker_version not in source_versions:
            reasons.append("ATTACHMENT_CHUNKER_PROVENANCE_MISMATCH")
    if isinstance(candidate.content, AttachmentRetrievedChunkSupportContentV1):
        source_versions = {item.source_version for item in candidate.provenance}
        if candidate.content.manifest_set_hash not in source_versions:
            reasons.append("ATTACHMENT_TARGETED_MANIFEST_SET_PROVENANCE_MISMATCH")
        if candidate.content.retrieval_universe_hash not in source_versions:
            reasons.append("ATTACHMENT_TARGETED_UNIVERSE_PROVENANCE_MISMATCH")
        if candidate.content.retrieval_policy_version not in source_versions:
            reasons.append("ATTACHMENT_TARGETED_POLICY_PROVENANCE_MISMATCH")
        if not any(
            item.source_kind == "temporary_attachment"
            and item.index_version == candidate.content.index_content_hash
            for item in candidate.provenance
        ):
            reasons.append("ATTACHMENT_TARGETED_INDEX_PROVENANCE_MISMATCH")
    unique_reasons = tuple(dict.fromkeys(reasons))
    status = "rejected" if unique_reasons else "verified"
    if not unique_reasons:
        unique_reasons = ("PROVENANCE_VERIFIED",)
    provenance_hashes = tuple(item.provenance_hash for item in candidate.provenance)
    source_refs = tuple(
        f"{item.source_kind}:{item.source_id}@{item.source_version}#{item.provenance_hash[:12]}"
        for item in candidate.provenance
    )
    fingerprint = canonical_sha256(
        {
            "candidate_id": candidate.candidate_id,
            "candidate_hash": candidate.candidate_hash,
            "policy_hash": policy.policy_hash,
            "assessed_at": assessed_at.isoformat(),
            "status": status,
            "reason_codes": unique_reasons,
            "provenance_hashes": provenance_hashes,
        }
    )
    return ProvenanceAssessment(
        assessment_id=f"provenance-{fingerprint[:24]}",
        candidate_id=candidate.candidate_id,
        status=status,
        reason_codes=unique_reasons,
        provenance_hashes=provenance_hashes,
        source_refs=source_refs,
        policy_id=policy.policy_id,
        policy_version=policy.policy_version,
        assessed_at=assessed_at,
    )


def _require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("assessment timestamp must be timezone-aware")
