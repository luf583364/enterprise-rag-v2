"""Logistics family name for the shared governed aggregate Analysis closure."""

from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator

GovernedAggregateAnalysisCoordinator = GovernedSalesAnalysisCoordinator
GovernedLogisticsAnalysisCoordinator = GovernedAggregateAnalysisCoordinator

__all__ = [
    "GovernedAggregateAnalysisCoordinator",
    "GovernedLogisticsAnalysisCoordinator",
]
