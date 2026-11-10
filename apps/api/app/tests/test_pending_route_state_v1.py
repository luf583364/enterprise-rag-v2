from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select

from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.core.config import Settings
from app.domain.query_routing.pending_state import (
    PendingRouteState,
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
)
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
from app.infrastructure.persistence.tables import PendingRouteStateRow

NOW = datetime(2026, 7, 21, 1, 0, tzinfo=UTC)


@pytest.fixture
def service(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'pending.db').as_posix()}")
    init_db(engine)
    state_ids = iter(("pending-1", "pending-2", "pending-3"))
    return RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        max_attempts=2,
        ttl_seconds=120,
        token_factory=lambda: "resume-token-value-with-at-least-24-chars",
        state_id_factory=lambda: next(state_ids),
    )


def test_default_lifecycle_allows_three_ordered_clarification_rounds(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'three-round-default.db').as_posix()}")
    init_db(engine)
    clarification = RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        token_factory=lambda: "resume-token-value-with-at-least-24-chars",
        state_id_factory=lambda: "pending-1",
    )

    issued = _open(clarification)

    assert issued.state.max_attempts == 3


def test_pending_route_attempt_setting_defaults_to_three_and_honors_env(monkeypatch) -> None:
    monkeypatch.delenv("PENDING_ROUTE_MAX_ATTEMPTS", raising=False)
    assert Settings(_env_file=None).pending_route_max_attempts == 3

    monkeypatch.setenv("PENDING_ROUTE_MAX_ATTEMPTS", "4")
    assert Settings(_env_file=None).pending_route_max_attempts == 4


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
            resume_token=issued.resume_token,
            envelope=_envelope(session_id="other-session"),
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
        envelope=_envelope(request_id="request-2"),
        now=NOW + timedelta(seconds=1),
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
            envelope=_envelope(request_id="request-3"),
            now=NOW + timedelta(seconds=2),
            route_plan_revision=3,
            missing_requirements=("comparison_basis",),
            resolved_slot_refs=("slot:time_scope:2026",),
            scope_intent=_scope(),
            grant_ref=None,
        )

    service.close(
        second.state,
        reason="CLARIFICATION_ATTEMPTS_EXHAUSTED",
        now=NOW + timedelta(seconds=2),
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_with_token(
            pending_state_id="pending-1",
            resume_token=second.resume_token,
            envelope=_envelope(),
            now=NOW,
        )


def test_advance_appends_a_new_snapshot_and_preserves_the_previous_hash(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'append-only.db').as_posix()}")
    sessions = make_session_factory(engine)
    init_db(engine)
    tokens = iter(("a" * 32, "b" * 32))
    state_ids = iter(("pending-1", "pending-2"))
    service = RouteClarificationService(
        SqlitePendingRouteStore(sessions),
        token_factory=lambda: next(tokens),
        state_id_factory=lambda: next(state_ids),
    )
    first = _open(service)
    first_hash = first.state.state_hash

    second = service.advance(
        first.state,
        envelope=_envelope(request_id="request-2"),
        now=NOW + timedelta(seconds=1),
        route_plan_revision=2,
        missing_requirements=("comparison_basis",),
        resolved_slot_refs=("slot:time_scope:2026",),
        scope_intent=_scope(),
        grant_ref=None,
    )

    with sessions() as session:
        rows = session.scalars(
            select(PendingRouteStateRow).order_by(PendingRouteStateRow.attempt)
        ).all()
    assert [row.pending_state_id for row in rows] == ["pending-1", "pending-2"]
    assert [row.status for row in rows] == ["resumed", "open"]
    assert rows[0].state_hash == first_hash
    assert PendingRouteState.model_validate(rows[0].state_json).state_hash == first_hash
    assert rows[0].state_json["route_plan_revision"] == 1
    assert second.state.previous_pending_state_id == "pending-1"
    assert second.state.current_trace_id == "request-2"


def test_only_one_open_head_is_allowed_per_actor_and_session(service) -> None:
    _open(service)
    with pytest.raises(PendingRouteStateConflict):
        service.open(
            envelope=_envelope(request_id="request-2"),
            route_plan_id="plan-2",
            route_plan_revision=1,
            unresolved_goal_types=("business.descriptive_analysis",),
            resolved_slot_refs=(),
            missing_requirements=("time_scope",),
            scope_intent=_scope(),
            grant_ref=None,
            now=NOW,
        )


def test_successor_revision_must_increment_exactly_once(service) -> None:
    issued = _open(service)

    with pytest.raises(ValueError, match="increment by one"):
        service.advance(
            issued.state,
            envelope=_envelope(request_id="request-2"),
            now=NOW + timedelta(seconds=1),
            route_plan_revision=3,
            missing_requirements=("comparison_basis",),
            resolved_slot_refs=("slot:time_scope:2026",),
            scope_intent=_scope(),
            grant_ref=None,
        )


def test_pending_route_migration_roundtrip_preserves_replay_revision(tmp_path: Path) -> None:
    db_path = tmp_path / "pending-migration.db"
    cfg = Config()
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    command.upgrade(cfg, "20260720_0015")
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    assert "restricted_replay_snapshots" in inspect(engine).get_table_names()
    assert "pending_route_states" not in inspect(engine).get_table_names()

    command.upgrade(cfg, "20260721_0016")
    assert "pending_route_states" in inspect(engine).get_table_names()
    command.downgrade(cfg, "20260720_0015")
    tables = inspect(engine).get_table_names()
    assert "pending_route_states" not in tables
    assert "restricted_replay_snapshots" in tables
    command.upgrade(cfg, "20260721_0016")
    assert "pending_route_states" in inspect(engine).get_table_names()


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


def _envelope(
    *,
    actor_id: str = "actor-1",
    session_id: str = "session-1",
    request_id: str = "request-1",
) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id=request_id,
            trace_id=request_id,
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
