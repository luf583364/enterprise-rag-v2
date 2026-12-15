from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.report_delivery_snapshot_v1 import (
    REPORT_DELIVERY_SNAPSHOT_V1,
    REPORT_DELIVERY_SNAPSHOT_V2,
    ReportDeliveryProjectionError,
    ReportDeliverySnapshotProjectorV1,
)
from app.application.reporting.report_service import ReportService
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    FindingItemV1,
    KeyFindingsBlockV1,
)
from app.domain.agent_run.delivery_ports import ReportDeliverySnapshotProjectorPort
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1, ReportSnapshot
from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.tests.test_delivery_planner_v1 import _delivery_case


def _answer_view(kind: str = "db") -> AnswerViewModelV1:
    _, snapshot, output, catalog, _, result = _delivery_case(kind, surface="report")
    return DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )


def _rebuild(view: AnswerViewModelV1, *, blocks) -> AnswerViewModelV1:
    values = view.model_dump(exclude={"schema_version", "content_hash"})
    values["blocks"] = blocks
    return AnswerViewModelV1.create(**values)


def test_report_snapshot_projector_is_replaceable_deterministic_and_actor_bound() -> None:
    projector = ReportDeliverySnapshotProjectorV1()
    assert isinstance(projector, ReportDeliverySnapshotProjectorPort)
    view = _answer_view("analytics")

    first = projector.project(
        view,
        created_by="owner-1",
        created_by_role="analyst",
        release_id="release-d6",
    )
    second = projector.project(
        view,
        created_by="owner-1",
        created_by_role="analyst",
        release_id="release-d6",
    )

    assert first == second
    assert first.created_by == "owner-1"
    assert first.created_by_role == "analyst"
    assert first.release_id == "release-d6"
    assert first.source_snapshot["projection_schema_version"] == REPORT_DELIVERY_SNAPSHOT_V1
    assert first.source_snapshot["answer_view_model_hash"] == view.content_hash
    assert first.source_snapshot["masking_basis"] == "inherited_from_answer_view"


@pytest.mark.parametrize("with_finding", [False, True])
def test_governed_report_narratives_project_existing_claim_and_evidence_bindings(
    with_finding,
) -> None:
    view = _answer_view("analytics")
    summary = next(block for block in view.blocks if block.kind == "summary")
    (claim_id,) = summary.binding.claim_ids
    expected_text = summary.body
    if with_finding:
        expected_text = f"核验结论：{summary.body}"
        finding = FindingItemV1(
            finding_id="report-finding",
            text=expected_text,
            statement_kind="fact",
            claim_id=claim_id,
            citation_ids=summary.citation_ids,
            evidence_ids=summary.binding.evidence_ids,
        )
        block = KeyFindingsBlockV1(
            block_id="report-findings",
            order=view.blocks[-1].order + 1,
            binding=summary.binding,
            citation_ids=summary.citation_ids,
            items=(finding,),
        )
        view = _rebuild(view, blocks=(*view.blocks, block))
    report = ReportDeliverySnapshotProjectorV1(governed_narratives_enabled=True).project(
        view,
        created_by="owner-1",
        created_by_role="analyst",
    )

    assert report.source_snapshot["projection_schema_version"] == REPORT_DELIVERY_SNAPSHOT_V2
    (item,) = report.narratives_snapshot
    assert item.body == expected_text
    assert item.claim_ids == (claim_id,)
    assert item.citation_ids == summary.citation_ids
    assert item.evidence_ids == tuple(
        citation.evidence_id
        for citation_id in summary.citation_ids
        for citation in view.citations
        if citation.citation_id == citation_id
    )
    assert item.placement in ({"performance", "dimension"} if with_finding else {"executive"})
    assert bool(item.data_view_ids) == with_finding


def test_governed_report_narratives_default_off_is_exact_rollback() -> None:
    report = ReportDeliverySnapshotProjectorV1().project(
        _answer_view("analytics"),
        created_by="owner-1",
        created_by_role="analyst",
    )

    assert report.narratives_snapshot == []
    assert report.source_snapshot["projection_schema_version"] == REPORT_DELIVERY_SNAPSHOT_V1
    legacy_governance = {
        "plans_snapshot": report.plans_snapshot,
        "detail_projection": report.detail_projection,
        "source_snapshot": report.source_snapshot,
        "metric_versions": report.metric_versions,
        "trace_id": report.trace_id,
    }
    assert report_governance_snapshot(report) == legacy_governance
    assert report.content_hash == snapshot_content_hash(
        report.metrics_snapshot,
        report.charts_snapshot,
        report.tables_snapshot,
        report.narrative,
        legacy_governance,
    )


def test_report_snapshot_rejects_narrative_outside_its_citation_evidence_catalog() -> None:
    report = ReportDeliverySnapshotProjectorV1(governed_narratives_enabled=True).project(
        _answer_view("analytics"),
        created_by="owner-1",
        created_by_role="analyst",
    )
    payload = report.model_dump(mode="python")
    payload["narratives_snapshot"] = [
        ReportNarrativeSnapshotV1(
            narrative_id="cross-report-narrative",
            placement="executive",
            title="不应进入报告",
            body="该文字引用了当前报告之外的证据。",
            claim_text_hash=canonical_sha256(
                {"claim_id": "claim-outside", "text": "该文字引用了当前报告之外的证据。"}
            ),
            claim_ids=("claim-outside",),
            citation_ids=("citation-outside",),
            evidence_ids=("evidence-outside",),
        ).model_dump(mode="python")
    ]

    with pytest.raises(
        ValidationError,
        match="citations must resolve exactly to its Evidence IDs",
    ):
        ReportSnapshot.model_validate(payload)


