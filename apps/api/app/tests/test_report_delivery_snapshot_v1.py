from __future__ import annotations

import pytest

from app.application.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.report_delivery_snapshot_v1 import (
    REPORT_DELIVERY_SNAPSHOT_V1,
    ReportDeliveryProjectionError,
    ReportDeliverySnapshotProjectorV1,
)
from app.application.report_service import ReportService
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.delivery_ports import ReportDeliverySnapshotProjectorPort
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
