"""Original executor/SQLite artifact path; adjacent model and security are fakes."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app.api.reports import (
    export_goal_report_artifact,
    get_goal_report_artifact,
    preview_goal_report_artifact,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent
from app.infrastructure.persistence.tables import GoalReportArtifactRow
from app.tests.test_goal_database_query_access import NOW, _REGISTRY, _case
from app.tests.test_goal_report_html_artifact import report_case
from app.tests.test_route_plan_cutover import (
    _CaptureSink,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


class RecordingOutbox:
    def __init__(self):
        self.records = []

    def enqueue(self, kind, record):
        self.records.append((kind, record))


@pytest.mark.parametrize("fault", [None, "commit_denied", "disabled"])
def test_formal_chat_report_ready_requires_persisted_artifact(monkeypatch, tmp_path, fault):
    _enable_shared_context(monkeypatch)
    _, actor, service, store, checker, _, _ = asyncio.run(report_case(tmp_path))
    handoff, _, tool, _, _, _ = _case(two_orders=True, include_report=True)
    if fault == "commit_denied":
        checker.deny_call = 3

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            raise AssertionError("report failure must preserve independent verified orders")

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", Clock)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY), clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    query_sink = _CaptureSink()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=RouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        goal_report_delivery_enabled=True,
        goal_report_artifact_enabled=fault != "disabled",
        goal_report_service=service,
        goal_report_actor=actor,
        observability_sink=query_sink,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    assert answer.splitlines().count("- ORDERNUM：RD0792504250068") == 1
    assert answer.splitlines().count("- ORDERNUM：RD87654321") == 1
    assert len(next(event for event in events if isinstance(event, CitationsEvent)).items) == 2
    assert len(query_sink.queries) == 1
    assert query_sink.queries[0].standalone_query == query_sink.queries[0].answer_preview == ""
    assert "RD0792504250068" not in query_sink.queries[0].model_dump_json()
    if fault is None:
        assert "HTML 报告已保存" in answer
        snapshot_id = checker.calls[-1][1]
        stored = store.read_goal_report_html(snapshot_id, actor_id=actor.actor_id)
        assert stored is not None and b"RD87654321" in stored.canonical_html
        assert snapshot_id in answer
    else:
        assert "HTML 报告已保存" not in answer and "/goal-artifacts/" not in answer


@pytest.mark.anyio
async def test_report_api_serves_only_scoped_html_and_audits_denial(tmp_path):
    request, actor, service, _, checker, _, _ = await report_case(tmp_path)
    artifact = service.create_goal_report_html(request, actor).artifact
    container = SimpleNamespace(report_service=service, outbox=RecordingOutbox(), release_id="test")
    snapshot_id = artifact.report_snapshot_id
    assert get_goal_report_artifact(snapshot_id, container, actor) == artifact
    preview = preview_goal_report_artifact(snapshot_id, container, actor)
    assert b"RD0792504250068" in preview.body
    assert "script-src 'none'" in preview.headers["Content-Security-Policy"]
    exported = export_goal_report_artifact(snapshot_id, "html", container, actor)
    assert exported.body == preview.body and "attachment" in exported.headers["Content-Disposition"]
    with pytest.raises(HTTPException) as unsupported:
        export_goal_report_artifact(snapshot_id, "pdf", container, actor)
    assert unsupported.value.status_code == 503
    checker.revoked = True
    with pytest.raises(HTTPException) as denied:
        preview_goal_report_artifact(snapshot_id, container, actor)
    assert denied.value.status_code == 404
    assert container.outbox.records[-1][1]["outcome"] == "denied"
    assert "private" not in str(denied.value.detail)


@pytest.mark.anyio
async def test_report_api_corrupt_snapshot_is_refused_and_audited(tmp_path):
    request, actor, service, _, _, sessions, engine = await report_case(tmp_path)
    artifact = service.create_goal_report_html(request, actor).artifact
    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER trg_goal_report_artifacts_no_update"))
    with sessions() as session:
        row = session.scalar(select(GoalReportArtifactRow))
        row.canonical_html = b"corrupt"
        session.commit()
    container = SimpleNamespace(report_service=service, outbox=RecordingOutbox(), release_id="test")
    with pytest.raises(HTTPException) as refused:
        preview_goal_report_artifact(artifact.report_snapshot_id, container, actor)
    assert refused.value.status_code == 409
    assert refused.value.detail == "REPORT_SNAPSHOT_INTEGRITY_FAILED"
    assert container.outbox.records[-1][1]["outcome"] == "error"


def test_chat_exhausted_report_budget_preserves_each_remaining_report(monkeypatch, tmp_path):
    _enable_shared_context(monkeypatch)
    _, actor, service, _, _, _, _ = asyncio.run(report_case(tmp_path))
    handoff, _, tool, _, _, _ = _case(two_orders=True, include_report=True, report_count=2)
    elapsed = SimpleNamespace(value=0)

    class Service:
        def create_goal_report_html(self, request, received_actor, **budget):
            result = service.create_goal_report_html(request, received_actor, **budget)
            assert result.outcome == "ready"
            elapsed.value = 11
            return result

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is not None else NOW.replace(tzinfo=None)

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            raise AssertionError("report budget failure cannot discard independent order results")

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", Clock)
    # Replace only Chat's presentation timer, not the original executor's deadline clock.
    monkeypatch.setattr(
        "app.application.conversation.chat_service.time",
        SimpleNamespace(monotonic=lambda: elapsed.value),
    )
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_REGISTRY), clock=lambda: NOW, multi_goal_order_lookup_enabled=True
        ),
        goal_validator=MultiGoalRoutePlanValidator(_REGISTRY),
        clock=lambda: NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=RouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        goal_report_delivery_enabled=True,
        goal_report_artifact_enabled=True,
        goal_report_service=Service(),
        goal_report_actor=actor,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    assert "HTML 报告已保存" in answer and "报告生成超时" in answer
    assert [answer.index(f"### {ordinal}.") for ordinal in range(1, 5)] == sorted(
        answer.index(f"### {ordinal}.") for ordinal in range(1, 5)
    )
    assert answer.splitlines().count("- ORDERNUM：RD0792504250068") == 1
    assert answer.splitlines().count("- ORDERNUM：RD87654321") == 1
    assert len(next(event for event in events if isinstance(event, CitationsEvent)).items) == 2
