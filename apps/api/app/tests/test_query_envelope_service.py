from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from starlette.requests import Request

from app.api.auth import require_authenticated_or_api_key
from app.application.query_routing.query_envelope_service import (
    QueryEnvelopeAuthenticationRequired,
    QueryEnvelopeService,
    QueryEnvelopeSessionDenied,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    QueryEnvelope,
    QueryEnvelopeV2,
    RuntimeSnapshot,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.schemas.chat_ingress import (
    ChatIngressRequest,
    ChatIngressRequestV2,
    DeliveryPreferenceInput,
    RequestedResourcesInput,
)


def test_chat_ingress_rejects_server_owned_fields_and_unknown_contract_version() -> None:
    payload = _ingress().model_dump(mode="json")
    for field, value in (
        ("actor_id", "forged-user"),
        ("role", "admin"),
        ("trace_id", "client-trace"),
        ("source_binding_version", "forged-binding"),
        ("runtime_snapshot", {"release_id": "forged"}),
        ("sql", "SELECT * FROM customer_orders"),
    ):
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            ChatIngressRequest.model_validate({**payload, field: value})

    with pytest.raises(ValidationError):
        ChatIngressRequest.model_validate({**payload, "contract_version": "chat-ingress.v999"})


def test_chat_ingress_enforces_query_history_and_resource_bounds() -> None:
    payload = _ingress().model_dump(mode="json")
    for message in ("", "   ", "x" * 16_001):
        with pytest.raises(ValidationError):
            ChatIngressRequest.model_validate({**payload, "message": message})

    with pytest.raises(ValidationError):
        ChatIngressRequest.model_validate(
            {
                **payload,
                "requested_resources": {
                    "knowledge_base_ids": [f"kb-{index}" for index in range(33)]
                },
            }
        )
    with pytest.raises(ValidationError):
        ChatIngressRequest.model_validate(
            {
                **payload,
                "history": [{"role": "user", "content": f"turn-{index}"} for index in range(101)],
            }
        )


def test_builder_rejects_anonymous_identity_and_ignores_client_identity_attempts() -> None:
    service = QueryEnvelopeService()
    with pytest.raises(QueryEnvelopeAuthenticationRequired):
        service.build(
            _ingress(),
            principal=None,
            session_revisions=_RevisionSource(3),
            runtime_snapshot=_runtime(),
            request_id="request-1",
            root_span_id="span-root",
            restricted_snapshot_enabled=True,
        )

    envelope = service.build(
        _ingress(),
        principal=_principal("server-user", UserRole.ANALYST),
        session_revisions=_RevisionSource(3),
        runtime_snapshot=_runtime(),
        request_id="request-1",
        root_span_id="span-root",
        restricted_snapshot_enabled=True,
        received_at=datetime(2026, 7, 20, 9, 0, tzinfo=UTC),
    )

    assert envelope.actor_context.actor_id == "server-user"
    assert envelope.actor_context.role == "analyst"
    assert envelope.request_context.request_id == envelope.request_context.trace_id
    assert envelope.query_input.raw_query == "比较本月和上月发货量"


def test_valid_api_key_maps_to_fixed_compatibility_principal() -> None:
    settings = Settings(_env_file=None, api_key="server-secret", admin_role="admin")
    principal = require_authenticated_or_api_key(
        Request({"type": "http", "headers": []}),
        x_api_key="server-secret",
        settings=settings,
        identity_service=_NoIdentity(),
    )

    assert principal.user_id == "legacy-api-key"
    assert principal.session_id == "legacy-api-key"
    assert principal.role is UserRole.ADMIN


def test_builder_reads_actor_owned_session_revision_and_hides_ownership_mismatch(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'sessions.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    owner_sessions = SessionMessageService(store, owned_mode=True, actor_id="owner-1")
    other_sessions = SessionMessageService(store, owned_mode=True, actor_id="other-1")
    owner_sessions.create_session(
        session_type="dialogue",
        title="Owned session",
        session_id="conversation-1",
    )
    owner_sessions.append_message(
        "conversation-1",
        role="user",
        content="first turn",
        idempotency_key="message-1",
        expected_revision=0,
    )
    service = QueryEnvelopeService()

    envelope = service.build(
        _ingress(),
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=owner_sessions,
        runtime_snapshot=_runtime(),
        request_id="request-owner",
        root_span_id="span-owner",
        restricted_snapshot_enabled=False,
    )
    assert envelope.conversation_context.message_store_revision == 1
    assert envelope.conversation_context.history_source == "server"

    with pytest.raises(QueryEnvelopeSessionDenied) as denied:
        service.build(
            _ingress(),
            principal=_principal("other-1", UserRole.ANALYST),
            session_revisions=other_sessions,
            runtime_snapshot=_runtime(),
            request_id="request-other",
            root_span_id="span-other",
            restricted_snapshot_enabled=False,
        )
    assert "owner-1" not in str(denied.value)


def test_ordinary_chat_ignores_client_kb_and_document_scope_without_grant_fields() -> None:
    envelope = QueryEnvelopeService().build(
        _ingress(),
        principal=_principal("owner-1", UserRole.ADMIN),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-1",
        root_span_id="span-root",
        restricted_snapshot_enabled=False,
    )
    payload = envelope.model_dump(mode="json")

    assert payload["requested_resources"] == {
        "selection_mode": "all_authorized",
        "knowledge_base_ids": [],
        "document_ids": [],
        "attachment_refs": [],
    }
    assert "authorized_scope" not in payload
    assert "scope_grant" not in payload


def test_builder_selects_v2_only_for_historical_analysis_and_rechecks_report_mode() -> None:
    service = QueryEnvelopeService()
    ordinary = service.build(
        _ingress(),
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-v1",
        root_span_id="span-v1",
        restricted_snapshot_enabled=False,
    )
    assert type(ordinary) is QueryEnvelope

    historical_ref = AnalysisOutputArtifactRefV2(
        artifact_id="analysis-output-42",
        artifact_schema_version="analysis-output-envelope.v2",
        revision=3,
        artifact_hash="a" * 64,
    )
    report_ingress = ChatIngressRequestV2(
        **_ingress().model_dump(exclude={"contract_version", "delivery_preference"}),
        contract_version="chat-ingress.v2",
        delivery_preference=DeliveryPreferenceInput(mode="report", stream=True),
        requested_analysis_output_ref=historical_ref,
    )
    with pytest.raises(
        ValidationError,
        match="historical AnalysisOutput selection requires report delivery",
    ):
        ChatIngressRequestV2(
            **_ingress().model_dump(exclude={"contract_version", "delivery_preference"}),
            contract_version="chat-ingress.v2",
            delivery_preference=DeliveryPreferenceInput(mode="analysis", stream=True),
            requested_analysis_output_ref=historical_ref,
        )
    historical = service.build(
        report_ingress,
        principal=_principal("owner-1", UserRole.ANALYST),
        session_revisions=_RevisionSource(0),
        runtime_snapshot=_runtime(),
        request_id="request-v2",
        root_span_id="span-v2",
        restricted_snapshot_enabled=False,
    )
    assert isinstance(historical, QueryEnvelopeV2)
    assert historical.requested_analysis_output_ref == historical_ref

    invalid_ingress = report_ingress.model_copy(
        update={"delivery_preference": DeliveryPreferenceInput(mode="answer", stream=True)}
    )
    with pytest.raises(ValueError, match="historical AnalysisOutput selection requires report"):
        service.build(
            invalid_ingress,
            principal=_principal("owner-1", UserRole.ANALYST),
            session_revisions=_RevisionSource(0),
            runtime_snapshot=_runtime(),
            request_id="request-invalid",
            root_span_id="span-invalid",
            restricted_snapshot_enabled=False,
        )


def _ingress() -> ChatIngressRequest:
    return ChatIngressRequest(
        contract_version="chat-ingress.v1",
        message="比较本月和上月发货量",
        conversation_session_id="conversation-1",
        workspace_preference="business",
        requested_resources=RequestedResourcesInput(
            knowledge_base_ids=["kb-requested"],
            document_ids=["doc-requested"],
        ),
        delivery_preference=DeliveryPreferenceInput(
            mode="analysis",
            stream=True,
            export_formats=["xlsx"],
        ),
        client_correlation_id="client-1",
    )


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
        primary_department_id="department-sales",
    )


class _RevisionSource:
    def __init__(self, revision: int) -> None:
        self._revision = revision

    def current_revision(self, session_id: str) -> int:
        assert session_id == "conversation-1"
        return self._revision


class _NoIdentity:
    def authenticate(self, token):
        del token
        return None
