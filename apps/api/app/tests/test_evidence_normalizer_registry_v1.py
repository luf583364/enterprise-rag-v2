from decimal import Decimal

import pytest

from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    BusinessRecord,
    BusinessRecordsPayload,
)
from app.domain.evidence.normalizers import (
    AggregateMetricsNormalizer,
    BusinessRecordsNormalizer,
    EvidenceNormalizationError,
    EvidenceNormalizerRegistry,
    default_normalizer_registry,
    payload_contract_key,
)
from app.tests._evidence_ingress_fixtures import batch, result


def _metric_result(*, capability_id: str = "descriptive_analytics"):
    return result(
        payload=AggregateMetricsPayload(
            metrics=(
                AggregateMetric(
                    metric_id="sales_amount_total",
                    value=str(Decimal("100.00")),
                    unit="CNY",
                ),
            ),
            source_query_refs=("query-1",),
            row_count=2,
        ),
        tool_call_id=f"call-{capability_id}",
        node_id=f"node-{capability_id}",
        capability_id=capability_id,
        source_kind="analytics_snapshot",
        source_id="sales-smoke",
        requirement_id="metric-required",
        evidence_kind="metric_observation",
        subject_refs=("product-1",),
    )


def test_default_registry_is_complete_and_keyed_only_by_payload_contract() -> None:
    registry = default_normalizer_registry()

    assert registry.registered_keys == (
        ("aggregate_metrics", "v1"),
        ("attachment_chunk_facts", "v1"),
        ("attachment_targeted_retrieval", "v1"),
        ("business_records", "v1"),
        ("conversation_context", "v1"),
        ("document_excerpts", "v1"),
        ("public_web_results", "v1"),
    )
    assert payload_contract_key("aggregate_metrics.v1") == ("aggregate_metrics", "v1")
    with pytest.raises(EvidenceNormalizationError) as caught:
        payload_contract_key("oracle.aggregate.metrics")
    assert caught.value.code == "MALFORMED_PAYLOAD_CONTRACT_KEY"


def test_registry_rejects_duplicate_or_unregistered_contracts() -> None:
    with pytest.raises(ValueError, match="duplicate Evidence normalizer key"):
        EvidenceNormalizerRegistry((AggregateMetricsNormalizer(), AggregateMetricsNormalizer()))

    envelope = _metric_result()
    execution = batch(envelope)
    with pytest.raises(EvidenceNormalizationError) as caught:
        EvidenceNormalizerRegistry((BusinessRecordsNormalizer(),)).normalize(
            envelope,
            execution,
        )
    assert caught.value.code == "UNREGISTERED_PAYLOAD_CONTRACT"


def test_registry_dispatch_is_independent_of_capability_and_provider_names() -> None:
    first = _metric_result(capability_id="descriptive_analytics")
    second = _metric_result(capability_id="future_mcp_metric_tool")

    first_candidates = default_normalizer_registry().normalize(first, batch(first))
    second_candidates = default_normalizer_registry().normalize(second, batch(second))

    assert first_candidates[0].normalizer_key == "aggregate_metrics@v1"
    assert second_candidates[0].normalizer_key == "aggregate_metrics@v1"
    assert first_candidates[0].content == second_candidates[0].content


def test_normalizer_preserves_governed_values_and_does_not_mutate_payload() -> None:
    envelope = result(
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
        node_id="node-db",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="record-required",
        evidence_kind="business_record",
    )
    execution = batch(envelope)
    before = envelope.payload.model_dump_json() if envelope.payload is not None else ""

    candidate = default_normalizer_registry().normalize(envelope, execution)[0]

    assert candidate.content.values == {"order_no": "SAFE-001", "amount": "12.30"}
    assert candidate.content.missing_fields == ("driver_name",)
    assert envelope.payload is not None
    assert envelope.payload.model_dump_json() == before


def test_registry_requires_inline_payload_and_explicit_requirement_binding() -> None:
    envelope = _metric_result()
    execution = batch(envelope)

    without_binding = envelope.model_copy(update={"requirement_bindings": ()})
    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(without_binding, execution)
    assert caught.value.code == "REQUIREMENT_BINDING_REQUIRED"

    without_payload = envelope.model_copy(update={"payload": None})
    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(without_payload, execution)
    assert caught.value.code == "INLINE_PAYLOAD_REQUIRED"


def test_same_content_has_stable_canonical_identity_but_distinct_source_candidate() -> None:
    first = _metric_result(capability_id="descriptive_analytics")
    second = _metric_result(capability_id="future_mcp_metric_tool")

    first_candidate = default_normalizer_registry().normalize(first, batch(first))[0]
    second_candidate = default_normalizer_registry().normalize(second, batch(second))[0]

    assert first_candidate.canonical_identity == second_candidate.canonical_identity
    assert first_candidate.candidate_id != second_candidate.candidate_id
