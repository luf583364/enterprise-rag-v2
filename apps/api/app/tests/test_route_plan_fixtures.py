"""Shared fixtures for RoutePlan main-path tests.

These helpers intentionally exercise only the authoritative RoutePlan path;
the retired migration comparison observer has no test fixture anymore.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.application.query_routing.goal_routing_service import GoalRoutingResult
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import EvidenceRequirement, GoalSpec, ScopeIntent
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.tests.test_pending_route_state_v1 import _envelope

NOW = datetime(2026, 7, 21, 1, 0, tzinfo=UTC)


class _FakeGoalRouting:
    def __init__(self, *results: GoalRoutingResult) -> None:
        self._results = list(results)

    def route(self, **_kwargs) -> GoalRoutingResult:
        return self._results.pop(0)


def _clarification(tmp_path) -> RouteClarificationService:
    engine = make_engine(f"sqlite:///{(tmp_path / 'route-plan.db').as_posix()}")
    init_db(engine)
    tokens = iter(("a" * 32, "b" * 32, "c" * 32))
    state_ids = iter(("pending-1", "pending-2", "pending-3"))
    return RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: next(state_ids),
    )


def _validator() -> RoutePlanValidator:
    path = Path(__file__).resolve().parents[2] / "config" / "goal_registry.example.yaml"
    return RoutePlanValidator(GoalRegistry.from_yaml(path))


def _scope() -> ScopeIntent:
    return ScopeIntent(
        requested_resource_refs=RequestedResources(),
        derivation="llm_candidate",
    )


def _clarify() -> GoalRoutingResult:
    return GoalRoutingResult(
        status="clarify",
        scope_intent=_scope(),
        reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
        missing_requirements=("time_scope",),
    )


def _proceed(request_id: str = "request-1") -> GoalRoutingResult:
    grant = AuthorizedScopeGrant(
        grant_id=f"grant-{request_id}",
        request_id=request_id,
        trace_id=request_id,
        actor_id="actor-1",
        role="analyst",
        workspace="knowledge",
        capability_registry_version="cap-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("kb_default",),
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    goal = GoalSpec(
        goal_id="goal-1",
        ordinal=1,
        domain="knowledge",
        goal_type="knowledge.question_answer",
        objective="Answer using governed knowledge",
        standalone_query="governed query",
        evidence_requirements=(
            EvidenceRequirement(
                requirement_id="evidence-1",
                evidence_kind="governed_document",
            ),
        ),
        confidence=0.9,
    )
    return GoalRoutingResult(
        status="proceed",
        goals=(goal,),
        scope_intent=_scope(),
        grant=grant,
    )


def _packet(query: str, request_id: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id=f"context-{request_id}",
        envelope=AgentRunEnvelope(
            request_id=request_id,
            session_id="session-1",
            workspace_mode="business",
            raw_query=query,
            release_id="release-1",
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            history_scope="none",
        ),
    )


def _env(request_id: str):
    envelope = _envelope()
    return envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            )
        }
    )


def _resume(result) -> PendingRouteResume:
    assert result.plan is not None and result.plan.clarification is not None
    return PendingRouteResume(
        pending_route_state_id=result.plan.clarification.pending_route_state_ref,
        resume_token=result.plan.clarification.resume_token,
    )
