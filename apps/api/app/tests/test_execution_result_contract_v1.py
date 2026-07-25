from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    ArtifactRef,
    BudgetUsage,
    CapabilityRef,
    DependencySummary,
    ExecutionMetrics,
    ExecutionResultBatch,
    Freshness,
    NodeRef,
    PayloadDescriptor,
    PlanRef,
    PolicyProof,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
    SourceProvenance,
    ToolResultEnvelope,
    derive_batch_status,
    describe_inline_payload,
    summarize_content,
    summarize_failures,
)
from app.domain.query_routing.hashing import canonical_sha256

NOW = datetime(2026, 7, 22, 9, 0, tzinfo=UTC)
HASH = "a" * 64


def _refs():
    request = RequestRef(
        request_id="req-1",
        trace_id="req-1",
        agent_run_id="run-1",
        actor_id="user-1",
        workspace="business",
        query_envelope_hash=HASH,
        context_packet_id="packet-1",
        context_packet_revision=1,
    )
    plan = PlanRef(
        route_plan_id="route-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
        execution_plan_id="exec-1",
        execution_plan_revision=1,
        execution_plan_hash="c" * 64,
    )
    grant = ScopeGrantRef(
        grant_id="grant-1",
        grant_version="authorized-scope-grant.v1",
        grant_hash="d" * 64,
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    runtime = RuntimeRef(
        release_id="rel-1",
        runtime_data_profile_id="smoke",
        runtime_data_profile_version="smoke-v1",
        capability_registry_version="cap-v1",
        source_binding_version="source-v1",
        policy_snapshot_version="policy-v1",
    )
    return request, plan, grant, runtime


def _result(**updates) -> ToolResultEnvelope:
    request, plan, grant, runtime = _refs()
    payload = AggregateMetricsPayload(
        metrics=(AggregateMetric(metric_id="sales_amount_total", value="100.00", unit="CNY"),),
        source_query_refs=("query-1",),
        row_count=2,
    )
    values = {
        "tool_call_id": "call-1",
        "idempotency_key": "batch-key:node-1:attempt-1",
        "request_ref": request,
        "plan_ref": plan,
        "scope_grant_ref": grant,
        "runtime_ref": runtime,
        "node_ref": NodeRef(node_id="node-1", attempt=1, execution_round=1, superstep=0),
        "capability_ref": CapabilityRef(
            capability_id="descriptive_analytics",
            capability_version="v1",
            adapter_id="analytics-result-adapter",
            adapter_version="v1",
        ),
        "status": "ok",
        "policy_proof": PolicyProof(
            grant_id=grant.grant_id,
            grant_version=grant.grant_version,
            grant_hash=grant.grant_hash,
            authorized_capability_id="descriptive_analytics",
            authorized_source_ids=("sales-smoke",),
            decision="filtered",
            row_policy_refs=("row-v1",),
            field_policy_refs=("field-v1",),
            redacted_field_count=None,
            removed_row_count=None,
            output_classification="confidential",
            policy_snapshot_version="policy-v1",
        ),
        "provenance": (
            SourceProvenance(
                source_kind="analytics_snapshot",
                source_id="sales-smoke",
                source_version="sales-v1",
                release_id="rel-1",
                snapshot_id="snapshot-v1",
                connector_id="analytics-adapter",
                connector_version="v1",
                data_profile_id="smoke",
                data_profile_version="smoke-v1",
                retrieved_at=NOW,
            ),
        ),
        "freshness": Freshness(status="known", data_as_of=NOW),
        "payload_descriptor": describe_inline_payload(payload, item_count=1),
        "payload": payload,
        "limitation_codes": ("POLICY_FILTER_COUNTS_UNAVAILABLE",),
        "execution_metrics": ExecutionMetrics(
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=8),
            duration_ms=8,
        ),
    }
    values.update(updates)
    return ToolResultEnvelope(**values)


def _batch(results: tuple[ToolResultEnvelope, ...]) -> ExecutionResultBatch:
    request, plan, grant, runtime = _refs()
    return ExecutionResultBatch(
        batch_id="batch-1",
        revision=1,
        idempotency_key="batch-key",
        request_ref=request,
        plan_ref=plan,
        scope_grant_ref=grant,
        runtime_ref=runtime,
        execution_round=1,
        execution_mode="initial",
        superstep=0,
        status=derive_batch_status(results),
        results=results,
        dependency_summary=DependencySummary(
            total_nodes=len(results),
            terminal_nodes=len(results),
            dependency_blocked_nodes=0,
            max_parallel_nodes=1,
        ),
        budget_usage=BudgetUsage(
            max_calls=3,
            used_calls=len(results),
            max_elapsed_ms=1_000,
            elapsed_ms=8,
        ),
        failure_summary=summarize_failures(results),
        content_summary=summarize_content(results),
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=8),
    )


