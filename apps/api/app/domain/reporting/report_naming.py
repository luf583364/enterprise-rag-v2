"""User-facing names for immutable report versions and their exports."""

import re
from datetime import date, timedelta

from app.domain.analytics.time_model import ComparisonType
from app.domain.reporting.period_resolver import resolve_period
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4

Snapshot = ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4
_PERIOD_NAMES = {
    "day": "日报",
    "week": "周报",
    "month": "月报",
    "quarter": "季报",
    "half_year": "半年报",
    "year": "年报",
    "custom": "报告",
}
_SUBJECTS = {
    "sales_standard_v1": "销售经营",
    "logistics_standard_v1": "物流经营",
    "sales_summary": "销售经营",
    "fixed_sales_monthly": "销售经营",
    "fixed_sales_logistics_parallel": "销售与物流",
}
_LEGACY_METRIC_LABELS = {
    "sales_amount_total": "销售额",
    "order_count": "订单数",
    "sales_quantity_total": "销售数量",
    "avg_order_value": "平均订单金额",
}


def _period_prefix(start: date, end: date, granularity: str) -> str:
    if granularity in {"month", "quarter", "half_year", "year"}:
        natural = resolve_period(granularity, start, ComparisonType.none).current
        if (start, end) == (natural.start, natural.end):
            return {
                "month": f"{start.year}年{start.month}月",
                "quarter": f"{start.year}年第{(start.month - 1) // 3 + 1}季度",
                "half_year": f"{start.year}年{'上' if start.month == 1 else '下'}半年",
                "year": f"{start.year}年",
            }[granularity]
    return start.isoformat() if start == end else f"{start.isoformat()}至{end.isoformat()}"


def _analysis_labels(snapshot: ReportSnapshot) -> list[str]:
    labels = {}
    for section in snapshot.metrics_snapshot:
        items = section.get("items")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("metric_id"), str):
                continue
            metric = item["metric_id"]
            label = item.get("label")
            labels[metric] = (
                label.strip()
                if isinstance(label, str) and label.strip()
                else _LEGACY_METRIC_LABELS.get(metric, metric)
            )
    # Table-only analyses may retain metric IDs only in the frozen plan.
    for plan in snapshot.plans_snapshot:
        metric_ids = plan.get("metric_ids")
        if isinstance(metric_ids, list):
            for metric in metric_ids:
                if isinstance(metric, str):
                    labels.setdefault(metric, _LEGACY_METRIC_LABELS.get(metric, metric))
    return list(labels.values())


def report_title(snapshot: Snapshot) -> str:
    labels = []
    if isinstance(snapshot, ReportSnapshotV4):
        family = snapshot.report_family
        period = snapshot.reporting_period
        granularity = period.granularity
        window = period.primary_window
        start = window.start_at.date()
        end = (window.end_at_exclusive - timedelta(microseconds=1)).date()
        if family == "ad_hoc":
            labels = [kpi.label for kpi in snapshot.presentation_snapshot.kpis]
        if period.period_mode == "current_to_date":
            prefix = f"截至{snapshot.data_as_of.astimezone(window.end_at_exclusive.tzinfo):%Y-%m-%d %H:%M} "
        else:
            prefix = _period_prefix(start, end, granularity)
    else:
        family = (
            snapshot.report_kind if isinstance(snapshot, ReportSnapshotV3) else snapshot.report_type
        )
        granularity = snapshot.period_type
        prefix = _period_prefix(snapshot.period_start, snapshot.period_end, granularity)
        if isinstance(snapshot, ReportSnapshot) and family == "analysis_result":
            labels = _analysis_labels(snapshot)
    subject = _SUBJECTS.get(family) or "、".join(dict.fromkeys(labels))
    if not subject:
        subject = "经营分析" if family in {"analysis_result", "ad_hoc"} else family
    return f"{prefix}{subject}{_PERIOD_NAMES[granularity]}"


def report_filename(snapshot: Snapshot, export_format: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", report_title(snapshot))
    # Leave room for the storage artifact ID and the public version/format suffix.
    stem = title.encode("utf-8")[:150].decode("utf-8", errors="ignore").rstrip(" .")
    revision = (
        snapshot.revision if isinstance(snapshot, (ReportSnapshotV3, ReportSnapshotV4)) else 1
    )
    audit = "_审计快照" if export_format == "csv" and isinstance(snapshot, ReportSnapshot) else ""
    extension = "md" if export_format == "markdown" else export_format
    return f"{stem}_r{revision}{audit}.{extension}"
