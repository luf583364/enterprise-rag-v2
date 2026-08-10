"""Top-level passive coordinator for one Execution/Evidence/Analysis Shadow."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.application.analysis_shadow_comparison_service import (
    AnalysisShadowComparisonService,
)
from app.application.analysis_shadow_runner import AnalysisShadowRunner
from app.application.document_rag_analysis import DocumentRagAnalysisUnavailable
from app.application.execution_evidence_shadow import (
    CapturedCapabilityResult,
    ExecutionEvidenceShadow,
    ExecutionEvidenceShadowRunResult,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.observability.analysis_shadow import AnalysisShadowComparisonRecord


AnalysisPrimaryUnavailable = DocumentRagAnalysisUnavailable


@dataclass(frozen=True)
class AnalysisPrimaryRunResult:
    execution_evidence: ExecutionEvidenceShadowRunResult
    analysis_record: AnalysisShadowComparisonRecord
    view_model: AnswerViewModelV1


class AnalysisPassiveShadow:
    """Run Analysis over one authorized result.

    Shadow comparison persistence is optional. ``run_primary`` treats only the
    governed Delivery view as authoritative; an observability projection can
    never approve or reject the user-facing answer.
    """

    def __init__(
        self,
        *,
        execution_evidence_shadow: ExecutionEvidenceShadow,
        runner: AnalysisShadowRunner,
        comparison_service: AnalysisShadowComparisonService | None,
    ) -> None:
        self._execution_evidence = execution_evidence_shadow
        self._runner = runner
        self._comparison = comparison_service

    def observe_best_effort(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
        delivery_view_consumer: Callable[[AnswerViewModelV1], None] | None = None,
    ):
        """Shadow errors are isolated after the single source invocation."""

        try:
            if route_plan is None:
                return self._execution_evidence.observe_best_effort(
                    observation,
                    envelope=envelope,
                    route_plan=route_plan,
                    grant=grant,
                    context_packet=context_packet,
                )
            result = self._execution_evidence.run(
                observation,
                envelope=envelope,
                route_plan=route_plan,
                grant=grant,
                context_packet=context_packet,
            )
            if result is None:
                return None
            analysis_record = self._runner.run(
                route_plan=route_plan,
                evidence=result.evidence,
                sufficiency=result.sufficiency,
                legacy=result.legacy_projection,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
                execution_evidence_comparison_id=(
                    result.comparison_record.comparison_id
                    if result.comparison_record is not None
                    else None
                ),
                observed_at=result.sufficiency.assessed_at,
                locale=(envelope.query_input.locale if envelope is not None else "zh-CN"),
                timezone=(
                    envelope.query_input.timezone if envelope is not None else "Asia/Shanghai"
                ),
                delivery_view_consumer=delivery_view_consumer,
            )
            if self._comparison is not None:
                self._comparison.record_best_effort(analysis_record)
            return result.comparison_record
        except Exception:
            return None

    def run_primary(
        self,
        observation: CapturedCapabilityResult,
        *,
        envelope: QueryEnvelope | None,
        route_plan: RoutePlan | None,
        grant: AuthorizedScopeGrant | None,
        context_packet: ContextPacket | None,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ) -> AnalysisPrimaryRunResult:
        """Run the same pure contracts as authority and fail on any open edge."""

        if route_plan is None or grant is None:
            raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_ROUTE_CONTEXT_MISSING",))
        result = self._execution_evidence.run(
            observation,
            envelope=envelope,
            route_plan=route_plan,
            grant=grant,
            context_packet=context_packet,
            orchestration_runtime="document-rag-primary.v1",
        )
        if result is None:
            raise AnalysisPrimaryUnavailable(("ANALYSIS_PRIMARY_EVIDENCE_UNAVAILABLE",))
        views: list[AnswerViewModelV1] = []
        analysis_record = self._runner.run(
            route_plan=route_plan,
            evidence=result.evidence,
            sufficiency=result.sufficiency,
            legacy=result.legacy_projection,
            analysis_directive=analysis_directive,
            analysis_directive_decision=analysis_directive_decision,
            execution_evidence_comparison_id=(
                result.comparison_record.comparison_id
                if result.comparison_record is not None
                else None
            ),
            observed_at=result.sufficiency.assessed_at,
            locale=(envelope.query_input.locale if envelope is not None else "zh-CN"),
            timezone=(
                envelope.query_input.timezone if envelope is not None else "Asia/Shanghai"
            ),
            delivery_view_consumer=views.append,
        )
        # Admin comparison persistence stays best-effort and never decides the
        # user-facing result. A closed Delivery view is the production gate.
        if self._comparison is not None:
            self._comparison.record_best_effort(analysis_record)
        if len(views) != 1:
            raise AnalysisPrimaryUnavailable(
                (
                    "ANALYSIS_PRIMARY_DELIVERY_NOT_CLOSED",
                    *analysis_record.shadow.reason_codes,
                )
            )
        return AnalysisPrimaryRunResult(
            execution_evidence=result,
            analysis_record=analysis_record,
            view_model=views[0],
        )
