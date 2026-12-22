"""P5d: one scheduler, per-node v3 scope and same-request typed dependencies."""

from datetime import timedelta
from pathlib import Path

import anyio
import pytest
import yaml
from pydantic import ValidationError

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.evidence.evidence_assembler import EvidenceIngressError
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.execution.multi_goal_execution_plan_compiler import (
    MultiGoalExecutionPlanCompiler,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor, _GoalExecutionMode
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    DocumentExcerptsPayload,
)
from app.domain.agent_run.goal_execution_result import (
    GoalResultRefV1,
    GoalToolResponseV1,
    GoalToolResultV1,
)
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.core.config import FeatureFlags
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource
from app.tests.test_multi_goal_clarification import (
    NOW as CLARIFICATION_NOW,
    _followup,
    _service_and_inputs,
)
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service
from app.tests.test_multi_goal_document_authorization import (
    _record_with_documents,
    _registry_for_documents,
)
from app.tests.test_multi_goal_route_plan_v3 import GOAL_IDS, _GOAL_REGISTRY, _proof
from app.tests.test_multi_goal_scope_issuance import _query_context, _resolved
from app.tests._configuration_surface_fixtures import configuration_surface_path


class _FakeGoalTool:
    tool_name = "knowledge_search"
    capability_id = "knowledge_search"
    output_type = "document_excerpts.v1"

    def __init__(
        self,
        *,
        fail_goal: str | None = None,
        deny_goal: str | None = None,
        deny_error_code: str = "FAKE_PERMISSION_DENIED",
    ) -> None:
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.fail_goal = fail_goal
        self.deny_goal = deny_goal
        self.deny_error_code = deny_error_code

    async def execute_goal(self, invocation, dependencies, cancellation):
        del cancellation
        self.calls.append((invocation.goal_id, tuple(dependencies)))
        await anyio.sleep(0)
        if invocation.goal_id == self.fail_goal:
            return GoalToolResponseV1(status="failed", error_code="FAKE_FAILURE")
        if invocation.goal_id == self.deny_goal:
            return GoalToolResponseV1(status="denied", error_code=self.deny_error_code)
        return GoalToolResponseV1(
            status="ok",
            typed_payload=DocumentExcerptsPayload(excerpts=()),
            source_versions={"fake": "release-1"},
        )


class _FakeAnalyticsTool(_FakeGoalTool):
    tool_name = "descriptive_analytics"
    capability_id = "descriptive_analytics"
    output_type = "aggregate_metrics.v1"

    async def execute_goal(self, invocation, dependencies, cancellation):
        del cancellation
        self.calls.append((invocation.goal_id, tuple(dependencies)))
        await anyio.sleep(0)
        if invocation.goal_id == self.fail_goal:
            return GoalToolResponseV1(status="failed", error_code="FAKE_FAILURE")
        if invocation.goal_id == self.deny_goal:
            return GoalToolResponseV1(status="denied", error_code=self.deny_error_code)
        return GoalToolResponseV1(
            status="ok",
            typed_payload=AggregateMetricsPayload(metrics=(), row_count=0),
            source_versions={"fake": "release-1"},
        )


def _compiler(*, now, tool, result_binding_enabled=False):
    return MultiGoalExecutionPlanCompiler(
        resolver=GoalExecutionResolver(
            RoutePlanValidator(_GOAL_REGISTRY),
            clock=lambda: now,
        ),
        validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        goal_tools=(tool,),
        result_binding_enabled=result_binding_enabled,
    )


def _independent_context(*, max_elapsed_ms: int = 20_000):
    route, grant, envelope, packet, resolved, decision = _proof()
    tool = _FakeGoalTool()
    compilation = _compiler(now=NOW, tool=tool).compile(
        route=route,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=decision,
        max_calls=2,
        max_elapsed_ms=max_elapsed_ms,
    )
    return GoalToolExecutionContext(compilation, route, grant), tool


