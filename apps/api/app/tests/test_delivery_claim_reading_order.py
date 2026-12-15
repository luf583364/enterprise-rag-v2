"""Summary and findings cover verified claims once, keeping the unsummarized tail."""

from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.tests.test_delivery_planner_v1 import _delivery_case
import pytest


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
