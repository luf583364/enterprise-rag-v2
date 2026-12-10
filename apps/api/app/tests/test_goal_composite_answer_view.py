from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.application.delivery.goal_composite_delivery_projection import (
    project_goal_composite_answer_view,
)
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
