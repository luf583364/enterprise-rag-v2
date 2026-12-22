"""Real governed Goal execution freezes only verified HTML, using fake sources."""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.data_services.db_service import DbService
from app.application.evidence.goal_business_evidence import build_goal_business_evidence
from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.reporting.goal_report_artifact_service import (
    GoalReportArtifactDenied,
    GoalReportArtifactUnavailable,
)
from app.application.delivery.goal_report_html import render_goal_report_html
from app.application.execution.plan_executor import PlanExecutor
from app.application.reporting.report_service import ReportService
from app.domain.agent_run.goal_business_analysis import analyze_goal_business
from app.domain.agent_run.goal_business_delivery import project_goal_business
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.identity.models import UserStatus
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.reporting.goal_report_artifact import (
    GoalReportArtifactRequestV1,
    GoalReportSnapshotV1,
)
from app.domain.reporting.integrity import ReportSnapshotIntegrityError
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import GoalReportArtifactRow
from app.tests.test_goal_database_query_access import NOW, _case
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item
from app.tests.audit_fakes import RecordingAuditSink


class ScopeChecker:
    def __init__(self):
        self.calls = []
        self.revoked = False
        self.deny_call = None

    def require_current_scope(self, *, actor, snapshot, action):
        self.calls.append((actor.actor_id, snapshot.report_snapshot_id, action))
        if self.revoked or self.deny_call == len(self.calls):
            raise PermissionError("private source authority detail")


