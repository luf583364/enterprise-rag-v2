import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.orchestration.supervisor_task_plan import (
    SupervisorTaskPlanV1,
    build_supervisor_state,
    prepare_supervisor_plan,
)
from app.application.orchestration import bounded_agent_online as online
from app.application.conversation.server_memory_service import (
    PreparedServerMemory,
    ServerMemoryService,
)
from app.api.sessions import _to_message_dto
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.domain.context.session_store import StoredConversationMessage
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, DoneEvent, StartEvent, TaskProgressEvent
from app.core.config import Settings
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


@pytest.fixture
def original_plan(tmp_path, monkeypatch):
    handoff, _, _, _ = _handoff_runtime(tmp_path)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        SimpleNamespace(now=lambda _: NOW),
    )
    request = ChatRequest(
        message=handoff.packet.envelope.raw_query,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
    )
    planning = RoutePlanningResult(status="planned", multi_goal_handoff=handoff)
    return (
        handoff,
        request,
        SupervisorTaskPlanV1.build(
            envelope=handoff.envelope,
            packet=handoff.packet,
            planning=planning,
        ),
    )


def test_plan_roundtrip_is_one_authoritative_projection(original_plan):
    handoff, request, plan = original_plan
    restored = SupervisorTaskPlanV1.model_validate(plan.model_dump(mode="json"))
    assert restored.require_current(handoff.envelope, request) == plan
    assert restored.requires_supervision
    assert [goal["requirement_id"] for goal in restored.goal_projection()] == [
        goal.requirement_id for goal in handoff.route.goals
    ]
    assert all("status" not in item for item in restored.goal_projection())
    projection = restored.public_projection()
    assert projection.plan_hash == restored.content_hash
    assert [goal.requirement_id for goal in projection.goals] == [
        goal.requirement_id for goal in handoff.route.goals
    ]
    assert all("standalone_query" not in goal.model_dump() for goal in projection.goals)


def test_tampered_plan_or_different_context_cannot_be_reused(original_plan):
    handoff, request, plan = original_plan
    serialized = plan.model_dump(mode="json")
    serialized["packet"]["effective_query"] = "altered"
    with pytest.raises(ValueError, match="SUPERVISOR_PLAN_CHANGED"):
        SupervisorTaskPlanV1.model_validate(serialized)
    changed_envelope = handoff.envelope.model_copy(
        update={
            "query_input": handoff.envelope.query_input.model_copy(update={"raw_query": "changed"})
        }
    )
    with pytest.raises(PermissionError, match="SUPERVISOR_PLAN_REQUEST_CHANGED"):
        plan.require_current(changed_envelope, request)
    with pytest.raises(PermissionError, match="SUPERVISOR_PLAN_REQUEST_CHANGED"):
        plan.require_current(handoff.envelope, request.model_copy(update={"message": "changed"}))


def test_expired_plan_must_not_execute_even_with_matching_request(original_plan, monkeypatch):
    handoff, request, plan = original_plan
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        SimpleNamespace(now=lambda _: handoff.grant.expires_at + timedelta(seconds=1)),
    )
    with pytest.raises(PermissionError, match="SUPERVISOR_PLAN_AUTHORIZATION_EXPIRED"):
        plan.require_current(handoff.envelope, request)


@pytest.mark.anyio
async def test_prepare_stops_after_one_routing_read_before_any_execution(original_plan):
    handoff, request, plan = original_plan
    calls = []

    async def original_runtime(current, **kwargs):
        calls.append("route")
        kwargs["supervisor_plan_consumer"](plan.planning, plan.packet)
        if False:
            yield None
        return

    captured = await prepare_supervisor_plan(
        request,
        envelope=handoff.envelope,
        legacy=original_runtime,
        kwargs={},
        check=lambda: calls.append("guard"),
    )
    assert captured == plan and calls.count("route") == 1


