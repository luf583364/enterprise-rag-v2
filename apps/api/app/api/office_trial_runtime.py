"""Request-owned model preparation for an administrator's Office trial."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from app.api.chat_model_runtime import prepare_chat_models
from app.api.network_policy import network_control_service, network_runtime
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.conversation.server_memory_service import ServerMemoryService
from app.application.conversation.session_message_service import SessionMessageService
from app.application.observability.query_log_stream import QueryLogStream
from app.domain.observability.sink import DiagnosticPersistenceError, observation_scope
from app.domain.observability.operation_result_projection import record_runtime_versions
from app.domain.context.session_store import (
    IdempotencyConflict,
    SessionNotFound,
    SessionRevisionConflict,
    SessionTurnInProgress,
    SessionTurnStateConflict,
)
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.skill_runtime.managed import ManagedSkillRunV1
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    ErrorEvent,
    OfficeSkillRunEventV1,
    StartEvent,
)


@dataclass
class OfficeTrialContext:
    request: ChatRequest
    envelope: QueryEnvelopeV3
    model_runtime: ModelRequestRuntime
    model_sources: ChatModelSources
    run: ManagedSkillRunV1 | None = None
    preparation_completed: bool = False


@asynccontextmanager
async def prepare_office_trial_context(
    chat_request,
    *,
    http_request,
    settings,
    container,
    principal,
    actor,
    idempotency_key,
    preparation_only: bool = False,
):
    """Resolve the actual owned binding; never invent a session/model authority.

    The single memory read and model/source preparation are the ordinary chat
    services. The context and its model runtime belong only to this HTTP request.
    """
    if (
        principal is None
        or principal.credential_kind != "auth_session"
        or principal.user_id != actor.actor_id
        or not principal.session_id
    ):
        raise NetworkPolicyError("network_permission_denied")
    if not settings.flags.network_modes_v1 or not settings.flags.model_access_v1:
        raise NetworkPolicyError("network_modes_unavailable", 503)
    sessions = SessionMessageService(
        container.session_message_store, owned_mode=True, actor_id=actor.actor_id
    )

    def original_access(call, current):
        try:
            return (
                current.actor_id == actor.actor_id
                and call.context.conversation_session_id == chat_request.session_id
                and sessions.current_revision(chat_request.session_id) >= 0
            )
        except SessionNotFound:
            return False

    network = network_control_service(
        http_request, settings, container, original_purpose_authorized=original_access
    )
    # Recheck the request's real auth-session, rather than trusting the passed actor.
    current, _ = network._identity(
        actor.actor_id, principal.session_id, actor.authorization_revision
    )
    try:
        revision = sessions.current_revision(chat_request.session_id)
    except SessionNotFound:
        raise NetworkPolicyError("source_not_readable") from None
    binding = network.store.get_owned_bindings(
        settings.canonical_organization_id, actor_id=actor.actor_id
    ).get(chat_request.session_id)
    if binding is None:
        raise NetworkPolicyError("network_context_required", 409)
    snapshot = network_runtime(container, principal, current)
    request_id = str(uuid4())
    context = network.resolve_context(
        current,
        principal.session_id,
        snapshot,
        session_id=chat_request.session_id,
        request_id=request_id,
        trace_id=request_id,
        contract_version="network-policy.v1",
        answer_method=binding.answer_method,
        expected_binding_revision=binding.revision,
    )
    if context is None:
        raise NetworkPolicyError("network_context_required", 409)
    request = chat_request.model_copy(
        update={
            "history": [],
            # The receipt turn is per HTTP request. Run idempotency remains the
            # original caller key + stable input hash in ManagedSkillRunService.
            "client_correlation_id": sha256(
                f"office-trial:{idempotency_key}:{request_id}".encode()
            ).hexdigest(),
            "expected_session_revision": revision,
            "network_contract_version": "network-policy.v1",
            "answer_method": binding.answer_method,
            "expected_network_binding_revision": binding.revision,
        }
    )
    envelope = container.query_envelope_service.build(
        container.legacy_chat_ingress_adapter.to_ingress(request),
        principal=principal,
        authorization_context=current,
        session_revisions=sessions,
        runtime_snapshot=snapshot,
        request_id=request_id,
        root_span_id=uuid4().hex[:16],
        restricted_snapshot_enabled=False,
        network_context=context,
    )
    if not isinstance(envelope, QueryEnvelopeV3):
        raise NetworkPolicyError("network_context_required", 409)
    memory = ServerMemoryService(sessions, settings)
    if memory.mode != "primary":
        raise NetworkPolicyError("network_context_required", 409)
    try:
        prepared = memory.prepare(request)
    except SessionTurnInProgress:
        raise NetworkPolicyError("session_turn_in_progress", 409) from None
    except (SessionRevisionConflict, SessionTurnStateConflict, IdempotencyConflict):
        raise NetworkPolicyError("session_turn_conflict", 409) from None
    closed = False
    diagnostic = QueryLogStream(
        container.observability_sink,
        request=request,
        principal=principal,
        release_id=envelope.runtime_snapshot.release_id,
        request_id=request_id,
        required=settings.flags.operation_recording_required_v1,
    )
    try:
        if diagnostic.required:
            diagnostic.begin()
        # The background task inherits this existing request-local observer.
        with observation_scope(diagnostic, request_id, envelope.runtime_snapshot.release_id):
            record_runtime_versions(diagnostic, envelope)
            runtime, sources = prepare_chat_models(
                container, settings, envelope, prepared, network, sessions
            )
            trial = OfficeTrialContext(request, envelope, runtime, sources)
            yield trial
            if trial.run is None and not (preparation_only and trial.preparation_completed):
                raise NetworkPolicyError("skill_trial_unavailable", 409)

        async def accepted():
            yield StartEvent(
                request_id=request_id,
                session_id=request.session_id,
                timestamp=datetime.now(UTC).isoformat(),
            )
            if preparation_only:
                yield AnswerDeltaEvent(
                    content="已整理表格处理要求，请核对候选计划或补充具体信息；尚未执行文件处理。"
                )
            else:
                yield OfficeSkillRunEventV1(
                    request_id=request_id,
                    run_id=trial.run.run_id,
                    session_id=request.session_id,
                    status=trial.run.status,
                    skill_pin=trial.run.skill_pin,
                    artifacts=trial.run.artifacts,
                    error_code=trial.run.error_code,
                    workbook_summary=trial.run.workbook_summary,
                )
                yield AnswerDeltaEvent(content="已创建办公技能试跑任务。")
            yield DoneEvent(request_id=request_id, latency_ms=0)

        async for event in diagnostic.wrap_stream(
            memory.wrap_stream(
                accepted(),
                prepared,
                retrieval_progress_text="",
                model_sources=sources.completed_sources,
            ),
            progress_text="",
        ):
            if isinstance(event, ErrorEvent):
                raise NetworkPolicyError(event.code, 503)
        closed = True
    except DiagnosticPersistenceError:
        raise NetworkPolicyError(DiagnosticPersistenceError.code, 503) from None
    except Exception as exc:
        error_code = getattr(exc, "code", "skill_trial_unavailable")

        async def failed():
            yield ErrorEvent(code=error_code, message="办公技能试跑未能受理。")

        async for event in diagnostic.wrap_stream(failed(), progress_text=""):
            if isinstance(event, ErrorEvent) and event.code == DiagnosticPersistenceError.code:
                raise NetworkPolicyError(event.code, 503) from None
        raise
    finally:
        if not closed:
            memory._fail(prepared, error_code="skill_trial_not_started")
