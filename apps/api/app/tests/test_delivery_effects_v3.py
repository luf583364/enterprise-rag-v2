from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.answer_view_model_v2 import ANSWER_VIEW_MODEL_V2
from app.domain.agent_run.delivery_effects_v3 import (
    ANSWER_VIEW_EVENT_CONTRACT_V1,
    DELIVERY_EMISSION_V1_SCHEMA_VERSION,
    PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
    REPORT_SNAPSHOT_STORE_CONTRACT_V1,
    DeliveryEmissionV1,
    PersistedDeliveryReceiptV1,
)
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.reporting.snapshot_v2 import REPORT_SNAPSHOT_V2_SCHEMA_VERSION

NOW = datetime(2026, 8, 21, 12, 0, tzinfo=UTC)


def _ref(artifact_id: str, schema: str, seed: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=seed * 64,
    )


def _request() -> RequestRef:
    return RequestRef(
        request_id="request:delivery-effects-v3",
        trace_id="request:delivery-effects-v3",
        agent_run_id="agent-run:delivery-effects-v3",
        actor_id="actor:delivery-effects-v3",
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context:delivery-effects-v3",
        context_packet_revision=1,
    )


def _scope() -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant:delivery-effects-v3",
        grant_version="scope-grant.v3",
        grant_hash="2" * 64,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=5),
    )


def _runtime() -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="release:delivery-effects-v3",
        runtime_data_profile_refs=(
            _ref(
                "profile:delivery-effects-v3",
                SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
                "3",
            ),
        ),
        capability_registry_version="capability-registry.v3",
        source_binding_versions=("source-binding.v3",),
        policy_snapshot_version="policy-snapshot.v3",
    )


def _receipt(
    *,
    report_snapshot_ref: VersionedArtifactRefV1 | None = None,
    persisted_at: datetime = NOW,
    idempotency_key: str = "persist:delivery-effects-v3",
) -> PersistedDeliveryReceiptV1:
    return PersistedDeliveryReceiptV1.create(
        persisted_delivery_receipt_id="persisted:delivery-effects-v3",
        request_ref=_request(),
        scope_grant_ref=_scope(),
        runtime_lineage_ref=_runtime(),
        report_snapshot_ref=report_snapshot_ref
        or _ref("report:delivery-effects-v3", REPORT_SNAPSHOT_V2_SCHEMA_VERSION, "4"),
        idempotency_key=idempotency_key,
        persisted_at=persisted_at,
    )


def _emission(
    *,
    receipt: PersistedDeliveryReceiptV1 | None = None,
    accepted_at: datetime = NOW + timedelta(seconds=1),
) -> DeliveryEmissionV1:
    return DeliveryEmissionV1.create(
        emission_id="emission:delivery-effects-v3",
        persisted_delivery=receipt or _receipt(),
        answer_view_ref=_ref("answer:delivery-effects-v3", ANSWER_VIEW_MODEL_V2, "5"),
        idempotency_key="emit:delivery-effects-v3",
        accepted_at=accepted_at,
    )


def test_persisted_delivery_receipt_is_self_verifying_and_reference_only() -> None:
    receipt = _receipt()
    restored = PersistedDeliveryReceiptV1.model_validate_json(receipt.model_dump_json())

    assert restored == receipt
    assert restored.store_contract == REPORT_SNAPSHOT_STORE_CONTRACT_V1
    assert restored.to_ref().artifact_schema_version == (
        PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION
    )
    assert restored.to_ref().artifact_hash == restored.content_hash
    assert set(restored.model_dump()) == {
        "request_ref",
        "scope_grant_ref",
        "runtime_lineage_ref",
        "report_snapshot_ref",
        "store_contract",
        "persisted_delivery_receipt_id",
        "revision",
        "idempotency_key",
        "closure_hash",
        "persisted_at",
        "schema_version",
        "content_hash",
    }
    assert not {"facts", "rows", "citations", "answer_view"} & set(restored.model_dump())
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PersistedDeliveryReceiptV1.model_validate(
            {**restored.model_dump(mode="json"), "facts": ("forbidden",)}
        )


