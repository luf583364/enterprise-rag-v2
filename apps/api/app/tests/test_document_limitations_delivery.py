"""Metadata consolidation never suppresses scope-specific or material restrictions."""

import pytest

from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.tests.test_delivery_planner_v1 import _delivery_case


@pytest.mark.parametrize("source_kind", ["rag", "db"])
def test_document_metadata_is_consolidated_without_changing_business_limits(source_kind):
    _, snapshot, output, catalog, request, _ = _delivery_case(source_kind)
    codes = [
        "CANDIDATE_LIMITATIONS_PRESENT",
        "DELTA_BUDGET_UNAVAILABLE",
        "ANALYSIS_DATA_AS_OF_UNKNOWN",
        "SOURCE_FRESHNESS_NOT_EXPOSED",
        "FRESHNESS_UNKNOWN_NOT_COVERED",
        "REQUIREMENT_ONLY_PARTIALLY_USABLE",
        "ANALYSIS_CANDIDATE_CLAIMS_REJECTED",
    ]
    limits = tuple(
        AnalysisLimitationV1(
            limitation_id=f"limit-{i}", code=code, message=f"已核验限制{i}", severity="warning"
        )
        for i, code in enumerate(codes)
    )
    values = output.model_dump(exclude={"schema_version", "content_hash"})
    values.update(limitations=limits, outcome="deliverable_with_limitations")
    output = type(output).create(**values)
    request = request.model_copy(
        update={"analysis_output": output, "analysis_output_ref": output.to_ref()}
    )
    planned = DeterministicDeliveryPlannerV1().plan(request, snapshot)
    view = DeterministicAnswerViewProjectorV1().project(planned, output, snapshot, catalog)
    shown = [
        item.code for block in view.blocks if block.kind == "limitations" for item in block.items
    ]
    assert set(shown) == (
        set(codes)
        if source_kind == "db"
        else {
            "FRESHNESS_UNKNOWN_NOT_COVERED",
            "REQUIREMENT_ONLY_PARTIALLY_USABLE",
            "ANALYSIS_CANDIDATE_CLAIMS_REJECTED",
        }
    )
    assert view.status == "partial"
    assert len(output.limitations) == 7
    assert "- 已核验限制" not in document_compatibility_text(view)


@pytest.mark.parametrize(
    "restriction", [{"severity": "blocking"}, {"evidence_ids": ("evidence-x",)}]
)
def test_scoped_or_blocking_metadata_is_never_deduplicated_as_global(restriction):
    from app.application.delivery.delivery_planner_v1 import _presentable_limitations

    specific = AnalysisLimitationV1(
        limitation_id="specific",
        code="SOURCE_FRESHNESS_NOT_EXPOSED",
        message="该来源更新时间未知。",
        **{"severity": "warning", **restriction},
    )
    general = AnalysisLimitationV1(
        limitation_id="general",
        code="FRESHNESS_UNKNOWN_NOT_COVERED",
        message="资料时效性无法确认。",
        severity="warning",
    )
    assert _presentable_limitations(
        (specific, general),
        suppress_attachment_internals=False,
        suppress_public_web_internals=False,
        document_content=True,
    ) == (specific, general)
