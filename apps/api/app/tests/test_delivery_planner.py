from datetime import UTC, date, datetime
from types import SimpleNamespace

from app.application.delivery.delivery_planner import DeliveryPlanner
from app.domain.agent_run.claims import AnalysisClaim, VerifiedAnalysisSnapshot
from app.domain.agent_run.delivery import VerifiedReportJob
from app.domain.agent_run.understanding import DeliverableSpec


def _snapshot() -> VerifiedAnalysisSnapshot:
    return VerifiedAnalysisSnapshot(
        verified_snapshot_id="vas-1",
        plan_id="plan-1",
        verified_claims=[
            AnalysisClaim(
                claim_id="claim-1",
                claim_type="numeric_fact",
                text="销售额为100",
                metric_id="sales",
                numeric_value=100,
                evidence_ids=["evidence-1"],
                entity_refs=[],
                period_start=date(2020, 1, 1),
                period_end=date(2020, 12, 31),
                data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
                status="verified",
            )
        ],
        evidence_item_ids=["evidence-1"],
        kpis=[{"id": "sales", "value": 100}],
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
        content_hash="hash-1",
    )


def test_inline_analysis_offers_report_without_creating_a_job() -> None:
    bundle = DeliveryPlanner().plan(
        _snapshot(),
        DeliverableSpec(response_mode="inline_analysis", report_mode="offer"),
    )

    assert bundle.status == "ready"
    assert bundle.inline is not None
    assert bundle.report is None
    assert bundle.actions[0].action_type == "generate_full_report"
    assert bundle.actions[0].verified_snapshot_id == "vas-1"


def test_explicit_report_creates_job_but_keeps_inline_analysis_available() -> None:
    report_service = SimpleNamespace(
        create_verified_job=lambda snapshot, **kwargs: VerifiedReportJob(
            job_id="job-1", verified_snapshot_id=snapshot.verified_snapshot_id, status="pending"
        )
    )
    bundle = DeliveryPlanner(report_service=report_service).plan(
        _snapshot(),
        DeliverableSpec(
            response_mode="analysis_and_report", report_mode="auto", report_type="monthly"
        ),
    )

    assert bundle.status == "report_running"
    assert bundle.inline is not None
    assert bundle.report.job_id == "job-1"
