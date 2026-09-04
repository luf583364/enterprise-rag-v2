import pytest

from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan, ExecutionPlanCompiler
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.domain.agent_run.planning import (
    AgentExecutionBudget,
    AnalysisGoal,
    AnalysisPlan,
    AnalysisStep,
    EvidenceRequirement,
)


def _plan(*, composite: bool = False, report: bool = False) -> AnalysisPlan:
    requirements = [EvidenceRequirement(requirement_id="data", requirement_type="data_fact")]
    steps = [
        AnalysisStep(
            step_id="analytics",
            template_id="analytics.v1",
            tool_name="descriptive_analytics",
            requirement_ids=["data"],
        )
    ]
    if composite:
        requirements.append(
            EvidenceRequirement(requirement_id="knowledge", requirement_type="knowledge_evidence")
        )
        steps.append(
            AnalysisStep(
                step_id="knowledge",
                template_id="knowledge.v1",
                tool_name="knowledge_search",
                requirement_ids=["knowledge"],
            )
        )
    if report:
        requirements.append(
            EvidenceRequirement(requirement_id="snapshot", requirement_type="verified_snapshot")
        )
        steps.append(
            AnalysisStep(
                step_id="report",
                template_id="report.v1",
                tool_name="report_generate",
                requirement_ids=["snapshot"],
                depends_on=["analytics"],
            )
        )
    return AnalysisPlan(
        status="ready",
        goal=AnalysisGoal(
            goal_type="descriptive_analysis",
            task_type="sales_analysis",
            source_binding_id="sales_smoke",
        ),
        evidence_requirements=requirements,
        steps=steps,
        budget=AgentExecutionBudget(max_calls=3),
    )


def test_compiler_marks_one_tool_single_and_independent_tools_composite() -> None:
    assert ExecutionPlanCompiler().compile(_plan()).shape == "single"
    assert ExecutionPlanCompiler().compile(_plan(composite=True)).shape == "composite"


def test_validator_rejects_cycles_unapproved_tools_and_report_without_snapshot_dependency() -> None:
    validator = PlanValidator(
        approved_capabilities={"descriptive_analytics", "knowledge_search", "report_generation"},
        approved_source_bindings={"sales_smoke"},
    )
    valid = ExecutionPlanCompiler().compile(_plan(composite=True))
    validator.validate(valid)

    cycle_nodes = [
        node.model_copy(update={"depends_on": ["knowledge"]})
        if node.node_id == "analytics"
        else node.model_copy(update={"depends_on": ["analytics"]})
        for node in valid.nodes
    ]
    cycle = valid.model_copy(
        update={
            "nodes": cycle_nodes,
            "dependencies": {"analytics": ["knowledge"], "knowledge": ["analytics"]},
        }
    )
    with pytest.raises(PlanValidationError, match="cycle"):
        validator.validate(cycle)

    denied = valid.model_copy(update={"approved_capabilities": ["descriptive_analytics"]})
    with pytest.raises(PlanValidationError, match="not approved"):
        validator.validate(denied)

    report = ExecutionPlanCompiler().compile(_plan(report=True))
    report_nodes = [
        node.model_copy(update={"depends_on": []}) if node.node_id == "report" else node
        for node in report.nodes
    ]
    report = report.model_copy(
        update={"nodes": report_nodes, "dependencies": {"analytics": [], "report": []}}
    )
    with pytest.raises(PlanValidationError, match="verified snapshot"):
        validator.validate(report)


def test_validator_rejects_an_unregistered_source_binding() -> None:
    validator = PlanValidator(
        approved_capabilities={"descriptive_analytics"}, approved_source_bindings=set()
    )

    with pytest.raises(PlanValidationError, match="source binding"):
        validator.validate(ExecutionPlanCompiler().compile(_plan()))


def test_validator_honors_explicit_versioned_capability_and_keeps_legacy_fallback() -> None:
    attachment_node = ExecutionNode(
        node_id="attachment",
        tool_name="attachment_full_text_analysis",
        capability_id="attachment_full_text_analysis.v1",
        requirement_ids=["attachment-evidence"],
    )
    attachment_plan = ExecutionPlan(
        execution_id="execution-attachment",
        shape="single",
        nodes=[attachment_node],
        dependencies={"attachment": []},
        approved_capabilities=["attachment_full_text_analysis.v1"],
        source_binding_id="temporary-chat-attachment-store-v1",
        required_evidence_ids=["attachment-evidence"],
        max_calls=1,
        max_elapsed_ms=60_000,
    )
    PlanValidator(
        approved_capabilities={"attachment_full_text_analysis.v1"},
        approved_source_bindings={"temporary-chat-attachment-store-v1"},
    ).validate(attachment_plan)

    with pytest.raises(PlanValidationError, match="not approved"):
        PlanValidator(
            approved_capabilities={"attachment_full_text_analysis"},
            approved_source_bindings={"temporary-chat-attachment-store-v1"},
        ).validate(attachment_plan)

    legacy_plan = ExecutionPlanCompiler().compile(_plan())
    PlanValidator(
        approved_capabilities={"descriptive_analytics"},
        approved_source_bindings={"sales_smoke"},
    ).validate(legacy_plan)
