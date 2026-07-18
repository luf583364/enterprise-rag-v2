from datetime import date

from app.domain.agent_run.planning import AgentAnalysisPlanner
from app.domain.agent_run.resolver import ResolvedUnderstanding, SourceBindingReference
from app.domain.agent_run.router import MainRouteDecision
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.analytics.time_model import TimeRange
from app.core.config import FeatureFlags


def _resolved(*, workspace: str = "business", output: str = "analysis", missing=None):
    return ResolvedUnderstanding(
        candidate=UnderstandingCandidate(
            workspace_candidate=workspace,
            task_candidate="sales_analysis",
            capability_candidates=["descriptive_analytics"],
            entity_mentions=[],
            time_expression="2020年",
            desired_output=output,
            deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
            confidence=0.9,
        ),
        time_range=TimeRange(period_type="year", start=date(2020, 1, 1), end=date(2020, 12, 31)),
        source_binding=SourceBindingReference(binding_id="sales_smoke", status="enabled"),
        missing_slots=missing or [],
    )


def _route(workspace: str = "business") -> MainRouteDecision:
    return MainRouteDecision(
        workspace=workspace,
        task_type="sales_analysis",
        execution_policy="single_or_composite_plan_required",
        decision_source="hierarchical",
        reason_codes=[],
    )


def test_descriptive_analysis_compiles_to_a_signed_analytics_template() -> None:
    plan = AgentAnalysisPlanner().compile(
        route=_route(),
        resolved=_resolved(),
        approved_capabilities={"descriptive_analytics"},
    )

    assert plan.status == "ready"
    assert plan.goal.goal_type == "descriptive_analysis"
    assert [step.tool_name for step in plan.steps] == ["descriptive_analytics"]
    assert plan.evidence_requirements[0].requirement_type == "data_fact"


def test_hybrid_analysis_requires_data_fact_and_knowledge_evidence() -> None:
    plan = AgentAnalysisPlanner().compile(
        route=_route("hybrid"),
        resolved=_resolved(workspace="hybrid"),
        approved_capabilities={"descriptive_analytics", "knowledge_search"},
    )

    assert plan.status == "ready"
    assert {step.tool_name for step in plan.steps} == {"descriptive_analytics", "knowledge_search"}
    assert {item.requirement_type for item in plan.evidence_requirements} == {
        "data_fact",
        "knowledge_evidence",
    }


def test_report_requires_verified_snapshot_evidence() -> None:
    plan = AgentAnalysisPlanner().compile(
        route=_route(),
        resolved=_resolved(output="report"),
        approved_capabilities={"descriptive_analytics", "report_generation"},
    )

    assert plan.status == "ready"
    assert "verified_snapshot" in {item.requirement_type for item in plan.evidence_requirements}
    assert "report_generate" in {step.tool_name for step in plan.steps}


def test_missing_resolution_or_unapproved_template_returns_clarification() -> None:
    plan = AgentAnalysisPlanner().compile(
        route=_route(),
        resolved=_resolved(missing=["time_range"]),
        approved_capabilities={"descriptive_analytics"},
    )

    assert plan.status == "clarify"
    assert plan.missing_slots == ["time_range"]


def test_agent_run_planner_flag_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_AGENT_RUN_PLANNER", raising=False)
    monkeypatch.delenv("FF_V2_EXECUTOR", raising=False)
    monkeypatch.delenv("FF_V2_EVIDENCE_BUNDLE", raising=False)
    monkeypatch.delenv("FF_V2_EVIDENCE_JUDGE", raising=False)
    monkeypatch.delenv("FF_V2_VERIFIED_SNAPSHOT", raising=False)
    monkeypatch.delenv("FF_V2_AGENT_RUN_DELIVERY", raising=False)
    monkeypatch.delenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", raising=False)
    flags = FeatureFlags(_env_file=None)

    assert flags.agent_run_planner is False
    assert flags.executor is False
    assert flags.evidence_bundle is False
    assert flags.evidence_judge is False
    assert flags.verified_snapshot is False
    assert flags.agent_run_delivery is False
    assert flags.conversation_memory_actions is False
