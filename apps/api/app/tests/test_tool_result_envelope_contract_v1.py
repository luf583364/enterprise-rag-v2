from datetime import UTC, datetime, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    BusinessRecord,
    BusinessRecordsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    ToolPayload,
)


def test_payload_union_uses_versioned_discriminator_and_forbids_unknown_fields() -> None:
    adapter = TypeAdapter(ToolPayload)
    payload = adapter.validate_python(
        {
            "payload_kind": "business_records.v1",
            "columns": ["order_no"],
            "records": [{"record_id": "row-1", "values": {"order_no": "SAFE-001"}}],
        }
    )

    assert isinstance(payload, BusinessRecordsPayload)
    with pytest.raises(ValidationError):
        adapter.validate_python(
            {
                "payload_kind": "business_records.v2",
                "columns": [],
                "records": [],
            }
        )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        BusinessRecord(record_id="row-1", values={}, raw_sql="select 1")  # type: ignore[call-arg]


def test_document_excerpt_round_trip_preserves_only_citation_safe_fields() -> None:
    payload = DocumentExcerptsPayload(
        excerpts=(
            DocumentExcerpt(
                excerpt_id="excerpt-1",
                source_type="chunk",
                text="安全文档摘录",
                knowledge_base_id="kb-1",
                file_id="file-1",
                page=2,
                source_span="p2:c1",
                retrieval_score=0.91,
            ),
        ),
        embedding_fingerprint="embed-v1",
    )

    restored = DocumentExcerptsPayload.model_validate(payload.model_dump(mode="json"))
    assert restored == payload
    assert "local_path" not in restored.model_dump_json()


def test_payloads_reject_duplicate_ids_undeclared_columns_and_non_finite_values() -> None:
    with pytest.raises(ValidationError, match="business record ids must be unique"):
        BusinessRecordsPayload(
            columns=("order_no",),
            records=(
                BusinessRecord(record_id="row-1", values={"order_no": "A"}),
                BusinessRecord(record_id="row-1", values={"order_no": "B"}),
            ),
        )
    with pytest.raises(ValidationError, match="undeclared column"):
        BusinessRecordsPayload(
            columns=("order_no",),
            records=(BusinessRecord(record_id="row-1", values={"secret": "x"}),),
        )
    with pytest.raises(ValidationError, match="finite"):
        AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="sales", value=float("nan")),),
            row_count=1,
        )
    with pytest.raises(ValidationError, match="retrieval_score must be finite"):
        DocumentExcerpt(
            excerpt_id="excerpt-1",
            source_type="chunk",
            text="safe",
            knowledge_base_id="kb-1",
            file_id="file-1",
            retrieval_score=float("inf"),
        )


def test_result_time_contract_requires_aware_timestamps() -> None:
    from app.domain.agent_run.execution_result import Freshness, ScopeGrantRef

    with pytest.raises(ValidationError, match="timezone-aware"):
        Freshness(status="known", data_as_of=datetime(2026, 7, 22))
    with pytest.raises(ValidationError, match="after issued_at"):
        ScopeGrantRef(
            grant_id="grant",
            grant_version="v1",
            grant_hash="a" * 64,
            scope_outcome="full",
            issued_at=datetime(2026, 7, 22, tzinfo=UTC),
            expires_at=datetime(2026, 7, 22, tzinfo=UTC) - timedelta(seconds=1),
        )
