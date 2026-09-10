from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.governed_effect import (
    DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION,
    EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION,
    EFFECT_OPERATION_MANIFEST_V1_SCHEMA_VERSION,
    DurableEffectRecordV1,
    EffectApprovalReceiptV1,
    EffectApprovalRequestV1,
    EffectOperationRefV1,
    EffectTargetBindingV1,
    GovernedEffectIntentV1,
    validate_governed_effect_admission,
)
from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)

NOW = datetime(2026, 9, 3, 9, 0, tzinfo=UTC)


def _artifact_ref(
    artifact_id: str,
    schema_version: str,
    *,
    seed: str = "a",
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema_version,
        revision=1,
        artifact_hash=seed * 64,
    )


def _request_ref() -> RequestRef:
    return RequestRef(
        request_id="request-1",
        trace_id="request-1",
        agent_run_id="agent-run-1",
        actor_id="actor-1",
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context-1",
        context_packet_revision=1,
    )


def _plan_ref() -> PlanRef:
    return PlanRef(
        route_plan_id="route-plan-1",
        route_plan_revision=1,
        route_plan_hash="2" * 64,
        execution_plan_id="execution-plan-1",
        execution_plan_revision=1,
        execution_plan_hash="3" * 64,
    )


def _scope_ref() -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="scope-grant-1",
        grant_version="1.0.0",
        grant_hash="4" * 64,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=15),
        authorization_revision=7,
        authorization_revalidate_at=NOW + timedelta(minutes=5),
    )


def _runtime_ref(*, policy: str = "effect-policy-release-1") -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="app-release-1",
        runtime_data_profile_refs=(
            _artifact_ref(
                "business-profile-1",
                SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
                seed="5",
            ),
        ),
        capability_registry_version="capability-registry-1",
        source_binding_versions=("business-binding-1",),
        policy_snapshot_version=policy,
    )


def _operation_ref() -> EffectOperationRefV1:
    return EffectOperationRefV1(
        operation_id="todo.create",
        operation_version="1.0.0",
        operation_manifest_ref=_artifact_ref(
            "todo.create",
            EFFECT_OPERATION_MANIFEST_V1_SCHEMA_VERSION,
            seed="6",
        ),
    )


def _target(*, kind: str = "user_owned") -> EffectTargetBindingV1:
    return EffectTargetBindingV1(
        target_kind=kind,
        target_ref="todo-reservation-1",
        target_version="reservation.v1",
        owner_actor_id="actor-1" if kind == "user_owned" else None,
        target_snapshot_hash="7" * 64,
        safe_target_summary="当前用户的待办事项",
    )


