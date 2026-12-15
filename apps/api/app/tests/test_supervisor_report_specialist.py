import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
import yaml

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.application.delivery.governed_sales_delivery import build_report_answer_view
from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.application.orchestration.supervisor_report_specialist import stream_standard_report
from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.config import FeatureFlags, get_settings
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.schemas.events import AnswerViewEvent, DoneEvent, ReportSummaryEvent
from app.tests.test_bounded_chat_agent import request
from app.tests.test_goal_routing_service import (
    NOW,
    _Model,
    _envelope,
    _packet,
    _registries,
    _service,
)
from app.tests.test_governed_sales_delivery import _deliver
from app.tests.test_report_snapshot_v4_projection import _v4


def report_plan(monkeypatch, question, request_id):
    envelope = _envelope(question)
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            )
        }
    )
    packet = _packet(question)
    packet = packet.model_copy(
        update={"envelope": packet.envelope.model_copy(update={"request_id": request_id})}
    )
    goals, _ = _registries()
    service = RoutePlanService(
        goal_routing=_service(
            _Model(RuntimeError("unexpected routing model")),
            governed_standard_reports_v1_enabled=True,
        ),
        validator=RoutePlanValidator(goals),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        SimpleNamespace(now=lambda _: NOW),
    )
    plan = SupervisorTaskPlanV1.build(
        envelope=envelope, packet=packet, planning=service.plan(packet=packet, envelope=envelope)
    )
    chat = request().model_copy(
        update={
            "message": question,
            "session_id": envelope.conversation_context.conversation_session_id,
        }
    )
    return plan, chat


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [True, False])
async def test_chat_dispatches_one_original_report_and_preserves_artifact(
    monkeypatch, tmp_path, enabled
):
    report, output, catalog, delivery = _v4()
    _, answer, _ = _deliver(output, catalog=catalog)
    material = dict(
        answer=answer,
        delivery_plan=delivery,
        analysis_output=output,
        citation_catalog=catalog,
        report=report,
    )
    summary = ReportSummaryEvent(
        view_model=build_report_answer_view(**material, artifact_status="pending")
    )
    final = AnswerViewEvent(view_model=build_report_answer_view(**material))
    request_id = final.view_model.request_id
    plan, chat = report_plan(monkeypatch, "生成2022年6月销售月报", request_id)
    assert plan.standard_report_goal
    flags = get_settings().flags
    monkeypatch.setattr(flags, "governed_standard_reports_v1", True)
    monkeypatch.setattr(flags, "supervisor_report_specialist_v1", enabled)
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", chat, 300, runner_id=SUPERVISOR_RUNNER)
    agent = BoundedChatAgent(
        store=store,
        run_id=state["run_id"],
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    calls = []
    release = asyncio.Event()

    async def runtime(current, **kwargs):
        if consumer := kwargs.get("supervisor_plan_consumer"):
            consumer(plan.planning, plan.packet)
            return
        assert current == chat and kwargs["supervisor_plan"] == plan
        calls.append(current)
        yield summary
        if enabled:
            await asyncio.wait_for(release.wait(), 3)
        yield final
        yield DoneEvent(request_id=request_id, latency_ms=1)

    events = []
    async for event in agent.stream(
        chat,
        runtime=SimpleNamespace(),
        sources=None,
        query_envelope=plan.envelope,
        legacy=runtime,
        request_id_override=request_id,
    ):
        events.append(event)
        if event.type == "report_summary":
            release.set()
    assert calls == [chat]
    assert [e for e in events if e.type in {"answer_view", "report_summary", "error"}] == [
        summary,
        final,
    ]
    assert events[-1].type == "done" and sum(e.type == "done" for e in events) == 1
    records = store.read(state["run_id"])["tool_calls"]
    assert [r["outcome"] for r in records if r["arguments"].get("subagent_type") == "report"] == (
        ["entered", "artifact_ready"] if enabled else []
    )


@pytest.mark.anyio
async def test_changed_goal_refused_before_execution(monkeypatch):
    plan, chat = report_plan(monkeypatch, "生成2025年7月销售月报", "req-1")
    outcomes = []
    with pytest.raises(PermissionError, match="SUPERVISOR_REPORT_ASSIGNMENT_CHANGED"):
        async for _ in stream_standard_report(
            {"goal_id": "another-goal", "plan_hash": plan.content_hash},
            plan=plan,
            envelope=plan.envelope,
            request=chat,
            check=lambda: None,
            execute=lambda: pytest.fail("must not execute"),
            record=outcomes.append,
        ):
            pytest.fail("must not deliver")
    assert outcomes == ["refused"]


@pytest.mark.anyio
async def test_revocation_during_report_stops_delivery(monkeypatch):
    plan, chat = report_plan(monkeypatch, "生成2025年7月销售月报", "req-1")
    revoked = False
    outcomes = []

    def guard():
        if revoked:
            raise PermissionError("authorization revoked")

    async def execute():
        nonlocal revoked
        revoked = True
        yield DoneEvent(request_id="req-1", latency_ms=1)

    with pytest.raises(PermissionError, match="authorization revoked"):
        async for _ in stream_standard_report(
            {"goal_id": plan.standard_report_goal, "plan_hash": plan.content_hash},
            plan=plan,
            envelope=plan.envelope,
            request=chat,
            check=guard,
            execute=execute,
            record=outcomes.append,
        ):
            pytest.fail("revoked result must not be delivered")
    assert outcomes == ["entered", "refused"]


def test_report_specialist_defaults_off(monkeypatch):
    assert FeatureFlags.model_fields["supervisor_report_specialist_v1"].default is False
    monkeypatch.setenv("FF_V2_BOUNDED_SUPERVISOR_V1", "false")
    with pytest.raises(ValidationError, match="SUPERVISOR_REPORT_SPECIALIST_V1 requires"):
        FeatureFlags(_env_file=None, supervisor_report_specialist_v1=True)
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_SUPERVISOR_REPORT_SPECIALIST_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    for filename in ("application.local.yaml", "application.example.yaml"):
        config = yaml.safe_load(
            configuration_surface_path(root, f"apps/api/config/{filename}").read_text(
                encoding="utf-8"
            )
        )
        assert config["feature_flags"]["supervisor_report_specialist_v1"] is False