async def report_case(
    tmp_path,
    *,
    failed_dependency=False,
    display_override=None,
    actor_context=None,
    access_factory=None,
    authorization=None,
    now=None,
    missing_fields=(),
    truncated=False,
):
    at = now or NOW
    source = None
    if display_override is not None:
        source = DbService(
            InMemorySqlExecutor(
                {
                    ("sales_order", "RD0792504250068"): [[display_override]],
                    ("sales_order", "RD87654321"): [["RD87654321"]],
                }
            ),
            catalog=build_query_catalog(
                _config_with_catalog(_order_catalog_item(roles=["viewer"]))
            ),
            observability_sink=RecordingAuditSink(),
        )
    handoff, context, tool, _, _, compilation = _case(
        two_orders=True,
        include_report=True,
        service=source,
        actor_context=actor_context,
        access_factory=access_factory,
        now=at,
    )
    query = tool._service.query

    def with_gaps(*args, **kwargs):
        result = query(*args, **kwargs, requested_fields=list(missing_fields))
        if truncated:
            result = result.model_copy(update={"warnings": [*result.warnings, "result_truncated"]})
        return result

    tool._service.query = with_gaps
    bound = await tool.bind_request(context, handoff)
    batch = await PlanExecutor(
        (), goal_tools=(bound.tool,), goal_execution_enabled=True, clock=lambda: at
    ).execute_goals(context)
    if failed_dependency:
        failed = GoalToolResultV1.build(
            **{
                **batch.results[1].model_dump(exclude={"content_hash", "schema_version"}),
                "status": "failed",
                "typed_payload": None,
                "source_versions": {},
                "error_code": "TEST_FAILURE",
            }
        )
        batch = GoalExecutionBatchV1.build(
            **{
                **batch.model_dump(
                    exclude={"content_hash", "schema_version", "disposition", "results"}
                ),
                "results": (batch.results[0], failed),
            }
        )
    status = build_goal_evidence_status_batch(
        handoff.route, compilation, batch, handoff.grant, assessed_at=at
    )
    evidence = build_goal_business_evidence(
        handoff, compilation, batch, tool._factory, assessed_at=at
    )
    business = project_goal_business(
        analyze_goal_business(evidence, handoff.route, handoff.grant, analyzed_at=at),
        handoff.grant,
        projected_at=at,
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        report_enabled=True,
        projected_at=at,
    )
    request = GoalReportArtifactRequestV1.build(
        composite=composite,
        report_goal_id=handoff.route.goals[-1].goal_id,
        actor_context=handoff.envelope.actor_context,
        runtime_snapshot=handoff.envelope.runtime_snapshot,
        compilation=compilation,
        execution_batch=batch,
        requested_at=at,
    )
    engine = make_engine(f"sqlite:///{tmp_path / 'goal-report.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteReportStore(sessions)
    actor = authorization or AuthorizationContext(
        actor_id=handoff.grant.actor_id,
        actor_username="synthetic-actor",
        user_status=UserStatus.ACTIVE,
        role_keys=("viewer",),
        capability_keys=frozenset({"report.generate", "report.read", "report.export"}),
        authorization_revision=12,
    )
    checker = ScopeChecker()
    service = ReportService(
        store,
        clock=lambda: at,
        goal_report_artifact_enabled=True,
        goal_report_scope_checker=checker,
        goal_report_audit_sink=lambda _request, _result, _actor: None,
    )
    return request, actor, service, store, checker, sessions, engine


@pytest.mark.anyio
async def test_goal_report_ready_only_after_atomic_html_and_restores_exact_snapshot(tmp_path):
    request, actor, service, store, checker, sessions, _ = await report_case(tmp_path)
    result = service.create_goal_report_html(request, actor)
    assert result.outcome == "ready" and result.artifact.format == "html"
    stored = service.read_goal_report_html(
        result.artifact.report_snapshot_id, actor, action="report.export"
    )
    html = stored.canonical_html.decode("utf-8")
    assert stored.artifact == result.artifact
    assert stored.snapshot.data_as_of is None
    assert (
        stored.snapshot.source_goal_ids
        == request.composite.route_plan.goals[-1].depends_on_goal_ids
    )
    assert stored.snapshot.citation_catalog == request.composite.citation_catalog
    assert (
        "RD0792504250068" in html and "RD87654321" in html and "【1】" in html and "【2】" in html
    )
    assert "报告生成时间" in html and "报告级统一业务时点：未知" in html
    assert "sales_analysis" not in html and "授权" not in html  # No technical grant content.
    assert stored.snapshot.input == request
    assert [call[2] for call in checker.calls] == ["report.generate"] * 3 + ["report.export"]
    service._clock = lambda: NOW + timedelta(seconds=1)
    service._goal_report_artifacts._clock = service._clock
    replay = service.create_goal_report_html(request, actor)
    assert replay == result
    assert store.read_goal_report_html(result.artifact.report_snapshot_id, actor_id="other") is None
    with sessions() as session:
        assert len(session.scalars(select(GoalReportArtifactRow)).all()) == 1
    for format in ("pdf", "csv", "xlsx"):
        with pytest.raises(GoalReportArtifactUnavailable, match="FORMAT_UNAVAILABLE"):
            service.read_goal_report_html(result.artifact.report_snapshot_id, actor, format=format)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault",
    ["disabled", "checker_missing", "revoked", "timeout", "oversize", "renderer", "commit_denied"],
)
async def test_goal_report_failures_have_no_ready_artifact_or_half_row(tmp_path, fault):
    request, actor, service, _, checker, sessions, _ = await report_case(tmp_path)
    helper = service._goal_report_artifacts
    if fault == "disabled":
        helper._enabled = False
    elif fault == "checker_missing":
        helper._checker = None
    elif fault == "revoked":
        checker.revoked = True
    elif fault == "timeout":
        helper._duration = 0
    elif fault == "oversize":
        helper._renderer = lambda _snapshot: b"x" * (10 * 1024 * 1024 + 1)
    elif fault == "renderer":

        def broken(_snapshot):
            raise ValueError("private renderer details")

        helper._renderer = broken
    else:
        checker.deny_call = 3  # After INSERT/flush, before COMMIT: must roll back.
    result = service.create_goal_report_html(request, actor)
    assert result.outcome != "ready" and result.artifact is None
    assert "private" not in result.reason_code
    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []


@pytest.mark.anyio
async def test_report_failed_dependency_stays_blocked_without_snapshot(tmp_path):
    request, actor, service, _, checker, sessions, _ = await report_case(
        tmp_path, failed_dependency=True
    )
    result = service.create_goal_report_html(request, actor)
    assert result.outcome == "blocked" and result.artifact is None
    assert not checker.calls
    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []


@pytest.mark.anyio
@pytest.mark.parametrize("gap", ["missing_fields", "truncated"])
async def test_report_known_incomplete_dependency_stays_blocked_without_snapshot(tmp_path, gap):
    request, actor, service, _, checker, sessions, _ = await report_case(
        tmp_path,
        missing_fields=("采购单价", "采购总额") if gap == "missing_fields" else (),
        truncated=gap == "truncated",
    )
    assert request.composite.outcome == "partial"
    assert "RD0792504250068" in request.composite.text
    assert request.composite.citation_catalog
    result = service.create_goal_report_html(request, actor)
    assert result.outcome == "blocked" and result.artifact is None
    assert not checker.calls
    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []


@pytest.mark.anyio
async def test_report_download_current_authority_and_stored_hash_are_required(tmp_path):
    request, actor, service, _, checker, sessions, engine = await report_case(tmp_path)
    artifact = service.create_goal_report_html(request, actor).artifact
    checker.revoked = True
    with pytest.raises(GoalReportArtifactDenied):
        service.read_goal_report_html(artifact.report_snapshot_id, actor)
    checker.revoked = False
    with pytest.raises(GoalReportArtifactDenied):
        service.read_goal_report_html(
            artifact.report_snapshot_id, replace(actor, capability_keys=frozenset())
        )
    with pytest.raises(KeyError):
        service.read_goal_report_html(artifact.report_snapshot_id, replace(actor, actor_id="other"))
    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER trg_goal_report_artifacts_no_update"))
    with sessions() as session:
        row = session.scalar(select(GoalReportArtifactRow))
        row.canonical_html = b"corrupted"
        session.commit()
    with pytest.raises(ReportSnapshotIntegrityError):
        service.read_goal_report_html(artifact.report_snapshot_id, actor)


def test_undated_content_cannot_satisfy_a_complete_report_dependency():
    from types import SimpleNamespace as View
    from app.domain.reporting.goal_report_artifact import _parts, GoalReportDependencyBlocked

    report = View(goal_id="report", depends_on_goal_ids=("source",))
    composite = View(
        outcome="partial",
        report_enabled=True,
        route_plan=View(goals=(report,)),
        status=View(entries=(View(goal_id="report", execution_disposition="delivery_only"),)),
        knowledge_request=View(
            analysis_batch=View(
                entries=(
                    View(
                        goal_id="source",
                        outcome="verified",
                        limitation_codes=("DOCUMENT_CONTENT_DATE_UNREVIEWED",),
                    ),
                )
            )
        ),
        catalog=None,
        business=None,
    )
    with pytest.raises(GoalReportDependencyBlocked, match="GOAL_REPORT_DEPENDENCIES_NOT_READY"):
        _parts(View(composite=composite, report_goal_id="report"))


@pytest.mark.anyio
async def test_report_renderer_fully_escapes_verified_order_display_values(tmp_path):
    request, _, _, _, _, _, _ = await report_case(
        tmp_path, display_override="<script>alert('x')</script> &"
    )
    html = render_goal_report_html(GoalReportSnapshotV1.freeze(request, frozen_at=NOW)).decode(
        "utf-8"
    )
    assert "<script>" not in html and "&lt;script&gt;" in html and "&amp;" in html
    assert "<img" not in html and "href=" not in html


