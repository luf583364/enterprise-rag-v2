"""V3 preferences cannot grant authority or fall through the legacy chat path."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.chat import chat
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.query_routing.query_envelope_service import (
    QueryEnvelopeNetworkContextRequired,
    QueryEnvelopeService,
)
from app.core.config import FeatureFlags
from app.domain.identity.models import UserRole
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.query_routing.query_envelope import QueryEnvelopeV3, has_historical_analysis_ref
from app.schemas.chat import ChatRequest
from app.schemas.chat_ingress import ChatIngressRequestV3
from app.tests.test_query_envelope_service import _principal, _runtime, _RevisionSource


PREFERENCE = {
    "network_contract_version": "network-policy.v1",
    "answer_method": "cloud",
    "expected_network_binding_revision": 1,
}


def _build(request, context=None):
    return QueryEnvelopeService().build(
        LegacyChatIngressAdapter().to_ingress(request),
        principal=_principal("owner", UserRole.ANALYST),
        session_revisions=_RevisionSource(1),
        runtime_snapshot=_runtime(),
        request_id="request",
        root_span_id="span",
        restricted_snapshot_enabled=False,
        network_context=context,
    )


def _context(request):
    base = _build(ChatRequest(message=request.message, session_id=request.session_id))
    return ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id="request",
        trace_id="request",
        actor_id="owner",
        auth_session_id=base.actor_context.auth_session_id,
        workspace_id="workspace",
        conversation_session_id=request.session_id,
        network_binding_revision=1,
        answer_method="cloud",
        recipient_set_hash="a" * 64,
        release_id=base.runtime_snapshot.release_id,
        data_profile_version=base.runtime_snapshot.data_profile_version,
        source_binding_version=base.runtime_snapshot.source_binding_version,
        model_access_release_id="model-release",
        authorization_revision=0,
        network_policy_revision=1,
    )


def test_v3_requires_server_network_context_and_preserves_system_release():
    request = ChatRequest(message="synthetic question", session_id="conversation-1", **PREFERENCE)
    assert isinstance(LegacyChatIngressAdapter().to_ingress(request), ChatIngressRequestV3)
    with pytest.raises(QueryEnvelopeNetworkContextRequired):
        _build(request)
    context = _context(request)
    envelope = _build(request, context)
    assert isinstance(envelope, QueryEnvelopeV3)
    assert envelope.runtime_snapshot.release_id != context.model_access_release_id
    assert envelope.network_context == context
    assert not has_historical_analysis_ref(envelope)
    assert (
        LegacyChatIngressAdapter().to_legacy(envelope, compatibility_request=request).answer_method
        == "cloud"
    )


def test_web_search_envelope_does_not_carry_internal_resource_scope():
    request = ChatRequest(
        message="今天南京的天气是什么样的啊？",
        session_id="conversation-1",
        **{**PREFERENCE, "answer_method": "web_search"},
    )
    context = _context(request).model_copy(update={"answer_method": "web_search"})

    envelope = _build(request, context)

    assert envelope.requested_resources.model_dump(mode="json") == {
        "selection_mode": "auto",
        "knowledge_base_ids": [],
        "document_ids": [],
        "attachment_refs": [],
    }


@pytest.mark.parametrize(
    "field",
    [
        "actor_id",
        "auth_session_id",
        "request_id",
        "release_id",
        "data_profile_version",
        "source_binding_version",
    ],
)
def test_context_mismatch_cannot_cross_the_envelope_boundary(field):
    request = ChatRequest(message="synthetic question", session_id="conversation-1", **PREFERENCE)
    with pytest.raises(ValidationError):
        _build(request, _context(request).model_copy(update={field: "different"}))


def test_v3_preserves_exact_historical_analysis_selection():
    reference = {
        "artifact_id": "artifact",
        "artifact_schema_version": "analysis-output-envelope.v1",
        "revision": 1,
        "artifact_hash": "b" * 64,
    }
    request = ChatRequest(
        message="synthetic report",
        session_id="conversation-1",
        delivery_preference="report",
        requested_analysis_output_ref=reference,
        **PREFERENCE,
    )
    envelope = _build(request, _context(request))
    assert has_historical_analysis_ref(envelope)
    assert (
        LegacyChatIngressAdapter()
        .to_legacy(envelope, compatibility_request=request)
        .requested_analysis_output_ref
        == request.requested_analysis_output_ref
    )
    with pytest.raises(ValidationError):
        ChatRequest(message="synthetic", requested_analysis_output_ref=reference, **PREFERENCE)


@pytest.mark.parametrize(
    "forged",
    [
        {"answer_method": "unknown"},
        {"network_contract_version": "network-policy.v99"},
        {"expected_network_binding_revision": True},
        {"expected_network_binding_revision": -1},
        {"egress_allowed": True},
        {"model_access_release_id": "forged"},
        {"network_context": {}},
    ],
)
def test_http_network_preferences_reject_unknown_authority_and_types(forged):
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({"message": "synthetic", **PREFERENCE, **forged})


@pytest.mark.parametrize(
    "fields,status,code",
    [
        ({"answer_method": "cloud"}, 409, "network_context_required"),
        (PREFERENCE, 503, "network_modes_unavailable"),
    ],
)
@pytest.mark.parametrize("bounded", [False, True])
def test_mode_requests_fail_before_touching_any_legacy_provider(
    fields, status, code, bounded, monkeypatch
):
    class NoProviderAccess:
        def __getattr__(self, _):
            raise AssertionError("a rejected preference touched the legacy container")

    def no_identity_lookup(_):
        pytest.fail("a rejected preference reached bounded submission")

    monkeypatch.setattr("app.api.chat.get_identity_service", no_identity_lookup)
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            chat(
                ChatRequest(message="synthetic", stream=True, **fields),
                role="analyst",
                container=NoProviderAccess(),
                settings=SimpleNamespace(
                    flags=FeatureFlags(
                        _env_file=None,
                        network_modes_v1=False,
                        bounded_chat_agent_v1=bounded,
                        attachment_shipment_continuation_v1=False,
                    )
                ),
                principal=None,
            )
        )
    assert error.value.status_code == status
    assert error.value.detail["code"] == code
