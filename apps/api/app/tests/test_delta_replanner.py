from app.domain.agent_run.delta_replanner import DeltaReplanner
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.sufficiency import SufficiencyDecision


def _plan() -> ExecutionPlan:
    nodes = [
        ExecutionNode(
            node_id="analytics", tool_name="descriptive_analytics", requirement_ids=["sales"]
        ),
        ExecutionNode(
            node_id="knowledge", tool_name="knowledge_search", requirement_ids=["project"]
        ),
    ]
    return ExecutionPlan(
        execution_id="execution-1",
        shape="composite",
        nodes=nodes,
        dependencies={"analytics": [], "knowledge": []},
        approved_capabilities=["descriptive_analytics", "knowledge_search"],
        source_binding_id="sales_smoke",
        required_evidence_ids=["sales", "project"],
        requirement_types={"sales": "data_fact", "project": "knowledge_evidence"},
        max_calls=2,
        max_elapsed_ms=1_000,
    )


def test_delta_replanner_adds_only_the_missing_requirement_node() -> None:
    decision = SufficiencyDecision(
        outcome="requery",
        requirement_coverage={"sales": "covered", "project": "missing"},
        missing_requirement_ids=["project"],
    )

    delta = DeltaReplanner(max_replans=1).replan(
        _plan(), decision, approved_capabilities={"knowledge_search"}, replan_count=0
    )

    assert delta.status == "ready"
    assert [node.tool_name for node in delta.nodes] == ["knowledge_search"]
    assert delta.nodes[0].requirement_ids == ["project"]


def test_delta_replanner_stops_for_non_requery_or_exhausted_attempts() -> None:
    decision = SufficiencyDecision(
        outcome="requery",
        requirement_coverage={"sales": "missing", "project": "covered"},
        missing_requirement_ids=["sales"],
    )

    exhausted = DeltaReplanner(max_replans=1).replan(
        _plan(), decision, approved_capabilities={"descriptive_analytics"}, replan_count=1
    )
    conflict = DeltaReplanner(max_replans=1).replan(
        _plan(),
        decision.model_copy(update={"outcome": "conflict"}),
        approved_capabilities={"descriptive_analytics"},
        replan_count=0,
    )

    assert exhausted.status == "stopped"
    assert conflict.status == "stopped"
