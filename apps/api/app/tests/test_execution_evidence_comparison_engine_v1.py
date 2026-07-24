from __future__ import annotations

import json

from pydantic import ValidationError
import pytest

from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonEngine,
    ExecutionEvidenceComparisonService,
)
from app.domain.observability.execution_evidence_comparison import (
    SafeResultDimensionProjection,
)
from app.tests._execution_evidence_comparison_fixtures import comparison_input


def test_matching_result_is_expected_governance_delta_not_false_mismatch() -> None:
    record = ExecutionEvidenceComparisonEngine().compare(comparison_input())

    assert record.comparability == "comparable"
    assert record.verdict == "expected_governance_delta"
    assert {item.dimension: item.outcome for item in record.dimensions} == {
        "lineage": "match",
        "pipeline_status": "match",
        "data_access_count": "match",
        "memory_read_count": "match",
        "analytics_projection": "match",
        "db_projection": "match",
        "evidence_governance": "expected_governance_delta",
    }
    assert record.latency_delta_ms == 7


def test_result_fingerprint_or_access_count_difference_is_real_mismatch() -> None:
    record = ExecutionEvidenceComparisonEngine().compare(
        comparison_input(v1_fingerprint="2" * 64, v1_accesses=2)
    )

    assert record.verdict == "mismatch"
    assert {
        item.dimension for item in record.dimensions if item.outcome == "mismatch"
    } == {"analytics_projection", "data_access_count"}


def test_lineage_difference_is_not_comparable_instead_of_fake_mismatch() -> None:
    record = ExecutionEvidenceComparisonEngine().compare(
        comparison_input(lineage_mismatch=True)
    )

    assert record.comparability == "not_comparable"
    assert record.verdict == "incomplete"
    assert [(item.dimension, item.outcome) for item in record.dimensions] == [
        ("lineage", "not_comparable")
    ]


def test_failed_side_is_comparison_error_and_unavailable_dimension_is_incomplete() -> None:
    failed = comparison_input()
    failed = failed.model_copy(
        update={"v1": failed.v1.model_copy(update={"result_status": "failed"})}
    )
    assert ExecutionEvidenceComparisonEngine().compare(failed).verdict == "comparison_error"

    incomplete = comparison_input()
    unavailable = SafeResultDimensionProjection(
        dimension="analytics_projection",
        status="unavailable",
    )
    incomplete = incomplete.model_copy(
        update={
            "v1": incomplete.v1.model_copy(
                update={"dimensions": (unavailable, incomplete.v1.dimensions[1])}
            )
        }
    )
    assert ExecutionEvidenceComparisonEngine().compare(incomplete).verdict == "incomplete"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rows", [["customer", "secret"]]),
        ("sql", "SELECT * FROM sales_order"),
        ("full_text", "customer contract body"),
        ("provider_metadata", {"dsn": "oracle://secret"}),
    ],
)
def test_safe_dimension_contract_rejects_payload_and_provider_fields(
    field: str, value
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        SafeResultDimensionProjection.model_validate(
            {
                "dimension": "result",
                "status": "observed",
                "fingerprint": "a" * 64,
                field: value,
            }
        )


def test_safe_dimension_rejects_free_form_semantic_identifier() -> None:
    with pytest.raises(ValidationError, match="bounded identifiers"):
        SafeResultDimensionProjection(
            dimension="result",
            status="observed",
            fingerprint="a" * 64,
            semantic_ids=("customer phone 13800138000",),
        )


def test_serialized_record_contains_no_raw_payload_surface() -> None:
    record = ExecutionEvidenceComparisonEngine().compare(comparison_input())
    serialized = json.dumps(record.model_dump(mode="json"), ensure_ascii=False).lower()

    for forbidden in (
        "rows",
        "sql",
        "full_text",
        "document_text",
        "oracle://",
        "credentials",
        "customer contract",
    ):
        assert forbidden not in serialized


def test_best_effort_store_failure_does_not_escape_shadow_boundary() -> None:
    service = ExecutionEvidenceComparisonService(_FailingStore())

    assert service.record_best_effort(comparison_input()) is None


class _FailingStore:
    def append(self, _record, *, graph=None):
        raise OSError("comparison store unavailable")
