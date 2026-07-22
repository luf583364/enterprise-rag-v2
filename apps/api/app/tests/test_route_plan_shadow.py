from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.application.goal_routing_service import GoalRoutingResult
from app.application.route_clarification_service import RouteClarificationService
from app.application.route_plan_service import RoutePlanService
from app.application.route_plan_shadow_compare import RoutePlanShadowCompare
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import EvidenceRequirement, GoalSpec, ScopeIntent
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.infrastructure.observability.route_comparison_store import JsonlRouteComparisonStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore

from app.tests.test_pending_route_state_v1 import _envelope

NOW = datetime(2026, 7, 21, 1, 0, tzinfo=UTC)


class _FakeGoalRouting:
    def __init__(self, *results: GoalRoutingResult) -> None:
        self._results = list(results)

    def route(self, **_kwargs) -> GoalRoutingResult:
        return self._results.pop(0)


def test_clarification_creates_new_immutable_revisions_and_stops_after_two(tmp_path) -> None:
    clarification = _clarification(tmp_path)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_clarify(), _clarify(), _clarify()),
        validator=_validator(),
        clarification=clarification,
        pending_enabled=True,
        clock=lambda: NOW,
    )

    first = service.plan(packet=_packet("分析销售额", "request-1"), envelope=_env("request-1"))
    second = service.plan(packet=_packet("2026年", "request-2"), envelope=_env("request-2"))
    third = service.plan(packet=_packet("2025年", "request-3"), envelope=_env("request-3"))

    assert first.plan is not None and first.plan.disposition == "clarify"
    assert second.plan is not None and second.plan.disposition == "clarify"
    assert third.plan is not None and third.plan.disposition == "reject"
    assert [first.plan.revision, second.plan.revision, third.plan.revision] == [1, 2, 3]
    assert first.plan.route_plan_id == second.plan.route_plan_id == third.plan.route_plan_id
    assert second.plan.lineage.previous_route_plan_revision == 1
    assert third.plan.rejection is not None
    assert third.plan.rejection.rejection_code == "CLARIFICATION_ATTEMPTS_EXHAUSTED"


def test_shadow_record_contains_only_safe_route_metadata(tmp_path) -> None:
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )
    planned = service.plan(
        packet=_packet("secret raw query", "request-1"), envelope=_env("request-1")
    )
    store = JsonlRouteComparisonStore(tmp_path)
    comparison = RoutePlanShadowCompare(store, clock=lambda: NOW).compare(
        request_id="request-1",
        trace_id="request-1",
        release_id="release-1",
        legacy_route_label="doc",
        plan=planned.plan,
        legacy_latency_ms=2,
        new_latency_ms=3,
    )

    assert comparison.outcome == "match"
    payload = (Path(tmp_path) / "route_comparisons.jsonl").read_text(encoding="utf-8")
    assert "secret raw query" not in payload
    assert "knowledge.question_answer" in payload


def _clarification(tmp_path) -> RouteClarificationService:
    engine = make_engine(f"sqlite:///{(tmp_path / 'route-plan.db').as_posix()}")
    init_db(engine)
    tokens = iter(("a" * 32, "b" * 32, "c" * 32))
    return RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: "pending-1",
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


def _proceed() -> GoalRoutingResult:
    grant = AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="request-1",
        trace_id="request-1",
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
    return _envelope().model_copy(
        update={
            "request_context": _envelope().request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            )
        }
    )
