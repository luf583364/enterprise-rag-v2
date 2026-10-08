"""Evidence DTOs that keep facts, document excerpts and validation scope distinct."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.evidence.candidates import EvidenceCandidate
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class EvidenceAssemblyContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str
    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None


class EvidenceBundleItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    item_id: str = Field(default_factory=lambda: str(uuid4()))
    requirement_id: str
    item_type: Literal["fact_payload", "knowledge_excerpt"]
    tool_call_id: str
    node_id: str
    source_versions: dict[str, str]
    data_as_of: datetime
    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    content: dict[str, Any]
    content_hash: str


class EvidenceBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle_id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    items: list[EvidenceBundleItem] = Field(default_factory=list)
    requirement_coverage: dict[str, Literal["covered", "missing"]]
    tool_call_ids: list[str] = Field(default_factory=list)


GOVERNED_EVIDENCE_ITEM_SCHEMA_VERSION = "governed-evidence-item.v1"


class GovernedEvidenceItem(ContractModel):
    """One admitted candidate with immutable governance decision bindings."""

    schema_version: Literal[GOVERNED_EVIDENCE_ITEM_SCHEMA_VERSION] = (
        GOVERNED_EVIDENCE_ITEM_SCHEMA_VERSION
    )
    evidence_id: ContractId
    candidate: EvidenceCandidate
    admission_decision_ref: ContractId
    admission_decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance_assessment_ref: ContractId
    provenance_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    freshness_assessment_ref: ContractId
    freshness_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    admission_limitation_codes: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _ordinary_item_cannot_embed_restricted_content(self) -> "GovernedEvidenceItem":
        if self.candidate.data_classification == "restricted":
            raise ValueError("restricted candidate requires the restricted Evidence path")
        if len(self.admission_limitation_codes) != len(set(self.admission_limitation_codes)):
            raise ValueError("Evidence admission limitation codes must be unique")
        return self

    @property
    def evidence_hash(self) -> str:
        return canonical_sha256(self)


EVIDENCE_REQUIREMENT_SCHEMA_VERSION = "evidence-requirement.v1"
EVIDENCE_DUPLICATE_GROUP_SCHEMA_VERSION = "evidence-duplicate-group.v1"
EVIDENCE_CONFLICT_SCHEMA_VERSION = "evidence-conflict.v1"
EVIDENCE_COVERAGE_SCHEMA_VERSION = "evidence-coverage.v1"
GOVERNED_EVIDENCE_BUNDLE_SCHEMA_VERSION = "governed-evidence-bundle.v1"

CoverageStatus = Literal["covered", "limited", "insufficient", "conflicted", "missing"]


class EvidenceRequirementSpec(ContractModel):
    """Execution-neutral statement of what Evidence must actually cover."""

    schema_version: Literal[EVIDENCE_REQUIREMENT_SCHEMA_VERSION] = (
        EVIDENCE_REQUIREMENT_SCHEMA_VERSION
    )
    requirement_id: ContractId
    evidence_kind: NonEmptyStr
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    minimum_distinct_items: int = Field(ge=1)

    @model_validator(mode="after")
    def _subjects_are_unique(self) -> "EvidenceRequirementSpec":
        if len(self.subject_refs) != len(set(self.subject_refs)):
            raise ValueError("Evidence requirement subjects must be unique")
        return self


class EvidenceDuplicateGroup(ContractModel):
    schema_version: Literal[EVIDENCE_DUPLICATE_GROUP_SCHEMA_VERSION] = (
        EVIDENCE_DUPLICATE_GROUP_SCHEMA_VERSION
    )
    group_id: ContractId
    requirement_id: ContractId
    semantic_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    representative_evidence_id: ContractId
    duplicate_evidence_ids: tuple[ContractId, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _group_is_disjoint(self) -> "EvidenceDuplicateGroup":
        if len(self.duplicate_evidence_ids) != len(set(self.duplicate_evidence_ids)):
            raise ValueError("duplicate Evidence IDs must be unique")
        if self.representative_evidence_id in self.duplicate_evidence_ids:
            raise ValueError("duplicate group representative cannot duplicate itself")
        return self


class EvidenceConflict(ContractModel):
    schema_version: Literal[EVIDENCE_CONFLICT_SCHEMA_VERSION] = EVIDENCE_CONFLICT_SCHEMA_VERSION
    conflict_id: ContractId
    requirement_id: ContractId
    comparison_kind: Literal[
        "business_record",
        "metric_observation",
        "document_support",
        "public_web_support",
        "attachment_chunk_support",
        "attachment_retrieved_chunk_support",
        "context_reference",
    ]
    comparison_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_ids: tuple[ContractId, ...] = Field(min_length=2)
    reason_code: NonEmptyStr

    @model_validator(mode="after")
    def _items_are_unique(self) -> "EvidenceConflict":
        if len(self.item_ids) != len(set(self.item_ids)):
            raise ValueError("conflicting Evidence item IDs must be unique")
        return self


class RequirementCoverage(ContractModel):
    schema_version: Literal[EVIDENCE_COVERAGE_SCHEMA_VERSION] = EVIDENCE_COVERAGE_SCHEMA_VERSION
    coverage_id: ContractId
    requirement_id: ContractId
    status: CoverageStatus
    required_distinct_items: int = Field(ge=1)
    matching_item_ids: tuple[ContractId, ...] = ()
    qualified_item_ids: tuple[ContractId, ...] = ()
    limited_item_ids: tuple[ContractId, ...] = ()
    mismatched_item_ids: tuple[ContractId, ...] = ()
    conflict_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _status_matches_evidence(self) -> "RequirementCoverage":
        collections = (
            self.matching_item_ids,
            self.qualified_item_ids,
            self.limited_item_ids,
            self.mismatched_item_ids,
            self.conflict_ids,
            self.reason_codes,
        )
        if any(len(values) != len(set(values)) for values in collections):
            raise ValueError("Evidence coverage references and reasons must be unique")
        matching = set(self.matching_item_ids)
        qualified = set(self.qualified_item_ids)
        limited = set(self.limited_item_ids)
        if not qualified <= matching or not limited <= matching or qualified & limited:
            raise ValueError("coverage qualified/limited items must partition matching items")
        if self.status == "covered" and (
            len(qualified) < self.required_distinct_items or self.conflict_ids
        ):
            raise ValueError("covered requirement needs enough conflict-free qualified items")
        if self.status == "conflicted" and not self.conflict_ids:
            raise ValueError("conflicted coverage requires a conflict reference")
        if self.status == "missing" and matching:
            raise ValueError("missing coverage cannot contain matching items")
        if self.status == "limited" and (not limited or self.conflict_ids):
            raise ValueError("limited coverage requires limited items and no conflict")
        if self.status == "insufficient" and (
            not qualified
            or len(qualified) >= self.required_distinct_items
            or self.conflict_ids
            or limited
        ):
            raise ValueError("insufficient coverage requires too few qualified items only")
        return self


class GovernedEvidenceBundle(ContractModel):
    """Immutable Evidence snapshot consumed by the later sufficiency stage."""

    schema_version: Literal[GOVERNED_EVIDENCE_BUNDLE_SCHEMA_VERSION] = (
        GOVERNED_EVIDENCE_BUNDLE_SCHEMA_VERSION
    )
    bundle_id: ContractId
    revision: int = Field(ge=1)
    parent_bundle_ref: ArtifactRef | None = None
    admission_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    admission_result_hashes: tuple[str, ...] = ()
    batch_ref: ArtifactRef
    execution_batch_refs: tuple[ArtifactRef, ...] = ()
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    requirements: tuple[EvidenceRequirementSpec, ...]
    items: tuple[GovernedEvidenceItem, ...]
    duplicate_groups: tuple[EvidenceDuplicateGroup, ...] = ()
    conflicts: tuple[EvidenceConflict, ...] = ()
    requirement_coverage: tuple[RequirementCoverage, ...]
    empty_tool_call_ids: tuple[ContractId, ...] = ()
    non_candidate_tool_call_ids: tuple[ContractId, ...] = ()
    built_at: datetime

    @field_validator("built_at")
    @classmethod
    def _built_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence bundle timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _bundle_is_closed_and_revisioned(self) -> "GovernedEvidenceBundle":
        if (self.revision == 1) != (self.parent_bundle_ref is None):
            raise ValueError("only Evidence bundle revision 1 may omit its parent")
        if self.parent_bundle_ref is not None and (
            self.parent_bundle_ref.artifact_id != self.bundle_id
            or self.parent_bundle_ref.revision != self.revision - 1
        ):
            raise ValueError("Evidence parent must be the immediately previous revision")

        requirement_ids = [item.requirement_id for item in self.requirements]
        coverage_requirements = [item.requirement_id for item in self.requirement_coverage]
        item_ids = [item.evidence_id for item in self.items]
        duplicate_ids = [item.group_id for item in self.duplicate_groups]
        conflict_ids = [item.conflict_id for item in self.conflicts]
        groups = (
            requirement_ids,
            coverage_requirements,
            item_ids,
            duplicate_ids,
            conflict_ids,
            list(self.empty_tool_call_ids),
            list(self.non_candidate_tool_call_ids),
            list(self.admission_result_hashes),
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Evidence bundle IDs must be unique within each collection")
        if set(requirement_ids) != set(coverage_requirements):
            raise ValueError("every Evidence requirement needs exactly one coverage record")
        if set(self.empty_tool_call_ids) & set(self.non_candidate_tool_call_ids):
            raise ValueError("Evidence non-candidate call groups must be disjoint")
        if not self.admission_result_hashes or (
            self.admission_result_hash not in self.admission_result_hashes
        ):
            raise ValueError("current admission hash must be retained in Bundle lineage")
        batch_identities = [
            (item.artifact_id, item.revision, item.artifact_hash)
            for item in self.execution_batch_refs
        ]
        if len(batch_identities) != len(set(batch_identities)):
            raise ValueError("Evidence execution Batch refs must be unique")
        if self.batch_ref not in self.execution_batch_refs:
            raise ValueError("current Evidence Batch must be retained in Bundle lineage")

        retained = set(item_ids)
        removed_duplicates: set[str] = set()
        for group in self.duplicate_groups:
            if group.representative_evidence_id not in retained:
                raise ValueError("duplicate representative must be retained in the bundle")
            removed_duplicates.update(group.duplicate_evidence_ids)
        if retained & removed_duplicates:
            raise ValueError("deduplicated Evidence IDs cannot remain in bundle items")
        if any(not set(item.item_ids) <= retained for item in self.conflicts):
            raise ValueError("Evidence conflicts may reference retained items only")

        known_conflicts = set(conflict_ids)
        for coverage in self.requirement_coverage:
            refs = (
                set(coverage.matching_item_ids)
                | set(coverage.qualified_item_ids)
                | set(coverage.limited_item_ids)
                | set(coverage.mismatched_item_ids)
            )
            if not refs <= retained or not set(coverage.conflict_ids) <= known_conflicts:
                raise ValueError("Evidence coverage contains an unresolved bundle reference")

        for item in self.items:
            candidate = item.candidate
            if (
                ArtifactRef(
                    artifact_id=candidate.batch_id,
                    revision=candidate.batch_revision,
                    artifact_hash=candidate.batch_hash,
                )
                not in self.execution_batch_refs
                or candidate.request_ref != self.request_ref
                or candidate.scope_grant_ref != self.scope_grant_ref
                or candidate.runtime_ref != self.runtime_ref
            ):
                raise ValueError("Evidence bundle item refs must match bundle refs")
            if (
                candidate.plan_ref.route_plan_id != self.plan_ref.route_plan_id
                or candidate.plan_ref.route_plan_revision != self.plan_ref.route_plan_revision
                or candidate.plan_ref.route_plan_hash != self.plan_ref.route_plan_hash
                or candidate.plan_ref.execution_plan_id != self.plan_ref.execution_plan_id
                or candidate.plan_ref.execution_plan_revision
                > self.plan_ref.execution_plan_revision
            ):
                raise ValueError("Evidence item Plan lineage must resolve to Bundle plan")
        return self

    @property
    def bundle_hash(self) -> str:
        return canonical_sha256(self)
