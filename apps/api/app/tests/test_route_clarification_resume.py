from __future__ import annotations

from datetime import UTC, datetime

from app.application.route_clarification_service import RouteClarificationService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore

from app.tests.test_pending_route_state_v1 import _envelope, _scope

NOW = datetime(2026, 7, 21, 1, 0, tzinfo=UTC)


def test_time_answer_resumes_but_a_genuinely_new_question_closes_state(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'clarification.db').as_posix()}")
    init_db(engine)
    service = RouteClarificationService(
        SqlitePendingRouteStore(make_session_factory(engine)),
        token_factory=lambda: "resume-token-value-with-at-least-24-chars",
        state_id_factory=lambda: "pending-1",
    )
    issued = service.open(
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

    assert (
        service.pending_for_packet(
            envelope=_envelope(),
            packet=_packet("2026年"),
            now=NOW,
        )
        == issued.state
    )
    assert (
        service.pending_for_packet(
            envelope=_envelope(),
            packet=_packet("公司的差旅制度是什么"),
            now=NOW,
        )
        is None
    )


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            request_id="request-2",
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