def _dependent_context(tmp_path, tool=None):
    clarification, _, _, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path, dependent=True
    )
    previous = opened.pending.state
    envelope, packet = _followup(envelope, packet)
    first = resolved.goal_resolutions[0].model_copy(
        update={
            "missing_requirements": (),
            "resolved_slot_refs": ("slot:time_scope:2020",),
        }
    )
    updated = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    transition = clarification.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=updated,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=CLARIFICATION_NOW + timedelta(seconds=1),
    )
    route = _route_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=updated,
        grant=transition.grant,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        goal_registry=_GOAL_REGISTRY,
        pending=transition.pending,
        previous_pending_state=previous,
        transition=transition,
    )
    validate_dependency_types = tool is not None
    if tool is None:
        tool = _FakeAnalyticsTool()
    compilation = _compiler(
        now=CLARIFICATION_NOW + timedelta(seconds=2),
        tool=tool,
        result_binding_enabled=validate_dependency_types,
    ).compile(
        route=route,
        grant=transition.grant,
        envelope=envelope,
        packet=packet,
        resolved=updated,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        previous_pending_state=previous,
        transition=transition,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    return GoalToolExecutionContext(compilation, route, transition.grant), tool


def _ten_goal_context(count=10):
    document_ids = tuple(f"doc-{index:02d}" for index in range(count))
    candidate, envelope, packet = _query_context(
        tuple(
            (f"总结《制度{index:02d}.pdf》", "knowledge.question_answer") for index in range(count)
        )
    )
    last = candidate.goal_candidates[-1].model_copy(
        update={"depends_on_candidate_ids": (f"g{count - 1}",)}
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (*candidate.goal_candidates[:-1], last),
        }
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped",
                knowledge_base_ids=("kb-a",),
                document_ids=document_ids,
            ),
        }
    )
    registry_payload = _registry_for_documents(include_second=False).model_dump(mode="json")
    registry_payload["sources"][0]["document_ids"] = document_ids
    registry = AgentRunRegistry.model_validate(registry_payload)
    source = FakeSnapshotSource(
        (
            _record_with_documents(
                "kb-a",
                tuple(
                    (document_id, f"制度{index:02d}.pdf", True)
                    for index, document_id in enumerate(document_ids)
                ),
            ),
        )
    )
    goal_ids = {f"g{index + 1}": f"goal:{index + 1}" for index in range(count)}
    resolved = _resolved(candidate, (None,) * count)
    decision = AuthorizedScopeService(registry).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:ten",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            source,
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    route = _route_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=decision.grant,
        goal_ids=goal_ids,
        goal_registry=_GOAL_REGISTRY,
        document_decision=decision,
    )
    tool = _FakeGoalTool()
    compilation = _compiler(now=NOW, tool=tool).compile(
        route=route,
        grant=decision.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=goal_ids,
        document_decision=decision,
        max_calls=count,
        max_elapsed_ms=20_000,
    )
    return GoalToolExecutionContext(compilation, route, decision.grant), tool


@pytest.mark.anyio
async def test_independent_goals_share_one_scheduler_and_budget() -> None:
    context, tool = _independent_context()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    assert [item.status for item in batch.results] == ["ok", "ok"]
    assert {item.goal_id for item in batch.results} == {"goal:1", "goal:2"}
    assert batch.used_calls == 2
    assert batch.max_calls == 2
    assert batch.max_parallel_nodes == 2
    assert len(tool.calls) == 2


