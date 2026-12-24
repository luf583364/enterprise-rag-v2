"""Request-local sales decisions. Nothing here grants access or signs a binding."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.resolver import DeterministicResolver, ResolvedGoalV1, ResolvedGoalsV1
from app.domain.agent_run.understanding import (
    MultiGoalUnderstandingError,
    SalesReviewWindow,
    UnderstandingCandidateV2,
)
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.analytics.time_model import is_month_edit_operand
from app.domain.query_routing.analysis_binding import conflicting_monthly_operation
from app.domain.query_routing.attachment_order_question import (
    explicit_population_limit,
    has_explicit_change_operation,
)
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.lf_metric_intent import (
    SalesMeasureEvidence,
    mask_bound_metric,
    metric_condition_text,
    named_metrics,
    reviewable_sales_measure,
)
from app.domain.query_routing.query_envelope import QueryEnvelope, has_historical_analysis_ref
from app.domain.query_routing.routing_preference import RoutingPreferenceDecision


def _check_edit_scope(goal, query: str, local: ResolvedGoalV1, reference: date | None) -> None:
    """An edit cannot introduce filters, irrespective of review label or budget."""
    text = "".join(metric_condition_text(goal, query).split()).strip("。！？，,；;!?")
    limit = explicit_population_limit(text)
    if not limit:
        return
    if not limit[0].startswith(("只", "仅")):
        raise MultiGoalUnderstandingError("LF_POPULATION_RESTRICTED")
    # Only a whole, positive restriction on the already verified operand is safe.
    # Unknown modifiers on either side may name a population.
    if limit.start():
        raise MultiGoalUnderstandingError("LF_POPULATION_UNCERTAIN")
    operand = text[limit.end() :]
    if named_metrics(operand) == ((operand, local.metric_id),):
        return
    remainder = mask_bound_metric(operand, local.metric_id).strip()
    if is_month_edit_operand(remainder, reference, local.time_scope.start.year):
        return
    raise MultiGoalUnderstandingError("LF_POPULATION_UNCERTAIN")


def _single_answer(candidate: UnderstandingCandidateV2) -> bool:
    return (
        len(candidate.goal_candidates) == 1
        and not candidate.unmapped_requirements
        and candidate.desired_output != "report"
        and not candidate.deliverable_spec.export_formats
    )


def _standalone(
    candidate: UnderstandingCandidateV2, packet: ContextPacket, envelope: QueryEnvelope
) -> bool:
    return (
        _single_answer(candidate)
        and not candidate.shared_constraints
        and packet.effective_query == envelope.query_input.raw_query
        and packet.mode == "normal"
        and envelope.requested_resources.selection_mode == "auto"
    )


def restatement_fields(candidate: UnderstandingCandidateV2) -> dict:
    """An operation conflict invalidates dependencies, including any accepted offer."""
    missing = {"analysis_restatement", "objective", "time_scope"}
    if candidate.goal_candidates[0].goal_type == "business.comparison":
        missing.add("comparison_basis")
    return dict(
        time_scope=None,
        metric_id=None,
        pending_time_text=None,
        threshold_reply=None,
        confirmed_proposal_hash=None,
        comparison_period=None,
        comparison_direction=None,
        resolved_slot_refs=(),
        inherited_constraint_origins=(),
        missing_requirements=tuple(sorted(missing)),
    )


def _request_complete_period(local: ResolvedGoalV1) -> ResolvedGoalV1:
    """Keep only a verified standalone measure. Even a parseable endpoint is unsafe."""
    if (
        not local.analysis_version
        or local.metric_id not in SALES_METRICS
        or local.conflicts
        or local.entity_refs
        or local.comparison_state != "single"
        or set(local.missing_requirements) - {"time_scope", "time_range", "year"}
    ):
        raise MultiGoalUnderstandingError("LF_PERIOD_INCOMPLETE")
    return local.model_copy(
        update={
            "time_scope": None,
            "pending_time_text": None,
            "inherited_constraint_origins": (),
            "missing_requirements": ("complete_period", "time_scope"),
            "resolved_slot_refs": tuple(
                ref for ref in local.resolved_slot_refs if not ref.startswith("slot:time_scope:")
            ),
        }
    )


@dataclass(frozen=True, slots=True)
class SalesTurn:
    """First turns own the review budget. Resumed turns carry only approved context."""

    window: SalesReviewWindow | None = None
    prior_query: str | None = None
    measure: SalesMeasureEvidence | None = None
    reply_action: str | None = None

    @classmethod
    def for_reply(cls, prior_query: str, action: str | None = None) -> SalesTurn | None:
        if action == "drop_comparison":
            return cls()  # The withdrawn comparison cannot veto its own removal.
        if action in {None, "accept_proposal", "period_edit", "select_metric", "condition_edit"}:
            return cls(prior_query=prior_query, reply_action=action)
        return None  # An explanation or another question cannot authorize an operation.

    @property
    def blocked_reason(self) -> str | None:
        return self.window.scope.blocked_reason if self.window and self.window.scope else None

    def check_candidate(
        self,
        candidate,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        preference: RoutingPreferenceDecision,
        *,
        resumable: bool,
    ) -> None:
        """Stop before compatibility fallbacks. Only an open range may reach resolution."""
        reason = self.blocked_reason
        if not reason:
            return
        if (
            reason == "LF_PERIOD_INCOMPLETE"
            and resumable
            and isinstance(candidate, UnderstandingCandidateV2)
            and _standalone(candidate, packet, envelope)
            and preference.constraint not in {"knowledge", "business_identifier"}
            and envelope.delivery_preference.mode != "report"
            and not has_historical_analysis_ref(envelope)
        ):
            goal = candidate.goal_candidates[0]
            if (
                goal.goal_type == "business.descriptive_analysis"
                and goal.output_intent != "comparison"
                and not goal.recent_business_review
                and not goal.analysis_followup
                and not goal.metric_alternatives
                and not goal.subject_mentions
            ):
                return
        raise MultiGoalUnderstandingError(reason)

    def project_measure(
        self,
        resolved: ResolvedGoalsV1,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        resolver: DeterministicResolver,
        registry: GoalRegistry,
    ) -> tuple[ResolvedGoalsV1, SalesTurn]:
        """A metric can affect calendar resolution. Never keep a partial projection."""
        candidate = resolved.candidate
        if (
            not self.window
            or not self.window.can_review
            or not self.window.scope
            or self.blocked_reason
            or not _standalone(candidate, packet, envelope)
        ):
            return resolved, self
        local = resolved.goal_resolutions[0]
        if (
            not local.analysis_version
            or local.metric_id
            or local.conflicts
            or local.entity_refs
            or "objective" not in local.missing_requirements
            or set(local.missing_requirements)
            - {"objective", "time_scope", "time_range", "comparison_basis"}
        ):
            return resolved, self
        evidence = reviewable_sales_measure(candidate.goal_candidates[0], packet.effective_query)
        if not evidence:
            return resolved, self
        provisional = resolver.resolve_goals(
            candidate,
            packet,
            goal_registry=registry,
            bind_analysis=True,
            sales_clarification=True,
            reviewed_metric=evidence,
        )
        checked = provisional.goal_resolutions[0]
        if (
            checked.metric_id != evidence.metric_id
            or not checked.analysis_ready
            or checked.entity_refs
        ):
            return resolved, self
        return provisional, replace(self, measure=evidence)

    def decide(
        self, resolved: ResolvedGoalsV1, query: str, *, reference_date: date | None = None
    ) -> ResolvedGoalsV1:
        """After source and access checks, adjudicate the merged conditions once."""
        candidate = resolved.candidate
        reason = self.blocked_reason
        if not _single_answer(candidate):
            if reason or self.measure:
                raise MultiGoalUnderstandingError(reason or "SEMANTIC_UNCERTAIN")
            return resolved
        local = resolved.goal_resolutions[0]
        if reason:
            if reason != "LF_PERIOD_INCOMPLETE":
                raise MultiGoalUnderstandingError(reason)
            local = _request_complete_period(local)
            resolved = resolved.model_copy(update={"goal_resolutions": (local,)})
        eligible = (
            local.analysis_version and local.metric_id in SALES_METRICS and not local.conflicts
        )
        ready = eligible and local.analysis_ready
        if self.measure and (not ready or local.metric_id != self.measure.metric_id):
            raise MultiGoalUnderstandingError("SEMANTIC_UNCERTAIN")
        if not eligible:
            return resolved
        goal = candidate.goal_candidates[0]
        comparison = local.comparison_state
        if comparison == "invalid":
            raise MultiGoalUnderstandingError("SEMANTIC_UNCERTAIN")
        calendar_edit = goal.analysis_followup in {
            "replace_month",
            "replace_year_month",
            "replace_period",
            "previous_month",
            "next_month",
            "previous_quarter",
            "next_quarter",
        }
        # Typed subset/threshold edits and menu choices have separate operand checks.
        ordinary_reply = self.prior_query and self.reply_action in {
            None,
            "accept_proposal",
            "period_edit",
        }
        if ready and (goal.analysis_followup or ordinary_reply):
            _check_edit_scope(goal, query, local, reference_date)
        if self.measure or (ready and self.window and self.window.review_required):
            if not self.window or not self.window.verify(
                query,
                has_comparison=comparison == "paired",
                evidence=self.measure or SalesMeasureEvidence(local.metric_id),
                calendar_edit=calendar_edit,
            ):
                raise MultiGoalUnderstandingError("SEMANTIC_UNCERTAIN")

        answer = local.analysis_answer_for(goal)
        if conflicting_monthly_operation(answer, query, self.prior_query) or (
            comparison == "single"
            and goal.goal_type == "business.descriptive_analysis"
            and (
                has_explicit_change_operation(query)
                or self.prior_query
                and has_explicit_change_operation(self.prior_query)
            )
        ):
            pending = local.model_copy(update=restatement_fields(candidate))
            return ResolvedGoalsV1(candidate=candidate, goal_resolutions=(pending,))
        return resolved