def test_persisted_delivery_receipt_detects_closure_and_content_tampering() -> None:
    receipt = _receipt()
    changed_closure = receipt.model_dump(mode="json")
    changed_closure["report_snapshot_ref"]["artifact_hash"] = "6" * 64
    with pytest.raises(ValidationError, match="closure hash mismatch"):
        PersistedDeliveryReceiptV1.model_validate(changed_closure)

    changed_content = receipt.model_dump(mode="json")
    changed_content["content_hash"] = "7" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        PersistedDeliveryReceiptV1.model_validate(changed_content)


def test_persisted_delivery_receipt_requires_exact_schema_and_active_scope() -> None:
    with pytest.raises(ValidationError, match="Report Snapshot v2"):
        _receipt(report_snapshot_ref=_ref("report:wrong", "report-snapshot.v1", "8"))
    with pytest.raises(ValidationError, match="ScopeGrant validity"):
        _receipt(persisted_at=_scope().expires_at)
    with pytest.raises(ValidationError, match="timezone-aware"):
        _receipt(persisted_at=NOW.replace(tzinfo=None))
    with pytest.raises(ValidationError, match="runtime lineage hash mismatch"):
        PersistedDeliveryReceiptV1.create(
            persisted_delivery_receipt_id="persisted:invalid-runtime",
            request_ref=_request(),
            scope_grant_ref=_scope(),
            runtime_lineage_ref=_runtime().model_copy(update={"release_id": "tampered"}),
            report_snapshot_ref=_ref(
                "report:delivery-effects-v3",
                REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
                "4",
            ),
            idempotency_key="persist:invalid-runtime",
            persisted_at=NOW,
        )


def test_receipt_closure_is_stable_and_idempotency_key_is_not_authority() -> None:
    first = _receipt()
    replay = _receipt()
    different_key = _receipt(idempotency_key="persist:retry-key")
    changed_report = _receipt(
        report_snapshot_ref=_ref("report:other", REPORT_SNAPSHOT_V2_SCHEMA_VERSION, "9")
    )

    assert replay == first
    assert replay.to_ref() == first.to_ref()
    assert different_key.closure_hash == first.closure_hash
    assert different_key.content_hash != first.content_hash
    assert changed_report.closure_hash != first.closure_hash


def test_delivery_emission_derives_the_complete_persisted_closure() -> None:
    receipt = _receipt()
    emission = _emission(receipt=receipt)
    restored = DeliveryEmissionV1.model_validate_json(emission.model_dump_json())

    assert restored == emission
    assert restored.event_contract == ANSWER_VIEW_EVENT_CONTRACT_V1
    assert restored.request_ref == receipt.request_ref
    assert restored.scope_grant_ref == receipt.scope_grant_ref
    assert restored.runtime_lineage_ref == receipt.runtime_lineage_ref
    assert restored.report_snapshot_ref == receipt.report_snapshot_ref
    assert restored.persisted_delivery_ref == receipt.to_ref()
    assert restored.persisted_at == receipt.persisted_at
    assert restored.to_ref().artifact_schema_version == DELIVERY_EMISSION_V1_SCHEMA_VERSION
    assert not {"facts", "rows", "citations", "answer_view"} & set(restored.model_dump())


def test_delivery_emission_rejects_wrong_dependency_schema_and_time() -> None:
    with pytest.raises(ValidationError, match="Answer View Model v2"):
        DeliveryEmissionV1.create(
            emission_id="emission:wrong-answer",
            persisted_delivery=_receipt(),
            answer_view_ref=_ref("answer:wrong", "answer-view-model.v1", "a"),
            idempotency_key="emit:wrong-answer",
            accepted_at=NOW + timedelta(seconds=1),
        )
    with pytest.raises(ValidationError, match="cannot predate"):
        _emission(accepted_at=NOW - timedelta(seconds=1))
    with pytest.raises(ValidationError, match="ScopeGrant validity"):
        _emission(accepted_at=_scope().expires_at)


def test_delivery_emission_detects_closure_and_content_tampering() -> None:
    emission = _emission()
    changed_closure = emission.model_dump(mode="json")
    changed_closure["answer_view_ref"]["artifact_hash"] = "b" * 64
    with pytest.raises(ValidationError, match="closure hash mismatch"):
        DeliveryEmissionV1.model_validate(changed_closure)

    changed_content = emission.model_dump(mode="json")
    changed_content["content_hash"] = "c" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        DeliveryEmissionV1.model_validate(changed_content)