def test_routing_result_cannot_silently_remove_original_requirements(original_plan):
    _, _, plan = original_plan
    serialized = plan.model_dump(mode="json", exclude={"content_hash"})
    serialized["packet"]["effective_query"] = "changed input"
    serialized["content_hash"] = canonical_sha256(serialized)
    with pytest.raises(ValueError, match="SUPERVISOR_PLAN_BINDING_CHANGED"):
        SupervisorTaskPlanV1.model_validate(serialized)


def test_state_projection_reuses_plan_and_keeps_execution_status_server_owned(original_plan):
    _, _, plan = original_plan
    state = {
        "run_id": "a" * 64,
        "attempt": 2,
        "status": "running",
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {"results": {}, "in_flight": [], "in_flight_goals": {}},
        "events": [],
    }
    projection = build_supervisor_state(state, request_id="request-1")
    assert projection is not None
    assert projection.plan_hash == plan.content_hash
    assert projection.attempt == 2
    assert [
        item.status == ("pending" if item.depends_on_goal_ids else "ready")
        for item in projection.goals
    ] == [True] * len(projection.goals)
    assert all("raw_query" not in item.model_dump() for item in projection.goals)
    assert projection.content_hash


@pytest.fixture
def coordination_history(original_plan):
    _, _, plan = original_plan
    goal_id = plan.public_projection().goals[0].goal_id
    operations = []
    events = []
    for ordinal in range(2):
        model_id = f"op-{ordinal + 1:016x}"
        operations.append(
            {
                "operation_id": model_id,
                "kind": "analyze",
                "status": "running",
            }
        )
        events.append(
            {
                "type": "task_progress",
                "progress": {
                    "phase": "planning",
                    "status": "running",
                    "operations": [dict(item) for item in operations],
                },
            }
        )
        operations[-1]["status"] = "completed"
        events.append(
            {
                "type": "task_progress",
                "progress": {
                    "phase": "analysis",
                    "status": "running",
                    "operations": [dict(item) for item in operations],
                },
            }
        )
        operations.append(
            {
                "operation_id": f"op-{ordinal + 3:016x}",
                "kind": "query",
                "status": "running",
            }
        )
        events.append(
            {
                "type": "task_progress",
                "progress": {
                    "phase": "execution",
                    "status": "running",
                    "operations": [dict(item) for item in operations],
                },
            }
        )
        if ordinal == 0:
            operations[-1]["status"] = "completed"
            events.append(
                {
                    "type": "task_progress",
                    "progress": {
                        "phase": "execution",
                        "status": "running",
                        "operations": [dict(item) for item in operations],
                    },
                }
            )
    return {
        "run_id": "a" * 64,
        "attempt": 1,
        "status": "running",
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": ["node-1"],
            "in_flight_goals": {"node-1": goal_id},
        },
        "events": events,
    }


def test_coordination_history_never_completes_business_stages(coordination_history):
    state = coordination_history
    assert [event["progress"]["phase"] for event in state["events"]] == [
        "planning",
        "analysis",
        "execution",
        "execution",
        "planning",
        "analysis",
        "execution",
    ]
    for count in range(1, len(state["events"]) + 1):
        history = state | {"events": state["events"][:count]}
        progress = history["events"][-1]["progress"]
        for current in ({}, {"phase": progress["phase"], "status": progress["status"]}):
            projection = build_supervisor_state(history, request_id="request-1", **current)
            assert (
                projection.evidence_status,
                projection.analysis_status,
                projection.delivery_status,
            ) == ("pending", "pending", "pending")
            assert projection.goals[0].status == "running"


@pytest.mark.parametrize("terminal", ["cancelled", "failed"])
def test_coordination_stop_does_not_complete_stages_or_leave_goal_running(
    coordination_history,
    terminal,
):
    state = coordination_history | {"status": terminal}
    projection = build_supervisor_state(
        state,
        request_id="request-1",
        phase="execution",
        status=terminal,
    )
    assert projection.goals[0].status == terminal
    assert (
        projection.evidence_status,
        projection.analysis_status,
        projection.delivery_status,
    ) == ("pending", "pending", "pending")


