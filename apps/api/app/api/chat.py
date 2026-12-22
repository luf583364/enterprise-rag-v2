"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.conversation.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

import uuid
import logging
import time
from contextlib import aclosing
from functools import partial
from datetime import UTC, datetime
from dataclasses import replace

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import (
    get_identity_service,
    enforce_capability,
    optional_authenticated_or_api_key,
    require_session_capability,
    resolve_role,
)
from app.api.authorization_audit import stream_authorization_audit
from app.application.data_services.business_service import (
    AnalysisDetailPage,
    AnalyticsCapabilitiesResponse,
    BusinessAnalyticsRequest,
    BusinessAnalyticsResponse,
    BusinessService,
)
from app.application.conversation.chat_attachment_service import attach_context_to_message
from app.application.query_routing.attachment_followup import inherited_attachment_refs
from app.application.analysis.attachment_analysis_reuse import (
    attachment_reuse_key,
    replay_attachment_message,
    reusable_attachment_view,
)
from app.application.delivery.attachment_delivery_access import (
    revalidate_verified_sections,
    AttachmentDeliveryAccess,
    AttachmentDeliveryAccessDenied,
    revalidate_attachment_replay,
)
from app.application.conversation.chat_service import (
    RETRIEVAL_PROGRESS_TEXT,
    chat_response_from_stream,
    ChatStreamError,
    run_chat_stream,
)
from app.application.bootstrap.container import Container, get_container
from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.application.delivery.presentation_reuse import (
    PresentationReuseProjection,
    build_presentation_access_binding,
    project_presentation_reuse,
    revalidate_presentation_access_binding,
    select_presentation_reuse_source,
)
from app.application.observability.query_log_stream import QueryLogStream
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatAdapterUnsupported
from app.application.query_routing.query_envelope_service import (
    QueryEnvelopeAuthenticationRequired,
    QueryEnvelopeSessionDenied,
    QueryEnvelopeNetworkContextRequired,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.conversation_knowledge_access import (
    current_conversation_knowledge_access,
)
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.model_access.model_access_service import ModelAccessError
from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError
from app.application.model_access.model_runtime_stream import model_runtime_stream
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotUnavailable
from app.application.conversation.server_memory_service import (
    ServerMemoryConfigurationError,
    ServerMemoryRequestInvalid,
    ServerMemoryService,
    effective_server_memory_mode,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.application.observability.replay_service import ReplayCaptureContext
from app.application.delivery.report_delivery_finalizer_v1 import ReportDeliveryFinalizerV1
from app.application.delivery.sse import chat_event_stream
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    RouteEvent,
    StartEvent,
    TaskProgressEvent,
)
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.identity.models import IdentityPrincipal
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.observability.replay import ReplayProjectionPolicy
from app.domain.observability.sink import AuditPersistenceError, NullSink, require_audit_sink
from app.domain.observability.models import AuditRecord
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
    http_request: Request = None,
) -> ChatResponse:
    if (
        settings.flags.bounded_chat_agent_v1
        and request.stream
        and not (
            settings.flags.attachment_shipment_continuation_v1 and request.clarification_resume
        )
        and request.skill_selection is None
        and request.instruction_skill_selection is None
    ):
        _validate_network_preferences(request, settings)
        from app.application.orchestration.bounded_agent_online import submit
        from app.api.bounded_agent import knowledge_scope

        return await submit(
            request,
            principal,
            container,
            settings,
            get_identity_service(settings),
            partial(
                _chat,
                request=request,
                role=role,
                container=container,
                settings=settings,
                principal=principal,
                http_request=http_request,
            ),
            knowledge=lambda actor: knowledge_scope(settings, actor),
            **stream_authorization_audit(
                http_request, container, principal.user_id if principal else None
            ),
        )
    return await _chat(request, role, container, settings, principal, http_request)


def _restore_knowledge_envelope(current, original):
    # The resume endpoint checks the current session revision. The original
    # context packet and its grant still bind the pre-interruption revision.
    conversation = current.conversation_context.model_copy(
        update={
            "message_store_revision": original.conversation_context.message_store_revision,
        }
    )
    if current.model_copy(update={"conversation_context": conversation}) != original:
        raise HTTPException(409, detail={"code": "agent_knowledge_resume_context_changed"})
    return original


def _validate_network_preferences(request: ChatRequest, settings: Settings) -> None:
    network_fields = {
        "network_contract_version",
        "answer_method",
        "expected_network_binding_revision",
    }
    if request.model_fields_set & network_fields:
        if not network_fields <= request.model_fields_set or any(
            getattr(request, field) is None for field in network_fields
        ):
            raise HTTPException(status_code=409, detail={"code": "network_context_required"})
        if not settings.flags.network_modes_v1 or not _query_envelope_enabled(settings):
            raise HTTPException(status_code=503, detail={"code": "network_modes_unavailable"})


