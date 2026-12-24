"""Pure contracts owned by the Query Routing layer."""

from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.goal_registry import GoalRegistry


def __getattr__(name: str):
    # A reference can import hashing before analytics has finished loading.
    if name == "RoutePlan":
        from app.domain.query_routing.route_plan import RoutePlan

        return RoutePlan
    if name == "RoutePlanValidator":
        from app.domain.query_routing.route_plan_validator import RoutePlanValidator

        return RoutePlanValidator
    raise AttributeError(name)


__all__ = ["GoalRegistry", "QueryEnvelope", "RoutePlan", "RoutePlanValidator"]
