from datetime import timedelta

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.multi_goal_execution_context import GoalToolBinding
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_execution_result import GoalResultRefV1
from app.domain.agent_run.goal_selection import (
    GoalSelectionRequestV1,
    GoalExecutionSelectionBatchV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.agent_run.registry import AgentRunRegistry
from app.tests.test_authorized_scope_grant import _registry
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_document_authorization import _record_with_documents
from app.tests.test_goal_execution_feedback import _context
from app.tests.test_multi_goal_result_binding import _FakeGoalTool, _FakeAnalyticsTool
from app.tests.test_multi_goal_route_plan_composition import _service
from app.tests.test_multi_goal_scope_issuance import _query_context, _resolved, _GOAL_REGISTRY


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Knowledge(_FakeGoalTool):
    supports_goal_dependencies = True
    dependency_input_types = ("document_excerpts.v1",)

    async def bind_request(self, context, handoff):
        return GoalToolBinding(
            self,
            {
                scope.goal_id: {"fake": "release-1"}
                for scope in context.compilation.node_scopes
                if scope.capability_id == self.capability_id
            },
        )


class Business(_FakeAnalyticsTool):
    binds = 0

    async def bind_request(self, context, handoff):
        self.binds += 1
        return GoalToolBinding(self, {})


def mixed_runtime(*, enabled=True):
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("查差旅制度", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped", knowledge_base_ids=("kb-default",)
            )
        }
    )
    resolved = _resolved(candidate, ("company-toray", None))
    ids = {"g1": "goal:1", "g2": "goal:2"}
    source = FakeSnapshotSource(
        (_record_with_documents("kb-default", (("doc-public", "差旅制度.pdf", True),)),)
    )
    registry_data = _registry().model_dump(mode="json")
    registry_data["sources"][0]["document_ids"] = []
    decision = AuthorizedScopeService(
        AgentRunRegistry.model_validate(registry_data)
    ).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:mixed-selection",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW),
        document_available=lambda _kb, _document: True,
    )
    grant = decision.grant
    route = _service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        document_decision=decision,
    )
    handoff = MultiGoalRouteHandoffV1(
        route, grant, envelope, packet, resolved, ids, document_decision=decision
    )
    knowledge, business = Knowledge(), Business()
    executor = PlanExecutor(
        (),
        goal_tools=(knowledge, business),
        goal_execution_enabled=True,
        goal_selection_enabled=enabled,
        clock=lambda: NOW,
    )
    runtime = CurrentOrchestrationRuntime(
        executor,
        clock=lambda: NOW,
        goal_selection_enabled=enabled,
        goal_resolver=GoalExecutionResolver(RoutePlanValidator(_GOAL_REGISTRY), clock=lambda: NOW),
        goal_validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
    )
    compilation = runtime.compile_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    selection = GoalSelectionRequestV1.build(
        route=route, grant=grant, compilation=compilation, selected_goal_ids=("goal:2",)
    )
    return handoff, runtime, knowledge, business, compilation, selection


@pytest.mark.anyio
async def test_mixed_plan_knowledge_selection_keeps_original_closure_and_zero_business_io():
    handoff, runtime, knowledge, business, compilation, selection = mixed_runtime()
    result = await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
    )
    assert result.compilation == compilation
    assert type(result.batch) is GoalExecutionSelectionBatchV1
    assert [goal for goal, _ in knowledge.calls] == ["goal:2"]
    assert not business.calls and business.binds == 0
    assert result.selection.deferred_goal_ids == ("goal:1",)
    assert result.selection.outcome == "ready"
    result.selection.require_matches(
        selection, handoff.route, grant=handoff.grant, compilation=compilation, batch=result.batch
    )
    for patch in (
        {"deferred_goal_ids": ()},
        {"executed_goal_ids": ("not-selected",)},
        {"blocked_goal_ids": ("not-selected",)},
    ):
        with pytest.raises(ValueError, match="GOAL_SELECTION_RESULT_"):
            result.selection.model_copy(update=patch).require_matches(
                selection,
                handoff.route,
                grant=handoff.grant,
                compilation=compilation,
                batch=result.batch,
            )
    for field, value in [
        ("request_id", "another-request"),
        ("actor_id", "another-actor"),
        ("output_hash", "d" * 64),
    ]:
        payload = result.selection.tool_result_refs[0].model_dump(
            mode="json", exclude={"content_hash"}
        )
        payload[field] = value
        wrong_ref = GoalResultRefV1(**payload, content_hash=canonical_sha256(payload))
        with pytest.raises(ValueError, match="GOAL_SELECTION_RESULT_"):
            result.selection.model_copy(update={"tool_result_refs": (wrong_ref,)}).require_matches(
                selection,
                handoff.route,
                grant=handoff.grant,
                compilation=compilation,
                batch=result.batch,
            )
    for field, value in [("compilation_hash", "c" * 64), ("max_calls", 3)]:
        payload = result.batch.model_dump(mode="json", exclude={"content_hash"})
        payload[field] = value
        wrong_batch = GoalExecutionSelectionBatchV1(
            **payload, content_hash=canonical_sha256(payload)
        )
        with pytest.raises(ValueError, match="GOAL_SELECTION_RESULT_BATCH_MISMATCH"):
            result.selection.require_matches(
                selection,
                handoff.route,
                grant=handoff.grant,
                compilation=compilation,
                batch=wrong_batch,
            )
    assert result.selection_context.requirement_refs[0].requirement_id == "g2"
    repeated = await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
    )
    assert repeated.batch == result.batch and len(knowledge.calls) == 1