async def _chat(request, role, container, settings, principal, http_request):
    started_at = time.monotonic()

    def audit_authorization_denial(
        request_id: str, *, query_id: str, reason: str, row_count: int = 0
    ):
        sink = container.observability_sink
        require_audit_sink(sink)
        sink.record_audit(
            AuditRecord(
                request_id=request_id,
                actor_id=principal.user_id if principal is not None else None,
                release_id=container.release_id,
                db_slot="knowledge_base"
                if query_id.startswith("conversation-knowledge-")
                else "authorization",
                query_id=query_id,
                query_type=query_id.replace("-", "_"),
                outcome="denied",
                reason=reason,
                row_count=row_count,
                latency_ms=int((time.monotonic() - started_at) * 1000),
            )
        )

    _validate_network_preferences(request, settings)
    query_envelope_enabled = _query_envelope_enabled(settings)
    if request.skill_selection is not None or request.instruction_skill_selection is not None:
        raise HTTPException(410, detail={"code": "chat_skill_retired"})
    attachment_full_text_requested = bool(
        request.attachment_refs and settings.flags.chat_attachment_full_text_analysis_v1
    )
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
        _owned_session_service(container, principal, settings)
        if principal is not None
        and (query_envelope_enabled or effective_server_memory_mode(settings) != "disabled")
        else None
    )
    query_envelope = None
    network = None
    network_context = None
    model_runtime = None
    model_sources = None
    web_search_primary = None
    authorize_legacy = None
    attachment_context = ""
    recording_required = settings.flags.operation_recording_required_v1
    request_id_override = str(uuid.uuid4()) if recording_required else None
    root_span_id = None
    resumed_knowledge_envelope = None
    resumed_knowledge_material = None
    if query_envelope_enabled:
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN

        active = CURRENT_RUN.get()
        if active is not None:
            run = active[0].read(active[1])
            if run.get("resume"):
                if run.get("knowledge_material") is not None:
                    from app.application.orchestration.knowledge_agent_exchange import (
                        KnowledgeAgentExchange,
                    )

                    resumed_knowledge_material = KnowledgeAgentExchange(
                        snapshot=run["knowledge_material"]
                    )
                    resumed_knowledge_envelope = (
                        resumed_knowledge_material.read_planning().multi_goal_handoff.envelope
                    )
                if settings.flags.bounded_goal_selection_v1 and run.get("knowledge_parent"):
                    from app.application.execution.bounded_knowledge_capability import (
                        read_knowledge_parent,
                    )

                    handoff, _ = read_knowledge_parent(run["knowledge_parent"])
                    if (
                        resumed_knowledge_envelope is not None
                        and resumed_knowledge_envelope != handoff.envelope
                    ):
                        raise HTTPException(
                            409, detail={"code": "agent_knowledge_resume_context_changed"}
                        )
                    resumed_knowledge_envelope = handoff.envelope
        # Evidence stays bound to its originating query; run_id/attempt identify the retry.
        # Current actor, session, network and runtime are still rebuilt and compared below.
        original_context = (
            resumed_knowledge_envelope.request_context if resumed_knowledge_envelope else None
        )
        request_id_override = original_context.request_id if original_context else str(uuid.uuid4())
        root_span_id = original_context.root_span_id if original_context else new_span_id()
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
            state_sessions = getattr(container, "state_sessions", None)
            retained_network = False
            if state_sessions is not None:
                network_store = SQLiteNetworkPolicyStore(state_sessions)
                try:
                    retained_network = network_store.has_binding(
                        request.session_id, actor_id=principal.user_id
                    ) or network_store.has_cutover(settings.canonical_organization_id)
                except SQLAlchemyError:
                    raise NetworkPolicyError("network_policy_unavailable", 503) from None
            if settings.flags.network_modes_v1 or retained_network:
                if http_request is None:
                    raise NetworkPolicyError("network_context_required", 409)
                from app.api.network_policy import network_control_service

                def original_access(call, actor):
                    try:
                        return (
                            actor.actor_id == principal.user_id
                            and owned_sessions.current_revision(request.session_id) >= 0
                        )
                    except SessionNotFound:
                        return False

                try:
                    network = network_control_service(
                        http_request,
                        settings,
                        container,
                        original_purpose_authorized=original_access,
                    )
                except (
                    ModelAccessError,
                    ModelAccessSecretUnavailable,
                    ModelAccessStoreError,
                    SQLAlchemyError,
                ):
                    raise NetworkPolicyError("network_policy_unavailable", 503) from None
                network_context = network.resolve_context(
                    authorization_context,
                    principal.session_id,
                    runtime_snapshot,
                    session_id=request.session_id,
                    request_id=request_id_override,
                    trace_id=request_id_override,
                    contract_version=request.network_contract_version,
                    answer_method=request.answer_method,
                    expected_binding_revision=request.expected_network_binding_revision,
                )
                if (
                    network_context is not None
                    and effective_server_memory_mode(settings) != "primary"
                ):
                    raise NetworkPolicyError("network_context_required", 409)
                if network_context is None:

                    def authorize_legacy():
                        actor, _ = network._identity(principal.user_id, principal.session_id)
                        owned_sessions.current_revision(request.session_id)
                        network.resolve_context(
                            actor,
                            principal.session_id,
                            runtime_snapshot,
                            session_id=request.session_id,
                            request_id=request_id_override,
                            trace_id=request_id_override,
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
                **({"received_at": original_context.received_at} if original_context else {}),
                **({"network_context": network_context} if network_context is not None else {}),
            )
            # The full-text route keeps only the validated reference in the
            # QueryEnvelope.  It must not read the capped preview or turn that
            # preview into legacy prompt bytes before RoutePlan selects its
            # native Goal.  Flag-off retains the historical call order.
            if not attachment_full_text_requested:
                attachment_context = _chat_attachment_context(
                    request,
                    container=container,
                    settings=settings,
                    principal=principal,
                )
        except NetworkPolicyError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from None
        except QueryEnvelopeAuthenticationRequired as exc:
            raise HTTPException(status_code=401, detail="authentication required") from exc
        except QueryEnvelopeSessionDenied as exc:
            raise HTTPException(status_code=404, detail="session not found") from exc
        except QueryEnvelopeNetworkContextRequired as exc:
            raise HTTPException(
                status_code=409, detail={"code": "network_context_required"}
            ) from exc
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
    reuse_key = None
    attachment_delivery_access = None
    prepared = None
    try:
        if attachment_full_text_requested and query_envelope is not None:
            attachment_delivery_access = AttachmentDeliveryAccess(
                envelope=query_envelope,
                principal=principal,
                identity=get_identity_service(settings),
                sessions=owned_sessions,
                attachments=container.chat_attachment_store,
                sink=container.observability_sink,
            )
        if (
            settings.flags.attachment_analysis_reuse_v1
            and settings.flags.attachment_document_template_v1
            and attachment_full_text_requested
            and query_envelope is not None
            and memory is not None
            and memory.mode == "primary"
            and owned_sessions is not None
            and request.delivery_preference != "report"
            and not request.resource_ids
            and not request.kb_id
        ):
            state = owned_sessions.turn_state(request.session_id)
            reuse_key = attachment_reuse_key(
                query_envelope,
                container.chat_attachment_store,
                sales_specialist_enabled=settings.flags.supervisor_report_specialist_v1,
            )
            retry_cached = (
                owned_sessions.find_attachment_analysis(
                    request.session_id,
                    reuse_key,
                    correlation_id=str(request.client_correlation_id),
                )
                if request.client_correlation_id and not state.active
                else None
            )
            if (
                not state.active
                and retry_cached is None
                and request.expected_session_revision != state.session_revision
            ):
                raise SessionRevisionConflict(
                    expected_revision=request.expected_session_revision or 0,
                    current_revision=state.session_revision,
                )
            cached = retry_cached or (
                None
                if request.attachment_analysis_refresh or state.active
                else owned_sessions.find_attachment_analysis(request.session_id, reuse_key)
            )
            if (
                cached is not None
                and reusable_attachment_view(
                    (cached.structured_result or {}).get("answer_view_model"),
                    request.attachment_refs,
                )
                is not None
            ):
                try:
                    require_audit_sink(container.observability_sink)
                    container.observability_sink.record_audit(
                        AuditRecord(
                            request_id=request_id_override,
                            db_slot="attachment_analysis_reuse",
                            query_id=cached.request_id,
                            query_type="attachment_document_reuse",
                            source_version=reuse_key,
                            release_id=container.release_id,
                            outcome="ok",
                            reason="AUTHORIZED_COMPLETED_ATTACHMENT_RESULT_REUSED",
                            latency_ms=0,
                        )
                    )
                except Exception as exc:
                    raise AttachmentDeliveryAccessDenied("AUDIT_PERSISTENCE_UNAVAILABLE") from exc
                logging.getLogger(__name__).info(
                    "attachment analysis reused request_id=%s original_request_id=%s actor_id=%s reuse_key=%s",
                    request_id_override,
                    cached.request_id,
                    principal.user_id,
                    reuse_key,
                )
                replay_events = revalidate_attachment_replay(
                    replay_attachment_message(cached),
                    access=attachment_delivery_access,
                    view=reusable_attachment_view(
                        (cached.structured_result or {}).get("answer_view_model"),
                        request.attachment_refs,
                    ),
                    request_id=request_id_override,
                )
                if recording_required:
                    replay_log = QueryLogStream(
                        container.observability_sink,
                        request=request,
                        principal=principal,
                        release_id=container.release_id,
                        request_id=request_id_override,
                        required=True,
                        reused_request_id=cached.request_id,
                    )
                    replay_events = replay_log.wrap_stream(replay_events, progress_text="")
                if _should_stream_response(request.stream, settings):
                    return chat_event_stream(replay_events)
                return await _buffer_chat_response(replay_events)
        prepared = memory.prepare(request) if memory is not None else None
        if (
            prepared is not None
            and query_envelope is not None
            and settings.flags.chat_attachment_full_text_analysis_v1
        ):
            restored_refs = inherited_attachment_refs(prepared)
            if restored_refs:
                request = request.model_copy(update={"attachment_refs": list(restored_refs)})
                prepared = replace(
                    prepared,
                    request=prepared.request.model_copy(
                        update={"attachment_refs": list(restored_refs)}
                    ),
                    inherited_attachment_refs=restored_refs,
                )
                query_envelope = query_envelope.model_copy(
                    update={
                        "requested_resources": query_envelope.requested_resources.model_copy(
                            update={
                                "selection_mode": "scoped",
                                "attachment_refs": restored_refs,
                            }
                        ),
                    }
                )
                attachment_full_text_requested = True
                attachment_delivery_access = AttachmentDeliveryAccess(
                    envelope=query_envelope,
                    principal=principal,
                    identity=get_identity_service(settings),
                    sessions=owned_sessions,
                    attachments=container.chat_attachment_store,
                    sink=container.observability_sink,
                )
        if resumed_knowledge_envelope is not None:
            try:
                query_envelope = _restore_knowledge_envelope(
                    query_envelope, resumed_knowledge_envelope
                )
                if resumed_knowledge_material is not None:
                    # Validate before history selection, which may itself invoke a model.
                    resumed_knowledge_material.restore(query_envelope, request)
            except (HTTPException, ValueError, PermissionError):
                if memory is not None and prepared is not None:
                    memory._fail(prepared, error_code="agent_knowledge_resume_context_changed")
                raise
    except AttachmentDeliveryAccessDenied as exc:
        if memory is not None and prepared is not None:
            memory._fail(prepared, error_code=exc.code)
        raise HTTPException(
            status_code=404 if exc.code == "ATTACHMENT_DELIVERY_SOURCE_UNAVAILABLE" else 403,
            detail={"code": exc.code.lower()},
        ) from exc
    except ChatAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment not found") from exc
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

    presentation_reuse = None
    if (
        settings.flags.presentation_delivery_reuse_v1
        and prepared is not None
        and principal is not None
    ):
        presentation_access = current_conversation_knowledge_access(
            principal,
            identities=get_identity_service(settings),
            registry_provider=getattr(container, "scope_registry_provider", None),
            documents=getattr(container, "knowledge_base_change_store", None),
        )

        def revalidate_presentation_source(source):
            if not revalidate_presentation_access_binding(
                (source.message.structured_result or {}).get("presentation_access_binding"),
                query_envelope,
                session_id=request.session_id,
                actor_id=principal.user_id,
            ):
                return False
            knowledge_citations = tuple(
                item
                for item in source.view.citations
                if item.source_type in {"chunk", "table_fact"}
            )
            if any(item.file_id is None for item in knowledge_citations):
                return False
            return presentation_access.permits_documents(
                {item.file_id for item in knowledge_citations}
            )

        source = select_presentation_reuse_source(
            prepared.history_messages,
            session_id=request.session_id,
            actor_id=principal.user_id,
            query=request.message,
            source_revalidator=revalidate_presentation_source,
        )
        if source is not None:
            request_id_override = request_id_override or str(uuid.uuid4())
            try:
                presentation_reuse = project_presentation_reuse(
                    source,
                    query=request.message,
                    request_id=request_id_override,
                )
            except ValueError:
                presentation_reuse = None

    if prepared is not None and prepared.inaccessible_knowledge_messages:
        request_id_override = request_id_override or str(uuid.uuid4())
        try:
            audit_authorization_denial(
                request_id_override,
                query_id="conversation-knowledge-context",
                reason="conversation_knowledge_source_denied",
                row_count=prepared.inaccessible_knowledge_messages,
            )
        except Exception:
            memory._fail(prepared, error_code="audit_persistence_unavailable")
            raise HTTPException(
                503,
                detail={"code": "audit_persistence_unavailable"},
                headers={"X-Request-ID": request_id_override},
            ) from None

    effective_request = prepared.request if prepared is not None else request
    if isinstance(query_envelope, QueryEnvelopeV3):
        from app.api.chat_model_runtime import prepare_chat_models

        try:
            model_runtime, model_sources = prepare_chat_models(
                container,
                settings,
                query_envelope,
                prepared,
                network,
                owned_sessions,
            )
            if resumed_knowledge_material is not None:
                from app.domain.knowledge_base.evidence_lineage import (
                    KnowledgeBaseEvidenceLineageV1,
                )

                model_sources.bind_agent_knowledge(
                    tuple(
                        KnowledgeBaseEvidenceLineageV1.model_validate(item["source_revision"])
                        for item in resumed_knowledge_material.snapshot["material"]["evidence"]
                    )
                )
            effective_request = effective_request.model_copy(
                update={"history": model_sources.safe_history}
            )
        except Exception as exc:
            if memory is not None and prepared is not None:
                memory._fail(prepared, error_code="network_context_unavailable")
            if isinstance(exc, NetworkPolicyError):
                raise HTTPException(exc.status, detail={"code": exc.code}) from None
            raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None
        if (
            settings.flags.web_search_v1
            and query_envelope.network_context is not None
            and query_envelope.network_context.answer_method == "web_search"
            and network is not None
        ):
            factory = getattr(container, "web_search_primary_factory", None)
            if callable(factory):
                web_search_primary = factory(
                    network=network,
                    network_context=query_envelope.network_context,
                )
    if query_envelope is not None and not attachment_full_text_requested:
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
        DeliveryViewCollectorV1(
            request_id_override,
            stream_version=request.delivery_stream_version or "delivery-stream.v1",
            incremental=(
                settings.flags.delivery_incremental_sse_v1
                and request.stream
                and request.delivery_stream_version in {"delivery-stream.v1", "delivery-stream.v2"}
            ),
        )
        if (
            (
                settings.flags.delivery_view_sse_v1
                or settings.flags.governed_report_narratives_v1
                or attachment_full_text_requested
            )
            and request_id_override is not None
        )
        else None
    )

    query_log = QueryLogStream(
        container.observability_sink,
        request=request,
        principal=principal,
        release_id=container.release_id,
        request_id=request_id_override,
        required=recording_required,
    )

    def consume_delivery_view(view_model):
        if attachment_delivery_access is not None:
            attachment_delivery_access.require_current(view_model)
        delivered_view = _consume_delivery_view(
            view_model,
            delivery_view=delivery_view,
            settings=settings,
            principal=principal,
            role=role,
            container=container,
            attachment_access=attachment_delivery_access,
        )
        if isinstance(delivered_view, BaseModel):
            query_log.accept_view(delivered_view)
        return delivered_view

    detail_rules_read = {}

    def pin_detail_receipts(pins):
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN

        active = CURRENT_RUN.get()
        if active:
            store, run_id = active
            store.change(run_id, lambda state: state["rules"].update(pins))
        detail_rules_read.update(pins)

    def authorize_recall_sources(request_id: str, document_ids: set[str | None]) -> bool:
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN

        access = current_conversation_knowledge_access(
            principal,
            identities=get_identity_service(settings) if principal is not None else None,
            registry_provider=getattr(container, "scope_registry_provider", None),
            documents=getattr(container, "knowledge_base_change_store", None),
        )
        sources = {item for item in document_ids if item is not None}
        allowed = None not in document_ids and access.permits_documents(sources)
        if not allowed:
            try:
                audit_authorization_denial(
                    request_id,
                    query_id="conversation-knowledge-delivery",
                    reason="conversation_knowledge_source_denied",
                )
            except Exception as exc:
                raise AuditPersistenceError() from exc
        active = CURRENT_RUN.get()
        if active is not None:
            store, run_id = active

            def retain_sources(state):
                previous = set(state.get("recalled_knowledge_documents", ()))
                state["recalled_knowledge_documents"] = sorted(
                    previous | (sources if allowed else set())
                )

            store.change(run_id, retain_sources)
        return allowed

    analysis_turn = None
    if (
        prepared is not None
        and prepared.mode == "primary"
        and query_envelope is not None
        and settings.flags.supervisor_analysis_clarification_v1
    ):
        from app.application.conversation.server_memory_service import AnalysisTurn

        analysis_turn = AnalysisTurn.prepare(
            prepared, query_envelope, settings.pending_route_ttl_seconds
        )
    create_events = partial(
        run_chat_stream,
        analysis_turn=analysis_turn,
        answer_service=container.answer_service,
        db_service=container.db_service,
        governed_record_lookup_primary=getattr(container, "governed_record_lookup_primary", None),
        governed_knowledge_record_primary=getattr(
            container, "governed_knowledge_record_primary", None
        ),
        governed_database_required=(
            settings.flags.enterprise_resource_authorization_v1
            or settings.flags.governed_record_lookup_v1
        ),
        observability_sink=query_log,
        role=role,
        recall_source_authorizer=(
            authorize_recall_sources
            if settings.flags.resource_authorization_runtime_mode == "enforce"
            else None
        ),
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
        **(
            {"material_lookup_runtime": getattr(container, "material_lookup_runtime", None)}
            if (
                getattr(settings.flags, "material_lookup_v1", False)
                and not request.resource_ids
                and not request.kb_id
                and not request.collection_name
                and not request.attachment_refs
                and not request.skill_selection
                and not request.instruction_skill_selection
                and not request.clarification_resume
            )
            else {}
        ),
        legacy_execution_intent_adapter=getattr(
            container,
            "legacy_execution_intent_adapter",
            None,
        ),
        goal_execution_resolver=getattr(container, "goal_execution_resolver", None),
        goal_orchestration_runtime=getattr(container, "goal_orchestration_runtime", None),
        goal_evidence_assembler=getattr(container, "evidence_ingress", None),
        goal_business_date_reader=(
            getattr(container, "knowledge_base_business_date_review_store", None)
            if settings.flags.kb_business_date_review_v1
            else None
        ),
        goal_business_date_review_enabled=settings.flags.kb_business_date_review_v1,
        goal_topic_review_reader=(
            getattr(container, "knowledge_base_business_date_review_store", None)
            if settings.flags.kb_document_topics_v1
            else None
        ),
        goal_document_topics_enabled=settings.flags.kb_document_topics_v1,
        goal_catalog_snapshot_service=(
            getattr(container, "authorized_knowledge_base_snapshot_service", None)
            if settings.flags.kb_document_catalog_goal_v1
            or settings.flags.kb_document_full_text_goal_v1
            else None
        ),
        goal_catalog_topic_reader=(
            getattr(container, "knowledge_base_business_date_review_store", None)
            if settings.flags.kb_document_catalog_goal_v1
            else None
        ),
        goal_document_catalog_enabled=settings.flags.kb_document_catalog_goal_v1,
        goal_document_full_text_enabled=settings.flags.kb_document_full_text_goal_v1,
        goal_report_delivery_enabled=settings.flags.multi_goal_report_delivery_v1,
        goal_report_artifact_enabled=settings.flags.multi_goal_report_artifact_v1,
        goal_report_service=(
            container.report_service if settings.flags.multi_goal_report_artifact_v1 else None
        ),
        goal_report_actor=(
            authorization_context
            if query_envelope_enabled and settings.flags.multi_goal_report_artifact_v1
            else None
        ),
        goal_revision_date_reader=(
            getattr(container, "knowledge_base_business_date_review_store", None)
            if settings.flags.kb_document_full_text_goal_v1
            and settings.flags.kb_business_date_review_v1
            else None
        ),
        lf_detail_execution=getattr(container, "lf_order_detail_execution", None),
        lf_detail_receipt_consumer=pin_detail_receipts,
        goal_database_query_access_factory=(
            getattr(container, "goal_database_query_access_factory", None)
            if settings.flags.multi_goal_order_lookup_v1
            else None
        ),
        goal_knowledge_strategy=getattr(container, "goal_knowledge_strategy", None),
        goal_knowledge_verifier=getattr(container, "goal_knowledge_verifier", None),
        goal_section_access_revalidator=getattr(
            getattr(container, "retrieval_service", None), "revalidate_snapshot_access", None
        ),
        goal_analysis_budget=getattr(container, "goal_analysis_budget", None),
        goal_fact_partial_delivery_enabled=settings.flags.goal_fact_partial_delivery_v1,
        document_rag_primary_runtime=getattr(
            container,
            "document_rag_primary_runtime",
            None,
        ),
        web_search_primary=web_search_primary,
        fixed_e0_chat_primary=getattr(
            container,
            "fixed_e0_chat_primary",
            None,
        ),
        attachment_full_text_primary=(
            getattr(container, "attachment_full_text_primary", None)
            if attachment_full_text_requested
            else None
        ),
        attachment_primary_dispatcher=(
            getattr(container, "attachment_primary_dispatcher", None)
            if attachment_full_text_requested
            else None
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
    from app.application.model_access.model_runtime_stream import chat_history_stream

    if settings.flags.bounded_chat_agent_v1:
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN

        active_run = CURRENT_RUN.get()
        if active_run is not None:
            from app.api.bounded_agent import build_agent, resolved_monthly_export_query
            from app.domain.context.query_plan import EXPLICIT_CONDITION_EDIT
            from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE
            from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation

            legacy_events = create_events

            async def create_events(candidate_request, **extras):
                plan = extras.get("query_plan_override")
                monthly_export = (
                    resolved_monthly_export_query(candidate_request, plan)
                    if query_envelope is not None
                    else None
                )
                if (
                    plan is not None
                    and (
                        plan.action in {"clarify", "memory_read"}
                        or plan.rule_hit == ORDER_GRADE_REFERENCE
                        or (plan.rule_hit == EXPLICIT_CONDITION_EDIT and monthly_export is None)
                    )
                    or requests_requirement_explanation(candidate_request.message)
                ):
                    async with aclosing(legacy_events(candidate_request, **extras)) as direct:
                        async for event in direct:
                            if (
                                isinstance(event, TaskProgressEvent)
                                and request_id_override is not None
                                and event.progress.agent_run_id == request_id_override
                            ):
                                # The Goal executor uses the request ID; chat history stores the owning run ID.
                                event = TaskProgressEvent(
                                    progress=event.progress.model_copy(
                                        update={"agent_run_id": active_run[1]}
                                    )
                                )
                            yield event
                    return
                agent = build_agent(
                    active_run, effective_request, principal, container, settings, model_sources
                )
                try:
                    async for event in agent.stream(
                        candidate_request,
                        runtime=model_runtime,
                        sources=model_sources,
                        query_envelope=query_envelope,
                        resolved_monthly_export=monthly_export,
                        legacy=legacy_events,
                        request_id_override=request_id_override,
                        verified_view_consumer=consume_delivery_view
                        if delivery_view is not None
                        else None,
                        **extras,
                    ):
                        yield event
                finally:
                    if (
                        settings.flags.bounded_goal_selection_v1
                        and container.goal_orchestration_runtime is not None
                    ):
                        container.goal_orchestration_runtime.release(request_id_override)

    prepare_subject_reply = getattr(
        getattr(container, "route_plan_service", None), "prepare_subject_reply", None
    )
    if presentation_reuse is not None:
        reused_view = consume_delivery_view(presentation_reuse.view)
        presentation_reuse = replace(presentation_reuse, view=reused_view)
        events = _presentation_reuse_stream(
            presentation_reuse,
            session_id=request.session_id,
        )
    else:
        events = chat_history_stream(
            effective_request,
            create_events,
            sources=model_sources,
            query_rewriter=getattr(container, "query_rewriter", None),
            prepare_subject_reply=(
                lambda: prepare_subject_reply(
                    envelope=query_envelope,
                    continuation=effective_request.clarification_resume,
                    query_rewriter=getattr(container, "query_rewriter", None),
                )
            )
            if query_envelope is not None
            and effective_request.clarification_resume is not None
            and callable(prepare_subject_reply)
            else None,
        )
    if presentation_reuse is None and (model_runtime is not None or authorize_legacy is not None):
        events = model_runtime_stream(
            events,
            runtime=model_runtime,
            sources=model_sources,
            authorize_legacy=authorize_legacy,
            request_id=request_id_override,
            observability_sink=container.observability_sink,
            release_id=(
                query_envelope.runtime_snapshot.release_id
                if query_envelope is not None
                else container.release_id
            ),
        )
    if (
        presentation_reuse is None
        and settings.flags.verified_section_sse_v1
        and request.verified_section_stream_version is not None
    ):
        events = revalidate_verified_sections(
            events, access=attachment_delivery_access, request_id=request_id_override
        )
    if delivery_view is not None and (
        settings.flags.delivery_view_sse_v1 or attachment_full_text_requested
    ):
        events = delivery_view.wrap_stream(events)
    if principal is not None and settings.flags.resource_authorization_runtime_mode == "enforce":

        async def audit_route_denial(stream):
            observed_request_id = request_id_override
            async with aclosing(stream):
                async for event in stream:
                    if isinstance(event, StartEvent):
                        observed_request_id = event.request_id
                    if (
                        observed_request_id
                        and isinstance(event, RouteEvent)
                        and event.terminal_stage == "authorization"
                        and event.flags.get("route_plan_disposition") == "reject"
                    ):
                        try:
                            audit_authorization_denial(
                                observed_request_id,
                                query_id="chat-route-authorization",
                                reason=",".join(event.flags.get("reason_codes") or [event.reason]),
                            )
                        except Exception:
                            yield ErrorEvent(
                                code="audit_persistence_unavailable",
                                message="授权审计不可用，本次请求已停止。",
                            )
                            yield DoneEvent(
                                request_id=observed_request_id,
                                latency_ms=int((time.monotonic() - started_at) * 1000),
                            )
                            return
                    yield event

        events = audit_route_denial(events)
    if memory is not None and prepared is not None:
        events = memory.wrap_stream(
            events,
            prepared,
            retrieval_progress_text=RETRIEVAL_PROGRESS_TEXT,
            attachment_reuse_key=reuse_key,
            analysis_turn=analysis_turn,
            detail_rules_read=detail_rules_read,
            model_sources=model_sources.completed_sources if model_sources is not None else None,
            presentation_access_binding=(
                build_presentation_access_binding(query_envelope)
                if query_envelope is not None
                else None
            ),
        )
    events = query_log.wrap_stream(events, progress_text=RETRIEVAL_PROGRESS_TEXT)
    if _should_stream_response(request.stream, settings):
        return chat_event_stream(
            events,
            initial_start=(
                StartEvent(
                    request_id=request_id_override,
                    session_id=request.session_id,
                    timestamp=datetime.now(UTC).isoformat(),
                )
                if request_id_override is not None
                else None
            ),
        )
    return await _buffer_chat_response(events)


async def _buffer_chat_response(events):
    try:
        return await chat_response_from_stream(events)
    except ChatStreamError as exc:
        code = exc.event.code
        error_status = 503
        if code in {
            "egress_source_denied",
            "egress_destination_denied",
            "network_permission_denied",
            "sensitive_input_detected",
        }:
            error_status = 403
        elif code in {"network_context_changed", "source_version_changed", "revision_conflict"}:
            error_status = 409
        raise HTTPException(
            status_code=error_status,
            detail={
                "code": exc.event.code,
                "message": exc.event.message,
                "request_id": exc.request_id,
            },
        ) from None


def _consume_delivery_view(
    view_model: AnswerViewModelV1 | AnswerViewModelV2,
    *,
    delivery_view,
    settings: Settings,
    principal: IdentityPrincipal | None,
    role: str,
    container: Container,
    attachment_access: AttachmentDeliveryAccess | None = None,
) -> AnswerViewModelV1 | AnswerViewModelV2:
    def publish(value):
        # Report finalization can take time too. Check immediately before the
        # view enters the outbound collector, not merely before finalization.
        if attachment_access is not None:
            attachment_access.require_current(value)
        if delivery_view is not None:
            delivery_view.accept(value)
        return value

    if isinstance(view_model, AnswerViewModelV2):
        return publish(view_model)
    report_requested = any(item.kind == "report" for item in view_model.artifacts)
    if (
        not settings.flags.governed_report_narratives_v1
        or principal is None
        or not report_requested
    ):
        return publish(view_model)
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
    return publish(published)


async def _presentation_reuse_stream(
    projection: PresentationReuseProjection,
    *,
    session_id: str,
):
    started_at = time.monotonic()
    request_id = projection.view.request_id
    yield StartEvent(
        request_id=request_id,
        session_id=session_id,
        timestamp=datetime.now(UTC).isoformat(),
    )
    yield RouteEvent(
        route="chat",
        reason="presentation_reused",
        terminal_stage="delivery",
        flags={
            "delivery_reused": True,
            "retrieval_skipped": True,
            "execution_skipped": True,
            "analysis_reused": True,
            "source_message_id": projection.source_message_id,
            "source_view_hash": projection.source_view_hash,
        },
    )
    yield AnswerDeltaEvent(content=projection.text)
    yield CitationsEvent(items=list(projection.view.citations))
    yield AnswerViewEvent(view_model=projection.view)
    yield DoneEvent(
        request_id=request_id,
        latency_ms=int((time.monotonic() - started_at) * 1000),
    )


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
    sessions = sessions or _owned_session_service(container, principal, settings)
    return ServerMemoryService(sessions, settings)


def _owned_session_service(
    container: Container,
    principal: IdentityPrincipal | None,
    settings: Settings,
) -> SessionMessageService:
    if principal is None:
        raise HTTPException(status_code=401, detail="authentication required")
    store = getattr(container, "session_message_store", None)
    if store is None:
        raise HTTPException(status_code=501, detail="server-side sessions require SQLite")
    access = None
    if settings.flags.resource_authorization_runtime_mode == "enforce":
        access = current_conversation_knowledge_access(
            principal,
            identities=get_identity_service(settings),
            registry_provider=getattr(container, "scope_registry_provider", None),
            documents=getattr(container, "knowledge_base_change_store", None),
        )
    return SessionMessageService(
        store, owned_mode=True, actor_id=principal.user_id, knowledge_access=access
    )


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
