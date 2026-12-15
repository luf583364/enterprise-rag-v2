"""Production execution ports consume typed predecessors and bounded recovery controls."""

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.goal_knowledge_search_tool import (
    GoalKnowledgeSearchTool,
    GoalKnowledgeCatalogTool,
)
from app.application.execution.multi_goal_execution_context import BoundGoalDependency
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.agent_run.goal_execution_result import GoalResultRefV1, GoalToolResultV1
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.retrieval.errors import RetrievalOperationalError
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_goal_execution_feedback import _KnowledgeTool, _context
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests import test_multi_goal_runtime_handoff as fixtures
from app.tests import test_multi_goal_route_entry_v1 as route_fixtures


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [False, True])
async def test_recovery_changes_only_the_method_inside_the_original_call_budget(enabled):
    tool = _KnowledgeTool(error=RetrievalOperationalError("RETRIEVAL_TIMEOUT"))
    tool.supports_serial_recovery = True
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        goal_adaptive_recovery_enabled=enabled,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    assert batch.used_calls == 3
    repeated = next(goal for goal, count in tool.attempts.items() if count == 2)
    first, second = [call for call in tool.calls if call.goal_id == repeated]
    assert first.retrieval_mode == "default"
    assert second.retrieval_mode == ("serial_resources" if enabled else "default")
    assert replace(second, retrieval_mode="default") == first


@pytest.mark.parametrize(
    "accepted,expected",
    [
        (("document_excerpts.v1",), "scheduled"),
        (("document_catalog.v1",), "unavailable"),
        ((), "unavailable"),
        (["document_excerpts.v1"], "unavailable"),
    ],
)
def test_compiler_checks_actual_predecessor_payload_type(accepted, expected):
    tool = _KnowledgeTool()
    tool.supports_goal_dependencies = True
    tool.dependency_input_types = accepted
    context = _context(tool, dependent=True, result_binding=True)
    assert context.compilation.decisions[1].disposition == expected


@pytest.mark.anyio
async def test_bound_tool_cannot_swap_the_published_input_contract():
    from app.application.execution.execution_control_context import ExecutionScopeViolation

    published, bound = _KnowledgeTool(), _KnowledgeTool()
    published.dependency_input_types = ("document_catalog.v1",)
    bound.dependency_input_types = ("document_excerpts.v1",)
    with pytest.raises(ExecutionScopeViolation, match="GOAL_TOOL_PUBLICATION_MISMATCH"):
        await PlanExecutor(
            (),
            goal_tools=(published,),
            goal_execution_enabled=True,
            goal_feedback_enabled=True,
            goal_result_binding_enabled=True,
            clock=lambda: NOW,
        ).execute_goals(_context(published), bound_tools=(bound,))
    assert bound.calls == []


@pytest.mark.anyio
async def test_bound_dependency_rejects_payload_substitution():
    tool = _KnowledgeTool()
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(_context(tool))
    result = batch.results[0]
    ref = GoalResultRefV1.from_result(result, expires_at=_context(tool).grant.expires_at)
    original = result.typed_payload
    replacement = original.model_copy(
        update={
            "excerpts": (original.excerpts[0].model_copy(update={"text": "substituted result"}),)
        }
    )
    with pytest.raises(ValueError, match="DEPENDENCY_PAYLOAD_MISMATCH"):
        BoundGoalDependency(ref, replacement)
    assert BoundGoalDependency(ref, original).typed_payload == original


