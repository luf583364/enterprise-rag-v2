"""Pure fail-closed validation at the Query Routing -> Execution boundary."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION,
    AuthorizedScopeGrantV3,
    has_structured_file_lookup_binding,
)
from app.domain.query_routing.route_plan import (
    ROUTE_PLAN_V2_SCHEMA_VERSION,
    ROUTE_PLAN_V3_SCHEMA_VERSION,
    ROUTE_PLAN_V6_SCHEMA_VERSION,
    GoalSpec,
    RoutePlan,
    RoutePlanV2,
)

_FORBIDDEN_EXECUTION_FIELDS = frozenset(
    {
        "capability_id",
        "connector",
        "connector_id",
        "execution_plan",
        "max_tokens",
        "model",
        "model_name",
        "model_parameters",
        "retrieval_k",
        "sql",
        "table",
        "table_name",
        "temperature",
        "tool",
        "tool_id",
        "top_k",
    }
)


class RoutePlanValidationError(ValueError):
    """Stable semantic validation failure suitable for trace reason codes."""

    def __init__(self, code: str, *, path: str, detail: str) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code} at {path}: {detail}")


class RoutePlanValidator:
    """Validate a RoutePlan using only immutable contracts and registry data."""

    def __init__(self, registry: GoalRegistry) -> None:
        self._registry = registry

    @property
    def registry_version(self) -> str:
        return self._registry.registry_version

    @property
    def registry_hash(self) -> str:
        return self._registry.registry_hash

    def validate(
        self,
        candidate: RoutePlan | Mapping[str, Any],
        *,
        grant: AuthorizedScopeGrant | None = None,
    ) -> RoutePlan:
        raw_payload = (
            candidate.model_dump(mode="json")
            if isinstance(candidate, RoutePlan)
            else dict(candidate)
        )
        scope = raw_payload.get("scope")
        scope_ref = scope.get("authorized_scope_grant_ref") if isinstance(scope, dict) else None
        if raw_payload.get("schema_version") in {
            ROUTE_PLAN_V3_SCHEMA_VERSION,
            ROUTE_PLAN_V6_SCHEMA_VERSION,
        }:
            raise RoutePlanValidationError(
                "ROUTE_PLAN_VERSION_UNSUPPORTED",
                path="schema_version",
                detail="v3/v6 requires explicit source-backed validation",
            )
        if isinstance(grant, AuthorizedScopeGrantV3) or (
            isinstance(scope_ref, dict)
            and scope_ref.get("grant_version") == AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
        ):
            raise RoutePlanValidationError(
                "GRANT_VERSION_UNSUPPORTED",
                path="scope.authorized_scope_grant_ref",
                detail="v3 requires the unreleased per-goal RoutePlan validator",
            )
        forbidden = _find_forbidden_field(raw_payload)
        if forbidden is not None:
            path, field = forbidden
            raise RoutePlanValidationError(
                "FORBIDDEN_EXECUTION_FIELD",
                path=path,
                detail=f"execution field is not allowed in RoutePlan: {field}",
            )

        # Re-validate even existing instances. model_copy/model_construct are useful
        # internally but must not bypass the routing boundary.
        plan_type = (
            RoutePlanV2
            if raw_payload.get("schema_version") == ROUTE_PLAN_V2_SCHEMA_VERSION
            else RoutePlan
        )
        plan = plan_type.model_validate(raw_payload)
        self._validate_registry_version(plan)
        self._validate_ordinals_and_dependency_order(plan)
        self._validate_goals(plan, grant=grant)
        return plan

    def _validate_registry_version(self, plan: RoutePlan) -> None:
        actual = plan.policy_summary.goal_registry_version
        if actual != self._registry.registry_version:
            raise RoutePlanValidationError(
                "GOAL_REGISTRY_VERSION_MISMATCH",
                path="policy_summary.goal_registry_version",
                detail=f"expected {self._registry.registry_version}, got {actual}",
            )

    @staticmethod
    def _validate_ordinals_and_dependency_order(plan: RoutePlan) -> None:
        ordinals = [goal.ordinal for goal in plan.goals]
        expected = list(range(1, len(plan.goals) + 1))
        if ordinals != expected:
            raise RoutePlanValidationError(
                "GOAL_ORDINAL_SEQUENCE_INVALID",
                path="goals",
                detail=f"expected contiguous ordinals {expected}, got {ordinals}",
            )

        ordinal_by_id = {goal.goal_id: goal.ordinal for goal in plan.goals}
        for goal in plan.goals:
            for dependency_id in goal.depends_on_goal_ids:
                if ordinal_by_id[dependency_id] >= goal.ordinal:
                    raise RoutePlanValidationError(
                        "GOAL_DEPENDENCY_ORDER_INVALID",
                        path=f"goals[{goal.ordinal - 1}].depends_on_goal_ids",
                        detail="a dependency must precede its dependent goal",
                    )

    def _validate_goals(self, plan: RoutePlan, *, grant: AuthorizedScopeGrant | None) -> None:
        unresolved_slots: set[str] = set()
        for index, goal in enumerate(plan.goals):
            path = f"goals[{index}]"
            try:
                definition = self._registry.require(goal.goal_type)
            except KeyError as exc:
                raise RoutePlanValidationError(
                    "UNREGISTERED_GOAL_TYPE",
                    path=f"{path}.goal_type",
                    detail=goal.goal_type,
                ) from exc
            structured_file_lookup = False
            if definition.structured_file_evidence_kinds:
                if (grant is None and plan.disposition == "proceed") or (
                    grant is not None and plan.scope.authorized_scope_grant_ref != grant.to_ref()
                ):
                    raise RoutePlanValidationError(
                        "EVIDENCE_SOURCE_GRANT_MISMATCH",
                        path=f"{path}.evidence_requirements",
                        detail="record evidence requires the original source grant",
                    )
                structured_file_lookup = has_structured_file_lookup_binding(grant)
                expected = definition.required_kinds_for_source(
                    structured_file_lookup=structured_file_lookup,
                )
            self._validate_goal_definition(
                goal,
                definition,
                path=path,
                structured_file_lookup=structured_file_lookup,
            )
            if definition.structured_file_evidence_kinds and (
                tuple(item.evidence_kind for item in goal.evidence_requirements) != expected
            ):
                raise RoutePlanValidationError(
                    "EVIDENCE_SOURCE_KIND_MISMATCH",
                    path=f"{path}.evidence_requirements",
                    detail="record evidence must match the original source grant",
                )
            unresolved_slots.update(_unresolved_blocking_slots(goal, definition))

        if plan.disposition == "proceed" and unresolved_slots:
            raise RoutePlanValidationError(
                "BLOCKING_SLOT_UNRESOLVED",
                path="goals",
                detail=",".join(sorted(unresolved_slots)),
            )
        if plan.disposition == "clarify":
            declared_missing = set(plan.policy_summary.missing_requirements)
            unreported = unresolved_slots - declared_missing
            if unreported:
                raise RoutePlanValidationError(
                    "UNRESOLVED_SLOT_NOT_DECLARED",
                    path="policy_summary.missing_requirements",
                    detail=",".join(sorted(unreported)),
                )

    @staticmethod
    def _validate_goal_definition(
        goal: GoalSpec,
        definition: GoalDefinition,
        *,
        path: str,
        structured_file_lookup: bool = False,
    ) -> None:
        if goal.domain != definition.domain:
            raise RoutePlanValidationError(
                "GOAL_DOMAIN_MISMATCH",
                path=f"{path}.domain",
                detail=f"{goal.goal_type} requires domain {definition.domain}",
            )

        allowed = set(definition.allowed_evidence_kinds)
        present_required: set[str] = set()
        for evidence_index, requirement in enumerate(goal.evidence_requirements):
            if requirement.evidence_kind not in allowed:
                raise RoutePlanValidationError(
                    "EVIDENCE_KIND_NOT_ALLOWED",
                    path=f"{path}.evidence_requirements[{evidence_index}].evidence_kind",
                    detail=f"{requirement.evidence_kind} is not allowed for {goal.goal_type}",
                )
            if requirement.required:
                present_required.add(requirement.evidence_kind)

        missing = (
            set(
                definition.required_kinds_for_source(
                    structured_file_lookup=structured_file_lookup,
                )
            )
            - present_required
        )
        if missing:
            raise RoutePlanValidationError(
                "MISSING_REQUIRED_EVIDENCE_KIND",
                path=f"{path}.evidence_requirements",
                detail=",".join(sorted(missing)),
            )


def _unresolved_blocking_slots(
    goal: GoalSpec,
    definition: GoalDefinition,
) -> set[str]:
    resolved = {
        slot_type
        for reference in goal.resolved_slot_refs
        if (slot_type := _slot_type(reference)) is not None
    }
    return set(definition.blocking_slot_types) - resolved


def _slot_type(reference: str) -> str | None:
    parts = reference.split(":", maxsplit=2)
    if len(parts) != 3 or parts[0] != "slot" or not parts[1] or not parts[2]:
        return None
    return parts[1]


def _find_forbidden_field(
    value: Any,
    *,
    path: str = "$",
) -> tuple[str, str] | None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key)
            normalized = key.strip().lower().replace("-", "_")
            child_path = f"{path}.{key}"
            if normalized in _FORBIDDEN_EXECUTION_FIELDS:
                return child_path, key
            found = _find_forbidden_field(child, path=child_path)
            if found is not None:
                return found
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, child in enumerate(value):
            found = _find_forbidden_field(child, path=f"{path}[{index}]")
            if found is not None:
                return found
    return None
