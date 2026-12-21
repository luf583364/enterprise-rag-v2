from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.agent_run.resolver import ResolvedGoalV1
from app.domain.agent_run.understanding import SlotCandidate
from app.domain.analytics.time_model import TimeRange
from app.domain.query_routing.analysis_binding import AnalysisBindingV1, AnalysisPeriodV1
from app.domain.query_routing.semantic_task_context import PendingReplyDecisionV1


def test_period_is_half_open_and_binding_is_goal_specific():
    local = ResolvedGoalV1(
        candidate_id="a",
        metric_id="sales_amount_total",
        analysis_version="analysis-binding.v1",
        time_scope=TimeRange(period_type="custom", start=date(2026, 9, 1), end=date(2026, 11, 30)),
    )
    binding = AnalysisBindingV1.from_resolved(local, goal_id="g", requirement_id="r")
    assert binding.primary_period.bounds == (date(2026, 9, 1), date(2026, 12, 1))
    assert (
        AnalysisBindingV1.from_resolved(local, goal_id="h", requirement_id="r").binding_hash
        != binding.binding_hash
    )
    for field in ("origin", "granularity", "binding_hash"):
        with pytest.raises(ValidationError):
            AnalysisBindingV1.model_validate(binding.model_dump(exclude={field}))
    for patch in (
        dict(metric_id="unknown"),
        dict(origin="unconfirmed"),
        dict(comparison_direction="primary_minus_comparison"),
        dict(comparison_period=binding.primary_period),
    ):
        with pytest.raises(ValidationError):
            AnalysisBindingV1.model_validate({**binding.model_dump(), **patch})
    with pytest.raises(ValidationError):
        SlotCandidate(slot_type="metric", value="sales_amount_total", analysis_binding=binding)


@pytest.mark.parametrize(
    "start,end",
    [("2026-01-02", "2026-02-01"), ("2026-01-01", "2026-01-31"), ("2026-01-01", "2026-01-01")],
)
def test_partial_or_empty_period_fails(start, end):
    with pytest.raises(ValidationError):
        AnalysisPeriodV1(start=start, end_exclusive=end)


def test_reply_proposal_is_not_an_authorization():
    data = dict(
        schema_version="pending-reply-decision.v1",
        action="supplement",
        target_ordinal=1,
        metric_id_candidate="sales_amount_total",
        confidence=0.95,
    )
    with pytest.raises(ValidationError):
        PendingReplyDecisionV1(**data)
    decision = PendingReplyDecisionV1(**data, value_span={"start": 2, "end": 4})
    assert decision.verified_text("统计营收", expected_ordinal=1) == "营收"
    with pytest.raises(ValueError):
        decision.verified_text("统计营收", expected_ordinal=2)


def test_metric_contract_matches_governed_catalog():
    from app.application.data_services.lf_analytics_request import _QUERY_BY_METRIC
    from app.domain.query_routing.lf_metric_intent import LF_METRIC_IDS

    assert LF_METRIC_IDS == set(_QUERY_BY_METRIC)