@pytest.mark.anyio
@pytest.mark.parametrize(
    "field,value",
    [
        ("request_id", "another-request"),
        ("trace_id", "another-trace"),
        ("capability_id", "another-capability"),
        ("tool_name", "another-tool"),
        ("actor_id", "another-actor"),
        ("release_id", "another-release"),
    ],
)
async def test_dependency_revalidates_lineage_even_if_the_result_hash_was_recomputed(field, value):
    from app.application.execution.plan_executor import _GoalExecutionMode

    tool = _KnowledgeTool()
    tool.supports_goal_dependencies = True
    tool.dependency_input_types = ("document_excerpts.v1",)
    context = _context(tool, dependent=True, result_binding=True)
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        goal_result_binding_enabled=True,
        clock=lambda: NOW,
    ).execute_goals(context)
    original = batch.results[0]
    forged = GoalToolResultV1.build(
        **{
            **original.model_dump(exclude={"content_hash"}),
            field: value,
        }
    )
    mode = _GoalExecutionMode(
        {tool.tool_name: tool},
        context,
        lambda: NOW,
        result_binding_enabled=True,
    )
    mode.prepare_ready({original.node_id: forged})
    assert mode.availability_error(context.compilation.plan.nodes[1]) == "DEPENDENCY_RESULT_INVALID"


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["empty", "read_failure", "cancelled", "budget", "deadline"])
async def test_adaptive_recovery_keeps_original_stop_conditions(case):
    from app.domain.agent_run.budget import ExecutionCancellation

    ticks = [0]
    cancellation = ExecutionCancellation()

    class Tool(_KnowledgeTool):
        supports_serial_recovery = True

        async def execute_goal(self, invocation, dependencies, token):
            if case == "cancelled":
                token.cancel("EXECUTION_CANCELLED")
            if case == "deadline":
                ticks[0] = 20_001
            return await super().execute_goal(invocation, dependencies, token)

    tool = Tool(
        empty=case == "empty",
        error=None
        if case == "empty"
        else RetrievalOperationalError(
            "RETRIEVAL_READ_FAILURE" if case == "read_failure" else "RETRIEVAL_TIMEOUT"
        ),
        persistent=True,
    )
    batch = await PlanExecutor(
        (),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        goal_adaptive_recovery_enabled=True,
        clock=lambda: NOW,
        monotonic_ms=lambda: ticks[0],
    ).execute_goals(
        _context(tool, max_calls=2 if case == "budget" else 3), cancellation=cancellation
    )
    assert all(call.retrieval_mode == "default" for call in tool.calls)
    assert batch.used_calls == len(tool.calls) <= 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "selection", [{}, {"not-authorized-kb": "doc"}, {"kb-default": "wrong-doc"}]
)
async def test_invalid_document_selection_stops_before_embedding_or_backend_read(selection):
    from app.application.execution.execution_control_context import ExecutionScopeViolation
    from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1
    from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _request_level
    from app.tests.test_fixed_e0_primary_contract import NOW as fixed_now
    from app.tests.test_knowledge_skill_selected_scope import _Membership

    _, _, context = _request_level()
    scope = context.knowledge_scope
    scope = KnowledgeSkillScopeV1.model_validate(
        scope.model_copy(
            update={
                "sources": tuple(
                    source.model_copy(update={"document_ids": ("selected-doc",)})
                    for source in scope.sources
                )
            }
        ).model_dump()
    )
    retrieval = _MultiRetrieval()
    tool = KnowledgeSearchTool(
        retrieval, membership_verifier=_Membership(), clock=lambda: fixed_now
    )
    with pytest.raises(ExecutionScopeViolation, match="GOAL_DOCUMENT_SELECTION_INVALID"):
        await tool.retrieve_scoped(
            scope=scope,
            query="leave policy",
            period_start=None,
            period_end=None,
            trace_id="trace",
            release_id="release",
            document_selection=selection,
        )
    assert retrieval.prepare_calls == 0 and retrieval.calls == []


@pytest.mark.anyio
async def test_serial_resources_actually_runs_one_backend_at_a_time():
    import threading
    import time
    from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _request_level
    from app.tests.test_fixed_e0_primary_contract import NOW as fixed_now
    from app.tests.test_knowledge_skill_selected_scope import _Membership

    class Retrieval(_MultiRetrieval):
        active = peak = 0
        lock = threading.Lock()

        def retrieve(self, query, kb, **kwargs):
            with self.lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
            try:
                time.sleep(0.02)
                return super().retrieve(query, kb, **kwargs)
            finally:
                with self.lock:
                    self.active -= 1

    _, _, context = _request_level()
    retrieval = Retrieval()
    tool = KnowledgeSearchTool(
        retrieval, membership_verifier=_Membership(), clock=lambda: fixed_now
    )
    pack = await tool.retrieve_scoped(
        scope=context.knowledge_scope,
        query="leave policy",
        period_start=None,
        period_end=None,
        trace_id="trace-test",
        release_id="release-test",
        serial_resources=True,
    )
    assert retrieval.peak == 1 and len(retrieval.calls) == 2
    assert {item.kb_id for item in pack.items} == {"kb-default", "kb-hr"}
    assert retrieval.prepare_calls == 1 and retrieval.checks


