"""Thin logistics binding for the shared governed report Evidence closure."""

from datetime import datetime

from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.evidence.governed_sales_evidence_pipeline import (
    GovernedStandardEvidenceResult,
    build_governed_standard_evidence_pipelines,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2

LOGISTICS_STANDARD_REPORT_METRIC_IDS = (
    "shipment_count",
    "delivery_quantity_total",
)


def build_governed_standard_logistics_evidence_pipelines(
    *,
    pipeline_id: str,
    execution_batch: ExecutionResultBatchV2,
    execution_inputs: tuple[GovernedAnalyticsExecutionInputV2, ...],
    execution_plan: ExecutionPlan,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
) -> GovernedStandardEvidenceResult:
    return build_governed_standard_evidence_pipelines(
        pipeline_id=pipeline_id,
        execution_batch=execution_batch,
        execution_inputs=execution_inputs,
        execution_plan=execution_plan,
        analysis_budget=analysis_budget,
        coordinated_at=coordinated_at,
        core_metric_ids=LOGISTICS_STANDARD_REPORT_METRIC_IDS,
    )


__all__ = [
    "LOGISTICS_STANDARD_REPORT_METRIC_IDS",
    "build_governed_standard_logistics_evidence_pipelines",
]
