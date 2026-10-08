from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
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
    RequirementBinding,
    RuntimeRef,
    SafeToolError,
    ScopeGrantRef,
    SourceKind,
    SourceProvenance,
    TemporalScope,
    ToolPayload,
    ToolResultEnvelope,
    derive_batch_status,
    describe_inline_payload,
    summarize_content,
    summarize_failures,
)
from app.domain.evidence.ports import EvidenceIngressContext
from app.domain.query_routing.hashing import canonical_sha256

NOW = datetime(2026, 7, 22, 9, 0, tzinfo=UTC)


def refs():
    request = RequestRef(
        request_id="req-1",
        trace_id="req-1",
        agent_run_id="run-1",
        actor_id="user-1",
        workspace="hybrid",
        query_envelope_hash="a" * 64,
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
        source_binding_version="binding-v1",
        policy_snapshot_version="policy-v1",
    )
    return request, plan, grant, runtime


def result(
    *,
    payload: ToolPayload | None,
    tool_call_id: str,
    node_id: str,
    capability_id: str,
    source_kind: SourceKind,
    source_id: str,
    requirement_id: str,
    evidence_kind: str,
    status: str = "ok",
    freshness: Freshness | None = None,
    subject_refs: tuple[str, ...] = (),
    data_classification: Literal["internal", "confidential", "restricted"] = ("confidential"),
) -> ToolResultEnvelope:
    request, plan, grant, runtime = refs()
    ok = status == "ok"
    empty = status == "empty"
    descriptor = (
        describe_inline_payload(
            payload,
            item_count=_item_count(payload),
            data_classification=data_classification,
        )
        if ok and payload is not None
        else PayloadDescriptor(
            payload_kind=(payload.payload_kind if payload is not None else "aggregate_metrics.v1"),
            storage_mode="none",
            data_classification=data_classification,
            item_count=0,
            content_hash=canonical_sha256(None),
        )
    )
    provenance = (
        (
            SourceProvenance(
                source_kind=source_kind,
                source_id=source_id,
                source_version=f"{source_id}-v1",
                release_id=runtime.release_id,
                snapshot_id=("snapshot-1" if source_kind != "knowledge_document" else None),
                index_version=("index-v1" if source_kind == "knowledge_document" else None),
                connector_id="test-contract-adapter",
                connector_version="v1",
                data_profile_id=runtime.runtime_data_profile_id,
                data_profile_version=runtime.runtime_data_profile_version,
                retrieved_at=NOW,
            ),
        )
        if ok or empty
        else ()
    )
    return ToolResultEnvelope(
        tool_call_id=tool_call_id,
        idempotency_key=f"batch-key:{node_id}:attempt-1",
        request_ref=request,
        plan_ref=plan,
        scope_grant_ref=grant,
        runtime_ref=runtime,
        node_ref=NodeRef(node_id=node_id, attempt=1, execution_round=1, superstep=0),
        capability_ref=CapabilityRef(
            capability_id=capability_id,
            capability_version="v1",
            adapter_id="test-contract-adapter",
            adapter_version="v1",
        ),
        status=status,  # type: ignore[arg-type]
        requirement_bindings=(
            RequirementBinding(
                requirement_id=requirement_id,
                evidence_kind=evidence_kind,
                subject_refs=subject_refs,
            ),
        ),
        policy_proof=PolicyProof(
            grant_id=grant.grant_id,
            grant_version=grant.grant_version,
            grant_hash=grant.grant_hash,
            authorized_capability_id=capability_id,
            authorized_source_ids=(source_id,),
            authorized_entity_refs=subject_refs,
            decision="allowed",
            row_policy_refs=("row-v1",),
            field_policy_refs=("field-v1",),
            redacted_field_count=0,
            removed_row_count=0,
            output_classification=data_classification,
            policy_snapshot_version=runtime.policy_snapshot_version,
        ),
        provenance=provenance,
        entity_refs=subject_refs,
        temporal_scope=TemporalScope(
            period_start=NOW.date(),
            period_end=NOW.date(),
            timezone="Asia/Shanghai",
        ),
        freshness=freshness or Freshness(status="known", data_as_of=NOW),
        payload_descriptor=descriptor,
        payload=(payload if ok else None),
        execution_metrics=ExecutionMetrics(
            started_at=NOW,
            completed_at=NOW + timedelta(milliseconds=5),
            duration_ms=5,
        ),
        error=(
            None
            if ok or empty
            else SafeToolError(
                code="SAFE_TEST_FAILURE",
                message_key="tool.safe_test_failure",
                retryable=False,
            )
        ),
    )


def batch(*results: ToolResultEnvelope) -> ExecutionResultBatch:
    request, plan, grant, runtime = refs()
    values = tuple(results)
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
        status=derive_batch_status(values),
        results=values,
        dependency_summary=DependencySummary(
            total_nodes=len(values),
            terminal_nodes=len(values),
            dependency_blocked_nodes=0,
            max_parallel_nodes=max(1, len(values)),
        ),
        budget_usage=BudgetUsage(
            max_calls=max(1, len(values)),
            used_calls=len(values),
            max_elapsed_ms=1_000,
            elapsed_ms=5,
        ),
        failure_summary=summarize_failures(values),
        content_summary=summarize_content(values),
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=5),
    )


def ingress_context(value: ExecutionResultBatch) -> EvidenceIngressContext:
    return EvidenceIngressContext(
        request_ref=value.request_ref,
        plan_ref=value.plan_ref,
        scope_grant_ref=value.scope_grant_ref,
        runtime_ref=value.runtime_ref,
        expected_batch_id=value.batch_id,
        expected_batch_revision=value.revision,
        expected_batch_hash=value.batch_hash,
    )


def _item_count(payload: ToolPayload) -> int:
    if isinstance(payload, AggregateMetricsPayload):
        return len(payload.metrics)
    if hasattr(payload, "records"):
        return len(payload.records)
    if hasattr(payload, "excerpts"):
        return len(payload.excerpts)
    if hasattr(payload, "results"):
        return len(payload.results)
    return len(payload.selected_turn_refs)
