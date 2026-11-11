import asyncio
from types import SimpleNamespace

import pytest

from app.application.execution.execution_progress import observe_phase
from app.application.conversation.chat_service import run_chat_stream
from app.schemas.chat import ChatRequest
from app.schemas.events import TaskProgressEvent, sse
from app.tests.test_route_plan_cutover import (
    _collect,
    _enable_shared_context,
    _env,
    _planned_proceed,
    _ExplodingAdapter,
    _FixedRoutePlanService,
    _ForbiddenTool,
)


@pytest.mark.parametrize(
    "enabled,negotiated", [(False, False), (False, True), (True, False), (True, True)]
)
@pytest.mark.parametrize(
    "failure,view_status",
    [(False, "ready"), (True, "ready"), (False, "partial"), (False, "refused"), (False, "failed")],
)
def test_chat_progress_requires_both_switch_and_client_and_preserves_terminal_order(
    monkeypatch,
    enabled,
    negotiated,
    failure,
    view_status,
):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                skill_fixed_e0_chat_primary_v1=True,
                chat_attachment_full_text_analysis_v1=False,
                sales_logistics_analytics_v1=False,
                execution_progress_sse_v1=enabled,
            ),
        ),
    )
    calls, delivered = [], []

    class Router:
        def select(self, **kwargs):
            return SimpleNamespace(
                plan=SimpleNamespace(selected_resource_ids=("kb-1",)),
                knowledge_base_snapshot_ref=None,
                knowledge_base_snapshot=None,
            )

        def bind_answer_service(self, service, decision):
            return service

    class Primary:
        async def run(self, **kwargs):
            calls.append(kwargs["route_plan"])
            observe_phase("request-1", "analysis")
            if failure:
                raise RuntimeError("synthetic failure")
            return SimpleNamespace(
                view_model=SimpleNamespace(
                    status=view_status,
                    blocks=(SimpleNamespace(kind="summary", headline=None, body="policy answer"),),
                ),
                citations=(),
                skill_id="knowledge.answer-policy",
                skill_version="1.1.0",
            )

    events = _collect(
        ChatRequest(
            message="policy question",
            kb_id="kb-1",
            execution_progress_version=("execution-task-progress.v2" if negotiated else None),
        ),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(_planned_proceed()),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        fixed_e0_chat_primary=Primary(),
        authorized_resource_routing_service=Router(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=delivered.append,
    )
    names = [event.type.value for event in events]
    progress = [event.progress for event in events if isinstance(event, TaskProgressEvent)]
    assert bool(progress) is (enabled and negotiated)
    assert names[0] == "start" and names[-1] == "done"
    assert names.count("start") == names.count("done") == len(calls) == 1
    assert len(delivered) == (0 if failure else 1)
    if progress:
        assert progress[0].phase == "planning"
        expected = {
            "ready": "completed",
            "partial": "limited",
            "refused": "refused",
            "failed": "failed",
        }[view_status]
        assert progress[-1].status == ("failed" if failure else expected)
        assert all(item.request_id == "request-1" for item in progress)
        assert "synthetic failure" not in "".join(
            sse(event) for event in events if isinstance(event, TaskProgressEvent)
        )


@pytest.mark.parametrize("failure", [None, "analysis", "delivery"])
def test_attachment_progress_preserves_profile_and_failure_stage(monkeypatch, failure):
    from app.application.orchestration.attachment_primary_dispatcher import (
        AttachmentPrimaryDispatcherError,
    )

    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
                execution_progress_sse_v1=True,
            ),
        ),
    )
    base = _planned_proceed()
    goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_full_text_analysis"}
    )
    planned = base.model_copy(update={"plan": base.plan.model_copy(update={"goals": (goal,)})})
    calls = []

    class Primary:
        async def run(self, **kwargs):
            calls.append(kwargs["route_plan"])
            observe_phase("request-1", "analysis")
            if failure == "analysis":
                raise AttachmentPrimaryDispatcherError(
                    "ATTACHMENT_ANALYSIS_FAILED",
                    terminal_stage="analysis",
                    execution_invoked=True,
                    retrieval_invoked=True,
                )
            observe_phase("request-1", "delivery")
            return SimpleNamespace(
                view_model=SimpleNamespace(status="partial"),
                compatibility_text="Synthetic limited answer",
            )

    def deliver(view):
        if failure == "delivery":
            raise ValueError("synthetic delivery failure")

    events = _collect(
        ChatRequest(
            message="attachment question",
            kb_id="kb-1",
            execution_progress_version="execution-task-progress.v2",
        ),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=Primary(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=deliver,
    )
    names = [event.type.value for event in events]
    snapshots = [event.progress for event in events if isinstance(event, TaskProgressEvent)]
    assert names[0] == "start" and names[-1] == "done"
    assert names.count("start") == len(calls) == 1
    assert snapshots[-1].status == ("failed" if failure else "limited")
    if failure:
        route = next(event for event in events if event.type.value == "route")
        assert route.terminal_stage == failure
        assert route.flags["execution_skipped"] is False


@pytest.mark.parametrize("attachment", [False, True])
def test_closing_chat_stream_joins_native_progress_worker(monkeypatch, attachment):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                skill_fixed_e0_chat_primary_v1=not attachment,
                chat_attachment_full_text_analysis_v1=attachment,
                sales_logistics_analytics_v1=False,
                execution_progress_sse_v1=True,
            ),
        ),
    )
    planned = _planned_proceed()
    if attachment:
        goal = planned.plan.goals[0].model_copy(
            update={"goal_type": "knowledge.attachment_full_text_analysis"}
        )
        planned = planned.model_copy(
            update={"plan": planned.plan.model_copy(update={"goals": (goal,)})}
        )

    class Router:
        def select(self, **kwargs):
            return SimpleNamespace(
                plan=SimpleNamespace(selected_resource_ids=("kb-1",)),
                knowledge_base_snapshot_ref=None,
                knowledge_base_snapshot=None,
            )

        def bind_answer_service(self, service, decision):
            return service

    async def check():
        stopped = []

        class Primary:
            async def run(self, **kwargs):
                observe_phase("request-1", "execution")
                try:
                    await asyncio.Future()
                finally:
                    stopped.append(True)

        stream = run_chat_stream(
            ChatRequest(
                message="synthetic request",
                kb_id="kb-1",
                execution_progress_version="execution-task-progress.v2",
            ),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=_ExplodingAdapter(),
            fixed_e0_chat_primary=None if attachment else Primary(),
            attachment_full_text_primary=Primary() if attachment else None,
            authorized_resource_routing_service=Router() if not attachment else None,
            answer_service=_ForbiddenTool(),
            db_service=_ForbiddenTool(),
            business_service=_ForbiddenTool(),
            delivery_view_consumer=lambda view: None,
        )
        async for event in stream:
            if isinstance(event, TaskProgressEvent) and event.progress.phase == "execution":
                break
        await stream.aclose()
        assert stopped == [True]

    asyncio.run(asyncio.wait_for(check(), timeout=2))
