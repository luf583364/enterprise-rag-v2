from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.container import build_route_plan_clarification_runtime
from app.application.goal_routing_service import GoalRoutingResult
from app.application.route_clarification_service import RouteClarificationService
from app.application.route_plan_service import RoutePlanService
from app.application.route_plan_shadow_compare import RoutePlanShadowCompare
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import PendingRouteResume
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
    first_hash = canonical_sha256(first.plan)
    second = service.plan(
        packet=_packet("2026年", "request-2"),
        envelope=_env("request-2"),
        continuation=_resume(first),
    )
    third = service.plan(
        packet=_packet("2025年", "request-3"),
        envelope=_env("request-3"),
        continuation=_resume(second),
    )

    assert first.plan is not None and first.plan.disposition == "clarify"
    assert second.plan is not None and second.plan.disposition == "clarify"
    assert third.plan is not None and third.plan.disposition == "reject"
    assert [first.plan.revision, second.plan.revision, third.plan.revision] == [1, 2, 3]
    assert first.plan.route_plan_id == second.plan.route_plan_id == third.plan.route_plan_id
    assert second.plan.lineage.previous_route_plan_revision == 1
    assert second.plan.lineage.caused_by_trace_id == "request-1"
    assert third.plan.lineage.caused_by_trace_id == "request-2"
    assert canonical_sha256(first.plan) == first_hash
    assert third.plan.rejection is not None
    assert third.plan.rejection.rejection_code == "CLARIFICATION_ATTEMPTS_EXHAUSTED"


def test_invalid_resume_token_fails_before_goal_routing(tmp_path) -> None:
    routing = _FakeGoalRouting(_clarify(), _clarify())
    service = RoutePlanService(
        goal_routing=routing,
        validator=_validator(),
        clarification=_clarification(tmp_path),
        pending_enabled=True,
        clock=lambda: NOW,
    )
    first = service.plan(packet=_packet("分析销售额", "request-1"), envelope=_env("request-1"))

    result = service.plan(
        packet=_packet("2026年", "request-2"),
        envelope=_env("request-2"),
        continuation=PendingRouteResume(
            pending_route_state_id=first.pending_state.pending_state_id,
            resume_token="tampered-token-value-at-least-24-chars",
        ),
    )

    assert result.status == "failed"
    assert result.reason_codes == ("PENDING_ROUTE_STATE_UNAVAILABLE",)
    assert len(routing._results) == 1


def test_resume_reauthorizes_for_the_new_request(tmp_path) -> None:
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_clarify(), _proceed("request-2")),
        validator=_validator(),
        clarification=_clarification(tmp_path),
        pending_enabled=True,
        clock=lambda: NOW,
    )
    first = service.plan(packet=_packet("分析销售额", "request-1"), envelope=_env("request-1"))
    second = service.plan(
        packet=_packet("2026年", "request-2"),
        envelope=_env("request-2"),
        continuation=_resume(first),
    )

    assert second.status == "planned"
    assert second.plan is not None and second.plan.disposition == "proceed"
    assert second.grant is not None and second.grant.request_id == "request-2"
    assert second.plan.scope.authorized_scope_grant_ref == second.grant.to_ref()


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
    assert planned.plan is not None
    forbidden_values = (
        "conversation history sentinel",
        "candidate payload sentinel",
        "SELECT * FROM customer_orders",
        "oracle://user:password@customer-db",
        "resume-token-secret",
        "customer-row-secret",
    )
    sensitive_goal = planned.plan.goals[0].model_copy(
        update={
            "objective": " | ".join(forbidden_values[:3]),
            "standalone_query": " | ".join(forbidden_values[3:]),
        }
    )
    sensitive_plan = planned.plan.model_copy(update={"goals": (sensitive_goal,)})
    store = JsonlRouteComparisonStore(tmp_path)
    comparison = RoutePlanShadowCompare(store, clock=lambda: NOW).compare(
        request_id="request-1",
        trace_id="request-1",
        release_id="release-1",
        legacy_route_label="doc",
        plan=sensitive_plan,
        legacy_latency_ms=2,
        new_latency_ms=3,
    )

    assert comparison.outcome == "match"
    payload = (Path(tmp_path) / "route_comparisons.jsonl").read_text(encoding="utf-8")
    assert "secret raw query" not in payload
    for forbidden in forbidden_values:
        assert forbidden not in payload
    assert "knowledge.question_answer" in payload


def test_shadow_clarification_builds_a_plan_without_retaining_pending_state() -> None:
    clarification, pending_enabled = build_route_plan_clarification_runtime(
        authoritative=None,
        shadow_enabled=True,
        main_enabled=False,
        max_attempts=2,
        ttl_seconds=600,
    )
    assert isinstance(clarification, RouteClarificationService)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_clarify()),
        validator=_validator(),
        clarification=clarification,
        pending_enabled=pending_enabled,
        clock=lambda: NOW,
    )

    result = service.plan(
        packet=_packet("analyse sales", "request-1"),
        envelope=_env("request-1"),
    )

    assert result.status == "planned"
    assert result.plan is not None and result.plan.disposition == "clarify"
    assert result.plan.clarification is not None
    assert (
        clarification.pending_for_packet(
            envelope=_env("request-2"),
            packet=_packet("2026", "request-2"),
            continuation=None,
            now=NOW,
        )
        is None
    )


def test_shadow_uses_the_execution_allowlist_for_unsupported_composites(tmp_path) -> None:
    planned = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))
    assert planned.plan is not None
    social_goal = GoalSpec(
        goal_id="goal-2",
        ordinal=2,
        domain="conversation",
        goal_type="conversation.social_reply",
        objective="Reply socially",
        standalone_query="hello",
        confidence=0.9,
    )
    unsupported = planned.plan.model_copy(update={"goals": (*planned.plan.goals, social_goal)})

    comparison = RoutePlanShadowCompare(
        JsonlRouteComparisonStore(tmp_path), clock=lambda: NOW
    ).compare(
        request_id="request-1",
        trace_id="request-1",
        release_id="release-1",
        legacy_route_label="doc",
        plan=unsupported,
        legacy_latency_ms=2,
        new_latency_ms=3,
    )

    assert comparison.outcome == "mismatch"
    assert comparison.reason_codes == ("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",)


def test_comparison_contract_rejects_payload_like_reason_codes(tmp_path) -> None:
    planned = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))

    with pytest.raises(ValueError, match="bounded identifiers"):
        RoutePlanShadowCompare(JsonlRouteComparisonStore(tmp_path), clock=lambda: NOW).compare(
            request_id="request-1",
            trace_id="request-1",
            release_id="release-1",
            legacy_route_label="doc",
            plan=planned.plan,
            legacy_latency_ms=2,
            new_latency_ms=3,
            failure_code="SELECT customer row payload",
        )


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
    return _envelope().model_copy(
        update={
            "request_context": _envelope().request_context.model_copy(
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
