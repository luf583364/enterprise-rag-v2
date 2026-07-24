"""Requirement coverage calculation over admitted, deduplicated Evidence."""

from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from app.domain.agent_run.evidence import (
    EvidenceConflict,
    EvidenceRequirementSpec,
    GovernedEvidenceItem,
    RequirementCoverage,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

EVIDENCE_COVERAGE_RESULT_SCHEMA_VERSION = "evidence-coverage-result.v1"


class EvidenceCoverageResult(ContractModel):
    schema_version: Literal[EVIDENCE_COVERAGE_RESULT_SCHEMA_VERSION] = (
        EVIDENCE_COVERAGE_RESULT_SCHEMA_VERSION
    )
    requirement_ids: tuple[str, ...]
    coverage: tuple[RequirementCoverage, ...]

    @model_validator(mode="after")
    def _all_requirements_are_assessed_once(self) -> "EvidenceCoverageResult":
        coverage_ids = tuple(item.requirement_id for item in self.coverage)
        if len(self.requirement_ids) != len(set(self.requirement_ids)):
            raise ValueError("Evidence requirement IDs must be unique")
        if set(coverage_ids) != set(self.requirement_ids) or len(coverage_ids) != len(
            self.requirement_ids
        ):
            raise ValueError("every Evidence requirement needs one coverage result")
        return self


def calculate_requirement_coverage(
    requirements: tuple[EvidenceRequirementSpec, ...],
    items: tuple[GovernedEvidenceItem, ...],
    conflicts: tuple[EvidenceConflict, ...],
) -> EvidenceCoverageResult:
    """Never infer coverage from a candidate that misses any required binding."""

    records = tuple(
        _coverage_for(requirement, items, conflicts)
        for requirement in sorted(requirements, key=lambda item: item.requirement_id)
    )
    return EvidenceCoverageResult(
        requirement_ids=tuple(sorted(item.requirement_id for item in requirements)),
        coverage=records,
    )


def _coverage_for(
    requirement: EvidenceRequirementSpec,
    items: tuple[GovernedEvidenceItem, ...],
    conflicts: tuple[EvidenceConflict, ...],
) -> RequirementCoverage:
    same_requirement = tuple(
        item
        for item in items
        if item.candidate.requirement_binding.requirement_id
        == requirement.requirement_id
    )
    matching = tuple(
        item
        for item in same_requirement
        if item.candidate.requirement_binding.evidence_kind
        == requirement.evidence_kind
        and item.candidate.requirement_binding.subject_refs == requirement.subject_refs
    )
    mismatched = tuple(item for item in same_requirement if item not in matching)
    qualified = tuple(
        item for item in matching if not item.admission_limitation_codes
    )
    limited = tuple(item for item in matching if item.admission_limitation_codes)
    matching_ids = {item.evidence_id for item in matching}
    relevant_conflicts = tuple(
        conflict
        for conflict in conflicts
        if conflict.requirement_id == requirement.requirement_id
        and bool(set(conflict.item_ids) & matching_ids)
    )

    if relevant_conflicts:
        status = "conflicted"
        reasons = ("REQUIREMENT_HAS_UNRESOLVED_CONFLICT",)
    elif len(qualified) >= requirement.minimum_distinct_items:
        status = "covered"
        reasons = ("REQUIREMENT_COVERED",)
    elif limited:
        status = "limited"
        reasons = ("REQUIREMENT_ONLY_PARTIALLY_USABLE",)
    elif qualified:
        status = "insufficient"
        reasons = ("REQUIREMENT_DISTINCT_ITEM_COUNT_NOT_MET",)
    else:
        status = "missing"
        reasons = ("REQUIREMENT_HAS_NO_MATCHING_ADMITTED_EVIDENCE",)

    fingerprint = canonical_sha256(
        {
            "requirement": requirement.model_dump(mode="json"),
            "matching": tuple(sorted(item.evidence_id for item in matching)),
            "qualified": tuple(sorted(item.evidence_id for item in qualified)),
            "limited": tuple(sorted(item.evidence_id for item in limited)),
            "mismatched": tuple(sorted(item.evidence_id for item in mismatched)),
            "conflicts": tuple(sorted(item.conflict_id for item in relevant_conflicts)),
            "status": status,
        }
    )
    return RequirementCoverage(
        coverage_id=f"coverage-{fingerprint[:24]}",
        requirement_id=requirement.requirement_id,
        status=status,
        required_distinct_items=requirement.minimum_distinct_items,
        matching_item_ids=tuple(sorted(item.evidence_id for item in matching)),
        qualified_item_ids=tuple(sorted(item.evidence_id for item in qualified)),
        limited_item_ids=tuple(sorted(item.evidence_id for item in limited)),
        mismatched_item_ids=tuple(sorted(item.evidence_id for item in mismatched)),
        conflict_ids=tuple(sorted(item.conflict_id for item in relevant_conflicts)),
        reason_codes=reasons,
    )