def test_real_business_stages_after_coordination_keep_completion(coordination_history):
    state = coordination_history
    for phase in ("evidence", "analysis", "delivery"):
        state["events"].append(
            {
                "type": "task_progress",
                "progress": {
                    "phase": phase,
                    "status": "running",
                    "operations": [
                        {
                            "operation_id": "op-0000000000000010",
                            "kind": "verify",
                            "status": "running",
                        }
                    ],
                },
            }
        )
        projection = build_supervisor_state(state, request_id="request-1")
        assert getattr(projection, f"{phase}_status") == "running"
    state["events"].append(
        {
            "type": "task_progress",
            "progress": {
                "phase": "delivery",
                "status": "completed",
            },
        }
    )
    projection = build_supervisor_state(state, request_id="request-1")
    assert (
        projection.evidence_status,
        projection.analysis_status,
        projection.delivery_status,
    ) == ("completed", "completed", "completed")


@pytest.mark.parametrize("terminal", ["cancelled", "failed"])
def test_real_analysis_stop_is_preserved_in_history(coordination_history, terminal):
    state = coordination_history | {"status": terminal}
    state["events"] = [
        *state["events"],
        {
            "type": "task_progress",
            "progress": {
                "phase": "analysis",
                "status": terminal,
            },
        },
    ]
    projection = build_supervisor_state(state, request_id="request-1")
    assert projection.analysis_status == terminal
    assert projection.delivery_status == "pending"


@pytest.mark.parametrize("terminal", ["cancelled", "failed"])
def test_delivery_stop_does_not_complete_unobserved_stages(coordination_history, terminal):
    state = coordination_history | {"status": terminal}
    state["events"] = [
        *state["events"],
        {
            "type": "task_progress",
            "progress": {
                "phase": "delivery",
                "status": terminal,
            },
        },
    ]
    projection = build_supervisor_state(state, request_id="request-1")
    assert projection.evidence_status == "pending"
    assert projection.analysis_status == "pending"
    assert projection.delivery_status == terminal


def test_business_analyze_operation_is_not_mistaken_for_coordinator(coordination_history):
    state = coordination_history
    state["events"].append(
        {
            "type": "task_progress",
            "progress": {
                "phase": "analysis",
                "status": "running",
                "operations": [
                    {"operation_id": "op-0000000000000020", "kind": "analyze", "status": "running"}
                ],
            },
        }
    )
    projection = build_supervisor_state(state, request_id="request-1")
    assert projection.analysis_status == "running"
    assert projection.evidence_status == "completed"


def test_progress_publisher_does_not_project_coordinator_as_analysis(original_plan):
    from app.application.orchestration.bounded_agent_progress import publish_progress

    _, _, plan = original_plan
    state = {
        "run_id": "a" * 64,
        "attempt": 1,
        "status": "running",
        "created_at": 1,
        "events": [],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {"results": {}, "in_flight_goals": {}},
    }

    class Store:
        def change(self, run_id, update):
            update(state)
            return state

    operation = {
        "operation_id": "op-0000000000000001",
        "kind": "analyze",
        "label": "协调",
        "status": "running",
    }
    publish_progress(Store(), state["run_id"], "request-1", "planning", operation=operation)
    progress = publish_progress(
        Store(),
        state["run_id"],
        "request-1",
        "planning",
        operation=operation | {"status": "completed"},
    ).progress
    assert progress.supervisor_state.evidence_status == "pending"
    assert progress.supervisor_state.analysis_status == "pending"
    assert progress.supervisor_state.delivery_status == "pending"


@pytest.mark.parametrize(
    ("answer_status", "expected_delivery_status"),
    [
        ("ready", "completed"),
        ("partial", "limited"),
        ("refused", "refused"),
        ("failed", "failed"),
    ],
)
def test_state_projection_preserves_answer_view_delivery_outcome(
    original_plan, answer_status, expected_delivery_status
):
    _, _, plan = original_plan
    state = {
        "run_id": "f" * 64,
        "attempt": 1,
        "status": "completed",
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {"results": {}, "in_flight": [], "in_flight_goals": {}},
        "events": [
            {
                "type": "answer_view",
                "view_model": {
                    "status": answer_status,
                    "content_hash": "a" * 64,
                },
            }
        ],
    }

    projection = build_supervisor_state(state, request_id="request-1")

    assert projection is not None
    assert projection.delivery_status == expected_delivery_status
    assert projection.answer_view_hash == "a" * 64


