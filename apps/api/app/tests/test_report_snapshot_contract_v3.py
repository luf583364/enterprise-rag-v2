from __future__ import annotations

from datetime import date
import io
import inspect
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from app.application.delivery.report_snapshot_v3_export import ReportSnapshotV3ExportService
from app.application.delivery.report_snapshot_v3_projection import (
    ReportSnapshotV3RenderModelBuilder,
)
from app.domain.analytics.metric_registry import governed_metric_by_id
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import DimensionRefV2, MetricRefV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2, _ReportSnapshotPayloadV2
from app.domain.reporting.snapshot_v3 import (
    FIXED_LOGISTICS_METRIC_IDS,
    FIXED_SALES_MONTHLY_METRIC_IDS,
    REPORT_SNAPSHOT_V3_SCHEMA_VERSION,
    CreatorProvenanceV3,
    ReportSnapshotV3,
    ReportingPeriodV3,
    require_fixed_report_metric_set,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.domain.reporting.integrity import ReportSnapshotIntegrityError
from app.tests.test_report_snapshot_contract_v2 import _freeze as _freeze_v2
from app.tests.test_report_snapshot_contract_v2 import _sources
from app.tests.test_governed_sales_delivery import _analysis_output, _deliver
import app.tests.test_governed_monthly_sales_execution as monthly_sales_fixture


def _freeze_v3(*, report_kind="fixed_sales_monthly") -> ReportSnapshotV3:
    original_directive = monthly_sales_fixture._directive

    def full_month_directive():
        return original_directive().model_copy(update={"time_scope": "2022-06-01/2022-06-30"})

    directive_patch = patch.object(
        monthly_sales_fixture,
        "_directive",
        full_month_directive,
    )
    directive_patch.start()
    try:
        output = _analysis_output()
        _, _, base = _deliver(output)
        assert base is not None and output.verified_snapshot is not None
        verified = output.verified_snapshot
        directive = verified.analysis_input.directive
        period = ReportingPeriodV3(
            period_start=date(2022, 6, 1),
            period_end=date(2022, 6, 30),
            timezone=base.answer_view.timezone,
            period_label="2022年6月",
            source_refs=(directive.to_ref(),),
        )
        creator = CreatorProvenanceV3(
            actor_ref=base.request_ref.actor_id,
            role_id="analyst",
            role_version="identity-role.v1",
            authorization_ref=output.scope_grant_ref,
            created_at=base.frozen_at,
        )
        return ReportSnapshotV3.freeze(
            report_snapshot_id="report-snapshot-v3-sales-2022-06",
            report_kind=report_kind,
            reporting_period=period,
            creator_provenance=creator,
            base_snapshots=(base,),
            analysis_outputs=(output,),
            verified_analysis_snapshots=(verified,),
            analysis_directives=(directive,),
        )
    finally:
        directive_patch.stop()


def test_v3_freezes_period_creator_analysis_versions_and_limitations() -> None:
    report = _freeze_v3()
    restored = ReportSnapshotV3.model_validate_json(report.model_dump_json())

    assert restored == report
    assert report.schema_version == REPORT_SNAPSHOT_V3_SCHEMA_VERSION
    assert report.reporting_period.period_start == date(2022, 6, 1)
    assert report.reporting_period.period_end == date(2022, 6, 30)
    assert report.creator_provenance.role_id == "analyst"
    assert report.verified_analysis_snapshot_refs == (
        report.base_snapshots[0].verified_analysis_snapshot_ref,
    )
    assert (
        report.data_profile_refs == report.base_snapshots[0].runtime_ref.runtime_data_profile_refs
    )
    assert report.data_as_of == report.base_snapshots[0].data_as_of
    assert {item.metric_id for item in report.metric_definition_versions} == {
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    }
    assert report.dimension_definition_versions[0].dimension_id == "sales_month"
    assert report.to_ref().artifact_hash == report.content_hash


def test_v3_persists_in_existing_report_store_and_revalidates_hash(tmp_path) -> None:
    report = _freeze_v3()
    engine = make_engine(f"sqlite:///{(tmp_path / 'report-v3.db').as_posix()}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))

    assert store.save_snapshot(report) == report
    assert store.get_snapshot(report.report_snapshot_id) == report
    assert store.list_snapshots("sales_summary") == [report]

    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_snapshots SET content_hash = ? WHERE report_id = ?",
            ("0" * 64, report.report_snapshot_id),
        )
    with pytest.raises(ReportSnapshotIntegrityError) as failure:
        store.get_snapshot(report.report_snapshot_id)
    assert failure.value.reason_code == "IMMUTABLE_FIELD_MUTATED"


def test_v3_tamper_period_and_creator_mismatches_fail_closed() -> None:
    report = _freeze_v3()
    payload = report.model_dump(mode="json")
    payload["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        ReportSnapshotV3.model_validate(payload)

    with pytest.raises(ValidationError, match="complete calendar month"):
        ReportingPeriodV3(
            period_start=date(2022, 6, 2),
            period_end=date(2022, 6, 30),
            timezone="Asia/Shanghai",
            period_label="invalid",
            source_refs=report.reporting_period.source_refs,
        )

    wrong_creator = report.creator_provenance.model_copy(update={"actor_ref": "other-actor"})
    values = report.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "creator_provenance"},
    )
    with pytest.raises(ValidationError, match="creator actor mismatch"):
        ReportSnapshotV3(
            **values,
            creator_provenance=wrong_creator,
            content_hash=report.content_hash,
        )