@pytest.mark.anyio
async def test_ten_goals_preserve_instances_one_budget_and_dependent_edge() -> None:
    context, tool = _ten_goal_context()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    assert len(batch.results) == len(tool.calls) == 10
    assert len({item.goal_id for item in batch.results}) == 10
    assert batch.used_calls == batch.max_calls == 10
    assert batch.max_parallel_nodes == 9
    assert tool.calls[-1] == ("goal:10", ("goal_result:goal:9",))
    assert [item.goal_grant.document_ids for item in context.compilation.node_scopes] == [
        (document_id,) for document_id in tuple(f"doc-{index:02d}" for index in range(10))
    ]
    statuses = build_goal_evidence_status_batch(
        context.route,
        context.compilation,
        batch,
        context.grant,
        assessed_at=NOW + timedelta(seconds=1),
    )
    assert statuses.outcome == "not_ready"
    assert [item.ordinal for item in statuses.entries] == list(range(1, 11))
    assert len({item.goal_id for item in statuses.entries}) == 10
    assert all(item.outcome == "unsupported" and not item.citation_ids for item in statuses.entries)


@pytest.mark.anyio
async def test_dependent_goal_receives_only_typed_same_request_predecessor(tmp_path) -> None:
    context, tool = _dependent_context(tmp_path)
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)
    assert [item.status for item in batch.results] == ["ok", "ok"]
    assert tool.calls == [("goal-1", ()), ("goal-2", ("goal_result:goal-1",))]
    assert batch.max_parallel_nodes == 1


@pytest.mark.anyio
async def test_independent_permission_denial_keeps_sibling_result(tmp_path) -> None:
    del tmp_path
    context, tool = _independent_context()
    tool.deny_goal = GOAL_IDS["g1"]

    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)

    assert [item.status for item in batch.results] == ["denied", "ok"]
    assert batch.disposition == "partial"
    assert {goal_id for goal_id, _ in tool.calls} == set(GOAL_IDS.values())

    statuses = build_goal_evidence_status_batch(
        context.route,
        context.compilation,
        batch,
        context.grant,
        assessed_at=NOW + timedelta(seconds=1),
    )
    assert [item.outcome for item in statuses.entries] == ["failed", "unsupported"]
    assert statuses.entries[0].reason_code == "FAKE_PERMISSION_DENIED"


@pytest.mark.anyio
async def test_global_permission_denial_remains_fail_closed() -> None:
    context, tool = _independent_context()
    tool.deny_goal = GOAL_IDS["g1"]
    tool.deny_error_code = "SCOPE_GRANT_REVALIDATION_REQUIRED"

    with pytest.raises(ExecutionScopeViolation, match="SCOPE_GRANT_REVALIDATION_REQUIRED"):
        await PlanExecutor(
            tools=(),
            goal_tools=(tool,),
            goal_execution_enabled=True,
            clock=lambda: NOW,
        ).execute_goals(context)


@pytest.mark.anyio
async def test_denied_predecessor_blocks_downstream_without_tool_call(tmp_path) -> None:
    context, tool = _dependent_context(tmp_path)
    tool.deny_goal = "goal-1"

    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)

    assert [item.status for item in batch.results] == ["denied", "blocked"]
    assert batch.results[0].error_code == "FAKE_PERMISSION_DENIED"
    assert batch.results[1].error_code == "DEPENDENCY_UNAVAILABLE"
    assert tool.calls == [("goal-1", ())]
    assert batch.used_calls == 1

    with pytest.raises(EvidenceIngressError, match="GOAL_STATUS_PERMISSION_DENIED"):
        build_goal_evidence_status_batch(
            context.route,
            context.compilation,
            batch,
            context.grant,
            assessed_at=CLARIFICATION_NOW + timedelta(seconds=3),
        )


@pytest.mark.anyio
@pytest.mark.parametrize("versioned", [True, False])
async def test_empty_predecessor_has_no_inputs_and_does_not_dispatch_consumer(tmp_path, versioned):
    context, _ = _dependent_context(tmp_path)

    class EmptySelection(_FakeAnalyticsTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append(invocation.goal_id)
            assert not dependencies
            return GoalToolResponseV1(
                status="empty", source_versions={"fake": "release-1"} if versioned else {}
            )

    tool = EmptySelection()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)
    assert tool.calls == ["goal-1"]
    assert [item.status for item in batch.results] == ["empty", "blocked"]
    assert batch.results[1].error_code == (
        "DEPENDENCY_INPUT_EMPTY" if versioned else "DEPENDENCY_RESULT_INVALID"
    )
    assert batch.used_calls == 1
    evidence = build_goal_evidence_status_batch(
        context.route,
        context.compilation,
        batch,
        context.grant,
        assessed_at=CLARIFICATION_NOW + timedelta(seconds=3),
    )
    assert evidence.entries[1].reason_code == (
        "GOAL_DEPENDENCY_INPUT_EMPTY" if versioned else "GOAL_DEPENDENCY_BLOCKED"
    )


