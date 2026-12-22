"""Conversation session persistence with a reversible ownership boundary.

Flag off exposes only legacy rows whose ``owner_actor_id`` is NULL. Flag on
requires a server-authenticated principal and exposes only that actor's rows.
Owned data therefore never becomes global during rollback. QR-02 does not read
this store from the chat context path; memory cutover belongs to QR-03.
"""

from __future__ import annotations

import logging
from uuid import uuid4
from datetime import UTC, datetime
from collections.abc import Callable
from typing import TypeVar
from sqlalchemy.exc import SQLAlchemyError

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from app.api.auth import (
    get_identity_service,
    optional_authenticated_or_api_key,
    require_authenticated_or_api_key,
    require_authenticated,
    require_session_capability,
    require_trusted_origin,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.conversation_knowledge_access import (
    current_conversation_knowledge_access,
)
from app.domain.context.conversation_outcome import HISTORY_RECALL_VALIDATED_KEY
from app.api.authorization_audit import mark_authorization_denied
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotUnavailable
from app.domain.authorization.capabilities import KNOWLEDGE_QUERY_CAPABILITY
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
)
from app.domain.query_routing.pending_state import (
    PendingRouteStateUnavailable,
    PendingRouteStateConflict,
)
from app.domain.query_routing.pending_task import PendingTaskViewV1, RecoverPendingTaskRequestV1
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.schemas.chat_ingress import ChatIngressRequest
from app.schemas.events import RouteClarificationEvent
from app.application.bootstrap.container import Container, get_container
from app.application.conversation.conversation_title_service import (
    ConversationTitleService,
    local_display_title,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.model_access.model_access_service import ModelAccessError
from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError
from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore
from app.application.conversation.server_memory_service import (
    ServerMemoryConfigurationError,
    effective_server_memory_mode,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.session_store import (
    IdempotencyConflict,
    OwnedMessageInputRequired,
    SessionIdUnavailable,
    SessionNotFound,
    SessionRevisionConflict,
    StoredConversationMessage,
    StoredConversationSession,
)
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.schemas.sessions import (
    AppendMessageRequest,
    ConversationTitleSuggestionDTO,
    ConversationTitleSuggestionRequest,
    CreateSessionRequest,
    MessageDTO,
    RenameSessionRequest,
    SessionDTO,
    SessionNetworkUpdateDTO,
    SessionMemoryCapabilityDTO,
    SessionType,
    UpdateSessionNetworkBindingRequest,
)
from app.domain.observability.message_feedback import (
    MessageFeedbackError,
    MessageFeedbackState,
    MessageFeedbackWrite,
)
from app.application.access.identity_service import IdentityService

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    dependencies=[Depends(require_flag("chat_api"))],
)

T = TypeVar("T")
logger = logging.getLogger(__name__)
require_pending_task_actor = require_session_capability(KNOWLEDGE_QUERY_CAPABILITY)


def _feedback_target(container, actor, session_id, message_id):
    store = getattr(container, "badcase_store", None)
    if not callable(getattr(store, "feedback_request_id", None)):
        raise HTTPException(503, detail={"code": "feedback_unavailable"})
    request_id = store.feedback_request_id(
        actor_id=actor.actor_id, session_id=session_id, message_id=message_id
    )
    # Client-created historical messages cannot confer ownership of a runtime request.
    reader = getattr(container.observability_sink, "read_query", None)
    if reader is None:
        raise HTTPException(503, detail={"code": "feedback_unavailable"})
    record = reader(request_id=request_id)
    if (
        record is None
        or record.record_source != "runtime"
        or record.actor_id != actor.actor_id
        or record.session_id != session_id
    ):
        raise MessageFeedbackError("feedback_message_unavailable", 404)
    return store


@router.get("/{session_id}/messages/{message_id}/feedback", response_model=MessageFeedbackState)
def read_message_feedback(
    session_id: str,
    message_id: str,
    response: Response,
    actor: AuthorizationContext = Depends(require_pending_task_actor),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
) -> MessageFeedbackState:
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})
    if not settings.flags.message_feedback_v1:
        return MessageFeedbackState(enabled=False)
    try:
        store = _feedback_target(container, actor, session_id, message_id)
        return MessageFeedbackState(
            enabled=True,
            feedback=store.read_feedback(
                actor_id=actor.actor_id,
                session_id=session_id,
                message_id=message_id,
            ),
        )
    except MessageFeedbackError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from None
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, detail={"code": "feedback_unavailable"}) from None