def test_fixed_report_profiles_reject_arbitrary_or_incomplete_metric_sets() -> None:
    require_fixed_report_metric_set(
        "fixed_sales_monthly",
        frozenset(FIXED_SALES_MONTHLY_METRIC_IDS),
    )
    require_fixed_report_metric_set(
        "fixed_sales_logistics_parallel",
        frozenset(FIXED_SALES_MONTHLY_METRIC_IDS | FIXED_LOGISTICS_METRIC_IDS),
    )
    with pytest.raises(ValueError, match="unapproved metric"):
        require_fixed_report_metric_set(
            "fixed_sales_monthly",
            frozenset({"customer_top_n"}),
        )
    with pytest.raises(ValueError, match="exact approved metric set"):
        require_fixed_report_metric_set(
            "fixed_sales_logistics_parallel",
            frozenset(FIXED_SALES_MONTHLY_METRIC_IDS),
        )
    with pytest.raises(ValueError, match="exact approved metric set"):
        require_fixed_report_metric_set(
            "fixed_sales_monthly",
            frozenset(FIXED_LOGISTICS_METRIC_IDS),
        )
    with pytest.raises(ValueError, match="exact approved metric set"):
        _freeze_v3(report_kind="fixed_sales_logistics_parallel")

    answer, plan, output, verified, catalog, directive = _sources()
    base = _freeze_v2()
    period = ReportingPeriodV3(
        period_start=date(2022, 6, 1),
        period_end=date(2022, 6, 30),
        timezone=answer.timezone,
        period_label="2022年6月",
        source_refs=(directive.to_ref(),),
    )
    creator = CreatorProvenanceV3(
        actor_ref=base.request_ref.actor_id,
        role_id="analyst",
        role_version="identity-role.v1",
        authorization_ref=output.scope_grant_ref,
        created_at=base.frozen_at,
    )
    with pytest.raises(ValueError, match="exact approved metric set"):
        ReportSnapshotV3.freeze(
            report_snapshot_id="single-metric-must-not-be-monthly-report",
            report_kind="fixed_sales_monthly",
            reporting_period=period,
            creator_provenance=creator,
            base_snapshots=(base,),
            analysis_outputs=(output,),
            verified_analysis_snapshots=(verified,),
            analysis_directives=(directive,),
        )


def test_v3_projection_reuses_exact_frozen_values_and_provenance() -> None:
    report = _freeze_v3()
    builder = ReportSnapshotV3RenderModelBuilder()
    first = builder.build(report)
    second = builder.build(report)

    assert first == second
    assert first.report.snapshot_content_hash == report.content_hash
    assert first.report.period_start == report.reporting_period.period_start
    assert first.report.report_created_by == report.creator_provenance.actor_ref
    assert first.report.report_created_by_role == report.creator_provenance.role_id
    assert set(first.lineage.metric_versions) == {
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    }
    assert first.report.trace_id is None
    assert first.lineage.release_id is None
    assert "verified_analysis_snapshot_refs" not in first.lineage.source_snapshot
    assert "citations" not in first.lineage.source_snapshot
    assert all("locked_" not in column for table in first.tables for column in table.columns)
    assert not hasattr(builder, "_sql_executor")
    assert not hasattr(builder, "_analytics")
    assert not hasattr(builder, "_llm")


