from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.query_routing.query_envelope import QueryEnvelope, QueryEnvelopeV2, RuntimeSnapshot
from app.domain.query_routing.pending_state import PendingRouteResume
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.chat_ingress import (
    ChatIngressRequest,
    ChatIngressRequestV2,
    RequestedResourcesInput,
)


def test_legacy_request_roundtrip_discards_client_kb_authority_and_preserves_history() -> None:
    adapter = LegacyChatIngressAdapter()
    original = ChatRequest(
        message="介绍产品",
        session_id="conversation-1",
        kb_id="kb-1",
        collection_name="legacy-collection",
        history=[ChatTurn(role="user", content="上一轮")],
        stream=False,
        workspace_mode="knowledge",
        client_correlation_id="client-1",
        expected_session_revision=2,
        clarification_resume=PendingRouteResume(
            pending_route_state_id="pending-1",
            resume_token="a" * 32,
        ),
    )
    ingress = adapter.to_ingress(original)
    envelope = QueryEnvelopeService().build(
        ingress,
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(2),
        runtime_snapshot=_runtime(),
        request_id="request-1",
        root_span_id="span-root",
        restricted_snapshot_enabled=False,
    )

    restored = adapter.to_legacy(envelope, compatibility_request=original)

    assert restored.message == original.message
    assert restored.session_id == original.session_id
    assert restored.kb_id is None
    assert restored.collection_name is None
    assert restored.resource_ids == []
    assert restored.history == original.history
    assert len(restored.history) == 1
    assert restored.expected_session_revision == 2
    assert ingress.clarification_resume == original.clarification_resume
    assert restored.clarification_resume == original.clarification_resume
    assert type(envelope) is QueryEnvelope
    assert restored.delivery_preference == "answer"
    assert restored.requested_analysis_output_ref is None
    assert type(ingress) is ChatIngressRequest
    assert "requested_analysis_output_ref" not in ingress.model_dump()
    assert set(ingress.model_dump()) == {
        "contract_version",
        "message",
        "conversation_session_id",
        "workspace_preference",
        "requested_resources",
        "delivery_preference",
        "client_correlation_id",
        "clarification_resume",
        "history",
    }
    assert ingress.contract_version == "chat-ingress.v1"


def test_legacy_adapter_preserves_auto_workspace_preference() -> None:
    original = ChatRequest(
        message="解释牛顿第一定律",
        session_id="conversation-1",
        workspace_mode="auto",
    )
    adapter = LegacyChatIngressAdapter()
    envelope = QueryEnvelopeService().build(
        adapter.to_ingress(original),
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-1",
        root_span_id="span-root",
        restricted_snapshot_enabled=False,
    )

    restored = adapter.to_legacy(envelope, compatibility_request=original)

    assert envelope.workspace_preference == "auto"
    assert restored.workspace_mode == "auto"


@pytest.mark.parametrize("preference", ["answer", "analysis", "report"])
def test_legacy_adapter_roundtrips_delivery_preference_on_v1(preference: str) -> None:
    original = ChatRequest(
        message="生成内容",
        session_id="conversation-1",
        delivery_preference=preference,
    )
    adapter = LegacyChatIngressAdapter()
    ingress = adapter.to_ingress(original)
    envelope = QueryEnvelopeService().build(
        ingress,
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-preference",
        root_span_id="span-preference",
        restricted_snapshot_enabled=False,
    )
    restored = adapter.to_legacy(envelope, compatibility_request=original)

    assert type(ingress) is ChatIngressRequest
    assert type(envelope) is QueryEnvelope
    assert ingress.delivery_preference.mode == preference
    assert restored.delivery_preference == preference


def test_chat_request_rejects_short_clarification_tokens() -> None:
    with pytest.raises(ValueError):
        ChatRequest(
            message="2026年",
            clarification_resume={
                "pending_route_state_id": "pending-1",
                "resume_token": "short",
            },
        )


def test_legacy_adapter_preserves_chat_attachment_references() -> None:
    adapter = LegacyChatIngressAdapter()
    original = ChatRequest(message="分析附件", session_id="conversation-1")
    ingress = adapter.to_ingress(original).model_copy(
        update={"requested_resources": RequestedResourcesInput(attachment_refs=["attachment-1"])}
    )
    envelope = QueryEnvelopeService().build(
        ingress,
        principal=_principal("owner-1", UserRole.ADMIN),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-1",
        root_span_id="span-root",
        restricted_snapshot_enabled=False,
    )

    restored = adapter.to_legacy(envelope, compatibility_request=original)

    assert restored.attachment_refs == ["attachment-1"]


def test_legacy_adapter_roundtrips_report_preference_and_historical_analysis_ref() -> None:
    original = ChatRequest(
        message="把历史分析做成报告",
        session_id="conversation-1",
        delivery_preference="report",
        requested_analysis_output_ref={
            "artifact_id": "analysis-output-42",
            "artifact_schema_version": "analysis-output-envelope.v2",
            "revision": 3,
            "artifact_hash": "a" * 64,
        },
    )
    adapter = LegacyChatIngressAdapter()
    ingress = adapter.to_ingress(original)
    envelope = QueryEnvelopeService().build(
        ingress,
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-report",
        root_span_id="span-report",
        restricted_snapshot_enabled=False,
    )
    restored = adapter.to_legacy(envelope, compatibility_request=original)

    assert isinstance(envelope, QueryEnvelopeV2)
    assert isinstance(ingress, ChatIngressRequestV2)
    assert ingress.contract_version == "chat-ingress.v2"
    assert ingress.delivery_preference.mode == "report"
    assert envelope.requested_analysis_output_ref == original.requested_analysis_output_ref
    assert restored.delivery_preference == "report"
    assert restored.requested_analysis_output_ref == original.requested_analysis_output_ref


def _runtime() -> RuntimeSnapshot:
    return RuntimeSnapshot(
        release_id="release-1",
        configuration_version="config-1",
        capability_registry_version="capability-1",
        standard_business_model_version="business-model-1",
        data_profile_version="data-profile-1",
        source_binding_version="source-binding-1",
    )


def _principal(user_id: str, role: UserRole) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department="operations",
        role=role,
        must_change_password=False,
        session_id=f"auth-{user_id}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


class _RevisionSource:
    def __init__(self, revision: int) -> None:
        self._revision = revision

    def current_revision(self, session_id: str) -> int:
        assert session_id == "conversation-1"
        return self._revision