@router.put(
    "/{session_id}/messages/{message_id}/feedback",
    response_model=MessageFeedbackState,
    dependencies=[Depends(require_flag("message_feedback_v1"))],
)
def write_message_feedback(
    session_id: str,
    message_id: str,
    payload: MessageFeedbackWrite,
    request: Request,
    response: Response,
    actor: AuthorizationContext = Depends(require_pending_task_actor),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
    identity: IdentityService = Depends(get_identity_service),
) -> MessageFeedbackState:
    require_trusted_origin(request, settings)
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})
    try:
        store = _feedback_target(container, actor, session_id, message_id)
        return MessageFeedbackState(
            enabled=True,
            feedback=store.save_feedback(
                actor_id=actor.actor_id,
                session_id=session_id,
                message_id=message_id,
                payload=payload,
            ),
        )
    except MessageFeedbackError as exc:
        try:
            identity.store.record_activity(
                user_id=actor.actor_id,
                username=actor.actor_username,
                actor_user_id=actor.actor_id,
                action="message_feedback_rejected",
                module="feedback",
                outcome="denied",
                metadata={"code": exc.code, "ownership_verified": exc.status != 404},
            )
        except Exception:
            raise HTTPException(503, detail={"code": "feedback_unavailable"}) from None
        raise HTTPException(
            exc.status,
            detail={"code": exc.code},
            headers={"Retry-After": "60"} if exc.status == 429 else None,
        ) from None
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, detail={"code": "feedback_unavailable"}) from None


def resolve_session_principal(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> IdentityPrincipal | None:
    """Authenticate only on the owned path; flag-off keeps its old dependencies."""

    if not settings.flags.server_session_memory:
        return None
    identity_service = get_identity_service(settings)
    return optional_authenticated_or_api_key(
        request=request,
        x_api_key=x_api_key,
        settings=settings,
        identity_service=identity_service,
    )


def get_session_message_service(
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
) -> SessionMessageService:
    owned_mode = settings.flags.server_session_memory
    if owned_mode and principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
        )

    store = getattr(container, "session_message_store", None)
    # Existing tests and deployment seams may inject only state_sessions. Keep
    # that dependency-injection shape while routing every operation through the
    # new store/service boundary.
    if store is None and getattr(container, "state_sessions", None) is not None:
        store = SqliteSessionMessageStore(
            container.state_sessions,
            turn_lease_seconds=settings.session_memory_turn_lease_seconds,
        )
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail={
                "code": "persistence_unavailable",
                "phase": "QR-02",
                "message": "server-side sessions require PERSISTENCE_BACKEND=sqlite",
            },
        )
    return SessionMessageService(
        store,
        owned_mode=owned_mode,
        actor_id=principal.user_id if principal is not None else None,
    )


def get_conversation_title_service(
    container: Container = Depends(get_container),
) -> ConversationTitleService:
    service = getattr(container, "conversation_title_service", None)
    if not isinstance(service, ConversationTitleService):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="conversation title generator unavailable",
        )
    return service


def _to_session_dto(record: StoredConversationSession) -> SessionDTO:
    return SessionDTO(
        session_id=record.session_id,
        session_type=record.session_type,
        title=record.title,
        message_revision=record.message_revision,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _public_delivery_status(record: StoredConversationMessage) -> str | None:
    status = record.delivery_status
    if status != "complete" or not isinstance(record.structured_result, dict):
        return status
    answer_view = record.structured_result.get("answer_view_model")
    if isinstance(answer_view, dict):
        answer_status = answer_view.get("status")
        if answer_status in {"ready", "partial"}:
            return status
        if answer_status in {"refused", "failed"}:
            return "failed"
    supervisor_state = record.structured_result.get("supervisor_state")
    if isinstance(supervisor_state, dict) and supervisor_state.get("delivery_status") in {
        "refused",
        "failed",
    }:
        return "failed"
    progress = record.structured_result.get("execution_progress")
    if isinstance(progress, dict) and progress.get("status") in {"refused", "failed"}:
        return "failed"
    return status


def _to_message_dto(
    record: StoredConversationMessage,
    *,
    session_revision: int | None = None,
    idempotent_replay: bool = False,
) -> MessageDTO:
    structured_result = None
    if record.structured_result is not None:
        structured_result = {
            key: value
            for key, value in record.structured_result.items()
            if key
            not in {
                "attachment_analysis_reuse_key",
                "_network_model_sources",
                "_conversation_outcome",
                HISTORY_RECALL_VALIDATED_KEY,
                "_request_binding_digest",
                "_analysis_anchor",
                "presentation_access_binding",
            }
        }
        progress = structured_result.get("execution_progress")
        if isinstance(progress, dict):
            for key in ("supervisor_plan", "supervisor_state"):
                if structured_result.get(key) is None and progress.get(key) is not None:
                    structured_result[key] = progress[key]
    dto = MessageDTO(
        message_id=record.message_id,
        session_id=record.session_id,
        role=record.role,
        content=record.content,
        citations=record.citations,
        structured_result=structured_result or None,
        request_id=record.request_id,
        ordinal=record.ordinal,
        session_revision=session_revision,
        idempotent_replay=idempotent_replay,
        delivery_status=_public_delivery_status(record),
        error_code=record.error_code,
        created_at=record.created_at,
    )
    if (
        dto.role == "assistant"
        and dto.delivery_status == "complete"
        and dto.structured_result is not None
    ):
        from app.application.delivery.goal_delivery_projection import reflow_goal_delivery_history

        view = getattr(dto.structured_result, "answer_view_model", None)
        reading_view = reflow_goal_delivery_history(view, dto.content)
        if reading_view is not None:
            dto = dto.model_copy(
                update={
                    "content": reading_view.blocks[0].body,
                    "structured_result": dto.structured_result.model_copy(
                        update={"answer_view_model": reading_view}
                    ),
                }
            )
    return dto


def _run(operation: Callable[[], T]) -> T:
    try:
        return operation()
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
    except SessionIdUnavailable as exc:
        raise HTTPException(status_code=409, detail="session id unavailable") from exc
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail="idempotency key payload conflict") from exc
    except SessionRevisionConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "session_revision_conflict",
                "expected_revision": exc.expected_revision,
                "current_revision": exc.current_revision,
            },
        ) from exc
    except OwnedMessageInputRequired as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "owned_message_input_required",
                "required_fields": ["idempotency_key", "expected_revision"],
            },
        ) from exc


@router.get("", response_model=list[SessionDTO])
def list_sessions(
    session_type: SessionType | None = None,
    service: SessionMessageService = Depends(get_session_message_service),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
) -> list[SessionDTO]:
    records = service.list_sessions(session_type)
    bindings = {}
    state_sessions = getattr(container, "state_sessions", None)
    if principal is not None and state_sessions is not None:
        try:
            bindings = SQLiteNetworkPolicyStore(state_sessions).get_owned_bindings(
                settings.canonical_organization_id,
                actor_id=principal.user_id,
            )
        except SQLAlchemyError:
            raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None
    title_inputs = (
        service.first_title_inputs(
            [
                item.session_id
                for item in records
                if item.session_type == "dialogue" and not item.title
            ]
        )
        if principal is not None and settings.flags.conversation_title_generation_v1
        else {}
    )
    return [
        _to_session_dto(item).model_copy(
            update={
                "network_binding": bindings.get(item.session_id),
                "display_title": local_display_title(*title_inputs[item.session_id])
                if item.session_id in title_inputs
                else None,
            }
        )
        for item in records
    ]


@router.post("", response_model=SessionDTO, status_code=201)
def create_session(
    req: CreateSessionRequest,
    request: Request,
    service: SessionMessageService = Depends(get_session_message_service),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
) -> SessionDTO:
    try:
        if req.network_preference is not None:
            if not (settings.flags.network_modes_v1 and settings.flags.model_access_v1):
                raise NetworkPolicyError("network_modes_unavailable", 503)
            if principal is None or principal.credential_kind != "auth_session":
                raise HTTPException(401, detail={"code": "network_permission_denied"})
            from app.api.network_policy import network_control_service, network_runtime

            actor = get_identity_service(settings).authorization.resolve(principal)
            runtime = network_runtime(container, principal, actor)
            network = network_control_service(request, settings, container)
            request_id = uuid4().hex
            record, binding = network.create_session(
                req.network_preference,
                actor,
                principal.session_id,
                runtime,
                session_type=req.session_type,
                title=req.title,
                session_id=req.session_id,
                request_id=request_id,
                trace_id=request_id,
            )
            return _to_session_dto(record).model_copy(update={"network_binding": binding})
        state_sessions = getattr(container, "state_sessions", None)
        if state_sessions is not None and SQLiteNetworkPolicyStore(state_sessions).has_cutover(
            settings.canonical_organization_id
        ):
            raise NetworkPolicyError("network_context_required", 409)
    except SessionIdUnavailable:
        raise HTTPException(409, detail="session id unavailable") from None
    except (NetworkPolicyError, ModelAccessError) as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from None
    except (SQLAlchemyError, ModelAccessStoreError, ModelAccessSecretUnavailable):
        raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None
    return _to_session_dto(
        _run(
            lambda: service.create_session(
                session_type=req.session_type,
                title=req.title,
                session_id=req.session_id,
            )
        )
    )


@router.patch("/{session_id}", response_model=SessionDTO)
def rename_session(
    session_id: str,
    req: RenameSessionRequest,
    service: SessionMessageService = Depends(get_session_message_service),
) -> SessionDTO:
    return _to_session_dto(_run(lambda: service.rename_session(session_id, req.title)))


@router.put("/{session_id}/network-binding", response_model=SessionNetworkUpdateDTO)
def update_session_network_binding(
    session_id: str,
    req: UpdateSessionNetworkBindingRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
) -> SessionNetworkUpdateDTO:
    try:
        if not (settings.flags.network_modes_v1 and settings.flags.model_access_v1):
            raise NetworkPolicyError("network_modes_unavailable", 503)
        if principal is None or principal.credential_kind != "auth_session":
            raise HTTPException(401, detail={"code": "network_permission_denied"})
        from app.api.network_policy import network_control_service, network_runtime

        actor = get_identity_service(settings).authorization.resolve(principal)
        runtime = network_runtime(container, principal, actor)
        request_id = uuid4().hex
        record, binding, availability = network_control_service(
            request, settings, container
        ).update_session_binding(
            req.network_preference,
            actor,
            principal.session_id,
            runtime,
            session_id=session_id,
            expected_binding_revision=req.expected_binding_revision,
            request_id=request_id,
            trace_id=request_id,
        )
        return SessionNetworkUpdateDTO(
            **_to_session_dto(record).model_dump(exclude={"network_binding"}),
            network_binding=binding,
            network_availability=availability,
        )
    except (NetworkPolicyError, ModelAccessError) as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from None
    except (SQLAlchemyError, ModelAccessStoreError, ModelAccessSecretUnavailable):
        raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None


@router.post(
    "/{session_id}/title-suggestion",
    response_model=ConversationTitleSuggestionDTO,
    dependencies=[Depends(require_flag("conversation_title_generation_v1"))],
)
def suggest_conversation_title(
    http_request: Request,
    session_id: str,
    req: ConversationTitleSuggestionRequest,
    _principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    session_service: SessionMessageService = Depends(get_session_message_service),
    title_service: ConversationTitleService = Depends(get_conversation_title_service),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
) -> ConversationTitleSuggestionDTO:
    # This ownership-scoped read is intentionally performed before any model
    # call. A caller cannot use the endpoint for another actor's session.
    from app.api.conversation_title_runtime import suggest_owned_title
    from app.domain.network_policy.errors import EgressPolicyDenied
    from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyStoreError

    try:
        suggestion = _run(
            lambda: suggest_owned_title(
                http_request,
                session_id=session_id,
                first_message=req.first_message,
                principal=_principal,
                sessions=session_service,
                title_service=title_service,
                container=container,
                settings=settings,
            )
        )
    except NetworkPolicyError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from None
    except EgressPolicyDenied as exc:
        raise HTTPException(403, detail={"code": exc.code}) from None
    except (
        SQLAlchemyError,
        ModelAccessError,
        ModelAccessStoreError,
        ModelAccessSecretUnavailable,
        NetworkPolicyStoreError,
    ):
        raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None
    return ConversationTitleSuggestionDTO(title=suggestion.title, source=suggestion.source)


@router.post(
    "/{session_id}/generated-title",
    response_model=SessionDTO,
    dependencies=[Depends(require_flag("conversation_title_generation_v1"))],
)
def save_generated_title(
    session_id: str,
    expected_title: str = Query(max_length=256),
    suggestion: ConversationTitleSuggestionDTO = Depends(suggest_conversation_title),
    service: SessionMessageService = Depends(get_session_message_service),
) -> SessionDTO:
    return _to_session_dto(
        _run(
            lambda: service.rename_session(
                session_id, suggestion.title, expected_title=expected_title
            )
        )
    )


@router.delete("/{session_id}", status_code=204)
def delete_session(
    session_id: str,
    service: SessionMessageService = Depends(get_session_message_service),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
) -> None:
    attachment_store = getattr(container, "chat_attachment_store", None)
    if principal is not None and hasattr(attachment_store, "prepare_session_delete"):
        try:
            attachment_store.prepare_session_delete(
                actor_id=principal.user_id, session_id=session_id
            )
        except ChatAttachmentNotFound as exc:
            raise HTTPException(status_code=404, detail="session not found") from exc
    _run(lambda: service.delete_session(session_id))
    attachment_service = getattr(container, "chat_attachment_service", None)
    if principal is None or attachment_service is None:
        return
    try:
        attachment_service.delete_session_attachments(
            actor_id=principal.user_id,
            session_id=session_id,
        )
    except (ChatAttachmentNotFound, OSError):
        # The session is already gone and the orphaned files remain inaccessible.
        # Keep deletion successful while making cleanup failures observable.
        logger.exception(
            "chat attachment cleanup failed after session deletion",
            extra={"actor_id": principal.user_id, "session_id": session_id},
        )


@router.get("/{session_id}/messages", response_model=list[MessageDTO])
def list_messages(
    session_id: str,
    request: Request,
    response: Response,
    limit: int = Query(default=200, ge=1, le=500),
    service: SessionMessageService = Depends(get_session_message_service),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
) -> list[MessageDTO]:
    response.headers["Cache-Control"] = "private, no-store"
    messages = _run(lambda: service.list_messages(session_id, limit=limit))
    # Enforced scope is required for protected replay. Older modes retain their
    # conversation contract until the existing resource authorization cutover.
    messages = _project_history(messages, request, settings, container, principal)
    if principal is not None and settings.flags.bounded_chat_agent_v1:
        from app.application.orchestration.bounded_agent_online import project_interrupted_turns

        messages = project_interrupted_turns(messages, principal, settings)
    return [_to_message_dto(item) for item in messages]


def _project_history(messages, request, settings, container, principal):
    if settings.flags.resource_authorization_runtime_mode != "enforce":
        return messages
    access = current_conversation_knowledge_access(
        principal,
        identities=get_identity_service(settings) if principal is not None else None,
        registry_provider=getattr(container, "scope_registry_provider", None),
        documents=getattr(container, "knowledge_base_change_store", None),
    )
    messages, denied = access.project(messages)
    if denied:
        mark_authorization_denied(request, "conversation_knowledge_source_denied")
    return messages


@router.get("/{session_id}/memory-capability", response_model=SessionMemoryCapabilityDTO)
def memory_capability(
    session_id: str,
    service: SessionMessageService = Depends(get_session_message_service),
    settings: Settings = Depends(get_settings),
) -> SessionMemoryCapabilityDTO:
    try:
        mode = effective_server_memory_mode(settings)
    except ServerMemoryConfigurationError as exc:
        raise HTTPException(status_code=503, detail="server memory configuration invalid") from exc
    if mode == "disabled":
        _run(lambda: service.list_messages(session_id, limit=1))
        revision = service.current_revision(session_id)
        active = False
    else:
        state = _run(lambda: service.turn_state(session_id))
        revision = state.session_revision
        active = state.active
    return SessionMemoryCapabilityDTO(
        session_id=session_id,
        enabled=mode != "disabled",
        mode=mode,
        session_revision=revision,
        turn_state="in_progress" if active else "ready",
        client_history_required=mode != "primary",
        client_message_writes_allowed=mode != "primary",
        expected_revision_required=mode == "primary",
    )


def _pending_task_envelope(
    session_id: str,
    service: SessionMessageService,
    container: Container,
    principal: IdentityPrincipal,
    actor: AuthorizationContext,
) -> QueryEnvelope:
    _run(lambda: service.current_revision(session_id))
    snapshot = container.runtime_snapshot_provider.freeze(
        ScopeRegistryContext(
            actor_id=principal.user_id,
            role=principal.role.value,
            workspace_preference="auto",
            authorization_revision=actor.authorization_revision,
            auth_session_id=principal.session_id,
            identity_version="identity.v1",
            primary_department_id=principal.primary_department_id,
        )
    )
    request_id = str(uuid4())
    envelope = container.query_envelope_service.build(
        ChatIngressRequest(
            contract_version="chat-ingress.v1",
            message="恢复待补条件",
            conversation_session_id=session_id,
            workspace_preference="auto",
            delivery_preference={"mode": "answer", "stream": False},
        ),
        principal=principal,
        authorization_context=actor,
        session_revisions=service,
        runtime_snapshot=snapshot,
        request_id=request_id,
        root_span_id=request_id,
        restricted_snapshot_enabled=False,
    )
    return envelope


@router.get("/{session_id}/pending-task", response_model=PendingTaskViewV1)
def pending_task(
    session_id: str,
    response: Response,
    service: SessionMessageService = Depends(get_session_message_service),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal = Depends(require_authenticated),
    actor: AuthorizationContext = Depends(require_pending_task_actor),
) -> PendingTaskViewV1:
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})
    _run(lambda: service.current_revision(session_id))
    if not settings.flags.pending_task_recovery_v1:
        return PendingTaskViewV1(enabled=False, status="none")
    try:
        envelope = _pending_task_envelope(session_id, service, container, principal, actor)
        return container.route_clarification_service.pending_task(
            envelope=envelope, goal_registry=container.goal_registry, now=datetime.now(UTC)
        )
    except (
        RuntimeSnapshotUnavailable,
        ScopeRegistryVersionUnavailable,
        SQLAlchemyError,
        PendingRouteStateConflict,
    ):
        raise HTTPException(503, detail={"code": "pending_task_unavailable"}) from None


@router.post("/{session_id}/pending-task/resume", response_model=RouteClarificationEvent)
def recover_pending_task(
    session_id: str,
    body: RecoverPendingTaskRequestV1,
    request: Request,
    response: Response,
    service: SessionMessageService = Depends(get_session_message_service),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal = Depends(require_authenticated),
    actor: AuthorizationContext = Depends(require_pending_task_actor),
) -> RouteClarificationEvent:
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})
    require_trusted_origin(request, settings)
    if not settings.flags.pending_task_recovery_v1:
        raise HTTPException(404, detail={"code": "pending_task_recovery_disabled"})
    try:
        envelope = _pending_task_envelope(session_id, service, container, principal, actor)
        result = container.route_clarification_service.recover_pending_task(
            envelope=envelope,
            goal_registry=container.goal_registry,
            now=datetime.now(UTC),
            pending_state_id=body.pending_route_state_id,
            expected_revision=body.expected_revision,
        )
        return RouteClarificationEvent(
            pending_route_state_id=result.pending_route_state_ref,
            resume_token=result.resume_token,
            expires_at=result.expires_at,
            attempt=result.attempt,
            max_attempts=result.max_attempts,
            subject_choice=result.subject_choice,
        )
    except (PendingRouteStateUnavailable, PendingRouteStateConflict):
        raise HTTPException(409, detail={"code": "pending_task_changed"}) from None
    except (RuntimeSnapshotUnavailable, ScopeRegistryVersionUnavailable, SQLAlchemyError):
        raise HTTPException(503, detail={"code": "pending_task_unavailable"}) from None


@router.post("/{session_id}/messages", response_model=MessageDTO, status_code=201)
def append_message(
    session_id: str,
    req: AppendMessageRequest,
    request: Request,
    service: SessionMessageService = Depends(get_session_message_service),
    principal: IdentityPrincipal | None = Depends(resolve_session_principal),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
) -> MessageDTO:
    result = _run(
        lambda: service.append_message(
            session_id,
            role=req.role,
            content=req.content,
            citations=req.citations,
            structured_result=(
                req.structured_result.model_dump(mode="json")
                if req.structured_result is not None
                else None
            ),
            request_id=req.request_id,
            idempotency_key=req.idempotency_key,
            expected_revision=req.expected_revision,
        )
    )
    (message,) = _project_history((result.message,), request, settings, container, principal)
    return _to_message_dto(
        message,
        session_revision=result.session_revision,
        idempotent_replay=result.idempotent_replay,
    )