@pytest.mark.anyio
async def test_failed_predecessor_blocks_downstream_without_tool_call(tmp_path) -> None:
    context, _ = _dependent_context(tmp_path)
    tool = _FakeAnalyticsTool(fail_goal="goal-1")
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)
    assert [item.status for item in batch.results] == ["failed", "blocked"]
    assert batch.results[1].error_code == "DEPENDENCY_UNAVAILABLE"
    assert tool.calls == [("goal-1", ())]
    assert batch.used_calls == 1
    statuses = build_goal_evidence_status_batch(
        context.route,
        context.compilation,
        batch,
        context.grant,
        assessed_at=CLARIFICATION_NOW + timedelta(seconds=3),
    )
    assert [item.outcome for item in statuses.entries] == ["failed", "blocked"]
    assert all(not item.evidence_ids for item in statuses.entries)


@pytest.mark.anyio
async def test_pre_cancelled_request_invokes_no_tool() -> None:
    context, tool = _independent_context()
    cancellation = ExecutionCancellation()
    cancellation.cancel("USER_CANCELLED")
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(
        context,
        cancellation=cancellation,
    )
    assert all(item.status == "cancelled" for item in batch.results)
    assert not tool.calls


@pytest.mark.anyio
async def test_default_off_refuses_new_mode_and_keeps_tool_idle() -> None:
    context, tool = _independent_context()
    with pytest.raises(ExecutionScopeViolation, match="MULTI_GOAL_EXECUTION_DISABLED"):
        await PlanExecutor(tools=(), goal_tools=(tool,), clock=lambda: NOW).execute_goals(
            context,
        )
    assert not tool.calls


def test_execution_flag_has_safe_mirrors_and_requires_route_prerequisites() -> None:
    assert FeatureFlags(_env_file=None).multi_goal_execution_v1 is False
    root = Path(__file__).resolve().parents[4]
    for name, expected in ((".env", "true"), (".env.example", "false")):
        lines = (configuration_surface_path(root, name)).read_text(encoding="utf-8").splitlines()
        index = lines.index(f"FF_V2_MULTI_GOAL_EXECUTION_V1={expected}")
        assert lines[index - 1].startswith("#") and "关闭" in lines[index - 1]
    for name, expected in (("application.local.yaml", True), ("application.example.yaml", False)):
        mirror = yaml.safe_load(
            (configuration_surface_path(root, str(Path("apps/api/config") / name))).read_text(
                encoding="utf-8"
            )
        )
        assert mirror["feature_flags"]["multi_goal_execution_v1"] is expected
    with pytest.raises(ValueError, match="FF_V2_MULTI_GOAL_EXECUTION_V1 requires"):
        FeatureFlags(_env_file=None, multi_goal_execution_v1=True)
    flags = FeatureFlags(
        _env_file=None,
        multi_goal_execution_v1=True,
        multi_goal_route_entry_v1=True,
        goal_execution_resolution_v1=True,
        query_envelope_v1=True,
        goal_routing_v1=True,
        authorized_scope_grant=True,
        route_plan_v1=True,
        pending_route_state=True,
        knowledge_base_snapshot_pinning=True,
    )
    assert flags.multi_goal_execution_v1 is True