@pytest.mark.anyio
@pytest.mark.parametrize("before_start", [False, True])
async def test_serial_cancellation_prevents_the_next_backend_read(before_start):
    from app.domain.agent_run.budget import ExecutionCancellation
    from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _request_level
    from app.tests.test_fixed_e0_primary_contract import NOW as fixed_now
    from app.tests.test_knowledge_skill_selected_scope import _Membership

    token = ExecutionCancellation()

    class Retrieval(_MultiRetrieval):
        def retrieve_raw(self, query, kb, **kwargs):
            result = super().retrieve_raw(query, kb, **kwargs)
            token.cancel()
            return result

    if before_start:
        token.cancel()
    _, _, context = _request_level("global")
    retrieval = Retrieval(strategy="global")
    tool = KnowledgeSearchTool(
        retrieval, membership_verifier=_Membership(), clock=lambda: fixed_now
    )
    with pytest.raises(RuntimeError, match="EXECUTION_CANCELLED"):
        await tool.retrieve_scoped(
            scope=context.knowledge_scope,
            query="leave policy",
            period_start=None,
            period_end=None,
            trace_id="trace",
            release_id="release",
            serial_resources=True,
            cancellation=token,
        )
    assert len(retrieval.calls) == (0 if before_start else 1)
    assert retrieval.finalize_calls == []


@pytest.mark.anyio
@pytest.mark.parametrize("serial_resources", [False, True])
@pytest.mark.parametrize("cancel_on_access_check", [1, 2, 3])
async def test_cancellation_during_access_check_stops_next_work(
    serial_resources, cancel_on_access_check
):
    from app.domain.agent_run.budget import ExecutionCancellation
    from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _request_level
    from app.tests.test_fixed_e0_primary_contract import NOW as fixed_now
    from app.tests.test_knowledge_skill_selected_scope import _Membership

    cancellation = ExecutionCancellation()

    class Retrieval(_MultiRetrieval):
        def revalidate_snapshot_access(self, **kwargs):
            super().revalidate_snapshot_access(**kwargs)
            if len(self.checks) == cancel_on_access_check:
                cancellation.cancel()

    _, _, context = _request_level("global")
    retrieval = Retrieval(strategy="global")
    tool = KnowledgeSearchTool(
        retrieval, membership_verifier=_Membership(), clock=lambda: fixed_now
    )
    with pytest.raises(RuntimeError, match="EXECUTION_CANCELLED"):
        await tool.retrieve_scoped(
            scope=context.knowledge_scope,
            query="leave policy",
            period_start=None,
            period_end=None,
            trace_id="trace",
            release_id="release",
            serial_resources=serial_resources,
            cancellation=cancellation,
        )
    assert retrieval.prepare_calls == (0 if cancel_on_access_check == 1 else 1)
    assert len(retrieval.finalize_calls) == (1 if cancel_on_access_check == 3 else 0)
    assert len(retrieval.calls) == (0 if cancel_on_access_check == 1 else 2)


def test_adaptive_recovery_passes_real_adapter_evidence_analysis_and_delivery(
    tmp_path, monkeypatch
):
    from app.tests.test_goal_feedback_knowledge_runtime import _setup, _chat, _Completion
    from app.tests.test_route_plan_cutover import _answer_text
    from app.schemas.events import CitationsEvent

    methods = []
    original = KnowledgeSearchTool.retrieve_scoped

    async def tracked(self, **kwargs):
        methods.append(kwargs.get("serial_resources", False))
        return await original(self, **kwargs)

    monkeypatch.setattr(KnowledgeSearchTool, "retrieve_scoped", tracked)
    text = "样本资料描述了企业的材料业务。"
    handoff, runtime, retrieval = _setup(
        tmp_path,
        monkeypatch,
        "介绍样本企业",
        text,
        transient=True,
        adaptive=True,
    )
    completion = _Completion(text)
    events = _chat(handoff, runtime, completion)
    assert methods == [False, True]
    assert retrieval.attempts == 2 and text in _answer_text(events)
    assert any(event.items for event in events if isinstance(event, CitationsEvent))
    assert completion.operations


