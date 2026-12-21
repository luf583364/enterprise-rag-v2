"""One dated sales-review proposal within the existing encrypted slot context."""

from datetime import timedelta

from app.domain.analytics.time_model import TimeRange, recent_complete_months
from app.domain.query_routing.analysis_binding import (
    AnalysisBindingV1,
    AnalysisPeriodV1,
    SALES_AMOUNT,
    REVIEW_MONTHS,
)
from app.domain.query_routing.hashing import canonical_sha256, resolved_slot_ref


def suggest_sales_review(reference_date, *, goal_id, requirement_id):
    period = AnalysisPeriodV1.from_range(recent_complete_months(reference_date, REVIEW_MONTHS))
    values = dict(
        metric_id=SALES_AMOUNT,
        primary_period=period.model_dump(mode="json"),
        comparison_period=None,
        comparison_direction=None,
        granularity="month",
        origin="confirmed_proposal",
    )
    return AnalysisBindingV1(
        **values, binding_hash=AnalysisBindingV1.digest(goal_id, requirement_id, values)
    )


def offered_period(binding):
    return TimeRange(
        period_type="custom",
        start=binding.primary_period.start,
        end=binding.primary_period.end_exclusive - timedelta(days=1),
    )


def proposal_question(binding):
    period = offered_period(binding)
    return (
        f"想看看最近生意是变好了还是变差了？我可以先看{period.start.year}年{period.start.month}月"
        f"到{period.end.year}年{period.end.month}月每月的销售额（人民币），比较各月变化。按这个范围看吗？"
    )


def display_ref(state):
    if not state.proposal_binding_hash:
        return None
    return canonical_sha256(
        {
            "version": "analysis-display.v1",
            "pending": state.state_hash,
            "binding": state.proposal_binding_hash,
        }
    )


def verified_display(state, source, envelope, receipt):
    """No semantic decision can supply a display receipt or select among alternatives."""
    if not receipt or not state.proposal_binding_hash or len(state.goal_states) != 1:
        return None
    original = source.original.query_envelope
    proposal = source.current.resolved_goals.analysis_proposal
    (target,) = state.goal_states
    if (
        not proposal
        or proposal != source.original.resolved_goals.analysis_proposal
        or source.current != source.original
        or state.attempt != 1
        or state.route_plan_revision != 1
        or original.workspace_preference != envelope.workspace_preference
        or original.query_input.timezone != envelope.query_input.timezone
        or proposal.binding_hash != state.proposal_binding_hash
        or receipt.ref != display_ref(state)
        or receipt.question != proposal_question(proposal)
        or proposal.origin != "confirmed_proposal"
        or proposal.metric_id != SALES_AMOUNT
        or proposal.comparison_period
        or target.goal_type != "business.descriptive_analysis"
        or proposal.binding_hash
        != proposal.digest(
            target.goal_id,
            target.requirement_id,
            proposal.model_dump(mode="json", exclude={"binding_hash"}),
        )
    ):
        return None
    return proposal


def sales_review_slots(period, *, confirmation=None):
    return dict(
        metric_id=SALES_AMOUNT,
        time_scope=period,
        confirmed_proposal_hash=confirmation,
        missing_requirements=(),
        resolved_slot_refs=(
            resolved_slot_ref("objective", SALES_AMOUNT),
            resolved_slot_ref("metric", SALES_AMOUNT),
            resolved_slot_ref("time_scope", f"{period.start}:{period.end}"),
        ),
    )
