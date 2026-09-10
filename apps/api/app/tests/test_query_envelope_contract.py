from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain.query_routing.hashing import canonical_json, canonical_sha256
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryEnvelopeV2,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)


def _analysis_output_ref() -> AnalysisOutputArtifactRefV2:
    return AnalysisOutputArtifactRefV2(
        artifact_id="analysis-output-42",
        artifact_schema_version="analysis-output-envelope.v2",
        revision=3,
        artifact_hash="a" * 64,
    )


def _envelope(**overrides: object) -> QueryEnvelope:
    payload: dict[str, object] = {
        "schema_version": "query-envelope.v1",
        "request_context": RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="span-root",
            received_at=datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
            client_correlation_id="client-7",
        ),
        "actor_context": ActorContext(
            actor_id="user-1",
            role="analyst",
            department="operations",
            auth_session_id="auth-1",
            identity_version="identity-v3",
        ),
        "conversation_context": ConversationContext(
            conversation_session_id="conversation-1",
            message_store_revision=4,
            history_source="server",
        ),
        "query_input": QueryInput(
            raw_query="比较本月与上月的发货量",
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        "workspace_preference": "business",
        "requested_resources": RequestedResources(
            knowledge_base_ids=["kb-1"],
            document_ids=["doc-1"],
            attachment_refs=[],
        ),
        "delivery_preference": DeliveryPreference(
            mode="analysis",
            stream=True,
            export_formats=["xlsx"],
        ),
        "runtime_snapshot": RuntimeSnapshot(
            release_id="release-9",
            configuration_version="config-2",
            capability_registry_version="capability-5",
            standard_business_model_version="business-model-1",
            data_profile_version="profile-smoke-3",
            source_binding_version="binding-8",
        ),
        "replay_policy": ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=True,
        ),
    }
    payload.update(overrides)
    return QueryEnvelope.model_validate(payload)


def test_query_envelope_is_frozen_strict_and_deeply_immutable() -> None:
    envelope = _envelope()

    with pytest.raises(ValidationError):
        envelope.workspace_preference = "knowledge"  # type: ignore[misc]

    assert isinstance(envelope.requested_resources.knowledge_base_ids, tuple)
    with pytest.raises(AttributeError):
        envelope.requested_resources.knowledge_base_ids.append("kb-2")  # type: ignore[attr-defined]

    payload = envelope.model_dump(mode="json")
    payload["connector_type"] = "oracle"
    with pytest.raises(ValidationError):
        QueryEnvelope.model_validate(payload)


def test_query_envelope_requires_server_history_and_matching_request_trace_ids() -> None:
    with pytest.raises(ValidationError, match="request_id must equal trace_id"):
        _envelope(
            request_context=RequestContext(
                request_id="req-1",
                trace_id="client-chosen-trace",
                root_span_id="span-root",
                received_at=datetime(2026, 7, 20, 8, 30, tzinfo=UTC),
            )
        )

    with pytest.raises(ValidationError):
        ConversationContext(
            conversation_session_id="conversation-1",
            message_store_revision=0,
            history_source="client",  # type: ignore[arg-type]
        )


def test_query_envelope_preserves_raw_query_and_excludes_routing_or_grant_fields() -> None:
    envelope = _envelope()
    payload = envelope.model_dump(mode="json")

    assert payload["query_input"]["raw_query"] == "比较本月与上月的发货量"
    for forbidden in (
        "effective_query",
        "goals",
        "route",
        "resolved_slots",
        "authorized_scope_grant",
        "sql",
    ):
        invalid = dict(payload)
        invalid[forbidden] = "untrusted"
        with pytest.raises(ValidationError):
            QueryEnvelope.model_validate(invalid)


def test_query_envelope_rejects_blank_query_naive_time_and_invalid_versions() -> None:
    with pytest.raises(ValidationError, match="raw_query must not be blank"):
        _envelope(query_input=QueryInput(raw_query="   ", locale="zh-CN", timezone="UTC"))

    with pytest.raises(ValidationError, match="received_at must be timezone-aware"):
        RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="span-root",
            received_at=datetime(2026, 7, 20, 8, 30),
        )

    with pytest.raises(ValidationError):
        RuntimeSnapshot(
            release_id="",
            configuration_version="config-2",
            capability_registry_version="capability-5",
            standard_business_model_version="business-model-1",
            data_profile_version="profile-smoke-3",
            source_binding_version="binding-8",
        )


def test_canonical_hash_is_stable_and_sensitive_to_contract_changes() -> None:
    envelope = _envelope()
    equivalent = QueryEnvelope.model_validate(envelope.model_dump(mode="json"))
    changed = _envelope(
        conversation_context=ConversationContext(
            conversation_session_id="conversation-1",
            message_store_revision=5,
            history_source="server",
        )
    )

    assert canonical_json(envelope) == canonical_json(equivalent)
    assert canonical_sha256(envelope) == canonical_sha256(equivalent)
    assert canonical_sha256(envelope) != canonical_sha256(changed)
    assert len(canonical_sha256(envelope)) == 64


def test_query_envelope_v2_adds_one_exact_historical_analysis_ref() -> None:
    payload = _envelope(
        delivery_preference=DeliveryPreference(mode="report", stream=True)
    ).model_dump(mode="json")
    payload.update(
        schema_version="query-envelope.v2",
        requested_analysis_output_ref=_analysis_output_ref().model_dump(mode="json"),
    )

    envelope = QueryEnvelopeV2.model_validate(payload)
    restored = QueryEnvelopeV2.model_validate_json(envelope.model_dump_json())

    assert restored == envelope
    assert restored.requested_analysis_output_ref.revision == 3
    assert restored.requested_analysis_output_ref.artifact_hash == "a" * 64


def test_query_envelope_v1_remains_closed_to_historical_analysis_selection() -> None:
    payload = _envelope().model_dump(mode="json")
    payload["requested_analysis_output_ref"] = _analysis_output_ref().model_dump(mode="json")

    with pytest.raises(ValidationError):
        QueryEnvelope.model_validate(payload)


def test_query_envelope_v2_requires_report_delivery_and_an_exact_revision() -> None:
    payload = _envelope().model_dump(mode="json")
    payload.update(
        schema_version="query-envelope.v2",
        requested_analysis_output_ref=_analysis_output_ref().model_dump(mode="json"),
    )
    with pytest.raises(ValidationError, match="requires report delivery"):
        QueryEnvelopeV2.model_validate(payload)

    payload["delivery_preference"] = DeliveryPreference(mode="report", stream=True).model_dump(
        mode="json"
    )
    payload["requested_analysis_output_ref"]["revision"] = 0
    with pytest.raises(ValidationError):
        QueryEnvelopeV2.model_validate(payload)
