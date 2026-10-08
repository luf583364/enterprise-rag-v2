"""Deterministic semantic deduplication for admitted Evidence items."""

from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from app.domain.agent_run.evidence import (
    EvidenceDuplicateGroup,
    GovernedEvidenceItem,
)
from app.domain.agent_run.execution_result import (
    Freshness,
    RuntimeRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.evidence.candidates import CandidateContent
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

EVIDENCE_DEDUPLICATION_RESULT_SCHEMA_VERSION = "evidence-deduplication-result.v1"


class EvidenceDeduplicationResult(ContractModel):
    schema_version: Literal[EVIDENCE_DEDUPLICATION_RESULT_SCHEMA_VERSION] = (
        EVIDENCE_DEDUPLICATION_RESULT_SCHEMA_VERSION
    )
    input_item_ids: tuple[str, ...]
    retained_items: tuple[GovernedEvidenceItem, ...]
    duplicate_groups: tuple[EvidenceDuplicateGroup, ...]

    @model_validator(mode="after")
    def _every_input_is_retained_or_deduplicated(self) -> "EvidenceDeduplicationResult":
        if len(self.input_item_ids) != len(set(self.input_item_ids)):
            raise ValueError("deduplication input Evidence IDs must be unique")
        retained = {item.evidence_id for item in self.retained_items}
        duplicates = {
            evidence_id
            for group in self.duplicate_groups
            for evidence_id in group.duplicate_evidence_ids
        }
        if retained & duplicates or retained | duplicates != set(self.input_item_ids):
            raise ValueError("deduplication must account for every input exactly once")
        return self


def deduplicate_evidence(
    items: tuple[GovernedEvidenceItem, ...],
    *,
    preferred_evidence_ids: tuple[str, ...] = (),
) -> EvidenceDeduplicationResult:
    """Collapse semantic duplicates without merging different requirements/scopes."""

    preferred = set(preferred_evidence_ids)
    groups: dict[str, list[GovernedEvidenceItem]] = {}
    for item in items:
        groups.setdefault(_semantic_key(item), []).append(item)

    retained: list[GovernedEvidenceItem] = []
    duplicates: list[EvidenceDuplicateGroup] = []
    for semantic_key in sorted(groups):
        ordered = sorted(
            groups[semantic_key],
            key=lambda item: (item.evidence_id not in preferred, item.evidence_id),
        )
        representative = ordered[0]
        retained.append(representative)
        if len(ordered) > 1:
            duplicate_ids = tuple(item.evidence_id for item in ordered[1:])
            group_fingerprint = canonical_sha256(
                {
                    "semantic_key": semantic_key,
                    "representative": representative.evidence_id,
                    "duplicates": duplicate_ids,
                }
            )
            duplicates.append(
                EvidenceDuplicateGroup(
                    group_id=f"duplicate-{group_fingerprint[:24]}",
                    requirement_id=(representative.candidate.requirement_binding.requirement_id),
                    semantic_key=semantic_key,
                    representative_evidence_id=representative.evidence_id,
                    duplicate_evidence_ids=duplicate_ids,
                )
            )

    return EvidenceDeduplicationResult(
        input_item_ids=tuple(sorted(item.evidence_id for item in items)),
        retained_items=tuple(sorted(retained, key=lambda item: item.evidence_id)),
        duplicate_groups=tuple(sorted(duplicates, key=lambda item: item.group_id)),
    )


def _semantic_key(item: GovernedEvidenceItem) -> str:
    candidate = item.candidate
    binding = candidate.requirement_binding
    return evidence_semantic_key(
        requirement_id=binding.requirement_id,
        evidence_kind=binding.evidence_kind,
        subject_refs=binding.subject_refs,
        entity_refs=candidate.entity_refs,
        temporal_scope=candidate.temporal_scope,
        freshness=candidate.freshness,
        provenance=candidate.provenance,
        content=candidate.content,
        grant_hash=candidate.scope_grant_ref.grant_hash,
        runtime_ref=candidate.runtime_ref,
    )


def evidence_semantic_key(
    *,
    requirement_id: str,
    evidence_kind: str,
    subject_refs: tuple[str, ...],
    entity_refs: tuple[str, ...],
    temporal_scope: TemporalScope,
    freshness: Freshness,
    provenance: tuple[SourceProvenance, ...],
    content: CandidateContent,
    grant_hash: str,
    runtime_ref: RuntimeRef,
) -> str:
    """One semantic identity projection shared by legacy and Goal Evidence."""
    return canonical_sha256(
        {
            "requirement_id": requirement_id,
            "evidence_kind": evidence_kind,
            "subject_refs": subject_refs,
            "entity_refs": entity_refs,
            "temporal_scope": temporal_scope.model_dump(mode="json"),
            "freshness": freshness.model_dump(mode="json"),
            "provenance": tuple(source.model_dump(mode="json") for source in provenance),
            "content": content.model_dump(mode="json"),
            "grant_hash": grant_hash,
            "runtime_data_profile_id": runtime_ref.runtime_data_profile_id,
            "runtime_data_profile_version": runtime_ref.runtime_data_profile_version,
        }
    )
