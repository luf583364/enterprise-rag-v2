"""Deterministic pre-execution checks for a bounded ExecutionPlan."""

from __future__ import annotations

from app.domain.agent_run.delta_replanner import (
    DeltaPlanResult,
    EvidenceRequirementDelta,
    call_fingerprint,
)
from app.domain.agent_run.execution_plan import (
    ExecutionPlan,
    validate_execution_plan_structure,
)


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
        try:
            validate_execution_plan_structure(plan)
        except ValueError as exc:
            raise PlanValidationError(str(exc)) from exc
        if plan.max_calls < len(plan.nodes):
            raise PlanValidationError("max calls below node count")
        if plan.source_binding_id not in self._approved_source_bindings:
            raise PlanValidationError("source binding is not approved")
        for node in plan.nodes:
            dependencies = plan.dependencies[node.node_id]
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
        return plan

    def validate_delta(
        self,
        parent: ExecutionPlan,
        delta: EvidenceRequirementDelta,
        result: DeltaPlanResult,
    ) -> ExecutionPlan:
        """Fail closed unless a ready Delta is a strict subset of its parent plan."""

        if result.status != "ready" or result.plan is None:
            raise PlanValidationError("delta result is not executable")
        proposed = self.validate(result.plan)
        try:
            validate_execution_plan_structure(parent)
        except ValueError as exc:
            raise PlanValidationError(f"invalid parent plan: {exc}") from exc
        if result.delta_fingerprint != delta.delta_fingerprint:
            raise PlanValidationError("delta fingerprint mismatch")
        if proposed.execution_id != parent.execution_id or proposed.revision != parent.revision + 1:
            raise PlanValidationError("delta plan lineage mismatch")
        if proposed.source_binding_id != parent.source_binding_id:
            raise PlanValidationError("delta source binding cannot change")
        if proposed.scope_binding != parent.scope_binding:
            raise PlanValidationError("delta ScopeGrant binding cannot change")
        if proposed.max_calls > min(
            parent.max_calls, delta.remaining_budget.remaining_calls
        ):
            raise PlanValidationError("delta call budget expanded")
        if proposed.max_elapsed_ms > min(
            parent.max_elapsed_ms,
            delta.remaining_budget.remaining_elapsed_ms,
        ):
            raise PlanValidationError("delta elapsed budget expanded")
        if not set(proposed.approved_capabilities) <= set(parent.approved_capabilities):
            raise PlanValidationError("delta capability scope expanded")
        unresolved = {
            item.requirement_id for item in delta.unresolved_requirements
        }
        if set(proposed.required_evidence_ids) != unresolved:
            raise PlanValidationError("delta requirement scope changed")

        parent_nodes = {item.node_id: item for item in parent.nodes}
        selected_nodes = {item.node_id: item for item in proposed.nodes}
        preserved_ids = {item.node_id for item in result.preserved_dependency_refs}
        for node_id, node in selected_nodes.items():
            original = parent_nodes.get(node_id)
            if original is None:
                raise PlanValidationError("delta introduced a new node")
            for field in (
                "tool_name",
                "capability_id",
                "inputs",
                "requirement_ids",
                "source_ids",
                "entity_refs",
                "knowledge_base_ids",
                "document_ids",
                "attachment_refs",
            ):
                if getattr(node, field) != getattr(original, field):
                    raise PlanValidationError(f"delta node changed governed field: {field}")
            expected_dependencies = set(original.depends_on)
            actual_dependencies = set(node.depends_on)
            if not actual_dependencies <= set(selected_nodes):
                raise PlanValidationError("delta dependency is not executable")
            if expected_dependencies != actual_dependencies | (
                expected_dependencies & preserved_ids
            ):
                raise PlanValidationError("delta dependency proof is incomplete")

        relevant_preserved = {
            dependency
            for node in selected_nodes.values()
            for dependency in parent_nodes[node.node_id].depends_on
            if dependency not in selected_nodes
        }
        if preserved_ids != relevant_preserved:
            raise PlanValidationError("delta preserved dependency refs are not minimal")
        selected_fingerprints = {
            call_fingerprint(
                node,
                grant_hash=delta.scope_grant_ref.grant_hash,
            )
            for node in proposed.nodes
        }
        if selected_fingerprints != set(result.selected_call_fingerprints):
            raise PlanValidationError("delta selected call fingerprints mismatch")
        if selected_fingerprints & set(delta.forbidden_call_fingerprints):
            raise PlanValidationError("delta repeats a terminal call fingerprint")
        attempts = {item.node_id: item for item in delta.previous_attempts}
        for dependency in result.preserved_dependency_refs:
            attempt = attempts.get(dependency.node_id)
            if attempt is None or (
                attempt.status != "ok"
                or attempt.call_fingerprint != dependency.call_fingerprint
                or attempt.result_hash != dependency.result_hash
            ):
                raise PlanValidationError("delta dependency proof does not resolve")
        return proposed
