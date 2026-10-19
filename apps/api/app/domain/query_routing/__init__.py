"""Pure contracts owned by the Query Routing layer."""

from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.route_plan import RoutePlan


def __getattr__(name: str):
    # Contracts must load without eagerly importing validators that depend on them.
    if name == "RoutePlanValidator":
        from app.domain.query_routing.route_plan_validator import RoutePlanValidator

        return RoutePlanValidator
    raise AttributeError(name)


__all__ = ["GoalRegistry", "QueryEnvelope", "RoutePlan", "RoutePlanValidator"]