@pytest.mark.anyio
async def test_disabled_selection_refuses_but_old_full_execution_remains_unchanged():
    handoff, runtime, knowledge, business, _, selection = mixed_runtime(enabled=False)
    with pytest.raises(ExecutionScopeViolation, match="GOAL_SELECTION_DISABLED"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
        )
    assert not knowledge.calls and not business.calls and business.binds == 0
    result = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert result.selection is None and result.batch.schema_version == "goal-execution-batch.v1"
    assert len(knowledge.calls) == len(business.calls) == 1


@pytest.mark.anyio
async def test_bad_selection_hash_and_cancellation_stop_before_any_tool_io():
    handoff, runtime, knowledge, business, _, selection = mixed_runtime()
    bad = selection.model_copy(
        update={
            "parent_compilation_ref": selection.parent_compilation_ref.model_copy(
                update={"artifact_hash": "f" * 64}
            )
        }
    )
    with pytest.raises(ExecutionScopeViolation, match="GOAL_SELECTION_"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=bad
        )
    payload = selection.model_dump(mode="json", exclude={"content_hash"})
    payload["parent_route_ref"]["artifact_hash"] = "e" * 64
    valid_hash_wrong_parent = GoalSelectionRequestV1(
        **payload, content_hash=canonical_sha256(payload)
    )
    with pytest.raises(ExecutionScopeViolation, match="GOAL_SELECTION_PARENT_MISMATCH"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=valid_hash_wrong_parent
        )
    token = ExecutionCancellation()
    token.cancel("USER_CANCELLED")
    with pytest.raises(ExecutionScopeViolation, match="GOAL_EXECUTION_CANCELLED"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection, cancellation=token
        )
    assert not knowledge.calls and not business.calls and business.binds == 0


@pytest.mark.anyio
async def test_durable_remaining_budget_keeps_original_parent_and_fixed_deadline_on_restart():
    handoff, runtime, knowledge, business, compilation, selection = mixed_runtime()
    deadline = NOW + timedelta(seconds=10)
    first = await runtime.execute_goal_handoff(
        handoff,
        max_calls=2,
        max_elapsed_ms=20_000,
        selection=selection,
        selection_remaining_calls=2,
        selection_deadline=deadline,
    )
    assert first.batch.used_calls == 1 and first.compilation == compilation
    second = GoalSelectionRequestV1.build(
        route=handoff.route,
        grant=handoff.grant,
        compilation=compilation,
        selected_goal_ids=("goal:2",),
        gap="original requirement remains",
    )
    _, restarted, new_tool, _, new_compilation, _ = mixed_runtime()
    assert new_compilation == compilation
    after = await restarted.execute_goal_handoff(
        handoff,
        max_calls=2,
        max_elapsed_ms=20_000,
        selection=second,
        selection_remaining_calls=1,
        selection_deadline=deadline,
    )
    assert after.batch.used_calls == 1 and len(new_tool.calls) == 1 and not business.calls
    with pytest.raises(ExecutionScopeViolation, match="BUDGET_EXHAUSTED"):
        await restarted.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            selection=selection,
            selection_remaining_calls=0,
            selection_deadline=deadline,
        )
    with pytest.raises(ExecutionScopeViolation, match="BUDGET_DEADLINE_CHANGED"):
        await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            selection=second,
            selection_remaining_calls=1,
            selection_deadline=deadline + timedelta(seconds=1),
        )
    with pytest.raises(ExecutionScopeViolation, match="DURABLE_BUDGET_REQUIRED"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=second
        )
    assert len(knowledge.calls) == 1


@pytest.mark.anyio
async def test_expired_or_oversized_durable_budget_is_not_an_execution_authority():
    handoff, runtime, knowledge, business, _, selection = mixed_runtime()
    with pytest.raises((TimeoutError, ExecutionScopeViolation)):
        await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            selection=selection,
            selection_remaining_calls=1,
            selection_deadline=NOW - timedelta(seconds=1),
        )
    with pytest.raises(ExecutionScopeViolation, match="BUDGET_INVALID"):
        await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            selection=selection,
            selection_remaining_calls=3,
            selection_deadline=NOW + timedelta(seconds=10),
        )
    assert not knowledge.calls and not business.calls and business.binds == 0