def test_report_snapshot_rejects_tampered_narrative_claim_text() -> None:
    report = ReportDeliverySnapshotProjectorV1(governed_narratives_enabled=True).project(
        _answer_view("analytics"),
        created_by="owner-1",
        created_by_role="analyst",
    )
    payload = report.model_dump(mode="python")
    payload["narratives_snapshot"][0]["body"] = "被篡改的正文"

    with pytest.raises(ValidationError, match="Claim text hash mismatch"):
        ReportSnapshot.model_validate(payload)


def test_typed_narratives_survive_sqlite_round_trip(tmp_path) -> None:
    report = ReportDeliverySnapshotProjectorV1(governed_narratives_enabled=True).project(
        _answer_view("analytics"),
        created_by="owner-1",
        created_by_role="analyst",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'narratives.db').as_posix()}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))

    store.save_snapshot(report)
    restored = store.get_snapshot(report.report_id)

    assert restored == report
    assert restored is not None
    assert restored.narratives_snapshot == report.narratives_snapshot
    assert restored.content_hash == report.content_hash


def test_report_snapshot_inherits_masked_cells_without_raw_value_recovery() -> None:
    view = _answer_view()
    table = next(block for block in view.blocks if block.kind == "data_table")
    first_row = table.rows[0]
    masked_cell = first_row.cells[0].model_copy(
        update={
            "value": None,
            "formatted_value": None,
            "status": "masked",
            "citation_ids": (),
        }
    )
    masked_row = first_row.model_copy(update={"cells": (masked_cell, *first_row.cells[1:])})
    masked_table = table.model_copy(update={"rows": (masked_row,)})
    masked_view = _rebuild(
        view,
        blocks=tuple(
            masked_table if block.block_id == table.block_id else block for block in view.blocks
        ),
    )

    report = ReportDeliverySnapshotProjectorV1().project(
        masked_view,
        created_by="owner-1",
        created_by_role="analyst",
    )

    exported_row = report.tables_snapshot[0]["items"][0]["rows"][0]
    assert exported_row[0] == "已脱敏"
    assert "RD3601803140042" not in str(report.tables_snapshot)


def test_report_snapshot_rejects_truncated_table_instead_of_querying_artifact() -> None:
    view = _answer_view()
    table = next(block for block in view.blocks if block.kind == "data_table")
    truncated_table = table.model_copy(
        update={
            "row_count": table.row_count + 1,
            "artifact_id": "complete-table-artifact",
        }
    )
    truncated_view = _rebuild(
        view,
        blocks=tuple(
            truncated_table if block.block_id == table.block_id else block for block in view.blocks
        ),
    )

    with pytest.raises(ReportDeliveryProjectionError, match="complete governed table rows"):
        ReportDeliverySnapshotProjectorV1().project(
            truncated_view,
            created_by="owner-1",
            created_by_role="analyst",
        )


def test_report_service_persists_projection_without_calling_analytics() -> None:
    class Store:
        saved = None

        def save_snapshot(self, snapshot):
            self.saved = snapshot
            return snapshot

    class Analytics:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("Delivery report projection must not query analytics")

    store = Store()
    service = ReportService(
        store,
        analytics=Analytics(),
        delivery_snapshot_projector=ReportDeliverySnapshotProjectorV1(),
        release_id="release-d6",
    )

    snapshot = service.save_from_answer_view(
        _answer_view(),
        created_by="owner-1",
        created_by_role="analyst",
    )

    assert store.saved == snapshot
    assert snapshot.release_id == "release-d6"


def test_report_service_reuses_exact_snapshot_on_idempotent_retry() -> None:
    class Store:
        saved = None

        def save_snapshot(self, snapshot):
            if self.saved is not None:
                raise ValueError("report snapshot already exists")
            self.saved = snapshot
            return snapshot

        def get_snapshot(self, report_id):
            assert self.saved.report_id == report_id
            return self.saved

    store = Store()
    service = ReportService(
        store,
        delivery_snapshot_projector=ReportDeliverySnapshotProjectorV1(),
        release_id="release-d6",
    )
    view = _answer_view()

    first = service.save_from_answer_view(
        view,
        created_by="owner-1",
        created_by_role="analyst",
    )
    second = service.save_from_answer_view(
        view,
        created_by="owner-1",
        created_by_role="analyst",
    )

    assert second == first


def test_report_service_rejects_same_id_with_different_content() -> None:
    class Store:
        existing = None

        def save_snapshot(self, snapshot):
            self.existing = snapshot.model_copy(update={"content_hash": "f" * 64})
            raise ValueError("report snapshot already exists")

        def get_snapshot(self, _report_id):
            return self.existing

    service = ReportService(
        Store(),
        delivery_snapshot_projector=ReportDeliverySnapshotProjectorV1(),
    )

    with pytest.raises(ValueError, match="identity conflict"):
        service.save_from_answer_view(
            _answer_view(),
            created_by="owner-1",
            created_by_role="analyst",
        )