def test_parallel_report_freezes_exact_five_metrics_and_two_profiles() -> None:
    sales = _freeze_v3()
    sales_base = sales.base_snapshots[0]
    logistics_profile = VersionedArtifactRefV1(
        artifact_id="logistics_lf_2024_2025",
        artifact_schema_version="single-source-data-profile.v1",
        revision=1,
        artifact_hash="e" * 64,
    )
    logistics_runtime = RuntimeLineageRefV1.build(
        release_id=sales_base.runtime_ref.release_id,
        runtime_data_profile_refs=(logistics_profile,),
        capability_registry_version=sales_base.runtime_ref.capability_registry_version,
        source_binding_versions=("logistics-lf-binding.v1",),
        policy_snapshot_version=sales_base.runtime_ref.policy_snapshot_version,
    )
    logistics_directive_ref = sales_base.analysis_directive_ref.model_copy(
        update={"artifact_id": "directive-logistics-month", "artifact_hash": "d" * 64}
    )
    logistics_verified_ref = sales_base.verified_analysis_snapshot_ref.model_copy(
        update={"artifact_id": "verified-logistics-month", "artifact_hash": "c" * 64}
    )
    base_values = sales_base.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash"},
    )
    base_values.update(
        report_snapshot_id="report-snapshot-v2-logistics",
        analysis_output_ref=sales_base.analysis_output_ref.model_copy(
            update={"artifact_id": "analysis-output-logistics", "artifact_hash": "b" * 64}
        ),
        verified_analysis_snapshot_ref=logistics_verified_ref,
        analysis_directive_ref=logistics_directive_ref,
        runtime_ref=logistics_runtime,
        data_profile_refs=(logistics_profile,),
        source_binding_versions=logistics_runtime.source_binding_versions,
    )
    logistics_payload = _ReportSnapshotPayloadV2(**base_values)
    logistics_base = ReportSnapshotV2(
        **logistics_payload.model_dump(),
        content_hash=canonical_sha256(logistics_payload),
    )
    period = sales.reporting_period.model_copy(
        update={
            "source_refs": (
                sales_base.analysis_directive_ref,
                logistics_base.analysis_directive_ref,
            )
        }
    )
    metrics = tuple(
        MetricRefV2(
            metric_id=metric_id,
            definition_version=governed_metric_by_id(metric_id).definition_version,
        )
        for metric_id in sorted(FIXED_SALES_MONTHLY_METRIC_IDS | FIXED_LOGISTICS_METRIC_IDS)
    )
    dimensions = (
        DimensionRefV2(dimension_id="sales_month", definition_version="v1"),
        DimensionRefV2(
            dimension_id="shipment_leave_out_month",
            definition_version="v1",
        ),
    )

    report = ReportSnapshotV3.freeze_published(
        report_snapshot_id="report-snapshot-v3-parallel-2022-06",
        report_kind="fixed_sales_logistics_parallel",
        reporting_period=period,
        creator_provenance=sales.creator_provenance,
        base_snapshots=(sales_base, logistics_base),
        metric_definition_versions=metrics,
        dimension_definition_versions=dimensions,
        limitations=sales.limitations,
    )
    model = ReportSnapshotV3RenderModelBuilder().build(report)

    assert {item.metric_id for item in report.metric_definition_versions} == set(
        FIXED_SALES_MONTHLY_METRIC_IDS | FIXED_LOGISTICS_METRIC_IDS
    )
    assert {item.dimension_id for item in report.dimension_definition_versions} == {
        "sales_month",
        "shipment_leave_out_month",
    }
    assert len(report.data_profile_refs) == 2
    assert report.data_as_of.hour == report.data_as_of.minute == report.data_as_of.second == 0
    assert all(item.data_as_of == sales_base.data_as_of for item in report.base_snapshots)
    forbidden = {"fulfillment_rate", "sales_delivery_quantity_gap", "logistics_cost_total"}
    assert forbidden.isdisjoint(model.lineage.metric_versions)


class _PdfRenderer:
    calls = 0

    def render(self, html: str | bytes, *, expected_text=None) -> bytes:
        self.calls += 1
        assert html
        assert expected_text
        return b"%PDF-1.7\nfixed-report"


class _CountingProjector:
    def __init__(self) -> None:
        self.calls = 0
        self._delegate = ReportSnapshotV3RenderModelBuilder()

    def build(self, snapshot: ReportSnapshotV3):
        self.calls += 1
        return self._delegate.build(snapshot)


def test_one_projection_feeds_existing_html_pdf_xlsx_csv_renderers() -> None:
    report = _freeze_v3()
    projector = _CountingProjector()
    pdf = _PdfRenderer()
    service = ReportSnapshotV3ExportService(
        projector=projector,
        pdf_renderer=pdf,
    )

    result = service.render_all(report)

    assert projector.calls == 1
    assert pdf.calls == 1
    assert tuple(item.format for item in result.artifacts) == (
        "html",
        "pdf",
        "xlsx",
        "csv",
    )
    assert all(item.content for item in result.artifacts)
    assert {item.snapshot_content_hash for item in result.artifacts} == {report.content_hash}
    assert {item.render_input_hash for item in result.artifacts} == {
        result.render_model.render_input_hash
    }

    by_format = {item.format: item.content for item in result.artifacts}
    html = by_format["html"].decode("utf-8")
    csv_text = by_format["csv"].decode("utf-8-sig")
    workbook = load_workbook(io.BytesIO(by_format["xlsx"]), read_only=True)
    workbook_text = "\n".join(
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    workbook.close()
    forbidden = {
        report.content_hash,
        result.render_model.render_input_hash,
        report.report_snapshot_id,
        "Evidence 引用 ID",
        "Trace ID",
        "sales_order_count",
    }
    for rendered_text in (html, csv_text, workbook_text):
        assert all(value not in rendered_text for value in forbidden)
    assert "快照哈希" not in csv_text
    assert "创建者角色" in html


def test_v3_freeze_has_no_executor_persistence_or_free_form_sql_surface() -> None:
    parameters = inspect.signature(ReportSnapshotV3.freeze).parameters
    forbidden = {
        "executor",
        "sql",
        "query",
        "store",
        "outbox",
        "artifact_store",
        "sender",
    }
    assert forbidden.isdisjoint(parameters)
    assert forbidden.isdisjoint(ReportSnapshotV3.model_fields)
