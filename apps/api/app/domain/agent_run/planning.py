"""Signed template compilation from approved understanding to a non-executable analysis plan."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.agent_run.router import MainRouteDecision

ToolName = Literal[
    "external_news_read",
    "descriptive_analytics",
    "business_lookup",
    "business_order_range_lookup",
    "lf_customer_order_detail_v1",
    "lf_order_shipment_detail_v1",
    "lf_order_grade_detail_v1",
    "lf_product_sales_trend_v1",
    "knowledge_search",
    "knowledge_catalog",
    "knowledge_document_full_text",
    "attachment_full_text_analysis",
    "attachment_targeted_retrieval",
    "report_generate",
    "web_search",
    "office_skill_execute",
    "office.workbook.inspect_structure.v1",
]

MAX_EXECUTION_ELAPSED_MS = 120_000
MIN_EXECUTION_ELAPSED_MS = 100
MAX_EXECUTION_CALLS = 64


class AnalysisGoal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    goal_type: Literal["descriptive_analysis", "business_lookup", "knowledge_enrichment", "report"]
    task_type: str
    source_binding_id: str | None = None


class EvidenceRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    requirement_id: str
    requirement_type: Literal["data_fact", "knowledge_evidence", "verified_snapshot"]
    required: bool = True


class AnalysisStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str
    template_id: str
    tool_name: ToolName
    requirement_ids: list[str]
    depends_on: list[str] = Field(default_factory=list)


class AgentExecutionBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_calls: int = Field(default=3, ge=1, le=MAX_EXECUTION_CALLS)
    max_elapsed_ms: int = Field(
        default=15_000,
        ge=MIN_EXECUTION_ELAPSED_MS,
        le=MAX_EXECUTION_ELAPSED_MS,
    )
    max_calls_by_tool: dict[ToolName, int] = Field(default_factory=dict)


class AnalysisPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str = Field(default_factory=lambda: str(uuid4()))
    status: Literal["ready", "clarify"]
    goal: AnalysisGoal | None = None
    evidence_requirements: list[EvidenceRequirement] = Field(default_factory=list)
    steps: list[AnalysisStep] = Field(default_factory=list)
    budget: AgentExecutionBudget | None = None
    missing_slots: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class AgentAnalysisPlanner:
    """Compile only approved templates; no model-generated tool inputs are accepted."""

    def compile(
        self,
        *,
        route: MainRouteDecision,
        resolved: ResolvedUnderstanding,
        approved_capabilities: set[str],
    ) -> AnalysisPlan:
        if resolved.missing_slots:
            return _clarify(resolved.missing_slots, "RESOLUTION_INCOMPLETE")
        if route.execution_policy != "single_or_composite_plan_required":
            return _clarify(["execution_policy"], "ROUTE_NOT_ANALYSIS")

        required_tools = _required_tools(route=route, resolved=resolved)
        missing_capabilities = [
            tool
            for tool in required_tools
            if _capability_for_tool(tool) not in approved_capabilities
        ]
        if missing_capabilities:
            return _clarify([], "TEMPLATE_CAPABILITY_DENIED")

        requirements = _requirements(required_tools)
        steps = _steps(required_tools, requirements)
        goal = AnalysisGoal(
            goal_type="report" if "report_generate" in required_tools else "descriptive_analysis",
            task_type=route.task_type,
            source_binding_id=(
                resolved.source_binding.binding_id if resolved.source_binding is not None else None
            ),
        )
        return AnalysisPlan(
            status="ready",
            goal=goal,
            evidence_requirements=requirements,
            steps=steps,
            budget=AgentExecutionBudget(
                max_calls=len(steps),
                max_calls_by_tool={tool: 1 for tool in required_tools},
            ),
            reason_codes=["SIGNED_TEMPLATE_COMPILED"],
        )


def _required_tools(*, route: MainRouteDecision, resolved: ResolvedUnderstanding) -> list[ToolName]:
    tools: list[ToolName] = ["descriptive_analytics"]
    if route.workspace == "hybrid":
        tools.append("knowledge_search")
    if resolved.candidate.desired_output == "report":
        tools.append("report_generate")
    return tools


def _requirements(tools: list[ToolName]) -> list[EvidenceRequirement]:
    requirements = [EvidenceRequirement(requirement_id="data_fact", requirement_type="data_fact")]
    if "knowledge_search" in tools:
        requirements.append(
            EvidenceRequirement(
                requirement_id="knowledge_evidence", requirement_type="knowledge_evidence"
            )
        )
    if "report_generate" in tools:
        requirements.append(
            EvidenceRequirement(
                requirement_id="verified_snapshot", requirement_type="verified_snapshot"
            )
        )
    return requirements


def _steps(tools: list[ToolName], requirements: list[EvidenceRequirement]) -> list[AnalysisStep]:
    requirement_ids = {item.requirement_type: item.requirement_id for item in requirements}
    steps = [
        AnalysisStep(
            step_id="analytics",
            template_id="analytics.v1",
            tool_name="descriptive_analytics",
            requirement_ids=[requirement_ids["data_fact"]],
        )
    ]
    if "knowledge_search" in tools:
        steps.append(
            AnalysisStep(
                step_id="knowledge",
                template_id="knowledge.v1",
                tool_name="knowledge_search",
                requirement_ids=[requirement_ids["knowledge_evidence"]],
            )
        )
    if "report_generate" in tools:
        steps.append(
            AnalysisStep(
                step_id="report",
                template_id="report.v1",
                tool_name="report_generate",
                requirement_ids=[requirement_ids["verified_snapshot"]],
                depends_on=[item.step_id for item in steps],
            )
        )
    return steps


def _capability_for_tool(tool: ToolName) -> str:
    return "report_generation" if tool == "report_generate" else tool


def _clarify(missing_slots: list[str], reason: str) -> AnalysisPlan:
    return AnalysisPlan(
        status="clarify",
        missing_slots=list(dict.fromkeys(missing_slots)),
        reason_codes=[reason],
    )
