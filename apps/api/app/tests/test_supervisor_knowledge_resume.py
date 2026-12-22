from datetime import timedelta

import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.supervisor_goal_execution import SupervisorGoalExecution
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.tests import test_multi_goal_route_entry_v1 as route_fixture
from app.tests import test_multi_goal_runtime_handoff as runtime_fixture
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_bounded_chat_agent import request


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario",
    [
        "reuse",
        "missing_receipt",
        "receipt_hash",
        "text_changed",
        "wrong_lineage",
        "membership_denied",
        "access_denied",
        "revoked_during_check",
    ],
)
async def test_resume_knowledge_checks_current_membership_without_retrieval(
    tmp_path,
    monkeypatch,
    scenario,
):
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, tool = runtime_fixture._handoff_runtime(tmp_path)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind("owner", request(), 300, runner_id=SUPERVISOR_RUNNER)
    run_id = state["run_id"]

    def control():
        return SupervisorGoalExecution(
            store=store,
            run_id=run_id,
            check=lambda: store.require_live(store.read(run_id)),
        )

    first_control = control()

    async def first_invoke():
        return await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            goal_control=first_control,
        )

    try:
        ready = await first_control.advance([], first_invoke)
        first_goal, second_goal = [item["goal_id"] for item in ready["ready_goals"]]
        await first_control.advance([first_goal], first_invoke)
        saved = store.read(run_id)["supervisor_goal_execution"]
        assert len(retrieval.calls) == saved["used_calls"] == 1
        node_id = next(iter(saved["results"]))
        original_result = saved["results"][node_id]
        original_receipt = saved["membership_receipts"][node_id]
        assert original_receipt["result_hash"] == original_result["content_hash"]
    finally:
        await first_control.close()

    membership_checks = []

    class CurrentMembership:
        def require_membership(self, lineages):
            membership_checks.append(lineages)
            if scenario == "membership_denied":
                from app.application.evidence.knowledge_base_evidence_membership import (
                    KnowledgeBaseEvidenceMembershipDenied,
                )

                raise KnowledgeBaseEvidenceMembershipDenied(
                    "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID",
                )
            if scenario == "revoked_during_check":
                retrieval.denied = True

    tool._tool._membership_verifier = CurrentMembership()
    current_time = NOW + timedelta(seconds=3)
    tool._clock = tool._tool._clock = lambda: current_time
    if scenario == "access_denied":
        retrieval.denied = True
    if scenario in {"missing_receipt", "receipt_hash", "text_changed", "wrong_lineage"}:

        def alter(state):
            checkpoint = state["supervisor_goal_execution"]
            if scenario == "missing_receipt":
                checkpoint["membership_receipts"].clear()
            elif scenario == "receipt_hash":
                checkpoint["membership_receipts"][node_id]["result_hash"] = "0" * 64
            else:
                result = GoalToolResultV1.model_validate(checkpoint["results"][node_id])
                excerpt = result.typed_payload.excerpts[0]
                if scenario == "text_changed":
                    excerpt = excerpt.model_copy(update={"text": "forged source fact"})
                else:
                    lineage = KnowledgeBaseEvidenceLineageV1.model_validate(
                        excerpt.knowledge_base_lineage.model_dump()
                        | {"kb_release_id": "other-release"}
                    )
                    excerpt = excerpt.model_copy(update={"knowledge_base_lineage": lineage})
                payload = result.typed_payload.model_copy(update={"excerpts": (excerpt,)})
                changed = GoalToolResultV1.build(
                    **result.model_dump(exclude={"content_hash", "typed_payload"}),
                    typed_payload=payload,
                )
                checkpoint["results"][node_id] = changed.model_dump(mode="json")
                if scenario == "wrong_lineage":
                    from app.domain.query_routing.hashing import canonical_sha256

                    checkpoint["membership_receipts"][node_id].update(
                        result_hash=changed.content_hash,
                        lineages_hash=canonical_sha256([lineage.model_dump(mode="json")]),
                    )

        store.change(run_id, alter)
    fresh_runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            (), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: current_time
        ),
        clock=lambda: current_time,
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(registry), clock=lambda: current_time
        ),
        goal_validator=MultiGoalRoutePlanValidator(registry),
    )
    resumed = control()

    async def resume_invoke():
        return await fresh_runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            goal_control=resumed,
        )

    try:
        if scenario != "reuse":
            with pytest.raises(ExecutionScopeViolation):
                await resumed.advance([], resume_invoke)
            assert len(retrieval.calls) == 1
            assert not store.read(run_id)["supervisor_goal_execution"]["in_flight"]
            assert len(membership_checks) == (
                1 if scenario in {"membership_denied", "revoked_during_check"} else 0
            )
            return
        ready = await resumed.advance([], resume_invoke)
        assert [item["goal_id"] for item in ready["ready_goals"]] == [second_goal]
        assert len(retrieval.calls) == len(membership_checks) == 1
        assert ready["used_calls"] == 1
        outcome = await resumed.advance([second_goal], resume_invoke)
        assert outcome.batch.used_calls == len(retrieval.calls) == 2
        assert len(membership_checks) == 2
        restored_result = next(item for item in outcome.batch.results if item.node_id == node_id)
        assert restored_result.model_dump(mode="json") == original_result
        assert outcome.admission_context is not None
        restored_admission = [
            item for item in outcome.admission_context.items if item.node_id == node_id
        ]
        assert restored_admission and all(
            item.membership_receipt.model_dump(mode="json") == original_receipt
            for item in restored_admission
        )
        assert all(
            item.membership_receipt.verified_at < current_time for item in restored_admission
        )
    finally:
        await resumed.close()
