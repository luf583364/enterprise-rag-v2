"""Unified on-demand report generation over governed Smoke analytics."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from threading import RLock
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.reporting.interaction_task_v1 import ReportInteractionTaskV1

from app.domain.analytics.narrative import render_template
from app.domain.analytics.metric_registry import metric_by_id
from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.query_builder import build_analytics_query, restrict_plan_for_role
from app.domain.analytics.statistical import (
    StructuredAnalysisResult,
    analyze_rows,
    apply_structured_result_policy,
)
from app.domain.analytics.source_version import file_source_version
from app.domain.agent_run.delivery import VerifiedReportJob
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.delivery_ports import ReportDeliverySnapshotProjectorPort
from app.domain.agent_run.snapshot import VerifiedAnalysisSnapshot
from app.domain.reporting.period_resolver import resolve_period
from app.domain.reporting.integrity import ReportSnapshotMetadata, ReportSnapshotReadResult
from app.domain.reporting.snapshot import (
    ReportJob,
    ReportRequest,
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.domain.reporting.goal_report_artifact import (
    GoalReportArtifactRequestV1,
    GoalReportArtifactResultV1,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.reporting.goal_report_artifact_service import (
    GoalReportArtifactScopeCheckerV1,
    GoalReportArtifactServiceV1,
)
from app.domain.reporting.template_registry import ReportTemplateRegistry
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.application.reporting.report_version_service import (
    ReportRenderIdentityV4,
    ReportVersionResult,
    ReportVersionService,
)

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
DEFAULT_SMOKE_DB = Path(__file__).resolve().parents[3] / "data" / "sales_smoke.db"


class ReportSnapshotConflict(ValueError):
    """A deterministic report ID resolved to different immutable content."""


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

    @property
    def source_version(self) -> str:
        return file_source_version(self._database_path)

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
        source_profile: str = "smoke",
        source_name: str = "Sales Smoke Dataset",
        source_limitations: list[str] | None = None,
        delivery_snapshot_projector: ReportDeliverySnapshotProjectorPort | None = None,
        goal_report_artifact_enabled: bool = False,
        goal_report_scope_checker: GoalReportArtifactScopeCheckerV1 | None = None,
        goal_report_audit_sink=None,
    ) -> None:
        self._store = store
        self._analytics = analytics or SmokeAnalyticsPlanExecutor()
        self._templates = templates or ReportTemplateRegistry()
        self._release_id = release_id
        self._clock = clock or (lambda: datetime.now(SHANGHAI))
        self._source_profile = source_profile
        self._source_name = source_name
        self._source_limitations = list(source_limitations or [])
        self._delivery_snapshot_projector = delivery_snapshot_projector
        self._versions_v4 = ReportVersionService(store)
        self._goal_report_artifacts = GoalReportArtifactServiceV1(
            store,
            enabled=goal_report_artifact_enabled,
            scope_checker=goal_report_scope_checker,
            clock=self._clock,
            audit_sink=goal_report_audit_sink,
        )
        # The legacy ReportJob table has no verified_snapshot_id column. Keep
        # this short-lived hand-off in memory until a separately reviewed
        # Alembic migration introduces durable VAS report jobs.
        self._verified_jobs: dict[str, tuple[VerifiedReportJob, VerifiedAnalysisSnapshot, str]] = {}
        self._interaction_tokens: dict[str, ExecutionCancellation] = {}
        self._interaction_lock = RLock()

    def start_interaction_task(
        self,
        *,
        request_id: str,
        actor_id: str,
        session_id: str,
        cancellation: ExecutionCancellation,
    ) -> None:
        with self._interaction_lock:
            existing = self._store.get_interaction_task(request_id, actor_id=actor_id)
            if existing is not None:
                raise ValueError("report interaction request already accepted")
            now = self._clock()
            self._store.save_interaction_task(
                ReportInteractionTaskV1(
                    request_id=request_id,
                    actor_id=actor_id,
                    session_id=session_id,
                    state="running",
                    created_at=now,
                    updated_at=now,
                )
            )
            self._interaction_tokens[request_id] = cancellation

    def get_interaction_task(
        self, request_id: str, *, actor_id: str
    ) -> ReportInteractionTaskV1 | None:
        with self._interaction_lock:
            task = self._store.get_interaction_task(request_id, actor_id=actor_id)
            if (
                task is not None
                and not task.terminal
                and request_id not in self._interaction_tokens
            ):
                task = task.model_copy(update={"state": "interrupted", "updated_at": self._clock()})
                self._store.save_interaction_task(task)
            return task

    def update_interaction_task(
        self, request_id: str, *, actor_id: str, state: str, analysis_ready: bool = False
    ) -> None:
        with self._interaction_lock:
            task = self._store.get_interaction_task(request_id, actor_id=actor_id)
            if task is None or task.terminal:
                return
            token = self._interaction_tokens.get(request_id)
            effective_state = "cancelled" if token is not None and token.is_cancelled else state
            updated = ReportInteractionTaskV1.model_validate(
                {
                    **task.model_dump(),
                    "state": effective_state,
                    "analysis_ready": task.analysis_ready or analysis_ready,
                    "updated_at": self._clock(),
                }
            )
            self._store.save_interaction_task(updated)
            if updated.terminal:
                self._interaction_tokens.pop(request_id, None)

    def cancel_interaction_task(
        self, request_id: str, *, actor_id: str
    ) -> ReportInteractionTaskV1 | None:
        with self._interaction_lock:
            task = self.get_interaction_task(request_id, actor_id=actor_id)
            if task is None or task.terminal:
                return task
            self._interaction_tokens[request_id].cancel("OWNER_REPORT_CANCELLED")
            self.update_interaction_task(request_id, actor_id=actor_id, state="cancelled")
            return self.get_interaction_task(request_id, actor_id=actor_id)

    def list_interaction_tasks(
        self, *, session_id: str, actor_id: str
    ) -> tuple[ReportInteractionTaskV1, ...]:
        return tuple(
            self.get_interaction_task(task.request_id, actor_id=actor_id)
            for task in self._store.list_interaction_tasks(session_id=session_id, actor_id=actor_id)
        )

    def retry_interaction_task(
        self, request_id: str, *, actor_id: str, cancellation: ExecutionCancellation
    ) -> None:
        with self._interaction_lock:
            task = self.get_interaction_task(request_id, actor_id=actor_id)
            if (
                task is None
                or task.state != "failed"
                or not task.analysis_ready
                or task.attempt >= 3
            ):
                raise ValueError("report artifact retry unavailable")
            retried = task.model_copy(
                update={
                    "state": "rendering",
                    "attempt": task.attempt + 1,
                    "updated_at": self._clock(),
                }
            )
            self._store.save_interaction_task(retried)
            self._interaction_tokens[request_id] = cancellation

    def create_goal_report_html(
        self,
        request: GoalReportArtifactRequestV1,
        actor: AuthorizationContext,
        *,
        remaining_duration_seconds: float = 10,
    ) -> GoalReportArtifactResultV1:
        return self._goal_report_artifacts.create(
            request,
            actor,
            remaining_duration_seconds=remaining_duration_seconds,
        )

    def read_goal_report_html(
        self,
        report_snapshot_id: str,
        actor: AuthorizationContext,
        *,
        action: str = "report.preview",
        format: str = "html",
    ):
        return self._goal_report_artifacts.read(
            report_snapshot_id, actor, action=action, format=format
        )

    def save_from_answer_view(
        self,
        view_model: AnswerViewModelV1,
        *,
        created_by: str,
        created_by_role: str,
    ) -> ReportSnapshot:
        """Persist a Delivery projection without re-entering Analysis or Execution."""

        projector = self._delivery_snapshot_projector
        if projector is None:
            from app.application.delivery.report_delivery_snapshot_v1 import (
                ReportDeliverySnapshotProjectorV1,
            )

            projector = ReportDeliverySnapshotProjectorV1()
        snapshot = projector.project(
            view_model,
            created_by=created_by,
            created_by_role=created_by_role,
            release_id=self._release_id,
        )
        try:
            return self._store.save_snapshot(snapshot)
        except ValueError:
            # Delivery projection IDs are deterministic. Reuse an immutable
            # snapshot only when a retry produced exactly the same content.
            existing = self._store.get_snapshot(snapshot.report_id)
            if existing is not None and existing.content_hash == snapshot.content_hash:
                return existing
            raise ReportSnapshotConflict(f"report snapshot identity conflict: {snapshot.report_id}")

    def save_snapshot_v3(self, snapshot: ReportSnapshotV3) -> ReportSnapshotV3:
        """Persist one already-frozen V3 snapshot without reopening Analysis or source data."""

        resolved = ReportSnapshotV3.model_validate(snapshot.model_dump())
        try:
            stored = self._store.save_snapshot(resolved)
        except ValueError:
            existing = self._store.get_snapshot(resolved.report_snapshot_id)
            if isinstance(existing, ReportSnapshotV3) and existing == resolved:
                return existing
            raise ReportSnapshotConflict(
                f"report snapshot identity conflict: {resolved.report_snapshot_id}"
            ) from None
        if not isinstance(stored, ReportSnapshotV3):
            raise TypeError("ReportSnapshotV3 store returned a legacy snapshot")
        return stored

    def save_snapshot_v4(
        self,
        snapshot: ReportSnapshotV4,
        *,
        canonical_html: bytes,
        template_id: str,
        template_version: str,
        renderer_version: str,
        runtime_retry_metadata: dict[str, object] | None = None,
    ) -> ReportVersionResult:
        """Persist one V4 payload only with its durable canonical HTML."""

        return self._versions_v4.persist_generated(
            snapshot,
            canonical_html=canonical_html,
            render_identity=ReportRenderIdentityV4(
                template_id=template_id,
                template_version=template_version,
                renderer_version=renderer_version,
            ),
            runtime_retry_metadata=runtime_retry_metadata,
        )

    def set_snapshot_v4_archived(
        self,
        report_snapshot_id: str,
        *,
        actor_id: str,
        archived: bool,
    ) -> None:
        self._versions_v4.set_archived(
            report_snapshot_id,
            actor_id=actor_id,
            archived=archived,
            changed_at=self._now(),
        )

    def get_snapshot_v4_canonical_html(
        self,
        report_snapshot_id: str,
        *,
        revision: int | None = None,
        actor_id: str | None = None,
    ) -> bytes:
        content = self._store.get_canonical_html_v4(
            report_snapshot_id,
            revision=revision,
            actor_id=actor_id,
        )
        if content is None:
            raise KeyError(report_snapshot_id)
        return content

    def get_snapshot_v4_by_request_id(
        self,
        request_id: str,
        *,
        actor_id: str,
    ) -> ReportSnapshotV4 | None:
        return self._store.get_snapshot_v4_by_request_id(
            request_id,
            actor_id=actor_id,
        )

    def get_snapshot_v4_version(
        self,
        report_snapshot_id: str,
        *,
        revision: int,
    ) -> ReportSnapshotV4:
        snapshot = self._store.get_snapshot_v4(report_snapshot_id, revision=revision)
        if snapshot is None:
            raise KeyError(report_snapshot_id)
        return snapshot

    def create_verified_job(
        self,
        snapshot: VerifiedAnalysisSnapshot,
        *,
        report_type: str = "analysis_result",
    ) -> VerifiedReportJob:
        job = VerifiedReportJob(
            verified_snapshot_id=snapshot.verified_snapshot_id, status="pending"
        )
        self._verified_jobs[job.job_id] = (job, snapshot, report_type)
        return job

    def run_verified_job(
        self,
        job_id: str,
        *,
        created_by: str = "system",
        created_by_role: str = "system",
    ) -> VerifiedReportJob:
        job, snapshot, report_type = self._verified_jobs[job_id]
        running = job.model_copy(update={"status": "running"})
        self._verified_jobs[job_id] = (running, snapshot, report_type)
        try:
            report = self.generate_from_verified_snapshot(
                snapshot,
                report_type=report_type,
                created_by=created_by,
                created_by_role=created_by_role,
            )
        except Exception as exc:
            failed = running.model_copy(update={"status": "failed", "error": str(exc)[:1000]})
            self._verified_jobs[job_id] = (failed, snapshot, report_type)
            return failed
        succeeded = running.model_copy(
            update={"status": "succeeded", "report_id": report.report_id}
        )
        self._verified_jobs[job_id] = (succeeded, snapshot, report_type)
        return succeeded

    def generate_from_verified_snapshot(
        self,
        snapshot: VerifiedAnalysisSnapshot,
        *,
        report_type: str,
        created_by: str,
        created_by_role: str,
    ) -> ReportSnapshot:
        """Persist a report projection without invoking AnalyticsPlanExecutor."""

        created_at = self._now()
        metrics = [{"section_id": "verified_analysis", "items": snapshot.kpis}]
        charts = [{"section_id": "verified_analysis", "items": snapshot.chart_specs}]
        tables = [{"section_id": "verified_analysis", "items": snapshot.table_previews}]
        narrative = "\n".join(claim.text for claim in snapshot.verified_claims)
        report = ReportSnapshot(
            report_id=f"report-{uuid.uuid4()}",
            report_type=report_type,
            period_type="custom",
            period_start=min(
                claim.period_start for claim in snapshot.verified_claims if claim.period_start
            ),
            period_end=max(
                claim.period_end for claim in snapshot.verified_claims if claim.period_end
            ),
            data_as_of=snapshot.data_as_of,
            template_id="verified_analysis_snapshot",
            template_version=snapshot.version,
            metrics_snapshot=metrics,
            charts_snapshot=charts,
            tables_snapshot=tables,
            narrative=narrative,
            source_query_ids=[],
            source_snapshot={
                "verified_snapshot_id": snapshot.verified_snapshot_id,
                "verified_snapshot_hash": snapshot.content_hash,
                "data_as_of": snapshot.data_as_of.isoformat(),
            },
            created_at=created_at,
            created_by=created_by,
            created_by_role=created_by_role,
            content_hash="pending",
        )
        return self._store.save_snapshot(
            report.model_copy(
                update={
                    "content_hash": snapshot_content_hash(
                        metrics,
                        charts,
                        tables,
                        narrative,
                        report_governance_snapshot(report),
                    )
                }
            )
        )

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
        plans_snapshot: list[dict] = []
        detail_projection: list[dict] = []
        metric_versions: dict[str, str] = {}
        trace_id = f"report-trace-{uuid.uuid4()}"

        for spec in template.plans:
            if self._source_profile == "validation_snapshot" and any(
                dimension != "time" for dimension in spec.dimension_ids
            ):
                continue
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
            plans_snapshot.append(plan.model_dump(mode="json"))
            detail_projection.append(
                {"section_id": spec.section_id, "items": result.model_dump(mode="json")["tables"]}
            )
            for metric_id in spec.metric_ids:
                definition = metric_by_id(metric_id)
                metric_versions[metric_id] = (
                    f"{definition.status}:{definition.owner_decision_ref or 'unconfirmed'}"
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
            plans_snapshot=plans_snapshot,
            detail_projection=detail_projection,
            source_snapshot={
                "source_profile": self._source_profile,
                "source_name": self._source_name,
                "source_version": getattr(self._analytics, "source_version", "unknown"),
                "data_as_of": data_as_of.isoformat(),
                "limitations": self._source_limitations,
            },
            metric_versions=metric_versions,
            trace_id=trace_id,
            release_id=self._release_id,
            created_at=data_as_of,
            created_by=request.requested_by,
            created_by_role=request.requested_by_role,
            content_hash="pending",
        )
        content_hash = snapshot_content_hash(
            metrics,
            charts,
            tables,
            narrative_text,
            report_governance_snapshot(snapshot),
        )
        snapshot = snapshot.model_copy(update={"content_hash": content_hash})
        return self._store.save_snapshot(snapshot)

    def freeze_analysis(self, payload, *, created_by: str = "api-user") -> ReportSnapshot:
        """Persist one already-computed analysis; never execute its plan again."""

        created_at = self._now()
        result_json = payload.result.model_dump(mode="json")
        plan_json = payload.plan.model_dump(mode="json")
        metrics = [{"section_id": "analysis", "items": result_json["kpis"]}]
        charts = [{"section_id": "analysis", "items": result_json["charts"]}]
        tables = [
            {"section_id": "analysis", "items": result_json["tables"]},
            {
                "section_id": "details",
                "items": [
                    {
                        "title": "范围内明细",
                        "columns": payload.detail.columns,
                        "rows": payload.detail.rows,
                    }
                ],
            },
        ]
        metric_versions: dict[str, str] = {}
        for metric_id in payload.plan.metric_ids:
            definition = metric_by_id(metric_id)
            metric_versions[metric_id] = (
                f"{definition.status}:{definition.owner_decision_ref or 'unconfirmed'}"
            )
        snapshot = ReportSnapshot(
            report_id=f"report-{uuid.uuid4()}",
            report_type="analysis_result",
            period_type=payload.plan.time_range.period_type,
            period_start=payload.plan.time_range.start,
            period_end=payload.plan.time_range.end,
            data_as_of=payload.result.data_as_of,
            template_id="analysis_result",
            template_version="1.0",
            metrics_snapshot=metrics,
            charts_snapshot=charts,
            tables_snapshot=tables,
            narrative=payload.narrative,
            source_query_ids=payload.result.source_query_ids,
            plans_snapshot=[plan_json],
            detail_projection=[
                {
                    "columns": payload.detail.columns,
                    "rows": payload.detail.rows,
                    "total_rows": payload.detail.total_rows,
                }
            ],
            source_snapshot={
                **payload.source.model_dump(mode="json"),
                "source_version": payload.detail.source_version,
                "data_as_of": payload.result.data_as_of.isoformat(),
                "knowledge_enrichment": result_json.get("knowledge_enrichment"),
                "analysis_trace": result_json.get("analysis_trace"),
            },
            metric_versions=metric_versions,
            trace_id=payload.trace_id,
            release_id=self._release_id,
            created_at=created_at,
            created_by=created_by,
            created_by_role=payload.role,
            content_hash="pending",
        )
        snapshot = snapshot.model_copy(
            update={
                "content_hash": snapshot_content_hash(
                    metrics,
                    charts,
                    tables,
                    payload.narrative,
                    report_governance_snapshot(snapshot),
                )
            }
        )
        return self._store.save_snapshot(snapshot)

    def get_job(self, job_id: str) -> ReportJob:
        job = self._store.get_job(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def get_report(self, report_id: str) -> ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4:
        snapshot = self._store.get_snapshot(report_id)
        if snapshot is None:
            raise KeyError(report_id)
        return snapshot

    def get_report_metadata(self, report_id: str) -> ReportSnapshotMetadata:
        metadata = self._store.get_snapshot_metadata(report_id)
        if metadata is None:
            raise KeyError(report_id)
        return metadata

    def list_report_metadata(
        self,
        report_type: str | None = None,
    ) -> list[ReportSnapshotMetadata]:
        return self._store.list_snapshot_metadata(report_type)

    def list_report_results(
        self,
        report_ids: tuple[str, ...],
    ) -> list[ReportSnapshotReadResult]:
        return self._store.list_snapshot_results(report_ids=report_ids)

    def list_reports(
        self, report_type: str | None = None
    ) -> list[ReportSnapshot | ReportSnapshotV3 | ReportSnapshotV4]:
        return self._store.list_snapshots(report_type)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=SHANGHAI)
        return value.astimezone(SHANGHAI)
