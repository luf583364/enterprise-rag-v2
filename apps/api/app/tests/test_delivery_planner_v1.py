from datetime import timedelta
from typing import Literal

import pytest

from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.domain.agent_run.analysis_output import (
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimScopeV2,
    EvidenceReferenceV2,
    StatementKindV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.delivery_ports import (
    AnalysisOutputAdapterPort,
    DeliveryPlannerPort,
    ServerCitationCatalogV1,
)
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
    DeliveryPlanRequestV1,
    DeliveryRequestV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.observability.sink import NullSink
from app.tests.test_analysis_handoff_contract_v2 import _accepted_result_v2


def _delivery_case(
    kind: str = "rag",
    *,
    surface: str = "chat",
    chartable: bool = True,
):
    handoff = _accepted_result_v2()
    assert handoff.analysis_input is not None
    bundle = handoff.analysis_input.evidence
    evidence = bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=evidence.evidence_id,
        evidence_hash=evidence.evidence_hash,
        requirement_id=evidence.candidate.requirement_binding.requirement_id,
    )
    produced_at = handoff.decision.decided_at + timedelta(seconds=1)
    calculations = ()
    claim = VerifiedClaimV2(
        claim_id="claim-1",
        statement_kind="fact",
        text="经验证的业务事实。",
        scope=ClaimScopeV2(subject_refs=("subject-1",), data_as_of=produced_at),
        evidence_refs=(evidence_ref,),
    )
    views = ()
    if kind == "db":
        views = (_record_view(evidence.evidence_id),)
    elif kind == "analytics":
        calculations = (
            CalculationLineageV2(
                calculation_id="calculation-1",
                formula_id="metric.value.v1",
                input_evidence_ids=(evidence.evidence_id,),
                result=100,
                unit="CNY",
            ),
            CalculationLineageV2(
                calculation_id="calculation-2",
                formula_id="metric.value.v1",
                input_evidence_ids=(evidence.evidence_id,),
                result=120,
                unit="CNY",
            ),
        )
        claim = VerifiedClaimV2(
            claim_id="claim-1",
            statement_kind="calculation",
            text="经验证的指标为 100 CNY。",
            scope=ClaimScopeV2(subject_refs=("subject-1",), data_as_of=produced_at),
            evidence_refs=(evidence_ref,),
            calculation_ref="calculation-1",
        )
        views = (_metric_view(evidence.evidence_id, chartable=chartable),)

    snapshot = VerifiedAnalysisSnapshotV2.create(
        verified_snapshot_id=f"verified-snapshot-{kind}",
        request_ref=handoff.decision.request_ref,
        plan_ref=handoff.decision.plan_ref,
        evidence_bundle_ref=handoff.decision.evidence_bundle_ref,
        sufficiency_decision_ref=handoff.decision.sufficiency_decision_ref,
        directive_id=handoff.decision.directive_ref.directive_id,
        verified_claims=(claim,),
        calculations=calculations,
        evidence_refs=(evidence_ref,),
        data_as_of=produced_at,
    )
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id=f"snapshot-build-{kind}",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-1",
            revision=1,
            artifact_hash="a" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    adapter = AnalysisOutputAdapterV1()
    output = adapter.adapt(
        handoff,
        snapshot_result,
        verified_data_views=views,
        produced_at=produced_at,
    )
    source_type = "public_web" if kind == "web" else "db_row" if kind == "db" else "chunk"
    catalog = CitationCatalogV1(
        evidence_bundle_ref=snapshot.evidence_bundle_ref,
        items=(
            CitationCatalogItemV1(
                evidence_id=evidence.evidence_id,
                citation_id="citation-1",
                source_type=source_type,
                file_id=None if kind in {"db", "web"} else "file-1",
                file_name="Web result" if kind == "web" else None if kind == "db" else "source.md",
                table_id="sales-order" if kind == "db" else None,
                source_span=(
                    "https://example.com/result"
                    if kind == "web"
                    else "row:1"
                    if kind == "db"
                    else "lines:1-5"
                ),
                preview_text="经治理的证据摘要。",
            ),
        ),
    )
    delivery_surface = "report_preview" if surface == "report" else surface
    delivery_request = DeliveryRequestV1(
        delivery_request_id=f"delivery-request-{kind}-{delivery_surface}",
        request_ref=output.request_ref,
        surface=delivery_surface,
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        max_inline_rows=50,
        max_inline_blocks=16,
        requested_at=produced_at + timedelta(seconds=1),
    )
    request = DeliveryPlanRequestV1(
        idempotency_key=f"delivery-{kind}-{delivery_surface}",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=delivery_request,
        citation_catalog=catalog,
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    return handoff, snapshot, output, catalog, request, result


def _attachment_delivery_case(
    claim_texts: tuple[str, ...],
    *,
    statement_kinds: tuple[StatementKindV2, ...] | None = None,
    verification_reason_code: str = "ANALYSIS_EXACT_EXCERPT_VERIFIED",
    verification_reason_codes: tuple[str, ...] | None = None,
    detail_level: Literal["concise", "standard", "detailed"] = "standard",
    locale: str = "zh-CN",
    limitations: tuple[str, ...] = ("ANALYSIS_DATA_AS_OF_UNKNOWN",),
):
    handoff = _accepted_result_v2()
    assert handoff.analysis_input is not None
    source_evidence = handoff.analysis_input.evidence.items[0]
    requirement_id = source_evidence.candidate.requirement_binding.requirement_id
    evidence_refs = tuple(
        EvidenceReferenceV2(
            evidence_id=f"attachment-evidence-{index:02d}",
            evidence_hash=f"{index:064x}",
            requirement_id=requirement_id,
        )
        for index in range(1, len(claim_texts) + 1)
    )
    resolved_kinds = statement_kinds or tuple("fact" for _ in claim_texts)
    if len(resolved_kinds) != len(claim_texts):
        raise ValueError("attachment claim kinds must match claim texts")
    resolved_reason_codes = verification_reason_codes or tuple(
        verification_reason_code for _ in claim_texts
    )
    if len(resolved_reason_codes) != len(claim_texts):
        raise ValueError("attachment verification reasons must match claim texts")
    factual_claim_ids = tuple(
        f"attachment-claim-{index:02d}"
        for index, statement_kind in enumerate(resolved_kinds, start=1)
        if statement_kind in {"fact", "calculation", "comparison"}
    )
    claims = tuple(
        VerifiedClaimV2(
            claim_id=f"attachment-claim-{index:02d}",
            statement_kind=statement_kind,
            text=text,
            scope=ClaimScopeV2(
                subject_refs=("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
            ),
            evidence_refs=(evidence_refs[index - 1],),
            premise_claim_ids=(
                factual_claim_ids if statement_kind in {"inference", "recommendation"} else ()
            ),
            verification_reason_code=resolved_reason_codes[index - 1],
        )
        for index, (text, statement_kind) in enumerate(
            zip(claim_texts, resolved_kinds, strict=True),
            start=1,
        )
    )
    produced_at = handoff.decision.decided_at + timedelta(seconds=1)
    snapshot = VerifiedAnalysisSnapshotV2.create(
        verified_snapshot_id="verified-snapshot-temporary-attachment",
        request_ref=handoff.decision.request_ref,
        plan_ref=handoff.decision.plan_ref,
        evidence_bundle_ref=handoff.decision.evidence_bundle_ref,
        sufficiency_decision_ref=handoff.decision.sufficiency_decision_ref,
        directive_id=handoff.decision.directive_ref.directive_id,
        verified_claims=claims,
        evidence_refs=evidence_refs,
        limitations=limitations,
    )
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id="snapshot-build-temporary-attachment",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-temporary-attachment",
            revision=1,
            artifact_hash="e" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    output = AnalysisOutputAdapterV1().adapt(
        handoff,
        snapshot_result,
        produced_at=produced_at,
    )
    catalog = CitationCatalogV1(
        evidence_bundle_ref=snapshot.evidence_bundle_ref,
        items=tuple(
            CitationCatalogItemV1(
                evidence_id=reference.evidence_id,
                citation_id=f"attachment-citation-{index:02d}",
                source_type="temporary_attachment",
                file_id="att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                file_name="approved-attachment.docx",
                source_span=f"paragraph:{index}",
                preview_text=text[:1_000],
            )
            for index, (reference, text) in enumerate(
                zip(evidence_refs, claim_texts, strict=True),
                start=1,
            )
        ),
    )
    delivery_request = DeliveryRequestV1(
        delivery_request_id="delivery-request-temporary-attachment",
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level=detail_level,
        locale=locale,
        timezone="Asia/Shanghai",
        max_inline_rows=50,
        max_inline_blocks=16,
        requested_at=produced_at + timedelta(seconds=1),
    )
    request = DeliveryPlanRequestV1(
        idempotency_key="delivery-temporary-attachment",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=delivery_request,
        citation_catalog=catalog,
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    return snapshot, output, catalog, result


def _record_view(evidence_id: str) -> VerifiedDataViewV1:
    return VerifiedDataViewV1.create(
        data_view_id="order-view",
        kind="record_set",
        title_key="delivery.order_details",
        subject_refs=("order-1",),
        columns=(
            VerifiedDataColumnV1(
                column_id="order-id",
                semantic_field_id="sales.order_id",
                label_key="field.order_id",
                value_type="string",
                sensitivity="internal",
            ),
            VerifiedDataColumnV1(
                column_id="amount",
                semantic_field_id="sales.amount",
                label_key="field.amount",
                value_type="currency",
                unit="CNY",
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV1(
                row_id="order-row-1",
                subject_ref="order-1",
                cells=(
                    VerifiedDataCellV1(
                        column_id="order-id",
                        value="RD3601803140042",
                        status="supported",
                        evidence_ids=(evidence_id,),
                    ),
                    VerifiedDataCellV1(
                        column_id="amount",
                        value=100,
                        status="supported",
                        evidence_ids=(evidence_id,),
                    ),
                ),
            ),
        ),
    )


def _metric_view(evidence_id: str, *, chartable: bool) -> VerifiedDataViewV1:
    columns = []
    if chartable:
        columns.append(
            VerifiedDataColumnV1(
                column_id="period",
                semantic_field_id="analytics.period",
                label_key="field.period",
                value_type="string",
                sensitivity="internal",
            )
        )
    columns.append(
        VerifiedDataColumnV1(
            column_id="value",
            semantic_field_id="analytics.value",
            label_key="field.value",
            value_type="currency",
            unit="CNY",
            sensitivity="internal",
        )
    )
    rows = []
    for index, value in enumerate((100, 120), start=1):
        cells = []
        if chartable:
            cells.append(
                VerifiedDataCellV1(
                    column_id="period",
                    value=f"2026-Q{index}",
                    status="supported",
                    evidence_ids=(evidence_id,),
                )
            )
        cells.append(
            VerifiedDataCellV1(
                column_id="value",
                value=value,
                status="supported",
                evidence_ids=(evidence_id,),
                calculation_id=f"calculation-{index}",
            )
        )
        rows.append(
            VerifiedDataRowV1(
                row_id=f"metric-row-{index}",
                subject_ref=f"period-{index}",
                cells=tuple(cells),
            )
        )
    return VerifiedDataViewV1.create(
        data_view_id="metric-view",
        kind="metric_set",
        title_key="delivery.metrics",
        subject_refs=("period-1", "period-2"),
        columns=tuple(columns),
        rows=tuple(rows),
        source_calculation_ids=("calculation-1", "calculation-2"),
    )


def test_ports_are_replaceable_and_planning_is_deterministic() -> None:
    adapter = AnalysisOutputAdapterV1()
    planner = DeterministicDeliveryPlannerV1()
    assert isinstance(adapter, AnalysisOutputAdapterPort)
    assert isinstance(planner, DeliveryPlannerPort)

    *_, request, first = _delivery_case()
    second = planner.plan(request, _delivery_case()[1])
    assert first == second
    assert first.plan is not None
    assert first.plan.content_hash == second.plan.content_hash


@pytest.mark.parametrize(
    ("kind", "surface", "expected_outcome", "expected_sections"),
    [
        ("rag", "chat", "planned", {"summary", "key_findings", "citations"}),
        ("web", "chat", "planned", {"summary", "citations"}),
        ("db", "chat", "planned", {"summary", "data_table", "citations"}),
        (
            "analytics",
            "chat",
            "planned",
            {"summary", "metric_grid", "chart", "data_table", "citations"},
        ),
        (
            "rag",
            "report",
            "planned_degraded",
            {"summary", "key_findings", "citations", "artifact", "actions"},
        ),
    ],
)
def test_planner_covers_supported_delivery_shapes(
    kind: str,
    surface: str,
    expected_outcome: str,
    expected_sections: set[str],
) -> None:
    *_, result = _delivery_case(kind, surface=surface)
    assert result.outcome == expected_outcome
    assert result.plan is not None
    assert {section.kind for section in result.plan.sections} == expected_sections


def test_optional_chart_degrades_without_removing_the_accessible_table() -> None:
    *_, result = _delivery_case("analytics", chartable=False)
    assert result.outcome == "planned_degraded"
    assert result.plan is not None
    kinds = {section.kind for section in result.plan.sections}
    assert "chart" not in kinds
    assert {"metric_grid", "data_table"} <= kinds
    assert "DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE" in result.reason_codes


def test_temporary_attachment_exact_excerpts_skip_summary_without_truncating_claims() -> None:
    claim_texts = ("A" * 16_000, "B" * 16_000, "C" * 16_000)
    snapshot, output, catalog, result = _attachment_delivery_case(
        claim_texts,
        locale="en-US",
    )

    assert result.outcome == "planned"
    assert result.plan is not None
    assert tuple(section.kind for section in result.plan.sections) == (
        "key_findings",
        "limitations",
        "citations",
    )
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    findings = next(block for block in view.blocks if block.kind == "key_findings")
    assert findings.label == "Verified excerpts"
    assert tuple(item.text for item in findings.items) == claim_texts
    assert all(len(item.text) == 16_000 for item in findings.items)


def test_temporary_attachment_excerpt_visibility_limit_is_explicitly_degraded() -> None:
    claim_texts = tuple(f"exact excerpt {index}" for index in range(13))
    snapshot, output, catalog, result = _attachment_delivery_case(
        claim_texts,
        detail_level="detailed",
    )

    assert result.outcome == "planned_degraded"
    assert result.plan is not None
    assert "DELIVERY_ATTACHMENT_EXCERPTS_VISIBILITY_LIMITED" in result.reason_codes
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    findings = next(block for block in view.blocks if block.kind == "key_findings")
    assert view.status == "partial"
    assert findings.label == "已验证原文片段"
    assert len(findings.items) == 12
    assert tuple(item.text for item in findings.items) == claim_texts[:12]
    assert len(result.plan.citation_ids) == 12
    assert len(view.citations) == 12


def test_temporary_attachment_semantic_claims_do_not_manufacture_a_file_overview() -> None:
    claim_texts = (
        "核心条款要求在正式签署前完成授权核验。",
        "该文件概述了产品规划、风险和后续安排。",
        "建议由法务复核授权附件后再推进签署。",
    )
    snapshot, output, catalog, result = _attachment_delivery_case(
        claim_texts,
        statement_kinds=("fact", "inference", "recommendation"),
        verification_reason_codes=(
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        ),
        limitations=(
            "ANALYSIS_DATA_AS_OF_UNKNOWN",
            "ANALYSIS_CANDIDATE_CLAIMS_REJECTED",
        ),
    )

    assert result.outcome == "planned_degraded"
    assert result.plan is not None
    assert tuple(section.kind for section in result.plan.sections) == (
        "summary",
        "key_findings",
        "key_findings",
        "limitations",
        "citations",
    )
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    summaries = tuple(block for block in view.blocks if block.kind == "summary")
    findings = tuple(block for block in view.blocks if block.kind == "key_findings")
    assert tuple(block.label for block in summaries) == ("结论",)
    assert summaries[0].body == claim_texts[1]
    assert tuple(block.label for block in findings) == ("核心发现", "行动建议")
    assert tuple(item.text for item in findings[0].items) == (claim_texts[0],)
    assert tuple(item.text for item in findings[1].items) == (claim_texts[2],)
    assert view.status == "partial"
    limitations = next(block for block in view.blocks if block.kind == "limitations")
    assert len(limitations.items) == 1
    assert limitations.items[0].code == "ANALYSIS_CANDIDATE_CLAIMS_REJECTED"


def test_attachment_facts_do_not_become_an_arbitrary_conclusion_or_empty_actions() -> None:
    claim_texts = ("事前申请未获批准的情形须按原文规则处理。", "满一年不满十年的年休假为五天。")
    snapshot, output, catalog, result = _attachment_delivery_case(
        claim_texts,
        verification_reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
    )

    assert result.plan is not None
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    assert tuple(block.kind for block in view.blocks) == ("key_findings", "citations")
    findings = view.blocks[0]
    assert findings.label == "核心发现"
    assert tuple(item.text for item in findings.items) == claim_texts
    assert len(view.citations) == 2


def test_existing_overview_plan_uses_bound_claim_text_not_filename_boilerplate() -> None:
    claim_text = "文件说明了授权范围与交付条件。"
    snapshot, output, catalog, result = _attachment_delivery_case(
        ("授权和交付条件在文件中列明。", claim_text),
        statement_kinds=("fact", "inference"),
        verification_reason_codes=(
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        ),
    )
    assert result.plan is not None
    # The existing summary block contract remains readable, including an older
    # caller's overview label. Presentation must not replace its bound facts.
    summary, *remaining = result.plan.sections
    changed_plan = result.plan.model_copy(
        update={
            "sections": (
                summary.model_copy(update={"label_key": "delivery.attachment_overview"}),
                *remaining,
            ),
        }
    )
    view = DeterministicAnswerViewProjectorV1().project(
        result.model_copy(update={"plan": changed_plan}),
        output,
        snapshot,
        catalog,
    )
    assert view.blocks[0].label == "文件概览"
    assert view.blocks[0].body == claim_text
    assert "围绕用户提出的任务" not in view.blocks[0].body


def test_temporary_attachment_keeps_material_limitations_visible() -> None:
    _, _, _, result = _attachment_delivery_case(
        ("已核验主要条款。", "该文件可进入复核环节。", "建议补齐缺失页。"),
        statement_kinds=("fact", "inference", "recommendation"),
        verification_reason_codes=(
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        ),
        limitations=("ANALYSIS_DATA_AS_OF_UNKNOWN", "ATTACHMENT_SOURCE_TRUNCATED"),
    )

    assert result.plan is not None
    assert "limitations" in tuple(section.kind for section in result.plan.sections)


@pytest.mark.parametrize(
    "code", ["KNOWLEDGE_SOURCE_UNAVAILABLE", "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE"]
)
def test_source_loss_is_partial_with_material_limitations(code):
    snapshot, output, catalog, result = _attachment_delivery_case(
        ("Supported finding.",),
        verification_reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        limitations=("ANALYSIS_DATA_AS_OF_UNKNOWN", code),
    )
    assert result.outcome == "planned_degraded"
    assert (
        DeterministicAnswerViewProjectorV1()
        .project(
            result,
            output,
            snapshot,
            catalog,
        )
        .status
        == "partial"
    )


def test_missing_freshness_metadata_remains_visible_without_content_failure():
    snapshot, output, catalog, result = _attachment_delivery_case(
        ("Supported finding.",),
        verification_reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        limitations=("ANALYSIS_DATA_AS_OF_UNKNOWN", "SOURCE_FRESHNESS_NOT_EXPOSED"),
    )
    assert result.outcome == "planned"
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    assert view.status == "ready"
    assert any(block.kind == "limitations" for block in view.blocks)


def test_legacy_premise_only_marker_is_not_sufficient_for_new_attachment_delivery():
    _, _, _, result = _attachment_delivery_case(
        ("Verified finding.", "Existing premise-only conclusion."),
        statement_kinds=("fact", "inference"),
        verification_reason_codes=(
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ANALYSIS_INTERPRETATION_PREMISES_VERIFIED",
        ),
    )
    assert result.outcome == "refused"
    assert result.reason_codes == ("DELIVERY_ATTACHMENT_CLAIM_PROFILE_UNSUPPORTED",)


def test_temporary_attachment_mixed_exact_premises_are_not_presented() -> None:
    exact_text = "FULL SOURCE CHUNK MUST REMAIN INTERNAL"
    claim_texts = (
        exact_text,
        "该文件主要说明审批范围与交付条件。",
        "建议在执行前复核审批附件。",
    )
    snapshot, output, catalog, result = _attachment_delivery_case(
        claim_texts,
        statement_kinds=("fact", "inference", "recommendation"),
        verification_reason_codes=(
            "ANALYSIS_EXACT_EXCERPT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
            "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
        ),
    )

    assert result.outcome == "planned"
    assert result.plan is not None
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    rendered = "\n".join(
        block.body if block.kind == "summary" else "\n".join(item.text for item in block.items)
        for block in view.blocks
        if block.kind in {"summary", "key_findings"}
    )
    assert exact_text not in rendered
    assert view.citations
    assert {item.evidence_id for item in view.citations} == {
        "attachment-evidence-02",
        "attachment-evidence-03",
    }
    assert result.plan.citation_ids == (
        "attachment-citation-02",
        "attachment-citation-03",
    )


def test_temporary_attachment_unknown_claim_profile_is_refused() -> None:
    _, _, _, result = _attachment_delivery_case(
        ("unclassified attachment claim",),
        verification_reason_code="UNKNOWN_ATTACHMENT_VERIFICATION",
    )

    assert result.outcome == "refused"
    assert result.plan is None
    assert result.reason_codes == ("DELIVERY_ATTACHMENT_CLAIM_PROFILE_UNSUPPORTED",)


def test_temporary_attachment_catalog_does_not_override_a_data_view_plan() -> None:
    _, snapshot, _, catalog, request, _ = _delivery_case("db")
    source = catalog.items[0]
    attachment_catalog = CitationCatalogV1(
        evidence_bundle_ref=catalog.evidence_bundle_ref,
        items=(
            CitationCatalogItemV1(
                evidence_id=source.evidence_id,
                citation_id=source.citation_id,
                source_type="temporary_attachment",
                file_id="att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                file_name="approved-attachment.xlsx",
                source_span="sheet:1/row:1",
                preview_text=source.preview_text,
            ),
        ),
    )

    result = DeterministicDeliveryPlannerV1().plan(
        request.model_copy(update={"citation_catalog": attachment_catalog}),
        snapshot,
    )

    assert result.outcome == "planned"
    assert result.plan is not None
    assert tuple(section.kind for section in result.plan.sections) == (
        "summary",
        "data_table",
        "citations",
    )


def test_snapshot_or_citation_closure_failure_is_typed_refusal() -> None:
    _, snapshot, _, catalog, request, _ = _delivery_case()
    planner = DeterministicDeliveryPlannerV1()

    changed_snapshot = snapshot.model_copy(update={"verified_snapshot_id": "different-snapshot"})
    mismatch = planner.plan(request, changed_snapshot)
    assert mismatch.outcome == "refused"
    assert mismatch.reason_codes == ("DELIVERY_VERIFIED_SNAPSHOT_REF_HASH_MISMATCH",)

    empty_catalog = CitationCatalogV1(
        evidence_bundle_ref=catalog.evidence_bundle_ref,
        items=(),
    )
    missing_citation = planner.plan(
        request.model_copy(update={"citation_catalog": empty_catalog}),
        snapshot,
    )
    assert missing_citation.outcome == "refused"
    assert missing_citation.reason_codes == ("DELIVERY_CITATION_EVIDENCE_NOT_CLOSED",)


def test_adapter_rejects_data_view_with_undeclared_evidence() -> None:
    handoff, snapshot, _, _, _, _ = _delivery_case()
    bad_view = _record_view("undeclared-evidence")
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id="snapshot-build-invalid-view",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-1",
            revision=1,
            artifact_hash="a" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )

    with pytest.raises(ValueError, match="undeclared Evidence"):
        AnalysisOutputAdapterV1().adapt(
            handoff,
            snapshot_result,
            verified_data_views=(bad_view,),
            produced_at=handoff.decision.decided_at + timedelta(seconds=1),
        )


def test_delivery_shadow_supports_governed_and_legacy_consumers() -> None:
    handoff, snapshot, *_ = _delivery_case()
    observed_at = handoff.decision.decided_at + timedelta(seconds=1)
    snapshot_result = AnalysisSnapshotBuildResultV2(
        build_result_id="snapshot-build-delivery-consumer",
        verification_result_ref=ArtifactRef(
            artifact_id="verification-delivery-consumer",
            revision=1,
            artifact_hash="f" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    evidence = handoff.analysis_input.evidence
    legacy_views = []
    governed_publications: list[tuple[object, ServerCitationCatalogV1]] = []
    shadow = DeliveryShadowV1(observability_sink=NullSink())

    legacy = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        view_model_consumer=lambda view: legacy_views.append(view),
    )
    governed = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        server_catalog_consumer=lambda view, catalog: governed_publications.append((view, catalog)),
    )
    mutated = shadow.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=snapshot_result,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
        server_catalog_consumer=lambda view, _catalog: view.model_copy(update={"citations": ()}),
    )

    assert legacy.outcome == "projected"
    assert governed.outcome == "projected"
    assert mutated.outcome == "failed"
    assert len(legacy_views) == 1
    assert len(governed_publications) == 1
    view, server_catalog = governed_publications[0]
    assert view == legacy_views[0]
    assert tuple(item.evidence_id for item in view.citations) == tuple(
        entry.citation.evidence_id for entry in server_catalog.entries
    )
    assert all("knowledge_base_lineage" not in item.model_dump() for item in view.citations)