def _chain(tmp_path, monkeypatch, *, enabled=True, damage=None, independent=False, broad=False):
    registry = fixtures._GOAL_REGISTRY.model_copy(
        update={
            "goals": tuple(
                goal.model_copy(
                    update={
                        "allowed_evidence_kinds": ("governed_document",),
                        "required_evidence_kinds": ("governed_document",),
                    }
                )
                if goal.goal_type == "knowledge.question_answer"
                else goal
                for goal in fixtures._GOAL_REGISTRY.goals
            )
        }
    )
    monkeypatch.setattr(fixtures, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(route_fixtures, "_GOAL_REGISTRY", registry)

    def case():
        pairs = [
            (
                "列出资料目录" if broad else "列出《差旅制度.pdf》的文档",
                "knowledge.question_answer",
            ),
            (
                "检索这些资料的报销条款" if broad else "检索《差旅制度.pdf》的报销条款",
                "knowledge.question_answer",
            ),
        ]
        if independent:
            pairs.append(("解释《差旅制度.pdf》的住宿条款", "knowledge.question_answer"))
        candidate, envelope, packet = _query_context(tuple(pairs))
        goals = list(candidate.goal_candidates)
        goals[1] = goals[1].model_copy(update={"depends_on_candidate_ids": ("g1",)})
        candidate = candidate.model_copy(update={"goal_candidates": tuple(goals)})
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("kb-a",),
                    document_ids=() if broad else ("doc-a",),
                )
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr(route_fixtures, "_case", case)
    original_source = route_fixtures._source

    def source(**kwargs):
        result = original_source(**kwargs)
        result.records = tuple(
            record for record in result.records if record.knowledge_base.kb_id == "kb-a"
        )
        return result

    monkeypatch.setattr(route_fixtures, "_source", source)
    handoff, original_runtime, retrieval, base = fixtures._handoff_runtime(
        tmp_path, catalog_first=True
    )
    search = GoalKnowledgeSearchTool(
        base._tool,
        snapshots=base._snapshots,
        registry=base._registry,
        clock=base._clock,
        adaptive_recovery_enabled=True,
        result_binding_enabled=enabled,
    )
    catalog = original_runtime._executor.published_goal_tools[1]
    if damage:

        class DamagedCatalog(GoalKnowledgeCatalogTool):
            async def execute_goal(self, invocation, dependencies, cancellation):
                result = await super().execute_goal(invocation, dependencies, cancellation)
                if damage in {"failed", "empty"}:
                    return GoalToolResponseV1(
                        status=damage,
                        error_code="CATALOG_TEST_FAILED" if damage == "failed" else None,
                    )
                if damage == "source_versions":
                    return result.model_copy(update={"source_versions": {"kb:kb-a": "b" * 64}})
                item = result.typed_payload.items[0]
                identity = item.identity.model_copy(update={damage: "forged-identity"})
                payload = result.typed_payload.model_copy(
                    update={"items": (item.model_copy(update={"identity": identity}),)}
                )
                return result.model_copy(update={"typed_payload": payload})

        catalog = DamagedCatalog(
            catalog._tool,
            snapshots=catalog._snapshots,
            registry=catalog._registry,
            clock=catalog._clock,
            topic_review_reader=catalog._topic_review_reader,
        )
    executor = PlanExecutor(
        (),
        goal_tools=(search, catalog),
        goal_execution_enabled=True,
        goal_feedback_enabled=True,
        goal_adaptive_recovery_enabled=True,
        goal_result_binding_enabled=enabled,
        clock=base._clock,
    )
    runtime = CurrentOrchestrationRuntime(
        executor,
        clock=base._clock,
        knowledge_undated_content_v1=True,
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(fixtures._GOAL_REGISTRY), clock=base._clock
        ),
        goal_validator=MultiGoalRoutePlanValidator(fixtures._GOAL_REGISTRY),
    )
    return handoff, runtime, retrieval


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [False, True])
async def test_catalog_field_is_consumed_by_real_scoped_retrieval(tmp_path, monkeypatch, enabled):
    handoff, runtime, retrieval = _chain(tmp_path, monkeypatch, enabled=enabled)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=3, max_elapsed_ms=20_000)
    assert outcome.compilation.decisions[1].disposition == (
        "scheduled" if enabled else "unavailable"
    )
    if enabled:
        assert [result.status for result in outcome.batch.results] == ["ok", "ok"]
        assert retrieval.calls[0][1]["metadata_filter"] == {"file_id": "doc-a"}
        assert outcome.batch.used_calls == 2
        assert outcome.admission_context is not None
        assert outcome.batch.results[1].typed_payload.excerpts[0].file_id == "doc-a"
    else:
        assert retrieval.calls == []


