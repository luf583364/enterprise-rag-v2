"""P4 formal slot clarification preserves Goals, scope and one understanding call."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.pending_state import PendingRouteResume
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.infrastructure.persistence.tables import (
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource
from app.tests.test_authorized_scope_grant import NOW
from app.tests.test_goal_routing_service import _Model
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_scope_issuance import (
    _GOAL_REGISTRY,
    _query_context,
    _registry_with_two_authorized_entities,
)
from app.tests.test_multi_goal_route_entry_v1 import _runtime as _document_runtime


def _runtime(tmp_path, *, second_ready=False):
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽销售额", "business.descriptive_analysis"),
            (
                "分析其他公司2024年销售额" if second_ready else "分析其他公司销售额",
                "business.descriptive_analysis",
            ),
        )
    )
    registry = GoalRegistry(
        registry_version=_GOAL_REGISTRY.registry_version,
        goals=tuple(
            item.model_copy(update={"blocking_slot_types": ("time_scope",)})
            if item.goal_type == "business.descriptive_analysis"
            else item
            for item in _GOAL_REGISTRY.goals
        ),
    )
    model = _Model(candidate.model_dump(mode="json"))
    routing = GoalRoutingService(
        goal_registry=registry,
        agent_registry=_registry_with_two_authorized_entities(),
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant:unused",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'slot-resume.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    clarification = RouteClarificationService(store)
    service = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(registry),
        clarification=clarification,
        pending_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: NOW + timedelta(seconds=1),
        knowledge_snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            FakeSnapshotSource(()),
            clock=lambda: NOW,
        ),
        document_available=lambda _kb, _doc: True,
    )
    return service, routing, model, store, sessions, envelope, packet


def _reply(service, envelope, packet, result, *, request_id, text):
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={
                    "request_id": request_id,
                    "trace_id": request_id,
                }
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": text}),
        }
    )
    current_packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={
                    "request_id": request_id,
                    "raw_query": text,
                }
            )
        }
    )
    return service.plan(
        envelope=current,
        packet=current_packet,
        continuation=PendingRouteResume(
            pending_route_state_id=result.clarification.pending_route_state_ref,
            resume_token=result.clarification.resume_token,
        ),
    )


def test_two_missing_dates_are_clarified_one_goal_at_a_time_without_second_model_call(tmp_path):
    service, _, model, store, sessions, envelope, packet = _runtime(tmp_path)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.safe_question.startswith("第 1 项：")
    second = _reply(service, envelope, packet, first, request_id="request:reply:1", text="2023年")
    assert second.status == "clarify", second.reason_codes
    assert second.clarification.safe_question.startswith("第 2 项：")
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW,
    )
    source = store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=2))
    assert source.current.resolved_goals.goal_resolutions[0].time_scope.start.year == 2023
    assert source.current.resolved_goals.goal_resolutions[1].time_scope is None
    assert source.original.resolved_goals.goal_resolutions[0].time_scope is None
    final = _reply(service, envelope, packet, second, request_id="request:reply:2", text="2024年")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1
    with sessions() as db:
        assert db.scalars(select(PendingOriginalGoalContextRow)).all() == []
        for row in db.scalars(select(PendingRouteStateRow)):
            assert "销售额" not in str(row.state_json)


def test_ready_sibling_conditions_do_not_change_after_target_reply(tmp_path):
    service, _, model, _, _, envelope, packet = _runtime(tmp_path, second_ready=True)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    final = _reply(service, envelope, packet, first, request_id="request:reply", text="2020年")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


def test_stale_token_cannot_advance_a_second_goal(tmp_path):
    service, _, model, store, _, envelope, packet = _runtime(tmp_path)
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:first", text="2020年")
    assert second.status == "clarify", second.reason_codes
    replay = _reply(service, envelope, packet, first, request_id="request:replay", text="2025年")
    assert replay.status == "failed"
    assert len(model.calls) == 1
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW,
    )
    assert state.pending_state_id == second.clarification.pending_route_state_ref


def test_new_question_replaces_pending_and_removes_its_trusted_context(tmp_path):
    service, _, _, store, sessions, envelope, packet = _runtime(tmp_path)
    first = service.plan(envelope=envelope, packet=packet)
    second = service.plan(envelope=envelope, packet=packet)
    assert second.status == "clarify", second.reason_codes
    assert (
        first.clarification.pending_route_state_ref != second.clarification.pending_route_state_ref
    )
    with sessions() as db:
        contexts = db.scalars(select(PendingOriginalGoalContextRow)).all()
        assert len(contexts) == 1
        assert contexts[0].initial_pending_state_id == second.clarification.pending_route_state_ref
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW,
    )
    assert state.pending_state_id == second.clarification.pending_route_state_ref


def test_unresolved_reply_keeps_the_target_and_does_not_borrow_sibling_date(tmp_path):
    service, _, model, store, _, envelope, packet = _runtime(tmp_path, second_ready=True)
    first = service.plan(envelope=envelope, packet=packet)
    reply = _reply(service, envelope, packet, first, request_id="request:unclear", text="还没想好")
    assert reply.status == "clarify", reply.reason_codes
    assert reply.clarification.safe_question.startswith("第 1 项：")
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=NOW,
    )
    source = store.read_original_context_for_resume(state, now=NOW + timedelta(seconds=2))
    assert source.current.resolved_goals.goal_resolutions[0].time_scope is None
    assert source.current.resolved_goals.goal_resolutions[1].time_scope.start.year == 2024
    assert len(model.calls) == 1


def test_bound_documents_still_clarify_unverified_latest_version(tmp_path):
    _, service, model, _, envelope, _ = _document_runtime(tmp_path, enabled=True)
    candidate, updated, packet = _query_context(
        (
            ("总结最新版《差旅制度.pdf》", "knowledge.question_answer"),
            ("总结《产品手册.pdf》", "knowledge.question_answer"),
        )
    )
    envelope = updated.model_copy(update={"requested_resources": envelope.requested_resources})
    model.response = candidate.model_dump(mode="json")
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.missing_requirements == ("version_basis",)
    assert "上传时间" in first.clarification.safe_question
    reply = _reply(
        service, envelope, packet, first, request_id="request:version", text="就是最新的"
    )
    assert reply.status == "clarify", reply.reason_codes
    assert reply.clarification.missing_requirements == ("version_basis",)
    assert len(model.calls) == 1


@pytest.mark.parametrize("document_still_available", [True, False])
@pytest.mark.parametrize("execution_enabled", [False, True])
def test_document_reply_then_date_reply_keeps_identity_and_revalidates_access(
    tmp_path,
    document_still_available,
    execution_enabled,
):
    routing, service, model, store, envelope, _ = _document_runtime(tmp_path, enabled=True)
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )

    service._multi_goal_execution_enabled = execution_enabled
    service._goal_continuation_references = SqliteGoalContinuationStore(
        store._sessions, _Secrets(), enabled=True
    )
    candidate, updated, packet = _query_context(
        (
            ("按年份总结所选制度", "knowledge.question_answer"),
            ("总结2024年《产品手册.pdf》", "knowledge.question_answer"),
        )
    )
    envelope = updated.model_copy(update={"requested_resources": envelope.requested_resources})
    registry = GoalRegistry(
        registry_version=_GOAL_REGISTRY.registry_version,
        goals=tuple(
            item.model_copy(update={"blocking_slot_types": ("time_scope",)})
            if item.goal_type == "knowledge.question_answer"
            else item
            for item in _GOAL_REGISTRY.goals
        ),
    )
    routing._goal_registry = registry
    service._validator = RoutePlanValidator(registry)
    model.response = candidate.model_dump(mode="json")
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    assert "文档完整名称" in first.clarification.safe_question
    second = _reply(
        service, envelope, packet, first, request_id="request:document", text="差旅制度.pdf"
    )
    assert second.status == "clarify", second.reason_codes
    assert second.clarification.safe_question.startswith("第 1 项：")
    assert "时间范围" in second.clarification.safe_question
    if execution_enabled:
        assert second.multi_goal_handoff is not None
        assert [item.status for item in second.multi_goal_handoff.pending_state.goal_states] == [
            "needs_clarification",
            "ready",
        ]
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    source = store.read_original_context_for_resume(state, now=service._clock())
    assert source.schema_version == "goal-slot-routing-context.v2"
    assert len(source.confirmed_document_identities) == 2
    service._document_available = lambda _kb, _doc: document_still_available
    final = _reply(service, envelope, packet, second, request_id="request:date", text="2023年")
    if execution_enabled and document_still_available:
        assert final.status == "planned", final.reason_codes
        assert final.multi_goal_handoff.grant.request_id == "request:date"
    else:
        assert final.reason_codes == (
            "MULTI_GOAL_EXECUTION_NOT_ENABLED"
            if document_still_available
            else "MULTI_GOAL_CONTINUATION_UNAVAILABLE",
        )
    assert len(model.calls) == 1