def _intent(
    *,
    effect_class: str = "E1_REVERSIBLE_USER_WRITE",
    target: EffectTargetBindingV1 | None = None,
) -> GovernedEffectIntentV1:
    return GovernedEffectIntentV1.build(
        effect_intent_id="effect-intent-1",
        revision=1,
        request_ref=_request_ref(),
        plan_ref=_plan_ref(),
        scope_grant_ref=_scope_ref(),
        runtime_lineage_ref=_runtime_ref(),
        requested_by_skill_ref=None,
        execution_node_id="todo-create-node",
        effect_class=effect_class,
        operation_ref=_operation_ref(),
        target_binding=target or _target(kind="user_owned"),
        parameter_hash="8" * 64,
        safe_effect_summary="创建一条仅当前用户可见且可撤销的待办事项",
        idempotency_key="request-1:todo.create:1",
        requested_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def _approval_chain(
    intent: GovernedEffectIntentV1,
) -> tuple[EffectApprovalRequestV1, EffectApprovalReceiptV1]:
    policy_ref = _artifact_ref(
        "effect-policy-release-1",
        EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION,
        seed="9",
    )
    request = EffectApprovalRequestV1.build(
        approval_request_id="approval-request-1",
        effect_intent=intent,
        approval_policy_ref=policy_ref,
        approver_mode="independent_checker",
        requested_at=NOW + timedelta(seconds=1),
        expires_at=NOW + timedelta(minutes=4),
    )
    receipt = EffectApprovalReceiptV1.build(
        approval_receipt_id="approval-receipt-1",
        approval_request=request,
        approved_by_actor_id="checker-1",
        approved_at=NOW + timedelta(seconds=2),
        expires_at=NOW + timedelta(minutes=3),
    )
    return request, receipt


def _admit(
    intent: GovernedEffectIntentV1,
    *,
    approval_request: EffectApprovalRequestV1 | None = None,
    approval_receipt: EffectApprovalReceiptV1 | None = None,
    **overrides: object,
):
    values: dict[str, object] = {
        "candidate": intent,
        "current_request_ref": _request_ref(),
        "current_plan_ref": _plan_ref(),
        "current_scope_grant_ref": _scope_ref(),
        "current_runtime_lineage_ref": _runtime_ref(),
        "now": NOW + timedelta(seconds=3),
        "budget_reserved": True,
        "idempotency_bindings": {},
        "approval_request": approval_request,
        "approval_receipt": approval_receipt,
        "consumed_approval_receipt_ids": frozenset(),
    }
    values.update(overrides)
    return validate_governed_effect_admission(**values)


def test_effect_intent_is_strict_frozen_hash_sealed_and_exact_versioned() -> None:
    intent = _intent()
    assert intent.to_ref().artifact_hash == intent.content_hash

    with pytest.raises(ValidationError):
        intent.effect_intent_id = "changed"  # type: ignore[misc]

    payload = intent.model_dump(mode="json")
    payload["tool_name"] = "arbitrary_write"
    with pytest.raises(ValidationError):
        GovernedEffectIntentV1.model_validate(payload)

    tampered = intent.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedEffectIntentV1.model_validate(tampered)

    with pytest.raises(ValidationError, match="cannot be latest"):
        EffectOperationRefV1(
            operation_id="todo.create",
            operation_version="latest",
            operation_manifest_ref=_operation_ref().operation_manifest_ref,
        )

    raw_e3 = intent.model_dump(mode="json")
    raw_e3["effect_class"] = "E3_PRIVILEGED_OR_IRREVERSIBLE"
    decision = validate_governed_effect_admission(
        candidate=raw_e3,
        current_request_ref=_request_ref(),
        current_plan_ref=_plan_ref(),
        current_scope_grant_ref=_scope_ref(),
        current_runtime_lineage_ref=_runtime_ref(),
        now=NOW + timedelta(seconds=3),
        budget_reserved=True,
    )
    assert decision.decision == "denied"
    assert decision.reason_code == "EFFECT_CLASS_PROHIBITED"

    raw_latest = intent.model_dump(mode="json")
    raw_latest["operation_ref"]["operation_version"] = "latest"
    assert (
        validate_governed_effect_admission(
            candidate=raw_latest,
            current_request_ref=_request_ref(),
            current_plan_ref=_plan_ref(),
            current_scope_grant_ref=_scope_ref(),
            current_runtime_lineage_ref=_runtime_ref(),
            now=NOW + timedelta(seconds=3),
            budget_reserved=True,
        ).reason_code
        == "EFFECT_VERSION_NOT_EXACT"
    )


def test_effect_class_enforces_e1_ownership_and_e2_target_kind() -> None:
    with pytest.raises(ValidationError, match="E1 target must be user_owned"):
        _intent(target=_target(kind="shared"))

    wrong_owner = _target().model_copy(update={"owner_actor_id": "actor-2"})
    with pytest.raises(ValidationError, match="E1 target owner must match"):
        _intent(target=wrong_owner)

    with pytest.raises(ValidationError, match="E2 target must be shared or external"):
        _intent(effect_class="E2_SHARED_OR_EXTERNAL_WRITE", target=_target())

    raw_wrong_owner = _intent().model_dump(mode="json")
    raw_wrong_owner["target_binding"]["owner_actor_id"] = "actor-2"
    assert (
        validate_governed_effect_admission(
            candidate=raw_wrong_owner,
            current_request_ref=_request_ref(),
            current_plan_ref=_plan_ref(),
            current_scope_grant_ref=_scope_ref(),
            current_runtime_lineage_ref=_runtime_ref(),
            now=NOW + timedelta(seconds=3),
            budget_reserved=True,
        ).reason_code
        == "EFFECT_TARGET_OWNERSHIP_MISMATCH"
    )


def test_e2_requires_exact_unexpired_one_shot_approval() -> None:
    intent = _intent(
        effect_class="E2_SHARED_OR_EXTERNAL_WRITE",
        target=_target(kind="external"),
    )
    approval_request, approval_receipt = _approval_chain(intent)

    admitted = _admit(
        intent,
        approval_request=approval_request,
        approval_receipt=approval_receipt,
    )
    assert admitted.decision == "admitted"
    assert admitted.reason_code == "EFFECT_ADMITTED"
    assert admitted.admission_fingerprint is not None

    assert _admit(intent).reason_code == "EFFECT_APPROVAL_REQUIRED"
    assert (
        _admit(
            intent,
            approval_request=approval_request,
            approval_receipt=approval_receipt,
            now=approval_receipt.expires_at,
        ).reason_code
        == "EFFECT_APPROVAL_EXPIRED"
    )
    assert (
        _admit(
            intent,
            approval_request=approval_request,
            approval_receipt=approval_receipt,
            consumed_approval_receipt_ids=frozenset({approval_receipt.approval_receipt_id}),
        ).reason_code
        == "EFFECT_APPROVAL_REPLAYED"
    )

    tampered_receipt = approval_receipt.model_copy(update={"idempotency_key": "other"})
    assert (
        _admit(
            intent,
            approval_request=approval_request,
            approval_receipt=tampered_receipt,
        ).reason_code
        == "EFFECT_APPROVAL_MISMATCH"
    )

    hash_tampered_receipt = approval_receipt.model_copy(update={"content_hash": "0" * 64})
    assert (
        _admit(
            intent,
            approval_request=approval_request,
            approval_receipt=hash_tampered_receipt,
        ).reason_code
        == "EFFECT_APPROVAL_MISMATCH"
    )


@pytest.mark.parametrize(
    ("overrides", "expected"),
    (
        (
            {"current_request_ref": _request_ref().model_copy(update={"actor_id": "actor-2"})},
            "EFFECT_REQUEST_MISMATCH",
        ),
        (
            {"current_plan_ref": _plan_ref().model_copy(update={"execution_plan_hash": "f" * 64})},
            "EFFECT_PLAN_MISMATCH",
        ),
        (
            {"current_scope_grant_ref": _scope_ref().model_copy(update={"grant_hash": "e" * 64})},
            "EFFECT_SCOPE_GRANT_MISMATCH",
        ),
        (
            {"current_runtime_lineage_ref": _runtime_ref(policy="effect-policy-release-2")},
            "EFFECT_RUNTIME_LINEAGE_MISMATCH",
        ),
        ({"budget_reserved": False}, "EFFECT_BUDGET_NOT_RESERVED"),
        (
            {"idempotency_bindings": {"request-1:todo.create:1": "f" * 64}},
            "EFFECT_IDEMPOTENCY_CONFLICT",
        ),
    ),
)
def test_admission_fails_closed_with_stable_reason_codes(
    overrides: dict[str, object],
    expected: str,
) -> None:
    decision = _admit(_intent(), **overrides)
    assert decision.decision == "denied"
    assert decision.reason_code == expected
    assert decision.admission_fingerprint is None


def test_scope_and_intent_expiry_fail_closed() -> None:
    intent = _intent()
    expired_scope = _scope_ref().model_copy(update={"expires_at": NOW + timedelta(seconds=2)})
    assert (
        _admit(intent, current_scope_grant_ref=expired_scope).reason_code
        == "EFFECT_SCOPE_GRANT_MISMATCH"
    )
    assert _admit(intent, now=intent.expires_at).reason_code == "EFFECT_INTENT_EXPIRED"
    assert (
        _admit(intent, now=intent.scope_grant_ref.expires_at).reason_code
        == "EFFECT_SCOPE_GRANT_EXPIRED"
    )


def test_durable_effect_record_is_contract_only_and_hash_sealed() -> None:
    intent = _intent()
    record = DurableEffectRecordV1.build(
        effect_record_id="effect-record-1",
        revision=1,
        effect_intent_ref=intent.to_ref(),
        approval_receipt_ref=None,
        effect_class=intent.effect_class,
        status="prepared",
        idempotency_key=intent.idempotency_key,
        admission_fingerprint="a" * 64,
        attempt=0,
        provider_correlation_hash=None,
        outcome_hash=None,
        recorded_at=NOW + timedelta(seconds=4),
    )
    assert record.schema_version == DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION

    tampered = record.model_dump(mode="json")
    tampered["status"] = "succeeded"
    with pytest.raises(ValidationError, match="content hash mismatch"):
        DurableEffectRecordV1.model_validate(tampered)


def test_p4_a_domain_has_no_runtime_tool_database_filesystem_or_network_entry() -> None:
    path = Path(__file__).parents[1] / "domain" / "agent_run" / "governed_effect.py"
    source = path.read_text(encoding="utf-8")
    forbidden = (
        "app.application",
        "app.infrastructure",
        "PlanExecutor",
        "AgentTool",
        "sqlalchemy",
        "requests.",
        "httpx",
        "open(",
        "subprocess",
    )
    assert not any(value in source for value in forbidden)