@pytest.mark.anyio
async def test_request_elapsed_budget_times_out_slow_tools() -> None:
    context, _ = _independent_context(max_elapsed_ms=100)

    class _SlowTool(_FakeGoalTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append((invocation.goal_id, tuple(dependencies)))
            await anyio.sleep(0.2)
            return GoalToolResponseV1(
                status="ok",
                typed_payload=DocumentExcerptsPayload(excerpts=()),
            )

    tool = _SlowTool()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    assert all(item.status in {"timeout", "cancelled"} for item in batch.results)
    assert batch.disposition == "failed"
    assert batch.elapsed_ms <= 100


@pytest.mark.anyio
async def test_elapsed_budget_exhaustion_is_not_permission_denial() -> None:
    context, _ = _independent_context(max_elapsed_ms=100)
    now_ms = [0]

    class _BudgetClockTool(_FakeGoalTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            self.calls.append((invocation.goal_id, tuple(dependencies)))
            now_ms[0] = 100
            return GoalToolResponseV1(status="empty")

    tool = _BudgetClockTool()
    token = ExecutionCancellation()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
        monotonic_ms=lambda: now_ms[0],
    ).execute_goals(context, cancellation=token)
    assert batch.used_calls == len(tool.calls) == 1
    assert all(item.status == "failed" for item in batch.results)
    assert all("ELAPSED_BUDGET_EXHAUSTED" == item.error_code for item in batch.results)
    assert not token.is_cancelled


@pytest.mark.anyio
async def test_provider_timeout_does_not_cancel_independent_goals() -> None:
    context, _ = _ten_goal_context()

    class _ProviderTimeout(_FakeGoalTool):
        async def execute_goal(self, invocation, dependencies, cancellation):
            if invocation.goal_id == "goal:9":
                self.calls.append((invocation.goal_id, tuple(dependencies)))
                raise TimeoutError("private provider address must not escape")
            await anyio.sleep(0.01)
            return await super().execute_goal(invocation, dependencies, cancellation)

    tool, token = _ProviderTimeout(), ExecutionCancellation()
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context, cancellation=token)
    assert [item.status for item in batch.results] == ["ok"] * 8 + ["timeout", "blocked"]
    assert batch.results[8].error_code == "TOOL_TIMEOUT"
    assert len(tool.calls) == batch.used_calls == 9
    assert not token.is_cancelled


def test_runtime_rejects_cross_request_and_expired_node_scope() -> None:
    context, tool = _independent_context()
    node = context.compilation.plan.nodes[0]
    with pytest.raises(ExecutionScopeViolation, match="SCOPE_GRANT_EXPIRED"):
        context.assert_node_authorized(node, at=context.grant.expires_at)
    forged = context.grant.model_copy(update={"request_id": "other-request"})
    with pytest.raises(ExecutionScopeViolation, match="GOAL_EXECUTION_CONTRACT_INVALID"):
        GoalToolExecutionContext(context.compilation, context.route, forged)
    assert tool.calls == []


@pytest.mark.anyio
async def test_result_reference_rejects_cross_request_even_with_recomputed_hash(tmp_path) -> None:
    context, tool = _dependent_context(tmp_path)
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    ).execute_goals(context)
    source = batch.results[0]
    ref = GoalResultRefV1.from_result(
        source,
        expires_at=context.compilation.node_scopes[0].expires_at,
    )
    assert ref.request_id == context.request_id
    bad_fields = source.model_dump(exclude={"content_hash"})
    bad_fields["request_id"] = "other-request"
    forged = GoalToolResultV1.build(**bad_fields)
    mode = _GoalExecutionMode(
        tools={tool.tool_name: tool},
        context=context,
        clock=lambda: CLARIFICATION_NOW + timedelta(seconds=2),
    )
    mode.prepare_ready({source.node_id: forged})
    assert mode.availability_error(context.compilation.plan.nodes[1]) == (
        "DEPENDENCY_RESULT_INVALID"
    )
    payload = ref.model_dump(mode="json")
    payload["release_id"] = "other-release"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GoalResultRefV1.model_validate(payload)