@pytest.mark.anyio
async def test_report_closure_rejects_scope_runtime_actor_and_source_goal_tampering(tmp_path):
    request, _, _, _, _, _, _ = await report_case(tmp_path)
    for updates in (
        {"actor_context": request.actor_context.model_copy(update={"actor_id": "other"})},
        {"runtime_snapshot": request.runtime_snapshot.model_copy(update={"release_id": "other"})},
        {"report_goal_id": request.composite.route_plan.goals[0].goal_id},
    ):
        with pytest.raises(ValueError, match="INPUT_LINEAGE"):
            GoalReportArtifactRequestV1.build(
                **{
                    **{
                        key: value
                        for key, value in request
                        if key not in {"schema_version", "content_hash"}
                    },
                    **updates,
                }
            )
    snapshot = GoalReportSnapshotV1.freeze(request, frozen_at=NOW)
    with pytest.raises(ValueError):
        GoalReportSnapshotV1.model_validate(
            {**snapshot.model_dump(mode="json"), "data_as_of": NOW.isoformat()}
        )
    with pytest.raises(ValueError, match="SNAPSHOT_NOT_CLOSED"):
        GoalReportSnapshotV1.model_validate(
            {**snapshot.model_dump(mode="json"), "source_goal_ids": [snapshot.source_goal_ids[0]]}
        )
    from app.domain.agent_run.goal_business_analysis import GoalBusinessAnalysisBatchV1

    analysis = request.composite.business.analysis
    entry = analysis.entries[0]
    forged_record = entry.payload.records[0].model_copy(
        update={"values": {"ORDERNUM": "RD99999999"}}
    )
    forged_entry = entry.model_copy(
        update={"payload": entry.payload.model_copy(update={"records": (forged_record,)})}
    )
    forged_analysis = GoalBusinessAnalysisBatchV1.build(
        **{
            **analysis.model_dump(exclude={"schema_version", "content_hash", "entries"}),
            "entries": (forged_entry, *analysis.entries[1:]),
        }
    )
    composite = GoalCompositeDeliveryProjectionV1.build(
        **{
            **{
                key: value
                for key, value in request.composite
                if key not in {"schema_version", "content_hash", "text", "outcome", "business"}
            },
            "business": project_goal_business(
                forged_analysis, request.composite.grant, projected_at=NOW
            ),
        }
    )
    with pytest.raises(ValueError, match="ORDER_SOURCE_MISMATCH"):
        GoalReportArtifactRequestV1.build(
            **{
                **{
                    key: value
                    for key, value in request
                    if key not in {"schema_version", "content_hash", "composite"}
                },
                "composite": composite,
            }
        )


@pytest.mark.anyio
async def test_report_audit_is_required_before_returning_ready_and_retry_can_recover(tmp_path):
    request, actor, service, _, _, sessions, _ = await report_case(tmp_path)
    helper = service._goal_report_artifacts
    helper._audit_sink = None
    assert service.create_goal_report_html(request, actor).outcome == "unavailable"
    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []

    def failed_audit(_request, _result, _actor):
        raise RuntimeError("private audit storage failure")

    helper._audit_sink = failed_audit
    result = service.create_goal_report_html(request, actor)
    assert result.outcome == "failed" and result.artifact is None and "AUDIT" in result.reason_code
    with sessions() as session:
        assert len(session.scalars(select(GoalReportArtifactRow)).all()) == 1
    audits = []
    helper._audit_sink = lambda request, result, actor: audits.append((request, result, actor))
    ready = service.create_goal_report_html(request, actor)
    assert ready.outcome == "ready" and audits == [(request, ready, actor)]


@pytest.mark.anyio
async def test_shared_report_budget_cannot_be_restarted_for_next_artifact(tmp_path):
    request, actor, service, _, checker, sessions, _ = await report_case(tmp_path)
    result = service.create_goal_report_html(request, actor, remaining_duration_seconds=0)
    assert result.outcome == "failed" and result.reason_code == "GOAL_REPORT_TIMEOUT"
    assert not checker.calls
    with sessions() as session:
        assert session.scalars(select(GoalReportArtifactRow)).all() == []
