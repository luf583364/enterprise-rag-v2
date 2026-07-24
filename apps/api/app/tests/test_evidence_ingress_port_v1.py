from decimal import Decimal

import pytest

from app.application.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    BusinessRecord,
    BusinessRecordsPayload,
    ConversationContextPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    Freshness,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ports import EvidenceIngressPort
from app.tests._evidence_ingress_fixtures import batch, ingress_context, result


def _four_payload_batch():
    business = result(
        payload=BusinessRecordsPayload(
            columns=("order_no", "amount"),
            records=(
                BusinessRecord(
                    record_id="row-1",
                    values={"order_no": "SAFE-001", "amount": "12.30"},
                ),
            ),
            missing_fields=("driver_name",),
        ),
        tool_call_id="call-db",
        node_id="db-node",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="record-required",
        evidence_kind="business_record",
        subject_refs=("product-1",),
    )
    metrics = result(
        payload=AggregateMetricsPayload(
            metrics=(
                AggregateMetric(
                    metric_id="sales_amount_total",
                    value=str(Decimal("100.00")),
                    unit="CNY",
                ),
            ),
            source_query_refs=("query-1",),
            row_count=3,
        ),
        tool_call_id="call-analytics",
        node_id="analytics-node",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="sales-smoke",
        requirement_id="metric-required",
        evidence_kind="metric_observation",
        subject_refs=("product-1",),
    )
    documents = result(
        payload=DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="受治理文档摘录",
                    knowledge_base_id="kb-default",
                    file_id="file-1",
                    page=2,
                    source_span="p2:c1",
                    retrieval_score=0.91,
                ),
            ),
            embedding_fingerprint="embed-v1",
        ),
        tool_call_id="call-rag",
        node_id="rag-node",
        capability_id="knowledge_search",
        source_kind="knowledge_document",
        source_id="kb-default",
        requirement_id="document-required",
        evidence_kind="document_support",
        freshness=Freshness(status="unknown", reason_code="DOCUMENT_CUTOFF_UNKNOWN"),
    )
    context = result(
        payload=ConversationContextPayload(
            context_packet_id="packet-1",
            context_packet_revision=1,
            selected_turn_refs=("turn-1",),
        ),
        tool_call_id="call-context",
        node_id="context-node",
        capability_id="conversation_context",
        source_kind="context_packet",
        source_id="packet-1",
        requirement_id="context-required",
        evidence_kind="context_reference",
        freshness=Freshness(status="not_applicable", reason_code="CONTEXT_REF_ONLY"),
    )
    return batch(business, metrics, documents, context)


def test_ingress_port_normalizes_all_v1_payloads_without_declaring_coverage() -> None:
    execution = _four_payload_batch()
    ingress = EvidenceAssembler(default_normalizer_registry())

    assert isinstance(ingress, EvidenceIngressPort)
    processed = ingress.ingest(execution, ingress_context(execution))

    assert {item.candidate_kind for item in processed.candidates} == {
        "business_record",
        "metric_observation",
        "document_support",
        "context_reference",
    }
    assert processed.normalized_tool_call_ids == (
        "call-db",
        "call-analytics",
        "call-rag",
        "call-context",
    )
    assert processed.empty_tool_call_ids == ()
    assert processed.non_candidate_tool_call_ids == ()
    assert all(item.batch_hash == execution.batch_hash for item in processed.candidates)
    assert all(item.candidate_hash for item in processed.candidates)
    assert "coverage" not in processed.model_dump()
    assert "sufficiency" not in processed.model_dump()


def test_ingress_preserves_document_unknown_freshness_and_safe_lineage() -> None:
    execution = _four_payload_batch()

    processed = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )
    document = next(
        item for item in processed.candidates if item.candidate_kind == "document_support"
    )

    assert document.freshness.status == "unknown"
    assert document.content.file_id == "file-1"
    assert document.content.source_span == "p2:c1"
    assert document.provenance[0].source_kind == "knowledge_document"
    serialized = processed.model_dump_json().lower()
    assert "select " not in serialized
    assert "raw_query" not in serialized
    assert "conversation_history" not in serialized


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("request_ref", None, "EVIDENCE_REQUEST_REF_MISMATCH"),
        ("plan_ref", None, "EVIDENCE_PLAN_REF_MISMATCH"),
        ("scope_grant_ref", None, "EVIDENCE_SCOPE_GRANT_MISMATCH"),
        ("runtime_ref", None, "EVIDENCE_RUNTIME_REF_MISMATCH"),
        ("expected_batch_hash", "0" * 64, "EVIDENCE_BATCH_HASH_MISMATCH"),
    ],
)
def test_ingress_fails_closed_on_cross_boundary_context(field, value, code) -> None:
    execution = _four_payload_batch()
    context = ingress_context(execution)
    if value is None:
        original = getattr(context, field)
        value = original.model_copy(
            update={next(iter(type(original).model_fields)): "other"}
        )
    mismatched = context.model_copy(update={field: value})

    with pytest.raises(EvidenceIngressError) as caught:
        EvidenceAssembler(default_normalizer_registry()).ingest(execution, mismatched)

    assert caught.value.code == code


def test_ingress_revalidates_tampered_in_process_batch() -> None:
    execution = _four_payload_batch()
    tampered = execution.model_copy(update={"status": "failed"})

    with pytest.raises(EvidenceIngressError) as caught:
        EvidenceAssembler(default_normalizer_registry()).ingest(
            tampered,
            ingress_context(execution),
        )

    assert caught.value.code == "MALFORMED_EXECUTION_BATCH"


def test_ingress_classifies_empty_and_failed_results_without_normalizing_them() -> None:
    ok = _four_payload_batch().results[1]
    empty = result(
        payload=None,
        tool_call_id="call-empty",
        node_id="empty-node",
        capability_id="knowledge_search",
        source_kind="knowledge_document",
        source_id="kb-default",
        requirement_id="empty-required",
        evidence_kind="document_support",
        status="empty",
    )
    failed = result(
        payload=None,
        tool_call_id="call-failed",
        node_id="failed-node",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="failed-required",
        evidence_kind="business_record",
        status="failed",
    )
    execution = batch(ok, empty, failed)

    processed = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )

    assert processed.normalized_tool_call_ids == (ok.tool_call_id,)
    assert processed.empty_tool_call_ids == ("call-empty",)
    assert processed.non_candidate_tool_call_ids == ("call-failed",)
    assert len(processed.candidates) == 1
