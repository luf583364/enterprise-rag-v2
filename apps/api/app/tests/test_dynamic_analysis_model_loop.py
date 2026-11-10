"""Local full composition with a fake HTTP client, not real-model ability A."""

import asyncio
from datetime import date
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.dynamic_analysis_execution_loop import (
    DynamicAnalysisExecutionLoopV1,
)
from app.application.execution.governed_analytics_execution_v2 import (
    prepare_governed_analysis_step_v1,
    require_governed_analysis_step_v1,
)
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.execution.execution_planning_model_sources import ExecutionPlanningModelScope
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.synthetic_planning_producer import (
    BuiltinSyntheticSalesProducer,
    synthetic_planning_artifact_codecs,
)
from app.domain.agent_run.execution_loop import ExecutionStepProposalV1, GovernedQueryCandidateV1
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.llm.dynamic_analysis_step_planner import DynamicAnalysisStepPlannerV1
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.tests.test_dynamic_analysis_execution_loop import _RecordingProducer
from app.tests.test_execution_planning_model_runtime import _runtime
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_network_mode_context import configured as shared_configured
from app.tests.test_network_mode_context import harness as shared_harness
from app.tests.test_governed_query_candidate_v1 import _root
from app.tests.test_synthetic_planning_audit import _capture, _expected, _records

configured = shared_configured
harness = shared_harness


class ResultDrivenFakeClient(FakeClient):
    """Provider substitute driven only by the actual approved prompt JSON."""

    def __init__(self):
        super().__init__({})
        self.inputs = []
        self.prompts = []

    def request_json(self, policy, url, **kwargs):
        prompt = kwargs["payload"]["messages"][0]["content"]
        value = json.loads(prompt.split("\n", 1)[1])["input"]
        self.inputs.append(value)
        self.prompts.append(prompt)
        step = value["step_index"]
        month = 10
        if step == 2:
            amount = Decimal(value["observations"][0]["points"][0]["value_decimal"])
            month = 9 if amount < 100 else 11
        queries = ()
        if step < 3:
            queries = (
                GovernedQueryCandidateV1(
                    candidate_id=f"fake-provider-query:{step}",
                    operation="timeseries",
                    metric_ref=value["metric_ref"],
                    dimension_ref=value["dimension_ref"],
                    period_start=date(2025, month, 1),
                    period_end_exclusive=date(2025, month + 1, 1),
                ),
            )
        proposal = ExecutionStepProposalV1(
            artifact_id=f"fake-provider-proposal:{step}",
            step_index=step,
            action="execute" if queries else "finish",
            queries=queries,
            observation_refs=tuple(item["observation_ref"] for item in value["observations"]),
        )
        self.responses = full_reply(text=proposal.model_dump_json())
        # The inherited client still invokes the real transport-boundary authorization.
        return super().request_json(policy, url, **kwargs)


def _compose(configured, monkeypatch, scenario):
    client = ResultDrivenFakeClient()
    model = _runtime(configured, monkeypatch, observed=False, client=client)
    h = model.synthetic
    catalog, closure, root = _root(monkeypatch)
    assert root == h.root_input
    # Replace the fixture's registry before any query: Scope, Loop and tool share this one resolver.
    h.resolver = RequestScopedArtifactResolver(
        (*governed_analytics_artifact_codecs(), *synthetic_planning_artifact_codecs()),
        clock=h.clock,
    )
    h.artifacts = h.resolver.bind_v3(
        ArtifactAccessContextV3(
            request_ref=h.anchor.request_ref,
            scope_grant_ref=h.anchor.scope_grant_ref,
            runtime_lineage_ref=h.anchor.runtime_lineage_ref,
            stage="execution",
        )
    )
    h.producer = BuiltinSyntheticSalesProducer(
        h.artifacts,
        h.anchor,
        scenario=scenario,
        clock=h.clock,
    )
    model.scope = ExecutionPlanningModelScope(
        producer=h.producer,
        root_input=h.root_input,
        context=model.runtime.context,
        max_call_seconds=30,
        now=h.clock,
    )
    ticks, events = [100000], []
    budget = ExecutionLoopBudgetV1(
        h.anchor,
        cancellation=h.cancellation,
        clock=h.clock,
        monotonic_ms=lambda: ticks[0],
    )
    planner = DynamicAnalysisStepPlannerV1(
        budget=budget,
        prompt_builder=model.scope.build_prompt,
        source_scope=model.scope.model_sources,
        max_output_tokens=512,
    )
    tool = _RecordingProducer(h.producer, ticks, events)
    executor = PlanExecutor([], tools_v2=[tool], clock=h.clock, monotonic_ms=lambda: ticks[0])
    runtime = CurrentOrchestrationRuntime(executor, clock=h.clock)
    observations, prepared = [], []

    def compile_step(proposal):
        step = prepare_governed_analysis_step_v1(
            proposal,
            root_input=h.root_input,
            anchor=h.anchor,
            catalog=catalog,
            closure=closure,
            now=h.clock(),
        )
        prepared.append(step)
        return step

    def observe(result, *, step_index):
        value = h.producer.observe_scheduled_result(result, step_index=step_index)
        observations.append(value)
        return value

    def authorize():
        context = model.runtime.context
        model.timeline.append("context_recheck_begin")
        try:
            configured.network.resolve_context(
                configured.current,
                configured.auth.session_id,
                configured.runtime,
                session_id=context.conversation_session_id,
                request_id=context.request_id,
                trace_id=context.trace_id,
                contract_version="network-policy.v1",
                answer_method=context.answer_method,
                expected_binding_revision=context.network_binding_revision,
            )
        finally:
            model.timeline.append("context_recheck_end")

    loop = DynamicAnalysisExecutionLoopV1(
        anchor=h.anchor,
        artifacts=h.artifacts,
        planner=planner,
        budget=budget,
        runtime=runtime,
        compile_step=compile_step,
        observe=observe,
        authorize=authorize,
        validate_step=lambda step, proposal: require_governed_analysis_step_v1(
            step, proposal, anchor=h.anchor
        ),
        catalog_entry_refs=(h.root_input.query_spec.query_catalog_ref,),
    )
    purposes = []

    def resolve(purpose, evidence):
        purposes.append(purpose)
        assert purpose == "analysis_planning" and evidence is None
        return model.runtime.resolve(purpose, evidence)

    return SimpleNamespace(
        model=model,
        synthetic=h,
        client=client,
        budget=budget,
        tool=tool,
        observations=observations,
        prepared=prepared,
        loop=loop,
        resolve=resolve,
        purposes=purposes,
    )