def test_state_projection_marks_current_completed_phase_completed(original_plan):
    _, _, plan = original_plan
    state = {
        "run_id": "c" * 64,
        "attempt": 1,
        "status": "running",
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {"results": {}, "in_flight": [], "in_flight_goals": {}},
        "events": [
            {
                "type": "task_progress",
                "progress": {"phase": "delivery", "status": "running"},
            }
        ],
    }

    projection = build_supervisor_state(
        state,
        request_id="request-1",
        phase="delivery",
        status="completed",
    )

    assert projection is not None
    assert projection.delivery_status == "completed"


def test_partial_permission_projection_keeps_sibling_and_history_delivery_status(original_plan):
    _, request, plan = original_plan
    goals = plan.public_projection().goals
    assert len(goals) == 2
    run_id = "p" * 64
    state = {
        "run_id": run_id,
        "session_id": request.session_id,
        "status": "completed",
        "attempt": 1,
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {
                goals[0].goal_id: {
                    "goal_id": goals[0].goal_id,
                    "status": "ok",
                    "content_hash": "a" * 64,
                },
                goals[1].goal_id: {
                    "goal_id": goals[1].goal_id,
                    "status": "denied",
                    "error_code": "GOAL_EXECUTION_PERMISSION_DENIED",
                    "content_hash": "b" * 64,
                },
            },
            "in_flight": [],
            "in_flight_goals": {},
        },
        "events": [
            {
                "type": "answer_view",
                "view_model": {"status": "partial", "content_hash": "c" * 64},
            }
        ],
    }

    projection = build_supervisor_state(state, request_id="request-1")

    assert projection is not None
    assert [goal.status for goal in projection.goals] == ["completed", "refused"]
    assert projection.delivery_status == "limited"
    record = StoredConversationMessage(
        message_id="message-partial",
        session_id=request.session_id,
        role="assistant",
        content="已交付独立结果",
        citations=None,
        structured_result={
            "version": "message-structured-result.v1",
            "supervisor_plan": plan.public_projection().model_dump(mode="json"),
            "supervisor_state": projection.model_dump(mode="json"),
        },
        request_id="request-1",
        ordinal=1,
        actor_id="actor-1",
        idempotency_key="turn:partial:assistant",
        delivery_status="complete",
        error_code=None,
        created_at="now",
    )

    public = _to_message_dto(record)

    assert public.delivery_status == "complete"
    assert public.structured_result is not None
    assert public.structured_result.supervisor_state.delivery_status == "limited"


def test_run_view_projects_plan_before_first_progress_snapshot(original_plan):
    _, _, plan = original_plan
    from app.application.orchestration.bounded_agent_online import view

    public = view(
        {
            "schema_version": "bounded-chat-run.v1",
            "run_id": "b" * 64,
            "session_id": "session-1",
            "status": "accepted",
            "created_at": 1.0,
            "updated_at": 1.0,
            "deadline": None,
            "attempt": 0,
            "model_calls": 0,
            "error": None,
            "events": [],
            "attempt_start": 0,
            "files": [],
            "supervisor_plan": plan.model_dump(mode="json"),
        }
    )
    assert public["supervisor_plan"].plan_hash == plan.content_hash
    assert public["supervisor_state"].request_id == public["run_id"]


def test_run_view_projects_persisted_plan_before_first_progress_event(original_plan):
    _, _, plan = original_plan
    state = {
        "schema_version": "bounded-chat-run.v1",
        "run_id": "b" * 64,
        "session_id": "session",
        "status": "running",
        "created_at": 1.0,
        "updated_at": 1.0,
        "deadline": None,
        "attempt": 1,
        "model_calls": 0,
        "error": None,
        "attempt_start": 0,
        "events": [
            {"type": "start", "request_id": "request-1"},
        ],
        "files": [],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": [],
            "in_flight_goals": {},
        },
    }

    public = online.view(state)

    assert public["supervisor_plan"].plan_hash == plan.content_hash
    assert public["supervisor_state"].goals[0].status == "ready"
    assert public["execution_progress"] is None


