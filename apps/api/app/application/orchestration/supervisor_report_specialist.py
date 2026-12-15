"""Request-scoped report specialist. Its only tool runs the already authorized report DAG."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from typing import TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.schemas.events import AnswerViewEvent, DoneEvent, ErrorEvent, ReportSummaryEvent


class ReportAssignment(TypedDict):
    plan_hash: str
    goal_id: str


async def stream_standard_report(
    assignment: ReportAssignment,
    *,
    plan: SupervisorTaskPlanV1,
    envelope,
    request,
    execute: Callable[[], AsyncIterator],
    check: Callable,
    record: Callable[[str], None],
):
    async def generate(state: ReportAssignment):
        check()
        plan.require_current(envelope, request)
        if (
            state["plan_hash"] != plan.content_hash
            or not state["goal_id"]
            or state["goal_id"] != plan.report_specialist_goal
        ):
            raise PermissionError("SUPERVISOR_REPORT_ASSIGNMENT_CHANGED")
        writer = get_stream_writer()
        record("entered")
        done = ready = failed = refused = False
        async with aclosing(execute()) as events:
            async for event in events:
                check()
                if done:
                    raise ValueError("SUPERVISOR_REPORT_EVENT_AFTER_DONE")
                if (
                    isinstance(event, (AnswerViewEvent, ReportSummaryEvent))
                    and event.view_model.request_id != envelope.request_context.request_id
                ):
                    raise ValueError("SUPERVISOR_REPORT_REQUEST_CHANGED")
                if isinstance(event, AnswerViewEvent):
                    artifacts = event.view_model.artifacts
                    ready = any(
                        item.kind == "report" and item.status == "ready" for item in artifacts
                    )
                    failed = (
                        failed
                        or event.view_model.status == "failed"
                        or any(item.status == "failed" for item in artifacts)
                    )
                    refused = refused or event.view_model.status == "refused"
                elif isinstance(event, ErrorEvent):
                    failed = True
                elif isinstance(event, DoneEvent):
                    if event.request_id != envelope.request_context.request_id:
                        raise ValueError("SUPERVISOR_REPORT_REQUEST_CHANGED")
                    done = True
                writer(event)
        check()
        if not done:
            raise ValueError("SUPERVISOR_REPORT_STREAM_INCOMPLETE")
        if refused or failed:
            record("refused" if refused else "failed")
        else:
            record("artifact_ready" if ready else "returned")
        return {}

    if set(assignment) != {"plan_hash", "goal_id"}:
        record("refused")
        raise PermissionError("SUPERVISOR_REPORT_ASSIGNMENT_CHANGED")
    graph = StateGraph(ReportAssignment)
    method = plan.attachment_report_mode or "standard_report"
    graph.add_node(method, generate)
    graph.add_edge(START, method)
    graph.add_edge(method, END)
    with tracing_context(enabled=False):
        stream = graph.compile(name="report").astream(assignment, stream_mode="custom")
        try:
            async with aclosing(stream):
                async for event in stream:
                    check()
                    yield event
        except (asyncio.CancelledError, GeneratorExit):
            record("cancelled")
            raise
        except PermissionError:
            record("refused")
            raise
        except Exception:
            record("failed")
            raise
