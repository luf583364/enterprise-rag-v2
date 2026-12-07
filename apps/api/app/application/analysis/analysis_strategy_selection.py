"""Select a knowledge strategy from validated Goal types, never Goal IDs."""

from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.query_routing.route_plan import RoutePlan


def select_analysis_strategy(
    route_plan: RoutePlan,
    *,
    default: AnalysisStrategyPort,
    knowledge: AnalysisStrategyPort | None,
) -> AnalysisStrategyPort:
    if (
        knowledge is not None
        and route_plan.goals
        and all(goal.goal_type == "knowledge.question_answer" for goal in route_plan.goals)
    ):
        return knowledge
    return default
