"""Unified on-demand report generation over governed Smoke analytics."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from app.domain.analytics.narrative import render_template
from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.query_builder import build_analytics_query, restrict_plan_for_role
from app.domain.analytics.statistical import (
    StructuredAnalysisResult,
    analyze_rows,
    apply_structured_result_policy,
)
from app.domain.reporting.period_resolver import resolve_period
from app.domain.reporting.snapshot import (
    ReportJob,
    ReportRequest,
    ReportSnapshot,
    snapshot_content_hash,
)
from app.domain.reporting.template_registry import ReportTemplateRegistry
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
DEFAULT_SMOKE_DB = Path(__file__).resolve().parents[2] / "data" / "sales_smoke.db"


class AnalyticsPlanExecutor(Protocol):
    def execute(
        self,
        plan: AnalyticsQueryPlan,
        *,
        role: str,
        data_as_of: datetime,
    ) -> tuple[StructuredAnalysisResult, str]: ...


class SmokeAnalyticsPlanExecutor:
    """Adapter over Batch 3's existing plan/query/statistics policy functions."""

    def __init__(self, database_path: Path | str = DEFAULT_SMOKE_DB) -> None:
        self._database_path = Path(database_path).resolve()

    def execute(
        self,
        plan: AnalyticsQueryPlan,
        *,
        role: str,
        data_as_of: datetime,
    ) -> tuple[StructuredAnalysisResult, str]:
        permitted_plan, _ = restrict_plan_for_role(plan, role=role)
        query = build_analytics_query(permitted_plan)
        uri = f"file:{self._database_path.as_posix()}?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            rows = [list(row) for row in connection.execute(query.sql, query.params).fetchall()]
        result = analyze_rows(
            permitted_plan,
            columns=query.columns,
            rows=rows,
            source_query_id=query.query_id,
            generated_at=data_as_of,
            data_as_of=data_as_of,
        )
        result = apply_structured_result_policy(result, plan=permitted_plan, role=role)
        return result, render_template(result, permitted_plan)


class ReportService:
    def __init__(
        self,
        store: SqliteReportStore,
        *,
        analytics: AnalyticsPlanExecutor | None = None,
        templates: ReportTemplateRegistry | None = None,
        release_id: str | None = None,
        clock=None,
    ) -> None:
        self._store = store
        self._analytics = analytics or SmokeAnalyticsPlanExecutor()
        self._templates = templates or ReportTemplateRegistry()
        self._release_id = release_id
        self._clock = clock or (lambda: datetime.now(SHANGHAI))

    def create_job(self, request: ReportRequest) -> ReportJob:
        now = self._now()
        job = ReportJob(
            job_id=f"report-job-{uuid.uuid4()}",
            report_request=request,
            status="pending",
            created_at=now,
            updated_at=now,
        )
        return self._store.create_job(job)

    def run_job(self, job_id: str) -> None:
        job = self.get_job(job_id)
        running = job.model_copy(update={"status": "running", "updated_at": self._now()})
        self._store.update_job(running)
        try:
            snapshot = self.generate(job.report_request)
        except Exception as exc:
            failed = running.model_copy(
                update={
                    "status": "failed",
                    "error": str(exc)[:1000],
                    "updated_at": self._now(),
                }
            )
            self._store.update_job(failed)
            return
        succeeded = running.model_copy(
            update={
                "status": "succeeded",
                "report_id": snapshot.report_id,
                "error": None,
                "updated_at": self._now(),
            }
        )
        self._store.update_job(succeeded)

    def generate(self, request: ReportRequest) -> ReportSnapshot:
        template = self._templates.get(request.report_type, request.period_type)
        period = resolve_period(request.period_type, request.anchor_date)
        data_as_of = self._now()
        report_id = f"report-{uuid.uuid4()}"
        metrics: list[dict] = []
        charts: list[dict] = []
        tables: list[dict] = []
        narratives: list[str] = []
        source_query_ids: list[str] = []

        for spec in template.plans:
            plan = AnalyticsQueryPlan(
                plan_id=f"{report_id}:{spec.section_id}",
                analysis_type=spec.analysis_type,
                metric_ids=list(spec.metric_ids),
                dimension_ids=list(spec.dimension_ids),
                time_range=period.current,
                comparison=spec.comparison,
                top_n=spec.top_n,
                requested_by_role=request.requested_by_role,
            )
            result, narrative = self._analytics.execute(
                plan,
                role=request.requested_by_role,
                data_as_of=data_as_of,
            )
            metrics.append(
                {"section_id": spec.section_id, "items": result.model_dump(mode="json")["kpis"]}
            )
            charts.append(
                {"section_id": spec.section_id, "items": result.model_dump(mode="json")["charts"]}
            )
            tables.append(
                {"section_id": spec.section_id, "items": result.model_dump(mode="json")["tables"]}
            )
            narratives.append(f"## {spec.section_id}\n{narrative}")
            source_query_ids.extend(result.source_query_ids)

        narrative_text = "\n\n".join(narratives)
        content_hash = snapshot_content_hash(metrics, charts, tables, narrative_text)
        snapshot = ReportSnapshot(
            report_id=report_id,
            report_type=request.report_type,
            period_type=request.period_type,
            period_start=period.current.start,
            period_end=period.current.end,
            data_as_of=data_as_of,
            template_id=template.template_id,
            template_version=template.template_version,
            metrics_snapshot=metrics,
            charts_snapshot=charts,
            tables_snapshot=tables,
            narrative=narrative_text,
            source_query_ids=list(dict.fromkeys(source_query_ids)),
            release_id=self._release_id,
            created_at=data_as_of,
            created_by=request.requested_by,
            created_by_role=request.requested_by_role,
            content_hash=content_hash,
        )
        return self._store.save_snapshot(snapshot)

    def get_job(self, job_id: str) -> ReportJob:
        job = self._store.get_job(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def get_report(self, report_id: str) -> ReportSnapshot:
        snapshot = self._store.get_snapshot(report_id)
        if snapshot is None:
            raise KeyError(report_id)
        return snapshot

    def list_reports(self, report_type: str | None = None) -> list[ReportSnapshot]:
        return self._store.list_snapshots(report_type)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=SHANGHAI)
        return value.astimezone(SHANGHAI)
