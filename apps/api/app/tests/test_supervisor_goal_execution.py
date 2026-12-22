import asyncio
import json

import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.supervisor_goal_execution import SupervisorGoalExecution
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.context_retention import execution_progress_fingerprint
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_bounded_chat_agent import request
from app.tests.test_goal_execution_feedback import _KnowledgeTool, _context


class SelectionControl:
    def __init__(self, select):
        self.select = select
        self.dispatches = []
        self.receipts = []

    def restore(self, context, source_versions, *, at):
        return None

    async def select_ready(self, context, ready, completed):
        return self.select(tuple(context.scope_for(node.node_id).goal_id for node in ready))

    def dispatching(self, context, nodes):
        self.dispatches.append(tuple(node.node_id for node in nodes))

    def record_results(self, context, results, *, budget, membership_receipts):
        self.receipts.append((results, budget.total_calls))


def executor(tool):
    return PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW)


@pytest.mark.anyio
@pytest.mark.parametrize("selection", [(), ("not-in-plan",), ("goal:1", "goal:1"), ["goal:1"]])
async def test_scheduler_rejects_forged_or_empty_selection_before_tools(selection):
    tool = _KnowledgeTool()
    context = _context(tool)
    control = SelectionControl(lambda _: selection)
    with pytest.raises(ExecutionScopeViolation, match="GOAL_CONTROL_SELECTION_INVALID"):
        await executor(tool).execute_goals(context, goal_control=control)
    assert not tool.calls and not control.dispatches and not control.receipts


@pytest.mark.anyio
async def test_scheduler_checks_cancellation_after_model_selection():
    tool = _KnowledgeTool()
    context = _context(tool)
    token = ExecutionCancellation()

    def cancel(ready):
        token.cancel("USER_CANCELLED")
        return ready

    control = SelectionControl(cancel)
    batch = await executor(tool).execute_goals(context, goal_control=control, cancellation=token)
    assert batch.used_calls == 0 and not tool.calls
    assert {result.status for result in batch.results} == {"cancelled"}


@pytest.mark.anyio
async def test_selected_steps_reuse_receipts_and_keep_one_full_batch(tmp_path):
    tool = _KnowledgeTool()
    context = _context(tool)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind("owner", request(), 300, runner_id=SUPERVISOR_RUNNER)
    activity = []
    control = SupervisorGoalExecution(store=store, run_id=state["run_id"],
                                      on_activity=activity.append, check=lambda: store.require_live(store.read(state["run_id"])))
    batches = []

    async def invoke():
        batches.append(await executor(tool).execute_goals(context, goal_control=control))
        return {"status": "delegated"}

    try:
        initial = await control.advance([], invoke)
        first, second = [goal["goal_id"] for goal in initial["ready_goals"]]
        assert not tool.calls
        rejected = await control.advance(["not-in-plan"], invoke)
        assert rejected["status"] == "invalid_parameters" and not tool.calls
        after_first = await control.advance([first], invoke)
        assert len(tool.calls) == 1 and after_first["used_calls"] == 1
        assert [op["status"] for op in activity] == ["running", "completed"]
        assert activity[0]["operation_id"] == activity[1]["operation_id"]
        assert activity[1]["observation"]["kind"] == "excerpts"
        fingerprint = execution_progress_fingerprint(store.read(state["run_id"]))
        reused = await control.advance([first], invoke)
        assert reused["reused"][0]["goal_id"] == first and len(tool.calls) == 1
        assert fingerprint == execution_progress_fingerprint(store.read(state["run_id"]))
        assert await control.advance([second], invoke) == {"status": "delegated"}
        assert len(batches) == 1 and len(batches[0].results) == batches[0].used_calls == 2
        saved = store.read(state["run_id"])["supervisor_goal_execution"]
        assert saved["used_calls"] == saved["dispatch_batches"] == 2 and saved["reuse_count"] == 1
        assert len(saved["results"]) == 2 and saved["in_flight"] == []
        assert fingerprint != execution_progress_fingerprint(store.read(state["run_id"]))
        assert "Approved synthetic company information." not in json.dumps(after_first)
    finally:
        await control.close()


@pytest.mark.anyio
async def test_unpersisted_receipt_window_stops_resume_without_requery(tmp_path):
    entered = asyncio.Event()

    class InterruptedTool(_KnowledgeTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation)
            entered.set()
            await asyncio.Event().wait()

    tool = InterruptedTool()
    context = _context(tool)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind("owner", request(), 300, runner_id=SUPERVISOR_RUNNER)
    control = SupervisorGoalExecution(store=store, run_id=state["run_id"],
                                      check=lambda: store.require_live(store.read(state["run_id"])))

    async def invoke():
        await executor(tool).execute_goals(context, goal_control=control)

    ready = await control.advance([], invoke)
    pending = asyncio.create_task(control.advance([ready["ready_goals"][0]["goal_id"]], invoke))
    await asyncio.wait_for(entered.wait(), 3)
    await control.close()
    await asyncio.gather(pending, return_exceptions=True)
    saved = store.read(state["run_id"])["supervisor_goal_execution"]
    assert saved["in_flight"] and not saved["results"]
    restored = SupervisorGoalExecution(store=store, run_id=state["run_id"],
                                       check=lambda: store.require_live(store.read(state["run_id"])))
    with pytest.raises(ValueError, match="SUPERVISOR_RESULT_UNKNOWN"):
        await restored.advance([], invoke)
    assert len(tool.calls) == 1
