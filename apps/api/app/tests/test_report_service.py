from datetime import UTC, date, datetime

from app.application.reporting.report_service import ReportService
from app.domain.agent_run.claims import AnalysisClaim, VerifiedAnalysisSnapshot


class _Store:
    def __init__(self) -> None:
        self.saved = []

    def save_snapshot(self, snapshot):
        self.saved.append(snapshot)
        return snapshot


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
        chart_specs=[],
        table_previews=[],
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
        content_hash="hash-1",
    )


def test_verified_report_projection_never_invokes_analytics_executor() -> None:
    service = ReportService(
        _Store(),
        analytics=object(),
        clock=lambda: datetime(2021, 1, 1, tzinfo=UTC),
    )

    report = service.generate_from_verified_snapshot(
        _snapshot(), report_type="monthly", created_by="analyst", created_by_role="analyst"
    )

    assert report.source_snapshot["verified_snapshot_id"] == "vas-1"
    assert report.metrics_snapshot[0]["items"] == [{"id": "sales", "value": 100}]
