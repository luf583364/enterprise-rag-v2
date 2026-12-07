import asyncio
from copy import deepcopy
from datetime import timedelta

import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.supervisor_goal_execution import SupervisorGoalExecution
from app.application.orchestration.supervisor_knowledge_supplement import (
    SupervisorKnowledgeSupplement,
    build_knowledge_supplement_action,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_continuation import GoalContinuationRefV1, GoalExecutionBatchV2
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.knowledge_evidence_gap import KnowledgeEvidenceGapV1
from app.domain.agent_run.knowledge_supplement import (
    GoalKnowledgeSupplementBatchV1, KnowledgeSupplementRequestV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_bounded_chat_agent import request
from app.tests.test_goal_execution_feedback import _KnowledgeTool, _context
from app.tests.test_knowledge_evidence_gap import case, seal


class RetainedTool(_KnowledgeTool):
    def __init__(self):
        super().__init__()
        self.checked = []
        self.versions = {"kb:synthetic": "frozen"}
        self.token = None
        self.entered = self.release = None

    async def execute_goal(self, invocation, dependencies, cancellation):
        response = await super().execute_goal(invocation, dependencies, cancellation)
        if self.entered is not None:
            self.entered.set()
            await self.release.wait()
        if self.token is not None:
            self.token.cancel("USER_CANCELLED")
        return response.model_copy(update={"source_versions": dict(self.versions)})

    def membership_receipt_for(self, result):
        return GoalMembershipReceiptV1(
            node_id=result.node_id, result_hash=result.content_hash,
            lineages_hash=canonical_sha256(result.typed_payload),
            verified_at=result.completed_at,
        )

    async def readmit_result(self, result, receipt):
        assert receipt == self.membership_receipt_for(result)
        self.checked.append(result.content_hash)


async def prepared(tmp_path, *, max_calls=3):
    tool = RetainedTool()
    context = _context(tool, max_calls=max_calls)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind("owner", request(), 300, runner_id=SUPERVISOR_RUNNER)
    control = SupervisorGoalExecution(
        store=store, run_id=state["run_id"],
        check=lambda: store.require_live(store.read(state["run_id"])),
    )
    executor = PlanExecutor(
        (), goal_tools=(tool,), goal_execution_enabled=True, goal_feedback_enabled=True,
        clock=lambda: NOW,
    )
    versions = {goal.goal_id: dict(tool.versions) for goal in context.route.goals}

    async def invoke():
        return await executor.execute_goals(
            context, goal_control=control, current_source_versions=versions,
        )

    ready = await control.advance([], invoke)
    batch = await control.advance([goal["goal_id"] for goal in ready["ready_goals"]], invoke)
    await control.close()
    feedback, snapshot, checked = case()
    snapshot["outcome"]["batch"] = batch.model_dump(mode="json")
    snapshot["material"]["status"].update(
        compilation_hash=context.compilation.content_hash, execution_batch_hash=batch.content_hash,
    )
    snapshot["material"]["status"] = seal(snapshot["material"]["status"])
    snapshot = seal(snapshot)
    gap = KnowledgeEvidenceGapV1.build(
        feedback, snapshot, assessment="missing_in_retained_material", checked_evidence_ids=checked,
    )
    action = KnowledgeSupplementRequestV1.from_material(
        feedback, gap, snapshot, context.compilation,
    )
    return tool, context, store, control, executor, versions, action, snapshot


async def supplement(prepared_case, *, action=None, cancellation=None):
    tool, context, store, control, executor, versions, original, snapshot = prepared_case
    return await executor.execute_goals(
        context, goal_control=SupervisorKnowledgeSupplement(control, action or original),
        current_source_versions=versions, supplement=action or original,
        cancellation=cancellation,
    )


@pytest.mark.anyio
async def test_once_only_supplement_uses_shared_scheduler_budget_and_keeps_original_receipts(tmp_path):
    fixture = await prepared(tmp_path)
    tool, context, store, control, executor, versions, action, snapshot = fixture
    before = deepcopy(store.read(control.run_id)["supervisor_goal_execution"])
    result = await supplement(fixture)
    after = store.read(control.run_id)["supervisor_goal_execution"]
    assert isinstance(result, GoalKnowledgeSupplementBatchV1)
    assert GoalKnowledgeSupplementBatchV1.model_validate_json(result.model_dump_json()) == result
    assert result.used_calls == len(tool.calls) == 3
    assert len(result.results) == 1 and result.results[0].node_id == action.node_id
    assert tool.calls[-1].query == action.query
    assert action.query.startswith(context.route.goals[0].standalone_query)
    assert action.query.endswith("conditions")
    assert tool.calls[-1].scope == tool.calls[0].scope
    assert after["results"] == before["results"]
    assert after["membership_receipts"] == before["membership_receipts"]
    entry = after["supplements"][action.feedback.goal_id]
    assert entry["membership_receipt"]["result_hash"] == result.results[0].content_hash
    assert not entry["in_flight"]
    repeated = await supplement(fixture)
    assert repeated.results == result.results
    assert repeated.used_calls == 3 and len(tool.calls) == 3
    assert len(tool.checked) == 5


@pytest.mark.anyio
async def test_supplement_has_no_fresh_budget_or_automatic_transport_retry(tmp_path):
    fixture = await prepared(tmp_path, max_calls=2)
    result = await supplement(fixture)
    assert result.results[0].status == "failed"
    assert result.results[0].error_code == "TOTAL_CALL_LIMIT_EXHAUSTED"
    assert result.used_calls == len(fixture[0].calls) == 2
    fixture = await prepared(tmp_path / "failed")
    fixture[0].error, fixture[0].persistent = RuntimeError("synthetic outage"), True
    result = await supplement(fixture)
    assert result.results[0].status == "failed"
    assert result.used_calls == len(fixture[0].calls) == 3
    assert not result.results[0].typed_payload


@pytest.mark.anyio
async def test_supplement_refuses_changed_goal_gap_query_scope_and_source(tmp_path):
    fixture = await prepared(tmp_path)
    tool, context, store, control, executor, versions, action, snapshot = fixture
    for changed in (
        action.model_copy(update={"query": "another customer"}),
        action.model_copy(update={"compilation_hash": "0" * 64}),
        action.model_copy(update={"original_result_hash": "0" * 64}),
        action.model_copy(update={"node_id": "foreign"}),
    ):
        with pytest.raises(ValueError):
            await supplement(fixture, action=changed)
    versions[action.feedback.goal_id] = {"kb:synthetic": "changed"}
    with pytest.raises(ExecutionScopeViolation, match="SOURCE_CHANGED"):
        await supplement(fixture)
    assert len(tool.calls) == 2
    assert not store.read(control.run_id)["supervisor_goal_execution"].get("supplements")


@pytest.mark.anyio
@pytest.mark.parametrize("classification", ["supported", "unknown"])
async def test_supported_or_unknown_is_not_automatic_retrieval_permission(tmp_path, classification):
    fixture = await prepared(tmp_path)
    action, snapshot = fixture[-2:]
    gap = KnowledgeEvidenceGapV1.build(
        action.feedback, snapshot, assessment=classification,
        checked_evidence_ids=action.gap.checked_evidence_ids,
        supporting_evidence_ids=("e2",) if classification == "supported" else (),
    )
    with pytest.raises(ValueError, match="SUPPLEMENT_INVALID"):
        KnowledgeSupplementRequestV1.from_material(
            action.feedback, gap, snapshot, fixture[1].compilation,
        )
    assert len(fixture[0].calls) == 2


@pytest.mark.anyio
async def test_supplement_unpersisted_window_is_unknown_and_never_retried(tmp_path):
    fixture = await prepared(tmp_path)
    tool, context, store, control, executor, versions, action, snapshot = fixture
    tool.entered, tool.release = asyncio.Event(), asyncio.Event()
    pending = asyncio.create_task(supplement(fixture))
    await asyncio.wait_for(tool.entered.wait(), 3)
    pending.cancel()
    await asyncio.gather(pending, return_exceptions=True)
    with pytest.raises(ExecutionScopeViolation, match="SUPERVISOR_RESULT_UNKNOWN"):
        await supplement(fixture)
    assert len(tool.calls) == 3
    assert store.read(control.run_id)["supervisor_goal_execution"]["supplements"][
        action.feedback.goal_id]["in_flight"]


@pytest.mark.anyio
async def test_cancelled_supplement_does_not_publish_late_payload(tmp_path):
    fixture = await prepared(tmp_path)
    token = ExecutionCancellation()
    fixture[0].token = token
    result = await supplement(fixture, cancellation=token)
    assert result.results[0].status == "cancelled" and result.results[0].typed_payload is None
    assert result.used_calls == len(fixture[0].calls) == 3
    assert len(fixture[2].read(fixture[3].run_id)["supervisor_goal_execution"]["results"]) == 2


@pytest.mark.anyio
async def test_supplement_restores_original_elapsed_time_and_stops_after_deadline(tmp_path):
    fixture = await prepared(tmp_path)
    original = fixture[2].read(fixture[3].run_id)["supervisor_goal_execution"]
    fixture[4]._clock = lambda: NOW + timedelta(seconds=21)
    with pytest.raises(ExecutionScopeViolation, match="BUDGET_EXHAUSTED"):
        await supplement(fixture)
    assert len(fixture[0].calls) == original["used_calls"] == 2


@pytest.mark.anyio
async def test_cancel_before_supplement_spends_nothing_and_leaves_no_unknown_window(tmp_path):
    fixture = await prepared(tmp_path)
    token = ExecutionCancellation()
    token.cancel("USER_CANCELLED")
    with pytest.raises(ExecutionScopeViolation, match="GOAL_EXECUTION_CANCELLED"):
        await supplement(fixture, cancellation=token)
    saved = fixture[2].read(fixture[3].run_id)["supervisor_goal_execution"]
    assert len(fixture[0].calls) == 2 and not saved.get("supplements")


@pytest.mark.anyio
async def test_changed_action_does_not_gain_another_attempt_after_terminal_failure(tmp_path):
    fixture = await prepared(tmp_path)
    fixture[0].error, fixture[0].persistent = RuntimeError("synthetic outage"), True
    first = await supplement(fixture)
    repeated = await supplement(fixture)
    assert repeated.results == first.results and len(fixture[0].calls) == 3
    action = fixture[-2]
    altered = KnowledgeSupplementRequestV1.model_validate(seal(
        action.model_dump(mode="json") | {"original_result_hash": "f" * 64}))
    with pytest.raises(ExecutionScopeViolation, match="ALREADY_ATTEMPTED"):
        await supplement(fixture, action=altered)
    assert len(fixture[0].calls) == 3


@pytest.mark.anyio
@pytest.mark.parametrize("late_state", ["new_attempt", "completed", "cancelled"])
async def test_late_supplement_cannot_commit_to_another_attempt_or_terminal_run(tmp_path, late_state):
    fixture = await prepared(tmp_path)
    tool, context, store, control, executor, versions, action, snapshot = fixture
    tool.entered, tool.release = asyncio.Event(), asyncio.Event()
    pending = asyncio.create_task(supplement(fixture))
    await asyncio.wait_for(tool.entered.wait(), 3)
    if late_state == "new_attempt":
        store.change(control.run_id, lambda state: state.update(attempt=state["attempt"] + 1))
    else:
        store.update(control.run_id, status=late_state)
    tool.release.set()
    with pytest.raises((ExecutionScopeViolation, RuntimeError)):
        await pending
    saved = store.read(control.run_id)["supervisor_goal_execution"]
    entry = saved["supplements"][action.feedback.goal_id]
    assert entry["in_flight"] and "result" not in entry
    assert len(saved["results"]) == 2 and saved["used_calls"] == 2


@pytest.mark.anyio
async def test_concurrent_replay_cannot_dispatch_another_supplement(tmp_path):
    fixture = await prepared(tmp_path)
    tool = fixture[0]
    tool.entered, tool.release = asyncio.Event(), asyncio.Event()
    pending = asyncio.create_task(supplement(fixture))
    await asyncio.wait_for(tool.entered.wait(), 3)
    with pytest.raises(ExecutionScopeViolation, match="SUPERVISOR_RESULT_UNKNOWN"):
        await supplement(fixture)
    tool.release.set()
    result = await pending
    assert result.used_calls == len(tool.calls) == 3


@pytest.mark.anyio
async def test_supplement_control_and_action_must_be_the_same_checkpointed_action(tmp_path):
    fixture = await prepared(tmp_path)
    other = await prepared(tmp_path / "other")
    with pytest.raises(ExecutionScopeViolation, match="CONTROL_MISMATCH"):
        await fixture[4].execute_goals(
            fixture[1],
            goal_control=SupervisorKnowledgeSupplement(fixture[3], other[6]),
            current_source_versions=fixture[5],
            supplement=fixture[6],
        )
    assert len(fixture[0].calls) == 2


@pytest.mark.anyio
async def test_model_action_is_derived_only_from_persisted_missing_evidence_gap(tmp_path):
    fixture = await prepared(tmp_path)
    tool, context, store, control, executor, versions, action, snapshot = fixture
    parent_payload = {
        "handoff": snapshot["planning"]["multi_goal_handoff"],
        "compilation": context.compilation.model_dump(mode="json"),
    }
    state = {
        "knowledge_material": snapshot,
        "knowledge_parent": {
            **parent_payload,
            "content_hash": canonical_sha256(parent_payload),
        },
        "knowledge_coverage_feedback": [action.feedback.model_dump(mode="json")],
        "knowledge_evidence_gaps": [action.gap.model_dump(mode="json")],
    }

    derived = build_knowledge_supplement_action(
        state,
        goal_id=action.feedback.goal_id,
        requirement_id=action.feedback.requirement_id,
        subject_id=action.feedback.subject_id,
    )

    assert derived == action
    assert derived.query == action.query
    assert not hasattr(derived, "kb_ids")


@pytest.mark.anyio
@pytest.mark.parametrize("classification", ["supported", "unknown"])
async def test_model_action_rejects_non_missing_evidence_gap(tmp_path, classification):
    fixture = await prepared(tmp_path)
    _, context, _, _, _, _, action, snapshot = fixture
    parent_payload = {
        "handoff": snapshot["planning"]["multi_goal_handoff"],
        "compilation": context.compilation.model_dump(mode="json"),
    }
    changed_gap = KnowledgeEvidenceGapV1.build(
        action.feedback,
        snapshot,
        assessment=classification,
        checked_evidence_ids=action.gap.checked_evidence_ids,
        supporting_evidence_ids=(
            action.gap.checked_evidence_ids[:1] if classification == "supported" else ()
        ),
    )
    state = {
        "knowledge_material": snapshot,
        "knowledge_parent": {
            **parent_payload,
            "content_hash": canonical_sha256(parent_payload),
        },
        "knowledge_coverage_feedback": [action.feedback.model_dump(mode="json")],
        "knowledge_evidence_gaps": [changed_gap.model_dump(mode="json")],
    }

    with pytest.raises(ValueError, match="KNOWLEDGE_SUPPLEMENT_INVALID"):
        build_knowledge_supplement_action(
            state,
            goal_id=action.feedback.goal_id,
            requirement_id=action.feedback.requirement_id,
            subject_id=action.feedback.subject_id,
        )


@pytest.mark.anyio
async def test_supplement_request_accepts_resumed_parent_batch_v2(tmp_path):
    fixture = await prepared(tmp_path)
    action, snapshot = fixture[-2:]
    parent = action.parent_batch
    result = parent.results[0]
    continuation = GoalContinuationRefV1(
        checkpoint_id="checkpoint-v2",
        checkpoint_hash="a" * 64,
        goal_id=result.goal_id,
        original_request_id=parent.request_id + "-previous",
        original_result_hash=result.content_hash,
        original_grant_hash=result.parent_grant_hash,
        current_result_hash=result.content_hash,
        outcome="reused",
    )
    resumed = GoalExecutionBatchV2.build(
        compilation_hash=parent.compilation_hash,
        request_id=parent.request_id,
        trace_id=parent.trace_id,
        actor_id=parent.actor_id,
        release_id=parent.release_id,
        parent_grant_hash=parent.parent_grant_hash,
        results=parent.results,
        max_calls=parent.max_calls,
        used_calls=parent.used_calls,
        max_elapsed_ms=parent.max_elapsed_ms,
        elapsed_ms=parent.elapsed_ms,
        max_parallel_nodes=parent.max_parallel_nodes,
        continuation_refs=(continuation,),
    )
    resumed_snapshot = deepcopy(snapshot)
    resumed_snapshot["outcome"]["batch"] = resumed.model_dump(mode="json")
    resumed_snapshot["material"]["status"]["execution_batch_hash"] = resumed.content_hash
    resumed_snapshot["material"]["status"] = seal(resumed_snapshot["material"]["status"])
    resumed_snapshot = seal(resumed_snapshot)
    gap = KnowledgeEvidenceGapV1.build(
        action.feedback,
        resumed_snapshot,
        assessment="missing_in_retained_material",
        checked_evidence_ids=action.gap.checked_evidence_ids,
    )

    resumed_action = KnowledgeSupplementRequestV1.from_material(
        action.feedback, gap, resumed_snapshot, fixture[1].compilation,
    )

    assert isinstance(resumed_action.parent_batch, GoalExecutionBatchV2)
    assert resumed_action.parent_batch.continuation_refs == (continuation,)
