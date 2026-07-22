"""Prepare a governed analysis plan without dispatching any tool or data query."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.execution_plan import ExecutionPlan, ExecutionPlanCompiler
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.domain.agent_run.planning import AgentAnalysisPlanner, AnalysisPlan
from app.domain.agent_run.policy import UnderstandingPolicy, UnderstandingPolicyDecision
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import DeterministicResolver, ResolvedUnderstanding
from app.domain.agent_run.router import (
    MainHierarchicalRouter,
    MainRouteDecision,
    RouterInputSnapshot,
)
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.workspace.intent_router import WorkspaceIntentRouter


class PreparedOperatingAnalysis(BaseModel):
    """The only hand-off from understanding to a future tool scheduler."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    context_packet_id: str
    status: Literal["ready", "clarify", "fallback"]
    resolved: ResolvedUnderstanding
    policy: UnderstandingPolicyDecision
    route: MainRouteDecision
    analysis_plan: AnalysisPlan | None = None
    execution_plan: ExecutionPlan | None = None
    reason_codes: list[str]


class OperatingAnalysisService:
    """Application boundary for Batch 02; it cannot execute tools or SQL."""

    def __init__(
        self,
        *,
        registry: AgentRunRegistry,
        legacy_router: WorkspaceIntentRouter,
        planner: AgentAnalysisPlanner | None = None,
        compiler: ExecutionPlanCompiler | None = None,
        relative_time_enabled: bool = False,
    ) -> None:
        self._registry = registry
        self._policy = UnderstandingPolicy()
        self._router = MainHierarchicalRouter(legacy_router)
        self._planner = planner or AgentAnalysisPlanner()
        self._compiler = compiler or ExecutionPlanCompiler()
        self._relative_time_enabled = relative_time_enabled

    def prepare(
        self,
        *,
        packet: ContextPacket,
        candidate: UnderstandingCandidate,
        role: str,
        reference_date: date,
        explicit_workspace: str | None = None,
    ) -> PreparedOperatingAnalysis:
        """Validate registered semantics and compile a plan; no tool is invoked here.

        ``reference_date`` must come from the approved source snapshot/cutoff,
        never from the wall clock.  This prevents silently changing period
        semantics as data refreshes.
        """

        resolver = DeterministicResolver(
            entity_registry=self._registry,
            source_binding_registry=_RegistrySourceBindingAdapter(self._registry),
            reference_date=reference_date,
            relative_time_enabled=self._relative_time_enabled,
        )
        resolved = resolver.resolve(candidate, packet)
        authorization = self._registry.authorization_for(role)
        policy = self._policy.decide(
            packet=packet,
            resolved=resolved,
            authorization=authorization,
            explicit_workspace=explicit_workspace,
        )
        route = self._router.route(
            snapshot=RouterInputSnapshot.from_context(packet=packet, resolved=resolved),
            policy=policy,
        )
        if policy.action == "clarify":
            return _prepared(packet, resolved, policy, route, status="clarify")
        if (
            policy.action != "approved"
            or route.execution_policy != "single_or_composite_plan_required"
        ):
            return _prepared(packet, resolved, policy, route, status="fallback")

        analysis_plan = self._planner.compile(
            route=route,
            resolved=resolved,
            approved_capabilities=authorization.allowed_capabilities,
        )
        if analysis_plan.status != "ready":
            return _prepared(
                packet,
                resolved,
                policy,
                route,
                status="clarify",
                analysis_plan=analysis_plan,
            )

        try:
            execution_plan = self._compiler.compile(analysis_plan)
            PlanValidator(
                approved_capabilities=authorization.allowed_capabilities,
                approved_source_bindings=self._registry.enabled_source_ids(),
            ).validate(execution_plan)
        except (PlanValidationError, ValueError):
            return _prepared(
                packet,
                resolved,
                policy,
                route,
                status="clarify",
                analysis_plan=analysis_plan,
                extra_reason="PLAN_VALIDATION_DENIED",
            )
        return _prepared(
            packet,
            resolved,
            policy,
            route,
            status="ready",
            analysis_plan=analysis_plan,
            execution_plan=execution_plan,
        )


def _prepared(
    packet: ContextPacket,
    resolved: ResolvedUnderstanding,
    policy: UnderstandingPolicyDecision,
    route: MainRouteDecision,
    *,
    status: Literal["ready", "clarify", "fallback"],
    analysis_plan: AnalysisPlan | None = None,
    execution_plan: ExecutionPlan | None = None,
    extra_reason: str | None = None,
) -> PreparedOperatingAnalysis:
    reasons = [*route.reason_codes]
    if analysis_plan is not None:
        reasons.extend(analysis_plan.reason_codes)
    if extra_reason is not None:
        reasons.append(extra_reason)
    return PreparedOperatingAnalysis(
        context_packet_id=packet.context_packet_id,
        status=status,
        resolved=resolved,
        policy=policy,
        route=route,
        analysis_plan=analysis_plan,
        execution_plan=execution_plan,
        reason_codes=list(dict.fromkeys(reasons)),
    )


class _RegistrySourceBindingAdapter:
    """Keep entity lookup and source lookup as separate registry ports."""

    def __init__(self, registry: AgentRunRegistry) -> None:
        self._registry = registry

    def resolve(self, workspace: str):
        return self._registry.analytics_binding(workspace)
