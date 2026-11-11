"""Delivery planning v2 for the version-closed five-layer runtime.

Delivery V2 reuses V1 presentation value objects and only selects identifiers
that already exist in Verified Analysis, Analysis Output, or the Evidence-owned
Citation Catalog.  Runtime lineage is never copied into a free-form Delivery
field; it remains resolvable through ``analysis_output_ref``.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    AnalysisOutputRefV2,
)
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.delivery_v1 import (
    ArtifactPolicyV1,
    DeliveryFormat,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    DeliverySurface,
)
from app.domain.agent_run.evidence_v2 import (
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.evidence_v3 import (
    CitationCatalog,
    GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION,
    revalidate_citation_catalog,
)
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

DELIVERY_CONTENT_INVENTORY_V2 = "delivery-content-inventory.v2"
DELIVERY_PLAN_REQUEST_V2 = "delivery-plan-request.v2"
DELIVERY_PLAN_V2 = "delivery-plan.v2"
DELIVERY_PLAN_RESULT_V2 = "delivery-plan-result.v2"
DELIVERY_STATE_PROJECTION_V2 = "delivery-state-projection.v2"
VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION = "verified-analysis-snapshot.v3"

DeliveryResultOutcomeV2 = Literal["planned", "planned_degraded", "not_deliverable", "refused"]

__all__ = [
    "DELIVERY_CONTENT_INVENTORY_V2",
    "DELIVERY_PLAN_REQUEST_V2",
    "DELIVERY_PLAN_RESULT_V2",
    "DELIVERY_PLAN_V2",
    "DELIVERY_STATE_PROJECTION_V2",
    "DeliveryContentInventoryV2",
    "DeliveryPlanRefV2",
    "DeliveryPlanRequestV2",
    "DeliveryPlanResultRefV2",
    "DeliveryPlanResultV2",
    "DeliveryPlanV2",
    "DeliveryStateProjectionV2",
]


class DeliveryContentInventoryV2(ContractModel):
    """Resolved allowlist of IDs that Delivery may select, never reinterpret."""

    schema_version: Literal[DELIVERY_CONTENT_INVENTORY_V2] = DELIVERY_CONTENT_INVENTORY_V2
    verified_snapshot_ref: VersionedArtifactRefV1
    evidence_bundle_ref: VersionedArtifactRefV1
    claim_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    data_view_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    comparison_matrix_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    calculation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    limitation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)

    @classmethod
    def from_sources(
        cls,
        *,
        snapshot: VerifiedAnalysisSnapshotV3,
        analysis_output: AnalysisOutputEnvelopeV2,
        citation_catalog: CitationCatalog,
    ) -> "DeliveryContentInventoryV2":
        citation_catalog = revalidate_citation_catalog(citation_catalog)
        if snapshot.to_ref() != analysis_output.verified_snapshot_ref:
            raise ValueError("Delivery inventory snapshot ref must match Analysis output")
        if snapshot != analysis_output.verified_snapshot:
            raise ValueError("Delivery inventory snapshot must match embedded Analysis output")
        if snapshot.request_ref != analysis_output.request_ref:
            raise ValueError("Delivery inventory request lineage mismatch")
        if snapshot.plan_ref != analysis_output.plan_ref:
            raise ValueError("Delivery inventory plan lineage mismatch")
        if snapshot.evidence_bundle_ref != citation_catalog.bundle_ref:
            raise ValueError("Delivery inventory Citation Catalog lineage mismatch")
        if snapshot.analysis_input.evidence != citation_catalog.bundle:
            raise ValueError("Delivery inventory Citation Catalog Bundle content mismatch")
        bundle = citation_catalog.bundle
        closure_pairs = (
            (bundle.request_ref, analysis_output.request_ref, "request"),
            (bundle.plan_ref, analysis_output.plan_ref, "plan"),
            (bundle.scope_grant_ref, analysis_output.scope_grant_ref, "ScopeGrant"),
            (bundle.runtime_lineage_ref, analysis_output.runtime_ref, "runtime"),
            (bundle.directive_ref, snapshot.analysis_directive_ref, "Directive"),
        )
        for actual, expected, label in closure_pairs:
            if actual.model_dump(mode="json") != expected.model_dump(mode="json"):
                raise ValueError(f"Delivery inventory {label} closure mismatch")
        snapshot_evidence_ids = {item.evidence_id for item in snapshot.evidence_refs}
        catalog_evidence_ids = {item.evidence_id for item in citation_catalog.citations}
        if not catalog_evidence_ids <= snapshot_evidence_ids:
            raise ValueError("Citation Catalog references undeclared snapshot Evidence")
        return cls(
            verified_snapshot_ref=snapshot.to_ref(),
            evidence_bundle_ref=snapshot.evidence_bundle_ref,
            claim_ids=tuple(
                item.claim_id for item in (*snapshot.verified_claims, *analysis_output.findings)
            ),
            data_view_ids=tuple(item.data_view_id for item in analysis_output.verified_data_views),
            comparison_matrix_ids=tuple(item.matrix_id for item in snapshot.comparison_matrices),
            calculation_ids=tuple(item.calculation_id for item in snapshot.calculations),
            limitation_ids=tuple(item.limitation_id for item in analysis_output.limitations),
            evidence_ids=tuple(item.evidence_id for item in citation_catalog.citations),
            citation_ids=tuple(item.citation_id for item in citation_catalog.citations),
        )

    @model_validator(mode="after")
    def _inventory_is_unique_and_versioned(self) -> "DeliveryContentInventoryV2":
        if (
            self.verified_snapshot_ref.artifact_schema_version
            != VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
        ):
            raise ValueError("Delivery inventory requires verified-analysis-snapshot.v3")
        if self.evidence_bundle_ref.artifact_schema_version not in {
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION,
        }:
            raise ValueError("Delivery inventory requires governed-evidence-bundle.v2")
        for values, label in (
            (self.claim_ids, "Claim"),
            (self.data_view_ids, "data view"),
            (self.comparison_matrix_ids, "comparison matrix"),
            (self.calculation_ids, "calculation"),
            (self.limitation_ids, "limitation"),
            (self.evidence_ids, "Evidence"),
            (self.citation_ids, "Citation"),
        ):
            _assert_unique(values, f"Delivery inventory {label} IDs")
        return self

    @property
    def inventory_hash(self) -> str:
        return canonical_sha256(self)


class DeliveryPlanRequestV2(ContractModel):
    schema_version: Literal[DELIVERY_PLAN_REQUEST_V2] = DELIVERY_PLAN_REQUEST_V2
    idempotency_key: NonEmptyStr
    analysis_output: AnalysisOutputEnvelopeV2
    analysis_output_ref: AnalysisOutputRefV2
    delivery_request: DeliveryRequestV1
    citation_catalog: CitationCatalog
    content_inventory: DeliveryContentInventoryV2

    @field_validator("citation_catalog", mode="before")
    @classmethod
    def _revalidate_catalog(cls, value: object) -> object:
        return revalidate_citation_catalog(value)

    @model_validator(mode="after")
    def _request_lineage_and_inventory_match(self) -> "DeliveryPlanRequestV2":
        output = self.analysis_output
        inventory = self.content_inventory
        if output.to_ref() != self.analysis_output_ref:
            raise ValueError("Delivery plan request Analysis output ref mismatch")
        if output.request_ref != self.delivery_request.request_ref:
            raise ValueError("Delivery request lineage mismatch")
        if output.verified_snapshot_ref is None:
            raise ValueError("Delivery plan request requires deliverable Analysis output")
        if inventory.verified_snapshot_ref != output.verified_snapshot_ref:
            raise ValueError("Delivery content inventory snapshot ref mismatch")
        if output.verified_snapshot is None:
            raise ValueError("Delivery plan request requires embedded Verified Analysis")
        if (
            output.verified_snapshot.evidence_bundle_ref != self.citation_catalog.bundle_ref
            or output.verified_snapshot.analysis_input.evidence != self.citation_catalog.bundle
        ):
            raise ValueError("Delivery plan request Citation Catalog must match Verified Analysis")
        if inventory.verified_snapshot_ref != output.verified_snapshot.to_ref():
            raise ValueError("Delivery content inventory embedded snapshot mismatch")
        if inventory.evidence_bundle_ref != self.citation_catalog.bundle_ref:
            raise ValueError("Delivery content inventory Evidence Bundle ref mismatch")
        if set(inventory.data_view_ids) != {
            item.data_view_id for item in output.verified_data_views
        }:
            raise ValueError("Delivery content inventory data view IDs mismatch")
        if set(inventory.limitation_ids) != {item.limitation_id for item in output.limitations}:
            raise ValueError("Delivery content inventory limitation IDs mismatch")
        if set(inventory.evidence_ids) != {
            item.evidence_id for item in self.citation_catalog.citations
        }:
            raise ValueError("Delivery content inventory Evidence IDs mismatch")
        if set(inventory.citation_ids) != {
            item.citation_id for item in self.citation_catalog.citations
        }:
            raise ValueError("Delivery content inventory Citation IDs mismatch")
        view_evidence_ids, view_calculation_ids, view_matrix_ids = _data_view_bindings(output)
        if not view_evidence_ids <= set(inventory.evidence_ids):
            raise ValueError("Analysis data view references uncatalogued Evidence")
        if not view_calculation_ids <= set(inventory.calculation_ids):
            raise ValueError("Analysis data view references undeclared calculations")
        if not view_matrix_ids <= set(inventory.comparison_matrix_ids):
            raise ValueError("Analysis data view references undeclared comparison matrices")
        if self.delivery_request.requested_at < output.produced_at:
            raise ValueError("Delivery request cannot precede Analysis output")
        grant = output.scope_grant_ref
        if not grant.issued_at <= self.delivery_request.requested_at < grant.expires_at:
            raise ValueError("Delivery plan request requires an active ScopeGrant")
        return self

    @property
    def request_hash(self) -> str:
        return canonical_sha256(self)


class DeliveryPlanRefV2(VersionedArtifactRefV1):
    artifact_schema_version: Literal[DELIVERY_PLAN_V2]


class _DeliveryPlanPayloadV2(ContractModel):
    delivery_plan_id: ContractId
    revision: int = Field(default=1, ge=1)
    analysis_output_ref: AnalysisOutputRefV2
    analysis_output_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_ref: RequestRef
    content_inventory: DeliveryContentInventoryV2
    surface: DeliverySurface
    format: DeliveryFormat
    detail_level: Literal["concise", "standard", "detailed"]
    locale: NonEmptyStr
    timezone: NonEmptyStr
    sections: tuple[DeliverySectionSpecV1, ...] = Field(min_length=1, max_length=32)
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    artifact_policy: ArtifactPolicyV1 = Field(default_factory=ArtifactPolicyV1)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delivery plan created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _plan_is_ordered_and_selects_only_inventory(self) -> "_DeliveryPlanPayloadV2":
        if self.analysis_output_hash != self.analysis_output_ref.artifact_hash:
            raise ValueError("Delivery plan Analysis output ref/hash mismatch")
        _assert_unique((item.section_id for item in self.sections), "Delivery section IDs")
        orders = tuple(item.order for item in self.sections)
        _assert_unique(orders, "Delivery section order values")
        if orders != tuple(sorted(orders)):
            raise ValueError("Delivery sections must be sorted by order")
        _assert_unique(self.citation_ids, "Delivery plan Citation IDs")
        allowed = self.content_inventory
        for section in self.sections:
            binding = section.binding
            _assert_subset(binding.claim_ids, allowed.claim_ids, "Claim")
            _assert_subset(binding.data_view_ids, allowed.data_view_ids, "data view")
            _assert_subset(
                binding.comparison_matrix_ids,
                allowed.comparison_matrix_ids,
                "comparison matrix",
            )
            _assert_subset(binding.calculation_ids, allowed.calculation_ids, "calculation")
            _assert_subset(binding.limitation_ids, allowed.limitation_ids, "limitation")
            _assert_subset(binding.evidence_ids, allowed.evidence_ids, "Evidence")
        _assert_subset(self.citation_ids, allowed.citation_ids, "Citation")
        return self


class DeliveryPlanV2(_DeliveryPlanPayloadV2):
    schema_version: Literal[DELIVERY_PLAN_V2] = DELIVERY_PLAN_V2
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "DeliveryPlanV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DeliveryPlanPayloadV2(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "DeliveryPlanV2":
        payload = _DeliveryPlanPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Delivery plan v2 content hash mismatch")
        return self

    def to_ref(self) -> DeliveryPlanRefV2:
        return DeliveryPlanRefV2(
            artifact_id=self.delivery_plan_id,
            artifact_schema_version=DELIVERY_PLAN_V2,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class DeliveryPlanResultRefV2(VersionedArtifactRefV1):
    artifact_schema_version: Literal[DELIVERY_PLAN_RESULT_V2]


class _DeliveryPlanResultPayloadV2(ContractModel):
    result_id: ContractId
    revision: int = Field(default=1, ge=1)
    outcome: DeliveryResultOutcomeV2
    plan: DeliveryPlanV2 | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _outcome_matches_plan(self) -> "_DeliveryPlanResultPayloadV2":
        planned = self.outcome in {"planned", "planned_degraded"}
        if planned != (self.plan is not None):
            raise ValueError("planned Delivery result requires exactly one plan")
        _assert_unique(self.reason_codes, "Delivery result reason codes")
        return self


class DeliveryPlanResultV2(_DeliveryPlanResultPayloadV2):
    schema_version: Literal[DELIVERY_PLAN_RESULT_V2] = DELIVERY_PLAN_RESULT_V2
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "DeliveryPlanResultV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DeliveryPlanResultPayloadV2(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "DeliveryPlanResultV2":
        payload = _DeliveryPlanResultPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Delivery result v2 content hash mismatch")
        return self

    def to_ref(self) -> DeliveryPlanResultRefV2:
        return DeliveryPlanResultRefV2(
            artifact_id=self.result_id,
            artifact_schema_version=DELIVERY_PLAN_RESULT_V2,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class DeliveryStateProjectionV2(ContractModel):
    schema_version: Literal[DELIVERY_STATE_PROJECTION_V2] = DELIVERY_STATE_PROJECTION_V2
    idempotency_key: NonEmptyStr
    delivery_result_ref: DeliveryPlanResultRefV2
    delivery_plan_ref: DeliveryPlanRefV2 | None = None
    outcome: DeliveryResultOutcomeV2
    section_count: int = Field(ge=0, le=32)
    next_action: Literal["project_frontend", "project_frontend_degraded", "refuse"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @classmethod
    def from_result(
        cls,
        *,
        idempotency_key: str,
        result: DeliveryPlanResultV2,
    ) -> "DeliveryStateProjectionV2":
        plan = result.plan
        next_action = {
            "planned": "project_frontend",
            "planned_degraded": "project_frontend_degraded",
            "not_deliverable": "refuse",
            "refused": "refuse",
        }[result.outcome]
        return cls(
            idempotency_key=idempotency_key,
            delivery_result_ref=result.to_ref(),
            delivery_plan_ref=plan.to_ref() if plan is not None else None,
            outcome=result.outcome,
            section_count=len(plan.sections) if plan is not None else 0,
            next_action=next_action,
            reason_codes=result.reason_codes,
        )

    @model_validator(mode="after")
    def _projection_matches_outcome(self) -> "DeliveryStateProjectionV2":
        expected = {
            "planned": "project_frontend",
            "planned_degraded": "project_frontend_degraded",
            "not_deliverable": "refuse",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action != expected:
            raise ValueError("Delivery projection next_action mismatch")
        planned = self.outcome in {"planned", "planned_degraded"}
        if planned != (self.delivery_plan_ref is not None):
            raise ValueError("planned Delivery projection requires exactly one plan ref")
        if planned != (self.section_count > 0):
            raise ValueError("planned Delivery projection requires sections")
        _assert_unique(self.reason_codes, "Delivery projection reason codes")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


def _data_view_bindings(
    output: AnalysisOutputEnvelopeV2,
) -> tuple[set[str], set[str], set[str]]:
    evidence_ids: set[str] = set()
    calculation_ids: set[str] = set()
    matrix_ids: set[str] = set()
    for view in output.verified_data_views:
        calculation_ids.update(view.source_calculation_ids)
        if view.source_matrix_ref is not None:
            matrix_ids.add(view.source_matrix_ref)
        for row in view.rows:
            for cell in row.cells:
                evidence_ids.update(cell.evidence_ids)
                if cell.calculation_id is not None:
                    calculation_ids.add(cell.calculation_id)
    return evidence_ids, calculation_ids, matrix_ids


def _assert_unique(values: Iterable[object], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _assert_subset(selected: Iterable[str], allowed: Iterable[str], label: str) -> None:
    if not set(selected) <= set(allowed):
        raise ValueError(f"Delivery plan selects undeclared {label} IDs")
