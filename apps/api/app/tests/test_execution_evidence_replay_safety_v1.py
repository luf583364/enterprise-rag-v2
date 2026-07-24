import json

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.observability.replay import (
    ExecutionEvidenceReplayControl,
    ReplayAuthorizedScopeProjection,
    ReplayCaptureInput,
    ReplayProjectionPolicy,
    ReplayProjector,
    ReplaySufficiencyDecisionRef,
)
from app.tests._evidence_ingress_fixtures import refs


def _control() -> ExecutionEvidenceReplayControl:
    request, plan, grant, runtime = refs()
    return ExecutionEvidenceReplayControl(
        request_ref=request,
        plan_refs=(plan,),
        scope_grant_ref=grant,
        runtime_ref=runtime,
        authorized_scope=ReplayAuthorizedScopeProjection(
            role="analyst",
            authorized_capability_ids=("business_lookup",),
            authorized_source_ids=("sales_smoke",),
            authorized_entity_ids=("company-1",),
            row_policy_refs=("row-v1",),
            field_policy_refs=("field-v1",),
        ),
        execution_batch_refs=(
            ArtifactRef(
                artifact_id="batch-1", revision=1, artifact_hash="1" * 64
            ),
        ),
        evidence_bundle_refs=(
            ArtifactRef(
                artifact_id="bundle-1", revision=1, artifact_hash="2" * 64
            ),
        ),
        sufficiency_decisions=(
            ReplaySufficiencyDecisionRef(
                decision_id="decision-1",
                decision_hash="3" * 64,
                outcome="sufficient",
                reason_codes=("EVIDENCE_SUFFICIENT",),
            ),
        ),
        graph_ref="graph-1",
        graph_hash="4" * 64,
    )


def test_execution_control_is_removed_before_encryption_without_permission() -> None:
    source = ReplayCaptureInput(
        effective_query="safe query",
        execution_evidence_control=_control(),
    )

    projected = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields={"query"}),
    )

    assert projected.effective_query == "safe query"
    assert projected.execution_evidence_control is None


def test_authorized_replay_keeps_control_proof_but_has_no_payload_escape_field() -> None:
    projected = ReplayProjector.project(
        ReplayCaptureInput(
            effective_query="safe query",
            execution_evidence_control=_control(),
        ),
        policy=ReplayProjectionPolicy(
            visible_fields={"execution_evidence_control"}
        ),
    )
    serialized = json.dumps(projected.model_dump(mode="json"), ensure_ascii=False).lower()

    assert projected.effective_query is None
    assert projected.execution_evidence_control is not None
    assert "sales_smoke" in serialized
    for forbidden in ("customer_rows", "raw_rows", "sql", "document_text", "dsn"):
        assert forbidden not in serialized


def test_replay_control_contract_rejects_raw_rows_sql_and_arbitrary_metadata() -> None:
    payload = _control().model_dump()
    for field, value in (
        ("customer_rows", [["secret"]]),
        ("sql", "SELECT * FROM orders"),
        ("metadata", {"provider": "oracle"}),
    ):
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            ExecutionEvidenceReplayControl.model_validate({**payload, field: value})


def test_replay_control_plan_lineage_and_delta_pair_are_closed() -> None:
    payload = _control().model_dump()
    with pytest.raises(ValidationError, match="together"):
        ExecutionEvidenceReplayControl.model_validate(
            {**payload, "delta_fingerprint": "5" * 64}
        )