@pytest.mark.anyio
async def test_multiple_documents_are_not_silently_truncated_to_one(tmp_path, monkeypatch):
    from app.tests.test_multi_goal_document_identity import _record_with_documents
    from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource

    original_registry = fixtures._registry_for_documents

    def registry():
        value = original_registry()
        return type(value).model_validate(
            value.model_copy(
                update={
                    "sources": [
                        source.model_copy(update={"document_ids": frozenset()})
                        for source in value.sources
                    ]
                }
            ).model_dump()
        )

    monkeypatch.setattr(fixtures, "_registry_for_documents", registry)
    monkeypatch.setattr(route_fixtures, "_registry_for_documents", registry)
    monkeypatch.setattr(
        route_fixtures,
        "_source",
        lambda **kwargs: FakeSnapshotSource(
            (
                _record_with_documents(
                    "kb-a", (("doc-a", "差旅制度.pdf", True), ("doc-a2", "报销说明.pdf", True))
                ),
            )
        ),
    )
    handoff, runtime, retrieval = _chain(tmp_path, monkeypatch, broad=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=3, max_elapsed_ms=20_000)
    assert outcome.batch.results[1].status == "blocked"
    assert outcome.batch.results[1].error_code == "DEPENDENCY_DOCUMENT_CARDINALITY_UNSUPPORTED"
    assert retrieval.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "damage", ["revision_id", "document_id", "source_versions", "empty", "failed"]
)
async def test_bad_upstream_blocks_its_consumer_but_preserves_an_independent_goal(
    tmp_path, monkeypatch, damage
):
    handoff, runtime, retrieval = _chain(tmp_path, monkeypatch, damage=damage, independent=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=4, max_elapsed_ms=20_000)
    assert [result.status for result in outcome.batch.results][1:] == ["blocked", "ok"]
    assert len(retrieval.calls) == 1
    assert outcome.batch.disposition == "partial"


@pytest.mark.parametrize("name", ["goal_execution_adaptive_recovery_v1", "goal_result_binding_v1"])
def test_new_execution_flags_default_off_and_have_complete_rollout_surfaces(monkeypatch, name):
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import configuration_surface_path

    env_name = "FF_V2_" + name.upper()
    monkeypatch.delenv(env_name, raising=False)
    assert getattr(FeatureFlags(_env_file=None), name) is False
    with pytest.raises(ValueError, match="requires"):
        FeatureFlags(_env_file=None, **{name: True})
    root = Path(__file__).resolve().parents[4]
    for filename, enabled in ((".env", True), (".env.example", False)):
        lines = configuration_surface_path(root, filename).read_text(encoding="utf-8").splitlines()
        index = lines.index(env_name + "=" + str(enabled).lower())
        assert "关闭" in lines[index - 1] and "授权" in lines[index - 1]
    for filename, enabled in (
        ("application.local.yaml", True),
        ("application.example.yaml", False),
    ):
        flags = yaml.safe_load(
            configuration_surface_path(root, "apps/api/config/" + filename).read_text(
                encoding="utf-8"
            )
        )["feature_flags"]
        assert flags[name] is enabled
