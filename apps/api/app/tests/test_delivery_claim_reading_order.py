"""Summary and findings cover verified claims once, keeping the unsummarized tail."""

from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.delivery_v1 import DeliveryPlanV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.tests.test_delivery_planner_v1 import _delivery_case
import pytest


@pytest.fixture
def two_source_answer():
    handoff, snapshot, _, catalog, request, _ = _delivery_case(surface="artifact")
    first = snapshot.evidence_refs[0]
    other = first.model_copy(update={"evidence_id": "000-extra", "evidence_hash": "b" * 64})
    claims = tuple(
        snapshot.verified_claims[0].model_copy(
            update={
                "claim_id": f"fact-{i}",
                "text": f"核准事实 {i}。",
                "evidence_refs": (first,) if i < 4 else (other,),
            }
        )
        for i in range(6)
    )
    snapshot = VerifiedAnalysisSnapshotV2.create(
        **{
            **snapshot.model_dump(),
            "verified_claims": claims,
            "evidence_refs": (first, other),
        }
    )
    built = AnalysisSnapshotBuildResultV2(
        build_result_id="reading-order",
        verification_result_ref=ArtifactRef(
            artifact_id="verification", revision=1, artifact_hash="a" * 64
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    output = AnalysisOutputAdapterV1().adapt(handoff, built, produced_at=snapshot.data_as_of)
    extra = catalog.items[0].model_copy(
        update={
            "evidence_id": other.evidence_id,
            "citation_id": "extra",
            "source_span": "lines:11-20",
        }
    )
    catalog = catalog.model_copy(update={"items": (*catalog.items, extra)})
    request = request.model_copy(
        update={
            "analysis_output": output,
            "analysis_output_ref": output.to_ref(),
            "citation_catalog": catalog,
        }
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    assert result.plan is not None
    return result, output, snapshot, catalog


def test_summary_only_binds_visible_claims_and_keeps_full_artifact(two_source_answer):
    result, output, snapshot, catalog = two_source_answer
    sections = {item.kind: item for item in result.plan.sections}
    summary = sections["summary"]
    assert summary.binding.claim_ids == tuple(c.claim_id for c in snapshot.verified_claims[:4])
    assert summary.binding.evidence_ids == (catalog.items[0].evidence_id,)
    assert sections["artifact"].binding.claim_ids == tuple(
        c.claim_id for c in snapshot.verified_claims
    )
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    blocks = {block.kind: block for block in view.blocks}
    assert blocks["summary"].citation_ids == ("citation-1",)
    assert blocks["key_findings"].citation_ids == ("extra",)
    assert tuple(item.citation_id for item in view.citations) == ("extra", "citation-1")
    assert blocks["artifact"].citation_ids == result.plan.citation_ids


def test_legacy_summary_projects_only_its_visible_sources(two_source_answer):
    result, output, snapshot, catalog = two_source_answer
    plan = result.plan
    full = next(s.binding for s in plan.sections if s.kind == "artifact")
    sections = tuple(
        s.model_copy(update={"binding": full}) if s.kind == "summary" else s for s in plan.sections
    )
    legacy = DeliveryPlanV1.create(**{**plan.model_dump(), "sections": sections})
    view = DeterministicAnswerViewProjectorV1().project(
        result.model_copy(update={"plan": legacy}),
        output,
        snapshot,
        catalog,
    )
    summary = next(block for block in view.blocks if block.kind == "summary")
    assert summary.citation_ids == ("citation-1",)
    assert view.delivery_plan_ref.artifact_hash == legacy.content_hash


def test_summary_cannot_borrow_unbound_evidence_from_the_report(two_source_answer):
    result, output, snapshot, catalog = two_source_answer
    plan = result.plan
    summary = next(s for s in plan.sections if s.kind == "summary")
    wrong = summary.binding.model_copy(update={"evidence_ids": (catalog.items[1].evidence_id,)})
    sections = tuple(
        s.model_copy(update={"binding": wrong}) if s.kind == "summary" else s for s in plan.sections
    )
    inconsistent = DeliveryPlanV1.create(**{**plan.model_dump(), "sections": sections})
    with pytest.raises(ValueError, match="outside its section binding"):
        DeterministicAnswerViewProjectorV1().project(
            result.model_copy(update={"plan": inconsistent}),
            output,
            snapshot,
            catalog,
        )


def test_summary_only_selects_its_own_calculations_not_sibling_tables():
    _, _, _, _, _, result = _delivery_case("analytics", surface="artifact")
    bindings = {item.kind: item.binding for item in result.plan.sections}
    assert bindings["summary"].calculation_ids == ("calculation-1",)
    assert bindings["summary"].data_view_ids == ()
    assert bindings["artifact"].calculation_ids == ("calculation-1", "calculation-2")
    assert bindings["artifact"].data_view_ids == bindings["data_table"].data_view_ids


def test_summary_preserves_paragraphs_and_findings_only_present_remaining_claims():
    handoff, snapshot, _, catalog, request, _ = _delivery_case()
    claims = tuple(
        snapshot.verified_claims[0].model_copy(
            update={"claim_id": f"claim-{i}", "text": f"已核验事实 {i}，保留适用条件。"}
        )
        for i in range(6)
    )
    values = snapshot.model_dump(exclude={"schema_version", "content_hash"})
    values["verified_claims"] = claims
    snapshot = VerifiedAnalysisSnapshotV2.create(**values)
    built = AnalysisSnapshotBuildResultV2(
        build_result_id="reading-order",
        verification_result_ref=ArtifactRef(
            artifact_id="verification", revision=1, artifact_hash="a" * 64
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    output = AnalysisOutputAdapterV1().adapt(handoff, built, produced_at=snapshot.data_as_of)
    request = request.model_copy(
        update={"analysis_output": output, "analysis_output_ref": output.to_ref()}
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    text = document_compatibility_text(view)
    for claim in claims:
        assert text.count(claim.text) == 1
    summary = next(block for block in view.blocks if block.kind == "summary")
    assert "\n\n".join(claim.text for claim in claims[:4]) == summary.body
    findings = next(block for block in view.blocks if block.kind == "key_findings")
    assert [item.text for item in findings.items] == [claim.text for claim in claims[4:]]
    assert view.citations == tuple(view.citations) and len(view.citations) == 1


@pytest.mark.parametrize(
    "body",
    [
        "| 对象 | 型号 |\n| --- | --- |\n| 样品 | M-12 |",
        "1. 检查库存。\n   - 不足时登记候补。\n2. 提交领用。",
        "```mermaid\nflowchart TD\n A --> B\n```",
        "$$r = (b-a)/a$$",
    ],
)
def test_unsummarized_structured_claim_survives_the_actual_compatibility_projection(body):
    handoff, snapshot, _, catalog, request, _ = _delivery_case()
    claims = tuple(
        snapshot.verified_claims[0].model_copy(
            update={"claim_id": f"claim-{i}", "text": body if i == 4 else f"已核验事实{i}。"}
        )
        for i in range(5)
    )
    values = snapshot.model_dump(exclude={"schema_version", "content_hash"})
    values["verified_claims"] = claims
    snapshot = VerifiedAnalysisSnapshotV2.create(**values)
    built = AnalysisSnapshotBuildResultV2(
        build_result_id="structured-tail",
        verification_result_ref=ArtifactRef(
            artifact_id="verification", revision=1, artifact_hash="a" * 64
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    output = AnalysisOutputAdapterV1().adapt(handoff, built, produced_at=snapshot.data_as_of)
    request = request.model_copy(
        update={"analysis_output": output, "analysis_output_ref": output.to_ref()}
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    assert document_compatibility_text(view).split("\n\n")[-1] == body
    assert view.citations[0].citation_id == "citation-1"


def test_chat_single_claim_has_no_generic_heading():
    handoff, snapshot, _, catalog, request, _ = _delivery_case()
    claims = snapshot.verified_claims[:1]
    values = snapshot.model_dump(exclude={"schema_version", "content_hash"})
    values["verified_claims"] = claims
    snapshot = VerifiedAnalysisSnapshotV2.create(**values)
    built = AnalysisSnapshotBuildResultV2(
        build_result_id="reading-order",
        verification_result_ref=ArtifactRef(
            artifact_id="verification", revision=1, artifact_hash="a" * 64
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )
    output = AnalysisOutputAdapterV1().adapt(handoff, built, produced_at=snapshot.data_as_of)
    request = request.model_copy(
        update={"analysis_output": output, "analysis_output_ref": output.to_ref()}
    )
    result = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    view = DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)
    summary = next(block for block in view.blocks if block.kind == "summary")
    assert summary.label is None and summary.headline is None
    assert summary.body == claims[0].text
