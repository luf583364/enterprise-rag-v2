"""T03-style requests expose safe, actionable routing diagnostics without granting access."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import MultiGoalAuthorizationUnavailable
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.route_clarification_service import (
    RouteClarificationService,
    _observe_clarification,
    goal_slot_question,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.observability.sink import observation_scope
from app.domain.query_routing.pending_state import PendingRouteStateUnavailable
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.infrastructure.persistence.tables import PendingRouteStateRow
from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource
from app.tests.test_goal_routing_service import _Model, _registries
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_clarification import _state
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_multi_goal_slot_continuation import _reply
from app.tests.test_route_plan_cutover import _CaptureSink


def _runtime(query: str, *, role="analyst", goal_type="business.order.lookup"):
    candidate, envelope, packet = _query_context(((query, goal_type),))
    envelope = envelope.model_copy(
        update={"actor_context": envelope.actor_context.model_copy(update={"role": role})}
    )
    now = envelope.request_context.received_at
    goals, registry = _registries("agent_run_registry.smoke.yaml")
    model = _Model(candidate.model_dump(mode="json"))
    routing = GoalRoutingService(
        goal_registry=goals,
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(model, contract_version="v2"),
        reference_date=now.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: now,
        grant_id_factory=lambda: "grant:test",
    )
    engine = make_engine("sqlite://")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
    service = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(goals),
        clarification=RouteClarificationService(store),
        pending_enabled=True,
        multi_goal_route_entry_enabled=True,
        clock=lambda: now + timedelta(seconds=1),
        knowledge_snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            FakeSnapshotSource(()), clock=lambda: now
        ),
        document_available=lambda _kb, _doc: True,
    )
    return service, model, store, sessions, envelope, packet


@pytest.mark.parametrize("brand", ["T03", "T300", "ZT7H"])
def test_brand_field_request_explains_the_approved_rd_boundary_and_preserves_original(brand):
    query = f"查询牌号 {brand} 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。"
    service, model, store, _, envelope, packet = _runtime(query)
    sink = _CaptureSink()
    with observation_scope(sink, envelope.request_context.request_id, "release:test"):
        result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "clarify", result.reason_codes
    assert result.clarification.missing_requirements == ("business_identifier",)
    assert "仅支持完整 RD 订单号" in result.clarification.safe_question
    assert "牌号" in result.clarification.safe_question
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    source = store.read_original_context_for_resume(state, now=service._clock())
    assert source.original.packet.effective_query == query
    assert source.original.resolved_goals.candidate.goal_candidates[0].standalone_query == query
    resolution = next(span for span in sink.spans if span.name == "routing.goal_resolution")
    assert resolution.attributes["record_query_types"] == "order_by_brand"
    assert resolution.attributes["needs_business_identifier"] is True
    assert resolution.attributes["needs_time_scope"] is False
    assert resolution.attributes["resolved_slot_count"] == 0
    assert all(span.status == "ok" for span in sink.spans)
    assert len(model.calls) == 1
    # ISO timestamps can contain a literal product code such as T03 at 03:00 UTC.
    serialized = json.dumps(
        [span.model_dump(mode="json", exclude={"start_ts", "end_ts"}) for span in sink.spans]
    )
    assert query not in serialized and brand not in serialized


def test_rd_reply_reuses_original_goal_and_never_calls_the_model_again():
    service, model, _, _, envelope, packet = _runtime("查询牌号 T03 的订单记录，输出交期")
    first = service.plan(packet=packet, envelope=envelope)
    final = _reply(service, envelope, packet, first, request_id="request:reply", text="RD12345678")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


@pytest.mark.parametrize("identifier", ["牌号 T03", "订单 RD12345678"])
def test_file_source_capability_gap_is_not_reported_as_missing_rd_or_clarification_failure(
    identifier,
):
    service, model, _, sessions, envelope, packet = _runtime(f"查询{identifier}的销售记录")
    service._goal_routing._automatic_record_source_binding_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "failed"
    assert result.reason_codes == ("STRUCTURED_FILE_BINDING_UNAVAILABLE",)
    assert result.clarification is None
    assert len(model.calls) == 1
    with sessions() as session:
        assert list(session.scalars(select(PendingRouteStateRow))) == []


def test_order_question_preserves_existing_missing_requirement_priority():
    state = _state()
    target = state.goal_states[0].model_copy(
        update={
            "goal_type": "business.order.lookup",
            "missing_requirements": ("business_identifier", "objective"),
        }
    )
    state = state.model_copy(update={"goal_states": (target, *state.goal_states[1:])})
    assert goal_slot_question(state) == "第 1 项：请明确这次希望完成的任务。"


@pytest.mark.parametrize("requirement", ["time_scope", "entity", "objective"])
def test_single_goal_clarification_drops_only_the_ordinal_not_the_required_condition(requirement):
    state = _state()
    target = state.goal_states[0].model_copy(update={"missing_requirements": (requirement,)})
    single = state.model_copy(update={"goal_states": (target,)})
    assert goal_slot_question(single) == goal_slot_question(
        state.model_copy(update={"goal_states": (target, *state.goal_states[1:])})
    ).removeprefix(f"第 {target.ordinal} 项：")


@pytest.mark.parametrize("fault", ["validation", "persistence"])
def test_internal_failure_is_separate_from_missing_information_and_never_logs_payload(
    monkeypatch, fault
):
    service, model, store, sessions, envelope, packet = _runtime("查询牌号 T03 的订单记录")
    secret = "customer-body password=very-private SELECT customer_rows"

    def fail(*_args, **_kwargs):
        if fault == "validation":
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="clarification", detail=secret
            )
        raise PendingRouteStateUnavailable(secret)

    if fault == "validation":
        monkeypatch.setattr(service, "compose_v3", fail)
    else:
        monkeypatch.setattr(store, "create_with_original_context", fail)
    sink = _CaptureSink()
    with observation_scope(sink, envelope.request_context.request_id, "release:test"):
        result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "failed"
    assert result.reason_codes == ("MULTI_GOAL_CLARIFICATION_UNAVAILABLE",)
    errors = [span for span in sink.spans if span.status == "error"]
    step = "slots.validate_plan" if fault == "validation" else "slots.persist"
    target = next(span for span in errors if span.attributes["step"] == step)
    assert target.attributes["reason_code"] == (
        "PENDING_STATE_MISMATCH" if fault == "validation" else "CLARIFICATION_PENDING_UNAVAILABLE"
    )
    assert target.trace_id == envelope.request_context.request_id
    assert "error_type" in target.attributes
    assert "error_site" in target.attributes
    serialized = json.dumps(
        [span.model_dump(mode="json", exclude={"start_ts", "end_ts"}) for span in sink.spans]
    )
    for value in [secret, "very-private", "SELECT", "T03"]:
        assert value not in serialized
    with sessions() as session:
        assert list(session.scalars(select(PendingRouteStateRow))) == []
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "query,goal,missing",
    [
        ("查询订单 RD12345678", "business.order.lookup", False),
        ("分析销售额趋势", "business.descriptive_analysis", True),
        ("分析2024年销售额趋势", "business.descriptive_analysis", False),
    ],
)
def test_existing_lookup_and_analytics_boundaries_remain(query, goal, missing):
    service, model, _, _, envelope, packet = _runtime(query, goal_type=goal)
    sink = _CaptureSink()
    with observation_scope(sink, envelope.request_context.request_id, "release:test"):
        result = service.plan(packet=packet, envelope=envelope)
    assert result.status == ("clarify" if missing else "failed")
    if missing:
        assert set(result.clarification.missing_requirements) == {"time_scope", "time_range"}
        assert "时间范围" in result.clarification.safe_question
    else:
        assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


def test_no_permission_does_not_open_a_clarification_or_turn_into_a_system_failure():
    service, model, _, sessions, envelope, packet = _runtime(
        "查询牌号 T03 的订单记录", role="unknown-role"
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert result.authorization_outcome == "denied"
    assert result.reason_codes == ("MULTI_GOAL_AUTHORIZATION_DENIED",)
    with sessions() as session:
        assert list(session.scalars(select(PendingRouteStateRow))) == []


def test_optional_observation_failure_does_not_change_clarification():
    service, _, _, _, envelope, packet = _runtime("查询牌号 T03 的订单记录")

    class BrokenSink(_CaptureSink):
        def record_span(self, _span):
            raise RuntimeError("observation unavailable")

    with observation_scope(BrokenSink(), envelope.request_context.request_id, None):
        result = service.plan(packet=packet, envelope=envelope)
    assert result.status == "clarify"


@pytest.mark.parametrize(
    "error_type,reason",
    [
        (MultiGoalAuthorizationUnavailable, "CLARIFICATION_AUTHORIZATION_UNAVAILABLE"),
        (TypeError, "CLARIFICATION_INTERNAL_ERROR"),
        (OSError, "CLARIFICATION_INTERNAL_ERROR"),
    ],
)
def test_diagnostics_rethrow_the_original_error_without_its_message(error_type, reason):
    sink = _CaptureSink()
    error = error_type("private-customer-body")
    with observation_scope(sink, "request:test", "release:test"):
        with pytest.raises(error_type) as caught:
            with _observe_clarification("slots.persist"):
                raise error
    assert caught.value is error
    assert sink.spans[0].status == "error"
    assert sink.spans[0].attributes["reason_code"] == reason
    assert "private-customer-body" not in json.dumps(sink.spans[0].model_dump(mode="json"))