@pytest.mark.parametrize("scenario,second_month", [("steady", 11), ("drop", 9)])
def test_actual_model_planner_network_audit_and_scheduler_close_one_loop_with_fake_provider(
    configured,
    monkeypatch,
    scenario,
    second_month,
):
    env = _compose(configured, monkeypatch, scenario)
    captured = _capture(configured, monkeypatch)
    original_source_callback = configured.network.source_authorizations
    controller = env.budget.execution
    with published_model_scope(env.resolve):
        outcome = asyncio.run(env.loop.run(cancellation=env.synthetic.cancellation))
    assert outcome.receipt.stop_reason == "completed" and len(outcome.receipt.steps) == 2
    assert env.purposes == ["analysis_planning"] * 3
    assert len(env.client.calls) == outcome.receipt.budget.model_steps_used == 3
    assert len(env.tool.calls) == outcome.receipt.budget.execution.total_calls == 2
    assert env.budget.execution is controller
    # Context admission checks credential availability for both published purposes.
    recheck = ["context_recheck_begin", "secret", "secret", "context_recheck_end"]
    assert (
        env.model.timeline
        == (recheck + ["policy_allowed", "secret", "policy_allowed"] + recheck) * 3
    )
    assert configured.network.source_authorizations is original_source_callback
    assert configured.source_reads == 0
    assert [value.query_spec.period_start.month for value in env.tool.calls] == [10, second_month]
    assert [len(value["observations"]) for value in env.client.inputs] == [0, 1, 2]
    assert all(call[1]["payload"]["max_tokens"] == 512 for call in env.client.calls)

    for index, value in enumerate(env.client.inputs):
        assert [row["observation_ref"] for row in value["observations"]] == [
            row.to_ref().model_dump(mode="json") for row in env.observations[:index]
        ]
        assert (
            "resolved_query" not in value and "request_id" not in value and "actor_id" not in value
        )
        assert (
            env.synthetic.root_input.analysis_directive.resolved_query
            not in env.client.prompts[index]
        )
    assert len(captured) == 6 and all(decision.outcome == "allow" for _, decision in captured)
    for index, (call, _decision) in enumerate(captured):
        count = index // 2
        permit = call.synthetic_planning.input
        assert call.binding.purpose == "analysis_planning" and permit.step_index == count + 1
        assert permit.result_ref_hashes == tuple(
            canonical_sha256(value.result_ref) for value in env.observations[:count]
        )
        assert permit.observation_ref_hashes == tuple(
            canonical_sha256(value.to_ref()) for value in env.observations[:count]
        )
        assert call.input_text.get_secret_value() == env.client.prompts[count]
    rows = _records(configured, env.model.runtime.context.request_id)
    proofs = {(row.operation, row.object_id) for row in rows if row.operation != "egress_decision"}
    assert proofs == set().union(*(_expected(call, decision) for call, decision in captured))
    assert {row.object_id for row in rows if row.operation == "egress_decision"} == {
        call.call_id for call, _decision in captured
    }
    assert all(row.outcome == "egress_allowed" for row in rows)
    assert all(prompt not in str([row.__dict__ for row in rows]) for prompt in env.client.prompts)
