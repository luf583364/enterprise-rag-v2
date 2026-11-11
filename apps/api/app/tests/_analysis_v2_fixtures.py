from __future__ import annotations

from datetime import timedelta

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.domain.agent_run.analysis import AnalysisBudget, AnalysisDirective, AnalysisInputV1
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    AttachmentChunkFactV1,
    AttachmentChunkFactsPayloadV1,
    Freshness,
    ToolResultEnvelope,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result
from app.tests.test_analysis_contract_v1 import _bundle_ref


def metric_envelope(
    *,
    suffix: str,
    subjects: tuple[str, ...],
    requirement_id: str,
    metric_id: str,
    value: int | float,
    unit: str | None = None,
) -> ToolResultEnvelope:
    return result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id=metric_id, value=value, unit=unit),),
            row_count=1,
        ),
        tool_call_id=f"call-{suffix}",
        node_id=f"node-{suffix}",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id=f"source-{suffix}",
        requirement_id=requirement_id,
        evidence_kind="metric_observation",
        subject_refs=subjects,
    )


def comparison_input(
    *,
    envelopes: tuple[ToolResultEnvelope, ...],
    requirements: tuple[EvidenceRequirementSpec, ...],
    subjects: tuple[str, ...] = ("GQ3522", "GM3035"),
    dimensions: tuple[str, ...] = ("strength",),
    max_claims: int = 32,
    max_cells: int = 64,
) -> AnalysisInputV1:
    bundle = assembler().assemble_bundle(
        admit(*envelopes),
        requirements,
        built_at=NOW,
    )
    unresolved = any(item.status != "covered" for item in bundle.requirement_coverage)
    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=0 if unresolved else 1,
            remaining_elapsed_ms=0 if unresolved else 500,
        ),
    )
    handoff = AnalysisHandoffService().prepare(
        AnalysisHandoffRequestV1(
            idempotency_key="analysis-v2-fixture",
            evidence=bundle,
            sufficiency_decision=decision,
            directive=AnalysisDirective(
                directive_id="analysis-directive-comparison",
                analysis_kind="comparison",
                resolved_query="compare requested product performance",
                subject_refs=subjects,
                dimension_ids=dimensions,
                requested_output_shapes=("answer", "table"),
            ),
            budget=AnalysisBudget(
                max_claims=max_claims,
                max_comparison_cells=max_cells,
                max_output_tokens=8192,
                max_duration_ms=15_000,
            ),
            handoff_at=NOW + timedelta(seconds=2),
        )
    )
    assert handoff.analysis_input is not None
    return handoff.analysis_input


def attachment_input(
    *,
    attachment_ref: str = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    text: str = "The approved attachment contains this exact paragraph.",
) -> AnalysisInputV1:
    payload = AttachmentChunkFactsPayloadV1(
        excerpts=(
            AttachmentChunkFactV1(
                chunk_id="attachment-chunk-1",
                segment_id="paragraph-1",
                attachment_ref=attachment_ref,
                file_name="approved-attachment.docx",
                text=text,
                content_hash="a" * 64,
                source_content_hash="b" * 64,
                manifest_hash="c" * 64,
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash="d" * 64,
                parser_name="python-docx",
                parser_version="1.1.2",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2_000,
                token_estimate=12,
                source_span="paragraph:1",
                char_start=0,
                char_end=len(text),
            ),
        ),
        manifest_set_hash="e" * 64,
        chunk_manifest_hashes=("d" * 64,),
        total_chunks=1,
        processed_chunks=1,
    )
    envelope = result(
        payload=payload,
        tool_call_id="call-attachment-analysis",
        node_id="node-attachment-analysis",
        capability_id="attachment_full_text_analysis.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id="requirement-attachment-full-text",
        evidence_kind="temporary_attachment",
        subject_refs=(attachment_ref,),
    )
    base_provenance = envelope.provenance[0]
    envelope = envelope.model_copy(
        update={
            "provenance": (
                base_provenance.model_copy(
                    update={
                        "source_version": payload.manifest_set_hash,
                        "snapshot_id": None,
                    }
                ),
                base_provenance.model_copy(
                    update={
                        "source_version": payload.excerpts[0].chunker_version,
                        "snapshot_id": None,
                    }
                ),
            ),
            "freshness": Freshness(
                status="not_applicable",
                reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE",
            ),
        }
    )
    evidence_requirement = EvidenceRequirementSpec(
        requirement_id="requirement-attachment-full-text",
        evidence_kind="temporary_attachment",
        subject_refs=(attachment_ref,),
        minimum_distinct_items=1,
    )
    bundle = assembler().assemble_bundle(
        admit(envelope),
        (evidence_requirement,),
        built_at=NOW,
    )
    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=1,
            remaining_elapsed_ms=500,
        ),
    )
    handoff = AnalysisHandoffService().prepare(
        AnalysisHandoffRequestV1(
            idempotency_key="attachment-analysis-v2-fixture",
            evidence=bundle,
            sufficiency_decision=decision,
            directive=AnalysisDirective(
                directive_id="analysis-directive-attachment-document",
                analysis_kind="document_analysis",
                resolved_query="analyze the approved attachment",
                subject_refs=(attachment_ref,),
                requested_output_shapes=("answer",),
            ),
            budget=AnalysisBudget(
                max_claims=32,
                max_comparison_cells=64,
                max_output_tokens=8192,
                max_duration_ms=15_000,
            ),
            handoff_at=NOW + timedelta(seconds=2),
        )
    )
    assert handoff.analysis_input is not None, handoff
    return handoff.analysis_input


def requirement(
    requirement_id: str,
    subjects: tuple[str, ...],
    *,
    minimum_distinct_items: int = 1,
) -> EvidenceRequirementSpec:
    return EvidenceRequirementSpec(
        requirement_id=requirement_id,
        evidence_kind="metric_observation",
        subject_refs=subjects,
        minimum_distinct_items=minimum_distinct_items,
    )
