"""Immutable V2 report snapshot over one already-governed Answer View."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    AnalysisOutputRefV2,
)
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    AnswerViewRefV2,
)
from app.domain.agent_run.claims_v3 import (
    VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.evidence_v3 import (
    CitationCatalog,
    revalidate_citation_catalog,
)
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

REPORT_SNAPSHOT_V2_SCHEMA_VERSION = "report-snapshot.v2"

__all__ = [
    "REPORT_SNAPSHOT_V2_SCHEMA_VERSION",
    "ReportSnapshotV2",
]


class _ReportSnapshotPayloadV2(ContractModel):
    """Sealed Delivery content plus the exact upstream artifact closure."""

    report_snapshot_id: ContractId
    revision: int = Field(default=1, ge=1)
    answer_view_ref: AnswerViewRefV2
    analysis_output_ref: AnalysisOutputRefV2
    analysis_input_ref: VersionedArtifactRefV1
    verified_analysis_snapshot_ref: VersionedArtifactRefV1
    citation_catalog_ref: VersionedArtifactRefV1
    analysis_directive_ref: AnalysisDirectiveRefV2
    request_ref: RequestRef
    runtime_ref: RuntimeLineageRefV1
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1)
    source_binding_versions: tuple[NonEmptyStr, ...] = Field(min_length=1)
    metric_registry_version: NonEmptyStr
    data_as_of: datetime
    answer_view: AnswerViewModelV2
    frozen_at: datetime

    @field_validator("data_as_of", "frozen_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Report Snapshot timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _lineage_and_content_are_closed(self) -> "_ReportSnapshotPayloadV2":
        AnswerViewModelV2.model_validate(self.answer_view.model_dump())
        RuntimeLineageRefV1.model_validate(self.runtime_ref.model_dump())
        if self.answer_view_ref != self.answer_view.to_ref():
            raise ValueError("Report Snapshot Answer View ref mismatch")
        if (
            self.verified_analysis_snapshot_ref.artifact_schema_version
            != VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
        ):
            raise ValueError("Report Snapshot requires a Verified Analysis Snapshot v3 ref")
        input_version = self.analysis_input_ref.artifact_schema_version
        if input_version not in {"analysis-input.v2", "analysis-input.v3"}:
            raise ValueError("Report Snapshot requires an Analysis Input v2 ref or v3 ref")
        expected_catalog = (
            "evidence-citation-catalog.v2"
            if input_version == "analysis-input.v2"
            else "evidence-citation-catalog.v3"
        )
        if self.citation_catalog_ref.artifact_schema_version != expected_catalog:
            raise ValueError(
                "Report Snapshot requires an Evidence Citation Catalog v2 ref "
                "or v3 ref matching Analysis Input"
            )
        if self.request_ref.request_id != self.answer_view.request_id:
            raise ValueError("Report Snapshot request lineage mismatch")
        if self.request_ref.trace_id != self.answer_view.trace_id:
            raise ValueError("Report Snapshot trace lineage mismatch")
        if self.answer_view.data_as_of != self.data_as_of:
            raise ValueError("Report Snapshot data_as_of must equal Answer View")
        if self.data_profile_refs != self.runtime_ref.runtime_data_profile_refs:
            raise ValueError("Report Snapshot DataProfile lineage mismatch")
        if self.source_binding_versions != self.runtime_ref.source_binding_versions:
            raise ValueError("Report Snapshot source binding lineage mismatch")
        if self.answer_view.status not in {"ready", "partial"}:
            raise ValueError("Report Snapshot can only freeze a deliverable Answer View")
        if self.frozen_at < self.answer_view.created_at:
            raise ValueError("Report Snapshot cannot predate its Answer View")
        return self


class ReportSnapshotV2(_ReportSnapshotPayloadV2):
    """Self-verifying snapshot that freezes, but never computes, report content."""

    schema_version: Literal[REPORT_SNAPSHOT_V2_SCHEMA_VERSION] = REPORT_SNAPSHOT_V2_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def freeze(
        cls,
        *,
        report_snapshot_id: str,
        answer_view: AnswerViewModelV2,
        delivery_plan: DeliveryPlanV2,
        analysis_output: AnalysisOutputEnvelopeV2,
        verified_analysis_snapshot: VerifiedAnalysisSnapshotV3,
        citation_catalog: CitationCatalog,
        analysis_directive: AnalysisDirectiveV2,
        frozen_at: datetime,
        revision: int = 1,
    ) -> "ReportSnapshotV2":
        """Freeze one resolved Delivery artifact without retrieval or recalculation."""

        resolved_answer = AnswerViewModelV2.model_validate(answer_view.model_dump())
        resolved_plan = DeliveryPlanV2.model_validate(delivery_plan.model_dump())
        resolved_output = AnalysisOutputEnvelopeV2.model_validate(analysis_output.model_dump())
        resolved_snapshot = VerifiedAnalysisSnapshotV3.model_validate(
            verified_analysis_snapshot.model_dump()
        )
        resolved_catalog = revalidate_citation_catalog(citation_catalog)
        resolved_directive = AnalysisDirectiveV2.model_validate(analysis_directive.model_dump())

        if resolved_answer.delivery_plan_ref != resolved_plan.to_ref():
            raise ValueError("Report Snapshot Answer View/Delivery Plan mismatch")
        if resolved_plan.analysis_output_ref != resolved_output.to_ref():
            raise ValueError("Report Snapshot Delivery Plan/Analysis output mismatch")
        if resolved_plan.request_ref != resolved_output.request_ref:
            raise ValueError("Report Snapshot Delivery Plan request mismatch")
        if resolved_output.request_ref.request_id != resolved_answer.request_id:
            raise ValueError("Report Snapshot Answer View/Analysis request mismatch")
        if resolved_output.request_ref.trace_id != resolved_answer.trace_id:
            raise ValueError("Report Snapshot Answer View/Analysis trace mismatch")
        if (
            resolved_output.data_as_of is None
            or resolved_output.data_as_of != resolved_answer.data_as_of
        ):
            raise ValueError("Report Snapshot Answer View/Analysis data_as_of mismatch")
        if resolved_output.verified_snapshot_ref != resolved_snapshot.to_ref():
            raise ValueError("Report Snapshot Verified Analysis ref mismatch")
        if resolved_output.verified_snapshot != resolved_snapshot:
            raise ValueError("Report Snapshot embedded Verified Analysis mismatch")
        if resolved_output.analysis_input_ref != resolved_snapshot.analysis_input_ref:
            raise ValueError("Report Snapshot Analysis Input lineage mismatch")
        if resolved_snapshot.request_ref != resolved_output.request_ref:
            raise ValueError("Report Snapshot Verified Analysis request mismatch")
        if resolved_snapshot.plan_ref != resolved_output.plan_ref:
            raise ValueError("Report Snapshot Verified Analysis plan mismatch")
        if resolved_snapshot.data_as_of != resolved_output.data_as_of:
            raise ValueError("Report Snapshot Verified Analysis data_as_of mismatch")
        if resolved_snapshot.evidence_bundle_ref != resolved_catalog.bundle_ref:
            raise ValueError("Report Snapshot Evidence Bundle lineage mismatch")
        if not _artifact_refs_match(
            resolved_snapshot.analysis_directive_ref,
            resolved_directive.to_ref(),
        ):
            raise ValueError("Report Snapshot Analysis Directive lineage mismatch")
        if resolved_catalog.bundle.directive_ref != resolved_directive.to_ref():
            raise ValueError("Report Snapshot Citation Catalog Directive mismatch")
        if resolved_catalog.bundle.request_ref != resolved_output.request_ref:
            raise ValueError("Report Snapshot Citation Catalog request mismatch")
        if resolved_catalog.bundle.plan_ref != resolved_output.plan_ref:
            raise ValueError("Report Snapshot Citation Catalog plan mismatch")
        if resolved_catalog.bundle.scope_grant_ref != resolved_output.scope_grant_ref:
            raise ValueError("Report Snapshot Citation Catalog scope mismatch")
        if resolved_catalog.bundle.runtime_lineage_ref != resolved_output.runtime_ref:
            raise ValueError("Report Snapshot runtime lineage mismatch")
        if resolved_catalog.bundle != resolved_snapshot.analysis_input.evidence:
            raise ValueError("Report Snapshot Evidence Bundle content mismatch")

        rebuilt_answer = AnswerViewModelV2.create_from_plan(
            view_model_id=resolved_answer.view_model_id,
            revision=resolved_answer.revision,
            delivery_plan=resolved_plan,
            content_inventory=resolved_plan.content_inventory,
            analysis_output=resolved_output,
            verified_snapshot=resolved_snapshot,
            citation_catalog=resolved_catalog,
            status=resolved_answer.status,
            blocks=resolved_answer.blocks,
            reason_codes=resolved_answer.reason_codes,
            created_at=resolved_answer.created_at,
            artifacts=resolved_answer.artifacts,
            capabilities=resolved_answer.capabilities,
            report_summary=resolved_answer.report_summary,
        )
        if rebuilt_answer != resolved_answer:
            raise ValueError("Report Snapshot Answer View content closure mismatch")

        catalog_citations = {item.citation_id: item for item in resolved_catalog.citations}
        for citation in resolved_answer.citations:
            if catalog_citations.get(citation.citation_id) != citation:
                raise ValueError("Report Snapshot Answer View citation is not catalog-safe")

        payload = _ReportSnapshotPayloadV2(
            report_snapshot_id=report_snapshot_id,
            revision=revision,
            answer_view_ref=resolved_answer.to_ref(),
            analysis_output_ref=resolved_output.to_ref(),
            analysis_input_ref=resolved_snapshot.analysis_input_ref,
            verified_analysis_snapshot_ref=resolved_snapshot.to_ref(),
            citation_catalog_ref=resolved_catalog.to_ref(),
            analysis_directive_ref=resolved_directive.to_ref(),
            request_ref=resolved_output.request_ref,
            runtime_ref=resolved_output.runtime_ref,
            data_profile_refs=resolved_output.runtime_ref.runtime_data_profile_refs,
            source_binding_versions=resolved_output.runtime_ref.source_binding_versions,
            metric_registry_version=resolved_directive.semantic_registry_version,
            data_as_of=resolved_output.data_as_of,
            answer_view=resolved_answer,
            frozen_at=frozen_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @classmethod
    def create(
        cls,
        *,
        report_snapshot_id: str,
        answer_view: AnswerViewModelV2,
        delivery_plan: DeliveryPlanV2,
        analysis_output: AnalysisOutputEnvelopeV2,
        verified_analysis_snapshot: VerifiedAnalysisSnapshotV3,
        citation_catalog: CitationCatalog,
        analysis_directive: AnalysisDirectiveV2,
        frozen_at: datetime,
        revision: int = 1,
    ) -> "ReportSnapshotV2":
        """Alias the explicit freeze operation for Versioned Artifact consistency."""

        return cls.freeze(
            report_snapshot_id=report_snapshot_id,
            answer_view=answer_view,
            delivery_plan=delivery_plan,
            analysis_output=analysis_output,
            verified_analysis_snapshot=verified_analysis_snapshot,
            citation_catalog=citation_catalog,
            analysis_directive=analysis_directive,
            frozen_at=frozen_at,
            revision=revision,
        )

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "ReportSnapshotV2":
        payload = _ReportSnapshotPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Report Snapshot v2 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.report_snapshot_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def _artifact_refs_match(
    left: VersionedArtifactRefV1,
    right: VersionedArtifactRefV1,
) -> bool:
    """Compare ref values without depending on a narrowed Pydantic subclass."""

    return left.model_dump() == right.model_dump()
