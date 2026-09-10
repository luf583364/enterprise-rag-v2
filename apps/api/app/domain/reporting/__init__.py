"""Report generation contracts and pure period/template helpers."""

from app.domain.reporting.period_resolver import PeriodResolution, ReportPeriod, resolve_period
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot
from app.domain.reporting.snapshot_v4 import ReportSnapshotSummaryV4, ReportSnapshotV4
from app.domain.reporting.template_registry import ReportTemplate, ReportTemplateRegistry

__all__ = [
    "PeriodResolution",
    "ReportJob",
    "ReportPeriod",
    "ReportRequest",
    "ReportSnapshot",
    "ReportSnapshotSummaryV4",
    "ReportSnapshotV4",
    "ReportTemplate",
    "ReportTemplateRegistry",
    "resolve_period",
]
