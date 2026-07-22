from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.application.route_clarification_service import RouteClarificationService
from app.domain.query_routing.pending_state import PendingRouteStateUnavailable
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.route_plan import ScopeIntent
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore

NOW = datetime(2026, 7, 21, 1, 0, tzinfo=UTC)


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'pending.db').as_posix()}")
    init_db(engine)
    return RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        max_attempts=2,
        ttl_seconds=120,
        token_factory=lambda: "resume-token-value-with-at-least-24-chars",
        state_id_factory=lambda: "pending-1",
    )


def test_pending_state_is_actor_session_bound_and_token_is_not_persisted(service) -> None:
    issued = _open(service)

    assert issued.state.attempt == 1
    assert issued.resume_token not in issued.state.model_dump_json()
    assert issued.state.token_matches(issued.resume_token)
    assert (
        service.resume_with_token(
            pending_state_id="pending-1",
            resume_token=issued.resume_token,
            envelope=_envelope(),
            now=NOW,
        ).state_hash
        == issued.state.state_hash
    )

    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_with_token(
            pending_state_id="pending-1",
            resume_token=issued.resume_token,
            envelope=_envelope(actor_id="other-user"),
            now=NOW,
        )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_with_token(
            pending_state_id="pending-1",
            resume_token="tampered-token-value-with-at-least-24-chars",
            envelope=_envelope(),
            now=NOW,
        )


def test_pending_state_expires_and_maximum_two_questions_are_enforced(service) -> None:
    issued = _open(service)
    second = service.advance(
        issued.state,
        route_plan_revision=2,
        missing_requirements=("comparison_basis",),
        resolved_slot_refs=("slot:time_scope:2026",),
        scope_intent=_scope(),
        grant_ref=None,
    )
    assert second.state.attempt == 2
    with pytest.raises(PendingRouteStateUnavailable, match="attempts"):
        service.advance(
            second.state,
            route_plan_revision=3,
            missing_requirements=("comparison_basis",),
            resolved_slot_refs=("slot:time_scope:2026",),
            scope_intent=_scope(),
            grant_ref=None,
        )

    service.close(second.state, reason="CLARIFICATION_ATTEMPTS_EXHAUSTED")
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_with_token(
            pending_state_id="pending-1",
            resume_token=second.resume_token,
            envelope=_envelope(),
            now=NOW,
        )


def test_expired_state_has_same_unavailable_shape(service) -> None:
    issued = _open(service)
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_with_token(
            pending_state_id=issued.state.pending_state_id,
            resume_token=issued.resume_token,
            envelope=_envelope(),
            now=NOW + timedelta(seconds=121),
        )


def _open(service):
    return service.open(
        envelope=_envelope(),
        route_plan_id="plan-1",
        route_plan_revision=1,
        unresolved_goal_types=("business.descriptive_analysis",),
        resolved_slot_refs=(),
        missing_requirements=("time_scope",),
        scope_intent=_scope(),
        grant_ref=None,
        now=NOW,
    )


def _scope() -> ScopeIntent:
    return ScopeIntent(
        requested_resource_refs=RequestedResources(),
        derivation="llm_candidate",
    )


def _envelope(*, actor_id: str = "actor-1", session_id: str = "session-1") -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="request-1",
            trace_id="request-1",
            root_span_id="root-1",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id=actor_id,
            role="analyst",
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id=session_id,
            message_store_revision=0,
        ),
        query_input=QueryInput(
            raw_query="分析销售额",
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="business",
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-v1",
            capability_registry_version="cap-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )
