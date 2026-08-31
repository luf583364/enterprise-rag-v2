"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, ValidationError

from app.api.auth import (
    get_identity_service,
    enforce_capability,
    optional_authenticated_or_api_key,
    require_session_capability,
    resolve_role,
)
from app.application.business_service import (
    AnalysisDetailPage,
    AnalyticsCapabilitiesResponse,
    BusinessAnalyticsRequest,
    BusinessAnalyticsResponse,
    BusinessService,
)
from app.application.chat_attachment_service import attach_context_to_message
from app.application.chat_service import (
    RETRIEVAL_PROGRESS_TEXT,
    chat_response_from_stream,
    run_chat_stream,
)
from app.application.container import Container, get_container
from app.application.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.application.legacy_chat_ingress_adapter import LegacyChatAdapterUnsupported
from app.application.query_envelope_service import (
    QueryEnvelopeAuthenticationRequired,
    QueryEnvelopeSessionDenied,
)
from app.application.effective_capability_service import AuthorizationContext
from app.application.runtime_snapshot_provider import RuntimeSnapshotUnavailable
from app.application.server_memory_service import (
    ServerMemoryConfigurationError,
    ServerMemoryRequestInvalid,
    ServerMemoryService,
    effective_server_memory_mode,
)
from app.application.session_message_service import SessionMessageService
from app.application.replay_service import ReplayCaptureContext
from app.application.report_delivery_finalizer_v1 import ReportDeliveryFinalizerV1
from app.application.sse import chat_event_stream
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.schemas.chat import ChatRequest, ChatResponse
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.identity.models import IdentityPrincipal
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.observability.replay import ReplayProjectionPolicy
from app.domain.observability.sink import NullSink
from app.domain.observability.span import new_span_id
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.domain.context.session_store import (
    IdempotencyConflict,
    SessionNotFound,
    SessionRevisionConflict,
    SessionTurnInProgress,
    SessionTurnStateConflict,
)
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.query_routing.query_envelope import QueryEnvelope

router = APIRouter(tags=["chat"], dependencies=[Depends(require_flag("chat_api"))])

require_business_analytics = require_session_capability(BUSINESS_ANALYTICS_CAPABILITY)


class FreezeAnalysisRequest(BaseModel):
    created_by: str = "api-user"


def resolve_chat_memory_principal(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> IdentityPrincipal | None:
    try:
        mode = effective_server_memory_mode(settings)
    except ServerMemoryConfigurationError as exc:
        raise HTTPException(status_code=503, detail="server memory configuration invalid") from exc
    if mode == "disabled" and not _query_envelope_enabled(settings):
        return None
    return optional_authenticated_or_api_key(
        request=request,
        x_api_key=x_api_key,
        settings=settings,
        identity_service=get_identity_service(settings),
    )


@router.post("/api/chat", response_model=None)
async def chat(
    request: ChatRequest,
    role: str = Depends(resolve_role),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal | None = Depends(resolve_chat_memory_principal),
) -> ChatResponse:
    query_envelope_enabled = _query_envelope_enabled(settings)
    if request.attachment_refs and not query_envelope_enabled:
        raise HTTPException(
            status_code=503,
            detail="chat attachments require FF_V2_QUERY_ENVELOPE_V1",
        )
    if request.workspace_mode == "auto" and not settings.flags.unified_chat_ingress_v1:
        raise HTTPException(
            status_code=503,
            detail="feature disabled: FF_V2_UNIFIED_CHAT_INGRESS_V1",
        )
    if (
        getattr(container, "replay_capture_service", None) is not None or query_envelope_enabled
    ) and principal is None:
        # Replay cannot invent an actor or store an unowned request. The
        # disabled path retains the legacy unauthenticated compatibility seam.
        raise HTTPException(status_code=401, detail="trusted query ingress requires authentication")
    owned_sessions = (
        _owned_session_service(container, principal)
        if principal is not None
        and (query_envelope_enabled or effective_server_memory_mode(settings) != "disabled")
        else None
    )
    query_envelope = None
    attachment_context = ""
    request_id_override = None
    root_span_id = None
    if query_envelope_enabled:
        request_id_override = str(uuid.uuid4())
        root_span_id = new_span_id()
        try:
            ingress = container.legacy_chat_ingress_adapter.to_ingress(request)
            assert principal is not None
            authorization_context: AuthorizationContext = get_identity_service(
                settings
            ).authorization.resolve(principal)
            runtime_snapshot = container.runtime_snapshot_provider.freeze(
                ScopeRegistryContext(
                    actor_id=principal.user_id,
                    role=principal.role.value,
                    workspace_preference=ingress.workspace_preference,
                    authorization_revision=authorization_context.authorization_revision,
                    auth_session_id=principal.session_id,
                    identity_version="identity.v1",
                    primary_department_id=principal.primary_department_id,
                )
            )
            query_envelope = container.query_envelope_service.build(
                ingress,
                principal=principal,
                authorization_context=authorization_context,
                session_revisions=owned_sessions,
                runtime_snapshot=runtime_snapshot,
                request_id=request_id_override,
                root_span_id=root_span_id,
                restricted_snapshot_enabled=(
                    getattr(container, "replay_capture_service", None) is not None
                ),
            )
            attachment_context = _chat_attachment_context(
                request,
                container=container,
                settings=settings,
                principal=principal,
            )
            if attachment_context:
                # The server-owned attachment service has already enforced
                # actor/session ownership. Consume these temporary references
                # before governed resource authorization so they cannot be
                # mistaken for KB/document scope grants.
                query_envelope = _consume_attachment_resource_refs(
                    query_envelope,
                    fallback_selection_mode="all_authorized",
                )
        except QueryEnvelopeAuthenticationRequired as exc:
            raise HTTPException(status_code=401, detail="authentication required") from exc
        except QueryEnvelopeSessionDenied as exc:
            raise HTTPException(status_code=404, detail="session not found") from exc
        except RuntimeSnapshotUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "runtime_snapshot_unavailable"},
            ) from exc
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "chat_ingress_invalid"},
            ) from exc

    memory = _server_memory_service(
        container,
        settings,
        principal,
        sessions=owned_sessions,
    )
    try:
        prepared = memory.prepare(request) if memory is not None else None
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    except SessionRevisionConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "session_revision_conflict",
                "expected_revision": exc.expected_revision,
                "current_revision": exc.current_revision,
            },
        ) from exc
    except SessionTurnInProgress as exc:
        raise HTTPException(status_code=409, detail={"code": "session_turn_in_progress"}) from exc
    except (SessionTurnStateConflict, IdempotencyConflict) as exc:
        raise HTTPException(status_code=409, detail={"code": "session_turn_conflict"}) from exc
    except ServerMemoryRequestInvalid as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "server_memory_request_invalid",
                "required_fields": [
                    "client_correlation_id",
                    "expected_session_revision",
                ],
            },
        ) from exc

    effective_request = prepared.request if prepared is not None else request
    if query_envelope is not None:
        try:
            effective_request = container.legacy_chat_ingress_adapter.to_legacy(
                query_envelope,
                compatibility_request=effective_request,
                allow_multi_resource=settings.flags.authorized_resource_routing,
            )
        except LegacyChatAdapterUnsupported as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "legacy_chat_adapter_unsupported"},
            ) from exc
    if attachment_context:
        effective_request = effective_request.model_copy(
            update={
                "message": attach_context_to_message(
                    effective_request.message,
                    attachment_context,
                ),
                "attachment_refs": list(request.attachment_refs),
            }
        )
    delivery_view = (
        DeliveryViewCollectorV1(request_id_override)
        if (
            (settings.flags.delivery_view_sse_v1 or settings.flags.governed_report_narratives_v1)
            and request_id_override is not None
        )
        else None
    )

    def consume_delivery_view(view_model):
        return _consume_delivery_view(
            view_model,
            delivery_view=delivery_view,
            settings=settings,
            principal=principal,
            role=role,
            container=container,
        )

    events = run_chat_stream(
        effective_request,
        answer_service=container.answer_service,
        db_service=container.db_service,
        observability_sink=container.observability_sink,
        role=role,
        generator=container.generator,
        question_decomposer=getattr(container, "question_decomposer", None),
        query_rewriter=getattr(container, "query_rewriter", None),
        release_id=container.release_id,
        evidence_store=getattr(container, "evidence_store", None),
        badcase_store=getattr(container, "badcase_store", None),
        emit_retrieval_progress=True,
        business_service=getattr(container, "business_service", None),
        shadow_history=prepared.shadow_history if prepared is not None else None,
        memory_config_override={"max_memory_tokens": settings.session_memory_max_tokens},
        replay_capture_service=getattr(container, "replay_capture_service", None),
        replay_capture_context=(
            ReplayCaptureContext(
                actor_id=principal.user_id,
                workspace_id=str(request.workspace_mode),
                policy=ReplayProjectionPolicy(
                    visible_fields=(
                        {"query", "history", "query_envelope"}
                        if query_envelope is not None
                        else {"query", "history"}
                    ),
                    max_history_turns=min(settings.session_memory_max_turns, 100),
                ),
            )
            if principal is not None
            else None
        ),
        query_envelope=query_envelope,
        request_id_override=request_id_override,
        root_span_id=root_span_id,
        route_plan_service=getattr(container, "route_plan_service", None),
        legacy_execution_intent_adapter=getattr(
            container,
            "legacy_execution_intent_adapter",
            None,
        ),
        document_rag_primary_runtime=getattr(
            container,
            "document_rag_primary_runtime",
            None,
        ),
        delivery_view_consumer=(consume_delivery_view if delivery_view is not None else None),
        delivery_view_attempted=(
            delivery_view.mark_attempted if delivery_view is not None else None
        ),
        authorized_resource_routing_service=getattr(
            container,
            "authorized_resource_routing_service",
            None,
        ),
        governed_analytics_chat_primary=getattr(
            container,
            "governed_analytics_chat_primary",
            None,
        ),
    )
    if delivery_view is not None and settings.flags.delivery_view_sse_v1:
        events = delivery_view.wrap_stream(events)
    if memory is not None and prepared is not None:
        events = memory.wrap_stream(
            events,
            prepared,
            retrieval_progress_text=RETRIEVAL_PROGRESS_TEXT,
        )
    if _should_stream_response(request.stream, settings):
        return chat_event_stream(events)
    return await chat_response_from_stream(events)


def _consume_delivery_view(
    view_model: AnswerViewModelV1 | AnswerViewModelV2,
    *,
    delivery_view,
    settings: Settings,
    principal: IdentityPrincipal | None,
    role: str,
    container: Container,
) -> AnswerViewModelV1 | AnswerViewModelV2:
    if isinstance(view_model, AnswerViewModelV2):
        if delivery_view is not None:
            delivery_view.accept(view_model)
        return view_model
    report_requested = any(item.kind == "report" for item in view_model.artifacts)
    if (
        not settings.flags.governed_report_narratives_v1
        or principal is None
        or not report_requested
    ):
        if delivery_view is not None:
            delivery_view.accept(view_model)
        return view_model
    published = ReportDeliveryFinalizerV1(
        container.report_service,
        observability_sink=getattr(container, "observability_sink", NullSink()),
        release_id=getattr(container, "release_id", None),
        pdf_enabled=settings.flags.report_pdf,
    ).finalize(
        view_model,
        created_by=principal.user_id,
        created_by_role=role,
    )
    if delivery_view is not None:
        delivery_view.accept(published)
    return published


def _server_memory_service(
    container: Container,
    settings: Settings,
    principal: IdentityPrincipal | None,
    sessions: SessionMessageService | None = None,
) -> ServerMemoryService | None:
    try:
        mode = effective_server_memory_mode(settings)
    except ServerMemoryConfigurationError as exc:
        raise HTTPException(status_code=503, detail="server memory configuration invalid") from exc
    if mode == "disabled":
        return None
    if principal is None:
        if mode == "shadow":
            # Shadow is observational only. An unauthenticated legacy request
            # stays on its old client-history path and never reads owned data.
            return None
        raise HTTPException(status_code=401, detail="authentication required")
    sessions = sessions or _owned_session_service(container, principal)
    return ServerMemoryService(sessions, settings)


def _owned_session_service(
    container: Container,
    principal: IdentityPrincipal | None,
) -> SessionMessageService:
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication required")
    store = getattr(container, "session_message_store", None)
    if store is None:
        raise HTTPException(status_code=501, detail="server-side sessions require SQLite")
    return SessionMessageService(store, owned_mode=True, actor_id=principal.user_id)


def _query_envelope_enabled(settings: Settings) -> bool:
    return bool(getattr(settings.flags, "query_envelope_v1", False))


def _chat_attachment_context(
    request: ChatRequest,
    *,
    container: Container,
    settings: Settings,
    principal: IdentityPrincipal | None,
) -> str:
    if not request.attachment_refs:
        return ""
    if not settings.flags.chat_attachments_v1:
        raise HTTPException(
            status_code=503,
            detail="feature disabled: FF_V2_CHAT_ATTACHMENTS_V1",
        )
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication required")
    service = getattr(container, "chat_attachment_service", None)
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="feature disabled: FF_V2_CHAT_ATTACHMENTS_V1",
        )
    try:
        return service.build_model_context(
            actor_id=principal.user_id,
            session_id=request.session_id,
            attachment_refs=request.attachment_refs,
        )
    except ChatAttachmentNotFound as exc:
        # Missing and foreign references share one response so ownership is
        # never disclosed to another actor or conversation.
        raise HTTPException(status_code=404, detail="attachment not found") from exc


def _consume_attachment_resource_refs(
    envelope: QueryEnvelope,
    *,
    fallback_selection_mode: Literal["auto", "scoped", "all_authorized"],
) -> QueryEnvelope:
    resources = envelope.requested_resources
    has_remaining_scope = bool(resources.knowledge_base_ids or resources.document_ids)
    selection_mode = resources.selection_mode
    if selection_mode == "scoped" and not has_remaining_scope:
        selection_mode = (
            fallback_selection_mode
            if fallback_selection_mode in {"auto", "all_authorized"}
            else "all_authorized"
        )
    consumed = resources.model_copy(
        update={
            "selection_mode": selection_mode,
            "attachment_refs": (),
        }
    )
    return envelope.model_copy(update={"requested_resources": consumed})


@router.post("/api/business/analytics", response_model=BusinessAnalyticsResponse)
async def business_analytics(
    request: BusinessAnalyticsRequest,
    actor: AuthorizationContext = Depends(require_business_analytics),
    container: Container = Depends(get_container),
) -> BusinessAnalyticsResponse:
    return await _business_service(container).analyze(request, actor=actor)


@router.get(
    "/api/business/analytics/capabilities",
    response_model=AnalyticsCapabilitiesResponse,
)
async def business_analytics_capabilities(
    actor: AuthorizationContext = Depends(require_business_analytics),
    container: Container = Depends(get_container),
) -> AnalyticsCapabilitiesResponse:
    return _business_service(container).capabilities(actor=actor)


@router.get(
    "/api/business/analytics/{detail_id}/details",
    response_model=AnalysisDetailPage,
)
async def business_analytics_details(
    detail_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    actor: AuthorizationContext = Depends(require_business_analytics),
    container: Container = Depends(get_container),
) -> AnalysisDetailPage:
    try:
        return _business_service(container).get_details(
            detail_id,
            actor=actor,
            offset=offset,
            limit=limit,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="detail not found"
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="detail access denied"
        ) from exc


@router.post(
    "/api/business/analytics/{detail_id}/report",
    response_model=ReportSnapshot,
)
async def freeze_business_analysis_report(
    detail_id: str,
    request: FreezeAnalysisRequest,
    actor: AuthorizationContext = Depends(require_business_analytics),
    container: Container = Depends(get_container),
) -> ReportSnapshot:
    enforce_capability(actor, "report.generate")
    try:
        payload = _business_service(container).get_frozen_analysis(detail_id, actor=actor)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="detail not found") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="detail access denied") from exc
    del request  # accepted for backward compatibility; identity always comes from the server
    return container.report_service.freeze_analysis(payload, created_by=actor.actor_id)


def _should_stream_response(requested_stream: bool, settings: Settings) -> bool:
    mode = settings.normalized_chat_response_mode
    if mode == "stream":
        return True
    if mode == "non_stream":
        return False
    return requested_stream


def _business_service(container: Container) -> BusinessService:
    return container.business_service
