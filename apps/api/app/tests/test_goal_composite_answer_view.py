from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.application.delivery.goal_composite_delivery_projection import (
    independent_analytics_with_empty_search,
    project_goal_composite_answer_view,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1, GoalEvidenceStatusV1
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [("ready", "ready"), ("partial", "partial"), ("refused", "refused")],
)
def test_composite_delivery_projects_through_existing_answer_view(
    outcome: str,
    expected_status: str,
    monkeypatch,
) -> None:
    request_id = "request-composite"
    citation = CitationCatalogItemV1(
        evidence_id="evidence-1",
        citation_id="citation-1",
        source_type="db_row",
    )
    projection = SimpleNamespace(
        content_hash="a" * 64,
        projected_at=datetime.now(UTC),
        outcome=outcome,
        text="已核验的复合交付",
        reason_codes=(f"GOAL_COMPOSITE_DELIVERY_{outcome.upper()}",),
        citation_catalog=(citation,),
        business=None,
        grant=SimpleNamespace(request_id=request_id, trace_id=request_id),
    )

    monkeypatch.setattr(
        "app.application.delivery.goal_composite_delivery_projection._compose",
        lambda value, **_: (value.outcome, value.text, value.citation_catalog, ()),
    )
    view = project_goal_composite_answer_view(
        projection,
        locale="zh-CN",
        timezone="Asia/Shanghai",
    )

    assert view.status == expected_status
    assert view.request_id == request_id
    assert view.content_hash
    assert view.citations[0].citation_id == "citation-1"
    if expected_status == "refused":
        assert view.blocks[0].kind == "refusal"
    else:
        assert view.blocks[0].kind == "summary"
        assert view.blocks[0].citation_ids == ("citation-1",)


@pytest.mark.parametrize(
    "change",
    [
        {"reason_code": "DOCUMENT_BUSINESS_DATE_UNKNOWN"},
        {"reason_code": "GOAL_EVIDENCE_SUBJECT_UNVERIFIED"},
        {"reason_code": "GOAL_EVIDENCE_INSUFFICIENT"},
        {"outcome": "failed", "reason_code": "GOAL_EXECUTION_PERMISSION_DENIED"},
        {"outcome": "failed", "reason_code": "RETRIEVAL_TIMEOUT"},
    ],
)
def test_only_independent_zero_hits_can_be_isolated_from_verified_analytics(change):
    sales = SimpleNamespace(
        goal_id="g1",
        goal_type="business.descriptive_analysis",
        analysis_binding=object(),
        depends_on_goal_ids=(),
    )
    lookup = SimpleNamespace(
        goal_id="g2",
        goal_type="knowledge.question_answer",
        output_intent="answer",
        document_answer_purpose="document_content",
        depends_on_goal_ids=(),
    )
    route = SimpleNamespace(goals=(sales, lookup), unmapped_requirements=())
    analytics = GoalEvidenceStatusV1(
        ordinal=1,
        requirement_id="r1",
        goal_id="g1",
        execution_disposition="scheduled",
        outcome="unsupported",
        reason_code="GOAL_EVIDENCE_ADAPTER_UNAVAILABLE",
        result_hash="1" * 64,
    )
    empty = GoalEvidenceStatusV1(
        ordinal=2,
        requirement_id="r2",
        goal_id="g2",
        execution_disposition="scheduled",
        outcome="insufficient",
        reason_code="GOAL_EVIDENCE_EMPTY",
        result_hash="2" * 64,
    )

    def status(entry):
        return GoalEvidenceStatusBatchV1.build(
            request_id="request",
            trace_id="request",
            actor_id="actor",
            release_id="release",
            route_hash="a" * 64,
            grant_hash="b" * 64,
            compilation_hash="c" * 64,
            execution_batch_hash="d" * 64,
            governance_hash="e" * 64,
            outcome="refused" if entry.outcome == "insufficient" else "not_ready",
            entries=(analytics, entry),
        )

    assert independent_analytics_with_empty_search(route, status(empty))
    assert not independent_analytics_with_empty_search(
        route, status(empty.model_copy(update=change))
    )
    lookup.depends_on_goal_ids = ("g1",)
    assert not independent_analytics_with_empty_search(route, status(empty))
    lookup.depends_on_goal_ids = ()
    sales.depends_on_goal_ids = ("g2",)
    assert not independent_analytics_with_empty_search(route, status(empty))