def test_execution_batch_round_trip_hash_and_immutability_are_stable() -> None:
    result = _result()
    batch = _batch((result,))

    restored = ExecutionResultBatch.model_validate(batch.model_dump(mode="json"))
    assert restored == batch
    assert restored.batch_hash == batch.batch_hash
    assert restored.results[0].envelope_hash == result.envelope_hash
    assert restored.results[0].policy_proof.proof_hash
    assert restored.results[0].provenance[0].provenance_hash
    with pytest.raises(ValidationError, match="frozen"):
        batch.status = "failed"  # type: ignore[misc]


def test_batch_rejects_cross_refs_duplicates_and_wrong_summaries() -> None:
    result = _result()
    batch = _batch((result,))
    other_request = batch.request_ref.model_copy(update={"agent_run_id": "run-other"})

    with pytest.raises(ValidationError, match="request_ref must match"):
        ExecutionResultBatch.model_validate({**batch.model_dump(), "request_ref": other_request})
    with pytest.raises(ValidationError, match="tool_call_id values must be unique"):
        ExecutionResultBatch.model_validate(
            {
                **batch.model_dump(),
                "results": (
                    result,
                    result.model_copy(
                        update={
                            "node_ref": NodeRef(
                                node_id="node-2", attempt=1, execution_round=1, superstep=0
                            )
                        }
                    ),
                ),
                "dependency_summary": {
                    "total_nodes": 2,
                    "terminal_nodes": 2,
                    "dependency_blocked_nodes": 0,
                    "max_parallel_nodes": 1,
                },
            }
        )
    with pytest.raises(ValidationError, match="failure summary does not match"):
        ExecutionResultBatch.model_validate(
            {
                **batch.model_dump(),
                "failure_summary": {"failed": 1, "reason_codes": ["FAKE"]},
            }
        )


def test_batch_revision_requires_exact_parent_and_unknown_version_is_rejected() -> None:
    batch = _batch((_result(),))
    parent = ArtifactRef(
        artifact_id=batch.batch_id,
        revision=1,
        artifact_hash=batch.batch_hash,
    )
    revised = ExecutionResultBatch.model_validate(
        {**batch.model_dump(), "revision": 2, "parent_batch_ref": parent}
    )
    assert revised.revision == 2
    with pytest.raises(ValidationError, match="only batch revision 1"):
        ExecutionResultBatch.model_validate({**batch.model_dump(), "revision": 2})
    with pytest.raises(ValidationError, match="Input should be"):
        ExecutionResultBatch.model_validate(
            {**batch.model_dump(), "schema_version": "execution-result-batch.v2"}
        )


def test_descriptor_rejects_hash_storage_and_zero_item_mismatch() -> None:
    result = _result()
    with pytest.raises(ValidationError, match="payload content hash mismatch"):
        ToolResultEnvelope.model_validate(
            {
                **result.model_dump(mode="json"),
                "payload_descriptor": result.payload_descriptor.model_copy(
                    update={"content_hash": "0" * 64}
                ),
            }
        )
    with pytest.raises(ValidationError, match="restricted_ref storage"):
        PayloadDescriptor(
            payload_kind="aggregate_metrics.v1",
            storage_mode="restricted_ref",
            data_classification="restricted",
            item_count=1,
            content_hash="0" * 64,
        )
    with pytest.raises(ValidationError, match="canonical empty payload hash"):
        PayloadDescriptor(
            payload_kind="aggregate_metrics.v1",
            storage_mode="none",
            data_classification="confidential",
            item_count=0,
            content_hash="0" * 64,
        )
    assert (
        canonical_sha256(None)
        == PayloadDescriptor(
            payload_kind="aggregate_metrics.v1",
            storage_mode="none",
            data_classification="confidential",
            item_count=0,
            content_hash=canonical_sha256(None),
        ).content_hash
    )


def test_result_rejects_lying_item_count_and_unexplained_filter_counts() -> None:
    result = _result()
    with pytest.raises(ValidationError, match="payload item count mismatch"):
        ToolResultEnvelope.model_validate(
            {
                **result.model_dump(),
                "payload_descriptor": result.payload_descriptor.model_copy(
                    update={"item_count": 2}
                ),
            }
        )
    with pytest.raises(ValidationError, match="explicit limitation"):
        ToolResultEnvelope.model_validate({**result.model_dump(), "limitation_codes": ()})


def test_result_rejects_scope_provenance_and_unknown_field_leakage() -> None:
    result = _result()
    with pytest.raises(ValidationError, match="provenance exceeds authorized sources"):
        ToolResultEnvelope.model_validate(
            {
                **result.model_dump(),
                "policy_proof": result.policy_proof.model_copy(
                    update={"authorized_source_ids": ("another-source",)}
                ),
            }
        )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ToolResultEnvelope.model_validate(
            {**result.model_dump(), "raw_sql": "select secret from customer"}
        )
