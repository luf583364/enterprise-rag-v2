"""Compilation of signed analysis templates into a bounded tool DAG."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.agent_run.planning import AnalysisPlan, ToolName
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.query_routing.query_envelope import ContractId, NonEmptyStr


class ExecutionScopeBinding(BaseModel):
    """Immutable authorization snapshot bound before any tool can be invoked."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_ref: RequestRef
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    actor_id: ContractId
    role: NonEmptyStr
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    authorized_capability_ids: tuple[ContractId, ...]
    authorized_source_ids: tuple[ContractId, ...]
    authorized_entity_ids: tuple[ContractId, ...]
    knowledge_base_ids: tuple[ContractId, ...]
    document_ids: tuple[ContractId, ...]
    attachment_refs: tuple[ContractId, ...]
    row_policy_refs: tuple[ContractId, ...]
    field_policy_refs: tuple[ContractId, ...]

    @field_validator(
        "authorized_capability_ids",
        "authorized_source_ids",
        "authorized_entity_ids",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
        "row_policy_refs",
        "field_policy_refs",
    )
    @classmethod
    def _scope_sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("execution scope fields must be sorted and unique")
        return value


class ExecutionNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: ContractId
    tool_name: ToolName
    capability_id: NonEmptyStr | None = None
    inputs: dict[NonEmptyStr, NonEmptyStr] = Field(default_factory=dict)
    depends_on: list[ContractId] = Field(default_factory=list)
    requirement_ids: list[ContractId]
    source_ids: tuple[ContractId, ...] = ()
    entity_refs: tuple[ContractId, ...] = ()
    knowledge_base_ids: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    attachment_refs: tuple[ContractId, ...] = ()

    @field_validator(
        "source_ids",
        "entity_refs",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
    )
    @classmethod
    def _scope_sets_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("execution node scope fields must be sorted and unique")
        return value

    @field_validator("depends_on", "requirement_ids")
    @classmethod
    def _ordered_ids_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("execution node ids must be unique")
        return value


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: ContractId = Field(default_factory=lambda: str(uuid4()))
    revision: int = Field(default=1, ge=1)
    shape: Literal["single", "composite"]
    nodes: list[ExecutionNode] = Field(min_length=1, max_length=64)
    dependencies: dict[ContractId, list[ContractId]]
    approved_capabilities: list[NonEmptyStr]
    source_binding_id: ContractId | None = None
    required_evidence_ids: list[ContractId]
    requirement_types: dict[ContractId, NonEmptyStr] = Field(default_factory=dict)
    max_calls: int = Field(ge=1)
    max_elapsed_ms: int = Field(ge=1)
    scope_binding: ExecutionScopeBinding | None = None


class ExecutionPlanCompiler:
    def compile(self, analysis_plan: AnalysisPlan) -> ExecutionPlan:
        if analysis_plan.status != "ready" or analysis_plan.budget is None:
            raise ValueError("only ready analysis plans with a budget may compile")
        nodes = [
            ExecutionNode(
                node_id=step.step_id,
                tool_name=step.tool_name,
                capability_id=_capability(step.tool_name),
                requirement_ids=step.requirement_ids,
                depends_on=step.depends_on,
            )
            for step in analysis_plan.steps
        ]
        dependencies = {node.node_id: list(node.depends_on) for node in nodes}
        capabilities = sorted({_capability(node.tool_name) for node in nodes})
        return ExecutionPlan(
            shape="single" if len(nodes) == 1 else "composite",
            nodes=nodes,
            dependencies=dependencies,
            approved_capabilities=capabilities,
            source_binding_id=(
                analysis_plan.goal.source_binding_id if analysis_plan.goal is not None else None
            ),
            required_evidence_ids=[
                item.requirement_id for item in analysis_plan.evidence_requirements
            ],
            requirement_types={
                item.requirement_id: item.requirement_type
                for item in analysis_plan.evidence_requirements
            },
            max_calls=analysis_plan.budget.max_calls,
            max_elapsed_ms=analysis_plan.budget.max_elapsed_ms,
        )


def validate_execution_plan_structure(plan: ExecutionPlan) -> ExecutionPlan:
    """Single deterministic structural gate shared by validation and binding."""

    node_ids = {node.node_id for node in plan.nodes}
    if len(node_ids) != len(plan.nodes):
        raise ValueError("duplicate node id")
    expected_shape = "single" if len(plan.nodes) == 1 else "composite"
    if plan.shape != expected_shape:
        raise ValueError("execution shape does not match node count")
    if len(plan.approved_capabilities) != len(set(plan.approved_capabilities)):
        raise ValueError("approved capabilities must be unique")
    if len(plan.required_evidence_ids) != len(set(plan.required_evidence_ids)):
        raise ValueError("required evidence ids must be unique")
    if set(plan.dependencies) != node_ids:
        raise ValueError("dependency map must cover every node exactly once")
    for node in plan.nodes:
        dependencies = plan.dependencies[node.node_id]
        if any(dependency not in node_ids for dependency in dependencies):
            raise ValueError("unknown dependency")
        if dependencies != node.depends_on:
            raise ValueError("dependency map and node dependencies differ")
    covered_requirements = {
        requirement_id for node in plan.nodes for requirement_id in node.requirement_ids
    }
    if not set(plan.required_evidence_ids) <= covered_requirements:
        raise ValueError("required evidence is not covered by plan nodes")
    if not set(plan.requirement_types) <= covered_requirements:
        raise ValueError("requirement type references an unknown requirement")
    if _has_cycle(plan.dependencies):
        raise ValueError("dependency cycle")
    return plan


def _has_cycle(dependencies: dict[str, list[str]]) -> bool:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        if any(visit(dependency) for dependency in dependencies.get(node, [])):
            return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in dependencies)


def _capability(tool_name: ToolName) -> str:
    return "report_generation" if tool_name == "report_generate" else tool_name