def test_interrupted_run_view_uses_committed_state_without_rewriting_progress(coordination_history):
    state = coordination_history
    request_id = "interrupted-request"
    state.update(
        schema_version="bounded-chat-run.v1",
        session_id="session",
        files=[],
        created_at=1.0,
        updated_at=2.0,
        deadline=None,
        error=None,
        model_calls=2,
        attempt_start=0,
    )
    state["events"].insert(0, {"type": "start", "request_id": request_id})
    current = build_supervisor_state(state, request_id=request_id)
    stale = type(current).build(
        request_id=request_id,
        agent_run_id=state["run_id"],
        attempt=state["attempt"],
        plan_hash=current.plan_hash,
        goals=current.goals,
        evidence_status="completed",
    )
    progress = ExecutionTaskProgressV2(
        request_id=request_id,
        agent_run_id=state["run_id"],
        sequence=7,
        plan_revision=1,
        phase="execution",
        supervisor_state=stale,
    )
    state["execution_progress"] = progress.model_dump(mode="json")

    public = online.view(state)
    assert public["status"] == "interrupted"
    assert public["supervisor_state"] == public["execution_progress"].supervisor_state == current
    assert current.evidence_status == "pending"
    assert state["execution_progress"]["supervisor_state"]["evidence_status"] == "completed"


def test_history_projects_supervisor_fields_from_failed_progress(original_plan):
    _, request, plan = original_plan
    run_id = "d" * 64
    state = {
        "run_id": run_id,
        "session_id": request.session_id,
        "status": "failed",
        "attempt": 1,
        "events": [{"type": "start", "request_id": "request-1"}],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": [],
            "in_flight_goals": {},
        },
    }
    progress = ExecutionTaskProgressV2(
        request_id="request-1",
        agent_run_id=run_id,
        sequence=1,
        plan_revision=1,
        phase="execution",
        status="failed",
        supervisor_plan=plan.public_projection(),
        supervisor_state=build_supervisor_state(state, request_id="request-1"),
    )
    record = StoredConversationMessage(
        message_id="message-1",
        session_id=request.session_id,
        role="user",
        content=request.message,
        citations=None,
        structured_result={
            "version": "message-structured-result.v1",
            "blocks": [],
            "execution_progress": progress.model_dump(mode="json"),
        },
        request_id="request-1",
        ordinal=0,
        actor_id="actor-1",
        idempotency_key="turn:correlation:user",
        delivery_status="failed",
        error_code="agent_failed",
        created_at="now",
    )

    public = _to_message_dto(record).structured_result

    assert public is not None
    assert public.supervisor_plan is not None
    assert public.supervisor_state is not None
    assert public.supervisor_plan.plan_hash == plan.content_hash
    assert public.supervisor_state.request_id == "request-1"


def test_history_projects_failed_supervisor_delivery_as_failed_message(original_plan):
    _, request, plan = original_plan
    state = {
        "run_id": "f" * 64,
        "attempt": 1,
        "status": "completed",
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": [],
            "in_flight_goals": {},
        },
        "events": [],
    }
    supervisor_state = build_supervisor_state(state, request_id="request-1")
    assert supervisor_state is not None
    supervisor_state = supervisor_state.model_copy(update={"delivery_status": "failed"})
    supervisor_state = supervisor_state.model_copy(
        update={
            "content_hash": canonical_sha256(
                supervisor_state.model_dump(mode="json", exclude={"content_hash"})
            )
        }
    )
    record = StoredConversationMessage(
        message_id="message-failed",
        session_id=request.session_id,
        role="assistant",
        content="部分任务失败",
        citations=None,
        structured_result={
            "version": "message-structured-result.v1",
            "blocks": [],
            "supervisor_state": supervisor_state.model_dump(mode="json"),
        },
        request_id="request-1",
        ordinal=1,
        actor_id="actor-1",
        idempotency_key="turn:failed:assistant",
        delivery_status="complete",
        error_code=None,
        created_at="now",
    )

    public = _to_message_dto(record)

    assert public.delivery_status == "failed"


