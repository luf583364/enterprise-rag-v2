from datetime import timedelta

from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import AggregateMetric, AggregateMetricsPayload
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceTraceRecorder,
)
from app.tests._evidence_ingress_fixtures import NOW, batch, refs, result


def _metric(node_id: str, call_id: str, requirement_id: str):
    return result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id=requirement_id, value=1),),
            row_count=1,
        ),
        tool_call_id=call_id,
        node_id=node_id,
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="snapshot-1",
        requirement_id=requirement_id,
        evidence_kind="metric_observation",
    )


def test_graph_preserves_multi_parent_dag_and_calculates_real_critical_path() -> None:
    request, _, _, runtime = refs()
    roots = [
        ExecutionNode(
            node_id="root-a",
            tool_name="descriptive_analytics",
            requirement_ids=["a"],
        ),
        ExecutionNode(
            node_id="root-b",
            tool_name="descriptive_analytics",
            requirement_ids=["b"],
        ),
    ]
    join = ExecutionNode(
        node_id="join",
        tool_name="descriptive_analytics",
        depends_on=["root-a", "root-b"],
        requirement_ids=["joined"],
    )
    plan = ExecutionPlan(
        execution_id="exec-graph",
        shape="composite",
        nodes=[*roots, join],
        dependencies={
            "root-a": [],
            "root-b": [],
            "join": ["root-a", "root-b"],
        },
        approved_capabilities=["descriptive_analytics"],
        required_evidence_ids=["a", "b", "joined"],
        max_calls=3,
        max_elapsed_ms=1_000,
    )
    execution_batch = batch(
        _metric("root-a", "call-a", "a"),
        _metric("root-b", "call-b", "b"),
        _metric("join", "call-join", "joined"),
    )
    recorder = ExecutionEvidenceTraceRecorder(
        _Sink(),
        request_ref=request,
        orchestration_runtime="runtime-v1",
        release_id=runtime.release_id,
    )
    recorder.record_stage(
        "plan_validation",
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=2),
        duration_ms=2,
        object_ref="execution-plan:exec-graph.1",
        object_hash="a" * 64,
    )
    recorder.record_execution_batch(plan, execution_batch)

    graph = recorder.build_graph(state_revision=1)
    by_kind = [item for item in graph.nodes if item.kind == "capability_execution"]
    join_node = next(item for item in by_kind if item.object_ref == "tool-result:call-join")
    parent_kinds = {
        next(node.kind for node in graph.nodes if node.node_id == parent)
        for parent in join_node.parent_node_ids
    }

    assert len(join_node.parent_node_ids) == 2
    assert parent_kinds == {"capability_execution"}
    assert len([edge for edge in graph.edges if edge.target_node_id == join_node.node_id]) == 2
    assert graph.critical_path_ms == 17
    assert graph.graph_hash == graph.graph_hash


def test_graph_distinguishes_retry_resume_and_bounded_delta_modes() -> None:
    request, _, _, runtime = refs()
    recorder = ExecutionEvidenceTraceRecorder(
        _Sink(),
        request_ref=request,
        orchestration_runtime="runtime-v1",
        release_id=runtime.release_id,
    )
    for execution_round, mode in enumerate(
        ("initial", "retry", "resume", "bounded_delta"), start=1
    ):
        recorder.record_stage(
            "capability_execution",
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=execution_round),
            duration_ms=execution_round,
            execution_mode=mode,  # type: ignore[arg-type]
            execution_round=execution_round,
            attempt=(2 if mode == "retry" else 1),
            object_ref=f"tool-result:call-{execution_round}",
            object_hash=str(execution_round) * 64,
            parent_span_ids=(),
        )

    graph = recorder.build_graph(state_revision=1)

    assert [item.execution_mode for item in graph.execution_rounds] == [
        "initial",
        "retry",
        "resume",
        "bounded_delta",
    ]


def test_delta_target_links_to_proven_dependency_from_previous_round() -> None:
    request, _, _, runtime = refs()
    dependency = ExecutionNode(
        node_id="dependency",
        tool_name="descriptive_analytics",
        requirement_ids=["base"],
    )
    target = ExecutionNode(
        node_id="target",
        tool_name="descriptive_analytics",
        depends_on=["dependency"],
        requirement_ids=["delta"],
    )
    parent = ExecutionPlan(
        execution_id="exec-cross-round",
        shape="composite",
        nodes=[dependency, target],
        dependencies={"dependency": [], "target": ["dependency"]},
        approved_capabilities=["descriptive_analytics"],
        required_evidence_ids=["base", "delta"],
        max_calls=2,
        max_elapsed_ms=1_000,
    )
    delta = ExecutionPlan(
        execution_id="exec-cross-round",
        revision=2,
        shape="single",
        nodes=[target.model_copy(update={"depends_on": []})],
        dependencies={"target": []},
        approved_capabilities=["descriptive_analytics"],
        required_evidence_ids=["delta"],
        max_calls=1,
        max_elapsed_ms=500,
    )
    initial = batch(_metric("dependency", "call-base", "base"))
    delta_result_round_one = _metric("target", "call-delta", "delta")
    delta_result = delta_result_round_one.model_copy(
        update={
            "node_ref": _metric("target", "call-delta-copy", "delta").node_ref.model_copy(
                update={"execution_round": 2, "superstep": 1}
            )
        }
    )
    delta_batch = batch(delta_result_round_one).model_copy(
        update={
            "batch_id": "batch-delta",
            "execution_round": 2,
            "execution_mode": "bounded_delta",
            "superstep": 1,
            "results": (delta_result,),
        }
    )
    recorder = ExecutionEvidenceTraceRecorder(
        _Sink(),
        request_ref=request,
        orchestration_runtime="runtime-v1",
        release_id=runtime.release_id,
    )

    recorder.record_execution_batch(parent, initial)
    recorder.record_execution_batch(delta, delta_batch, dependency_plan=parent)
    graph = recorder.build_graph(state_revision=2)
    base = next(item for item in graph.nodes if item.object_ref == "tool-result:call-base")
    delta_node = next(
        item for item in graph.nodes if item.object_ref == "tool-result:call-delta"
    )

    assert base.node_id in delta_node.parent_node_ids
    assert any(
        edge.source_node_id == base.node_id
        and edge.target_node_id == delta_node.node_id
        and edge.edge_kind == "dependency"
        for edge in graph.edges
    )


class _Sink:
    def record_span(self, _record) -> None:
        return None

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None
