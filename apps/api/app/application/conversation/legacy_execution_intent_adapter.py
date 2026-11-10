"""Rollback/client projection over the single governed Execution binding validator."""

from __future__ import annotations

from typing import Literal

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.domain.agent_run.goal_execution_resolution import (
    ExecutionIntentBinding,
    ExecutionResolutionError as LegacyExecutionIntentDenied,
    LEGACY_ROUTE_BY_TARGET,
    target_for_goal_types,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

__all__ = [
    "LegacyExecutionIntent",
    "LegacyExecutionIntentAdapter",
    "LegacyExecutionIntentDenied",
    "legacy_route_for_goal_types",
]


class LegacyExecutionIntent(ExecutionIntentBinding):
    route: Literal["doc", "db", "hybrid", "chat", "business"]


class LegacyExecutionIntentAdapter(GoalExecutionResolver):
    def adapt(
        self,
        *,
        plan: RoutePlan,
        grant: AuthorizedScopeGrant | None,
        envelope: QueryEnvelope,
    ) -> LegacyExecutionIntent:
        binding = self.resolve(plan=plan, grant=grant, envelope=envelope)
        if binding.target == "web_search":
            raise LegacyExecutionIntentDenied("LEGACY_WEB_SEARCH_NOT_AVAILABLE")
        return LegacyExecutionIntent(
            **binding.model_dump(exclude={"schema_version", "target", "goal_ids"}),
            route=binding.route,
        )


def legacy_route_for_goal_types(
    goal_types: set[str], *, structured_file_lookup: bool = False
) -> str:
    return LEGACY_ROUTE_BY_TARGET[
        target_for_goal_types(
            goal_types,
            structured_file_lookup=structured_file_lookup,
        )
    ]