def test_server_memory_projects_persisted_plan_without_progress_snapshot(original_plan):
    _, request, plan = original_plan
    run_id = "c" * 64
    state = {
        "run_id": run_id,
        "session_id": request.session_id,
        "status": "running",
        "attempt": 1,
        "events": [{"type": "start", "request_id": "request-1"}],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": [],
            "in_flight_goals": {},
        },
    }

    class Store:
        def read(self, requested_run_id):
            assert requested_run_id == run_id
            return state

    prepared = PreparedServerMemory(mode="primary", request=request)
    service = ServerMemoryService(
        None,
        SimpleNamespace(
            flags=SimpleNamespace(server_session_memory=False),
            server_session_memory_mode="disabled",
        ),
    )
    token = online.CURRENT_RUN.set((Store(), run_id))
    try:
        public_plan, public_state = service._supervisor_projection(
            prepared,
            request_id="request-1",
        )
    finally:
        online.CURRENT_RUN.reset(token)

    assert public_plan["plan_hash"] == plan.content_hash
    assert public_state["request_id"] == "request-1"
    assert public_state["goals"][0]["status"] == "ready"

    token = online.CURRENT_RUN.set((Store(), run_id))
    try:
        with pytest.raises(ValueError, match="supervisor projection request binding mismatch"):
            service._supervisor_projection(prepared, request_id="forged-request")
    finally:
        online.CURRENT_RUN.reset(token)


def test_supervisor_run_progress_sse_and_history_keep_one_plan_binding(
    tmp_path, monkeypatch, original_plan
):
    _enable_memory_flags(monkeypatch)
    _, request, plan = original_plan
    service = _service(tmp_path)
    service.create_session(
        session_type="dialogue",
        title="Supervisor",
        session_id=request.session_id,
    )
    memory = ServerMemoryService(
        service,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    run_id = "e" * 64
    request_id = "request-cross-exit"
    state = {
        "run_id": run_id,
        "session_id": request.session_id,
        "status": "completed",
        "attempt": 1,
        "events": [{"type": "start", "request_id": request_id}],
        "supervisor_plan": plan.model_dump(mode="json"),
        "supervisor_goal_execution": {
            "results": {},
            "in_flight": [],
            "in_flight_goals": {},
        },
    }
    supervisor_state = build_supervisor_state(state, request_id=request_id)
    assert supervisor_state is not None
    progress = ExecutionTaskProgressV2(
        request_id=request_id,
        agent_run_id=run_id,
        sequence=1,
        plan_revision=1,
        phase="delivery",
        status="completed",
        supervisor_plan=plan.public_projection(),
        supervisor_state=supervisor_state,
    )
    prepared = memory.prepare(
        request.model_copy(
            update={
                "client_correlation_id": "cross-exit",
                "expected_session_revision": 0,
            }
        )
    )

    class Store:
        def read(self, requested_run_id):
            assert requested_run_id == run_id
            return state

    async def source():
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp="now",
        )
        yield TaskProgressEvent(progress=progress)
        yield AnswerDeltaEvent(content="已完成受控交付")
        yield DoneEvent(request_id=request_id, latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                source(),
                prepared,
                retrieval_progress_text="处理中",
            )
        ]

    token = online.CURRENT_RUN.set((Store(), run_id))
    try:
        events = asyncio.run(collect())
    finally:
        online.CURRENT_RUN.reset(token)

    assert [event.type.value for event in events] == [
        "start",
        "task_progress",
        "answer_delta",
        "done",
    ]
    saved = service.list_messages(request.session_id)[-1]
    structured = saved.structured_result
    assert structured["supervisor_plan"]["plan_hash"] == plan.content_hash
    assert structured["supervisor_state"]["plan_hash"] == plan.content_hash
    assert structured["execution_progress"]["supervisor_plan"]["plan_hash"] == (plan.content_hash)
    assert structured["execution_progress"]["supervisor_state"]["request_id"] == request_id
