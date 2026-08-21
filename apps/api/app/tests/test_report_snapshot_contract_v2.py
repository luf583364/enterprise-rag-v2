from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import inspect

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import VerifiedDataColumnV1
from app.domain.agent_run.analysis_output_v2 import (
    VerifiedDataCellV2,
    VerifiedDataRowV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.answer_view_model import (
    DataTableColumnV1,
)
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    DataTableBlockV2,
    DataTableCellV2,
    DataTableRowV2,
)
from app.domain.agent_run.claims import EvidenceReferenceV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.delivery_v1 import (
    ContentBindingV1,
    DataTableOptionsV1,
    DeliverySectionSpecV1,
)
from app.domain.agent_run.delivery_v2 import (
    DeliveryContentInventoryV2,
    DeliveryPlanV2,
)
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.reporting.snapshot_v2 import (
    REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
    ReportSnapshotV2,
)
from app.tests.test_analysis_output_contract_v2 import _output
from app.tests.test_evidence_bundle_contract_v2 import _citation_catalog
from app.tests.test_execution_result_contract_v2 import _directive
from app.tests.test_verified_analysis_snapshot_v3 import _fact_claim, _snapshot_values


def _sources():
    catalog = _citation_catalog()
    bundle = catalog.bundle
    directive = _directive()
    assert directive.to_ref() == bundle.directive_ref
    governed_item = bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=governed_item.evidence_id,
        evidence_hash=governed_item.evidence_hash,
        requirement_id=governed_item.candidate.requirement_id,
    )
    observation = governed_item.candidate.content.observation
    precise_amount = observation.value_decimal
    snapshot = VerifiedAnalysisSnapshotV3.create(
        **_snapshot_values(
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            evidence_bundle_ref=catalog.bundle_ref,
            analysis_directive_ref=directive.to_ref(),
            verified_claims=(_fact_claim(evidence_ref),),
            evidence_refs=(evidence_ref,),
            data_as_of=bundle.built_at,
        )
    )
    view = VerifiedDataViewV2.create(
        data_view_id="report-sales-amount",
        kind="record_set",
        title_key="report.sales.amount",
        columns=(
            VerifiedDataColumnV1(
                column_id="sales-amount",
                semantic_field_id="source_order_id",
                label_key="metric.sales_amount_total",
                value_type="decimal",
                unit=observation.unit_code,
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV2(
                row_id="sales-amount-row",
                cells=(
                    VerifiedDataCellV2(
                        column_id="sales-amount",
                        value_type="decimal",
                        value=precise_amount,
                        status="supported",
                        evidence_ids=(evidence_ref.evidence_id,),
                    ),
                ),
            ),
        ),
    )
    output = _output(
        verified_snapshot=snapshot,
        verified_data_views=(view,),
    )
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    binding = ContentBindingV1(
        data_view_ids=(view.data_view_id,),
        evidence_ids=(evidence_ref.evidence_id,),
    )
    section = DeliverySectionSpecV1(
        section_id="report-sales-table",
        kind="data_table",
        label_key="report.sales.table",
        order=0,
        binding=binding,
        options=DataTableOptionsV1(),
    )
    citation_id = catalog.citations[0].citation_id
    plan = DeliveryPlanV2.create(
        delivery_plan_id="report-delivery-plan",
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=output.request_ref,
        content_inventory=inventory,
        surface="report_preview",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        sections=(section,),
        citation_ids=(citation_id,),
        created_at=output.produced_at,
    )
    block = DataTableBlockV2(
        block_id=section.section_id,
        label="Sales amount",
        order=section.order,
        binding=binding,
        citation_ids=(citation_id,),
        data_view_id=view.data_view_id,
        columns=(
            DataTableColumnV1(
                column_id="sales-amount",
                label="Sales amount",
                value_type="decimal",
                unit=observation.unit_code,
            ),
        ),
        rows=(
            DataTableRowV2(
                row_id="sales-amount-row",
                cells=(
                    DataTableCellV2(
                        column_id="sales-amount",
                        value_type="decimal",
                        value=precise_amount,
                        formatted_value=f"{format(precise_amount, 'f')} {observation.unit_code}",
                        status="supported",
                        citation_ids=(citation_id,),
                    ),
                ),
            ),
        ),
        row_count=1,
        preview_row_count=1,
    )
    answer = AnswerViewModelV2.create_from_plan(
        view_model_id="report-answer-view",
        delivery_plan=plan,
        content_inventory=inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=catalog,
        status="ready",
        blocks=(block,),
        reason_codes=("DELIVERY_READY",),
        created_at=plan.created_at,
    )
    return answer, plan, output, snapshot, catalog, directive


def _freeze(*, revision: int = 1) -> ReportSnapshotV2:
    answer, plan, output, snapshot, catalog, directive = _sources()
    return ReportSnapshotV2.freeze(
        report_snapshot_id="report-snapshot-sales",
        revision=revision,
        answer_view=answer,
        delivery_plan=plan,
        analysis_output=output,
        verified_analysis_snapshot=snapshot,
        citation_catalog=catalog,
        analysis_directive=directive,
        frozen_at=answer.created_at + timedelta(minutes=1),
    )


def test_freeze_closes_real_artifacts_and_has_no_execution_or_free_dict_surface() -> None:
    class FakeExecutorSentinel:
        calls = 0

        def execute(self) -> None:
            self.calls += 1
            raise AssertionError("Report Snapshot must never execute a query")

    executor = FakeExecutorSentinel()
    report = _freeze()

    assert executor.calls == 0
    assert "executor" not in inspect.signature(ReportSnapshotV2.freeze).parameters
    assert {
        "source_snapshot",
        "sql",
        "query",
        "query_executor",
        "physical_columns",
    }.isdisjoint(ReportSnapshotV2.model_fields)
    assert report.answer_view_ref == report.answer_view.to_ref()
    assert report.data_profile_refs == report.runtime_ref.runtime_data_profile_refs
    assert report.source_binding_versions == report.runtime_ref.source_binding_versions
    assert report.metric_registry_version == _directive().semantic_registry_version
    assert report.to_ref().artifact_schema_version == REPORT_SNAPSHOT_V2_SCHEMA_VERSION


def test_hash_revision_and_decimal_json_round_trip_are_exact() -> None:
    first = _freeze()
    same = _freeze()
    revised = _freeze(revision=2)
    restored = ReportSnapshotV2.model_validate_json(first.model_dump_json())

    assert first.content_hash == same.content_hash
    assert revised.content_hash != first.content_hash
    assert restored == first
    table = restored.answer_view.blocks[0]
    assert isinstance(table, DataTableBlockV2)
    expected = _citation_catalog().bundle.items[0].candidate.content.observation.value_decimal
    assert table.rows[0].cells[0].value == expected
    assert isinstance(table.rows[0].cells[0].value, Decimal)
    assert restored.to_ref().artifact_hash == restored.content_hash


def test_tamper_and_lineage_mismatch_fail_closed() -> None:
    report = _freeze()
    tampered = report.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        ReportSnapshotV2.model_validate(tampered)

    other_profile = VersionedArtifactRefV1(
        artifact_id="other-profile",
        artifact_schema_version="single-source-data-profile.v1",
        revision=1,
        artifact_hash="9" * 64,
    )
    wrong_runtime = RuntimeLineageRefV1.build(
        release_id=report.runtime_ref.release_id,
        runtime_data_profile_refs=(other_profile,),
        capability_registry_version=report.runtime_ref.capability_registry_version,
        source_binding_versions=report.runtime_ref.source_binding_versions,
        policy_snapshot_version=report.runtime_ref.policy_snapshot_version,
    )
    lineage_tamper = report.model_dump(mode="json")
    lineage_tamper["runtime_ref"] = wrong_runtime.model_dump(mode="json")
    with pytest.raises(ValidationError, match="DataProfile lineage mismatch"):
        ReportSnapshotV2.model_validate(lineage_tamper)


def test_float_and_unsafe_citation_cannot_enter_frozen_answer_view() -> None:
    answer, plan, output, snapshot, catalog, directive = _sources()
    table = answer.blocks[0]
    assert isinstance(table, DataTableBlockV2)
    float_cell = table.rows[0].cells[0].model_copy(update={"value": 100.1})
    float_row = table.rows[0].model_copy(update={"cells": (float_cell,)})
    float_table = table.model_copy(update={"rows": (float_row,)})
    float_answer = answer.model_copy(update={"blocks": (float_table,)})
    with pytest.warns(UserWarning), pytest.raises(ValidationError, match="forbids float"):
        ReportSnapshotV2.freeze(
            report_snapshot_id="report-float",
            answer_view=float_answer,
            delivery_plan=plan,
            analysis_output=output,
            verified_analysis_snapshot=snapshot,
            citation_catalog=catalog,
            analysis_directive=directive,
            frozen_at=answer.created_at + timedelta(minutes=1),
        )

    unsafe = answer.citations[0].model_dump()
    unsafe["physical_field"] = "TOTALAMOUNT"
    unsafe["phone"] = "13800000000"
    unsafe_answer = answer.model_copy(update={"citations": (unsafe,)})
    with (
        pytest.warns(UserWarning),
        pytest.raises(
            ValidationError,
            match="Extra inputs are not permitted",
        ),
    ):
        ReportSnapshotV2.freeze(
            report_snapshot_id="report-unsafe-citation",
            answer_view=unsafe_answer,
            delivery_plan=plan,
            analysis_output=output,
            verified_analysis_snapshot=snapshot,
            citation_catalog=catalog,
            analysis_directive=directive,
            frozen_at=answer.created_at + timedelta(minutes=1),
        )


def test_create_is_the_same_pure_freeze_operation() -> None:
    answer, plan, output, snapshot, catalog, directive = _sources()
    values = {
        "report_snapshot_id": "report-snapshot-created",
        "answer_view": answer,
        "delivery_plan": plan,
        "analysis_output": output,
        "verified_analysis_snapshot": snapshot,
        "citation_catalog": catalog,
        "analysis_directive": directive,
        "frozen_at": answer.created_at + timedelta(minutes=1),
    }

    assert ReportSnapshotV2.create(**values) == ReportSnapshotV2.freeze(**values)
