"""Deterministic pre-execution checks for a bounded ExecutionPlan."""

from __future__ import annotations

from app.domain.agent_run.execution_plan import ExecutionPlan


class PlanValidationError(ValueError):
    pass


class PlanValidator:
    def __init__(
        self,
        *,
        approved_capabilities: set[str],
        approved_source_bindings: set[str],
    ) -> None:
        self._approved_capabilities = approved_capabilities
        self._approved_source_bindings = approved_source_bindings

    def validate(self, plan: ExecutionPlan) -> ExecutionPlan:
        node_ids = {node.node_id for node in plan.nodes}
        if len(node_ids) != len(plan.nodes):
            raise PlanValidationError("duplicate node id")
        if plan.max_calls < len(plan.nodes):
            raise PlanValidationError("max calls below node count")
        if plan.source_binding_id not in self._approved_source_bindings:
            raise PlanValidationError("source binding is not approved")
        if set(plan.dependencies) != node_ids:
            raise PlanValidationError("dependency map must cover every node exactly once")
        for node in plan.nodes:
            dependencies = plan.dependencies[node.node_id]
            if any(dependency not in node_ids for dependency in dependencies):
                raise PlanValidationError("unknown dependency")
            if dependencies != node.depends_on:
                raise PlanValidationError("dependency map and node dependencies differ")
            capability = (
                "report_generation" if node.tool_name == "report_generate" else node.tool_name
            )
            if (
                capability not in plan.approved_capabilities
                or capability not in self._approved_capabilities
            ):
                raise PlanValidationError(f"tool not approved: {node.tool_name}")
            if node.tool_name == "report_generate" and not dependencies:
                raise PlanValidationError("report requires verified snapshot dependency")
        covered_requirements = {
            requirement_id for node in plan.nodes for requirement_id in node.requirement_ids
        }
        if not set(plan.required_evidence_ids) <= covered_requirements:
            raise PlanValidationError("required evidence is not covered by plan nodes")
        if _has_cycle(plan.dependencies):
            raise PlanValidationError("dependency cycle")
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