@pytest.mark.anyio
async def test_selection_and_full_execution_cannot_reset_each_others_original_budget():
    handoff, runtime, knowledge, business, _, selection = mixed_runtime()
    await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
    )
    with pytest.raises(ExecutionScopeViolation, match="FULL_REPLAY_FORBIDDEN"):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert len(knowledge.calls) == 1 and not business.calls
    handoff, runtime, knowledge, business, _, selection = mixed_runtime()
    await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    with pytest.raises(ExecutionScopeViolation, match="FULL_RUN_ALREADY_COMPLETED"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
        )
    assert len(knowledge.calls) == len(business.calls) == 1


@pytest.mark.anyio
async def test_cross_request_selection_and_query_view_dependency_are_refused():
    handoff, runtime, knowledge, business, _, selection = mixed_runtime()
    wrong = selection.model_copy(update={"request_id": "another-request"})
    with pytest.raises(ExecutionScopeViolation, match="GOAL_SELECTION_"):
        await runtime.execute_goal_handoff(
            handoff, max_calls=2, max_elapsed_ms=20_000, selection=wrong
        )
    context = _context(Knowledge(), dependent=True, result_binding=True, max_calls=3)
    request = GoalSelectionRequestV1.build(
        route=context.route,
        grant=context.grant,
        compilation=context.compilation,
        selected_goal_ids=("goal:2",),
    )
    executor = PlanExecutor(
        (),
        goal_tools=(Knowledge(),),
        goal_execution_enabled=True,
        goal_selection_enabled=True,
        goal_result_binding_enabled=True,
        clock=lambda: NOW,
    )
    with pytest.raises(ExecutionScopeViolation, match="DEPENDENCY_INVALID"):
        await executor.execute_goals(
            context, selection=request, dependency_results=({"answer_view": {}},)
        )
    assert not knowledge.calls and not business.calls


@pytest.mark.anyio
async def test_missing_dependency_is_blocked_and_real_original_result_can_be_bound():
    knowledge = Knowledge()
    context = _context(knowledge, dependent=True, result_binding=True, max_calls=3)
    executor = PlanExecutor(
        (),
        goal_tools=(knowledge,),
        goal_execution_enabled=True,
        goal_selection_enabled=True,
        goal_result_binding_enabled=True,
        clock=lambda: NOW,
    )

    def select(ids, refs=()):
        return GoalSelectionRequestV1.build(
            route=context.route,
            grant=context.grant,
            compilation=context.compilation,
            selected_goal_ids=ids,
            dependency_result_refs=refs,
        )

    blocked = await executor.execute_goals(context, selection=select(("goal:2",)))
    assert (
        blocked.used_calls == 0 and blocked.results[0].status == "blocked" and not knowledge.calls
    )
    first = await executor.execute_goals(context, selection=select(("goal:1",)))
    original = first.results[0]
    ref = GoalResultRefV1.from_result(
        original, expires_at=context.scope_for(original.node_id).expires_at
    )
    second = await executor.execute_goals(
        context,
        selection=select(("goal:2",), (ref,)),
        dependency_results=(original,),
        current_source_versions={"goal:1": {"fake": "release-1"}},
    )
    assert second.results[0].status == "ok"
    assert knowledge.calls == [("goal:1", ()), ("goal:2", ("goal_result:goal:1",))]
    with pytest.raises(ExecutionScopeViolation, match="DEPENDENCY_BINDING_CHANGED"):
        await executor.execute_goals(
            context,
            selection=select(("goal:2",), (ref,)),
            dependency_results=(original,),
            current_source_versions={"goal:1": {"fake": "changed"}},
        )


@pytest.mark.anyio
async def test_parent_budget_is_shared_across_distinct_selections():
    handoff, runtime, knowledge, _, _, selection = mixed_runtime()
    await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=selection
    )
    second = selection.model_copy(update={"gap": "requirement remains"})
    second = GoalSelectionRequestV1.build(
        route=handoff.route,
        grant=handoff.grant,
        compilation=runtime.compile_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000),
        selected_goal_ids=("goal:2",),
        gap=second.gap,
    )
    await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=second
    )
    third = GoalSelectionRequestV1.build(
        route=handoff.route,
        grant=handoff.grant,
        compilation=runtime.compile_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000),
        selected_goal_ids=("goal:2",),
        gap="another unmet requirement",
    )
    result = await runtime.execute_goal_handoff(
        handoff, max_calls=2, max_elapsed_ms=20_000, selection=third
    )
    assert result.selection.outcome == "failed" and len(knowledge.calls) == 2
