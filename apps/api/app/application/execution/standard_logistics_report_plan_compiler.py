"""Thin logistics family binding for the shared standard-report DAG compiler."""

from app.application.execution.standard_sales_report_plan_compiler import (
    ReportMetricCompilationSource,
    StandardReportCompilation,
    compile_standard_report_plan,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.db.catalog import QueryCatalog
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.report_period_policy import ReportPeriodPolicyResult
from app.domain.reporting.request_plan_v1 import ReportRequestPlanV1

LOGISTICS_STANDARD_REPORT_QUERY_IDS = (
    "shipment_count_by_outbound_month",
    "delivery_quantity_total_by_outbound_month",
)


def compile_standard_logistics_report_plan(
    *,
    report_request_plan: ReportRequestPlanV1,
    period_policy: ReportPeriodPolicyResult,
    catalog: QueryCatalog,
    metric_sources: tuple[ReportMetricCompilationSource, ...],
    grant: AuthorizedScopeGrant,
    runtime_lineage: RuntimeLineageRefV1,
    row_policy_refs: tuple[VersionedArtifactRefV1, ...],
    field_policy_refs: tuple[VersionedArtifactRefV1, ...],
) -> StandardReportCompilation:
    return compile_standard_report_plan(
        report_request_plan=report_request_plan,
        period_policy=period_policy,
        catalog=catalog,
        metric_sources=metric_sources,
        grant=grant,
        runtime_lineage=runtime_lineage,
        row_policy_refs=row_policy_refs,
        field_policy_refs=field_policy_refs,
        report_family_id="logistics_standard_v1",
        expected_query_ids=LOGISTICS_STANDARD_REPORT_QUERY_IDS,
    )


__all__ = [
    "LOGISTICS_STANDARD_REPORT_QUERY_IDS",
    "compile_standard_logistics_report_plan",
]
