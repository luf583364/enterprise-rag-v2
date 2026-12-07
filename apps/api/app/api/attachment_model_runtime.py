"""Bind original-file processing to its owned session and retained job context."""

from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException

from app.api.network_grants import build_network_source_service
from app.api.network_policy import network_control_service, network_runtime
from app.application.model_access.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.conversation.session_message_service import SessionMessageService
from app.domain.context.chat_attachment_job import ChatAttachmentJobNotFound
from app.domain.context.session_store import SessionNotFound
from app.domain.network_policy.contracts import SourceVersionRefV1, original_attachment_source_id
from app.infrastructure.llm.model_runtime_scope import published_model_scope


def resolve_attachment_context(
    request, settings, container, principal, session_id, expected_revision
):
    network = network_control_service(request, settings, container)
    if principal.credential_kind != "auth_session" or not principal.session_id:
        raise NetworkPolicyError("network_permission_denied")
    actor, _ = network._identity(principal.user_id, principal.session_id)
    binding = network.store.get_owned_bindings(
        settings.canonical_organization_id,
        actor_id=principal.user_id,
    ).get(session_id)
    if binding is None:
        raise NetworkPolicyError("network_context_required", 409)
    runtime = network_runtime(container, principal, actor)
    request_id = uuid4().hex
    return network.resolve_context(
        actor,
        principal.session_id,
        runtime,
        session_id=session_id,
        request_id=request_id,
        trace_id=request_id,
        contract_version="network-policy.v1",
        answer_method=binding.answer_method,
        expected_binding_revision=binding.revision
        if expected_revision is None
        else expected_revision,
    )


@contextmanager
def attachment_model_scope(job, *, request, settings, container, principal):
    context = job.network_context
    if (
        context is None
        or not job.source_attachment_ref
        or (
            principal.credential_kind != "auth_session"
            or principal.user_id != context.actor_id
            or principal.session_id != context.auth_session_id
            or context.workspace_id != settings.canonical_organization_id
        )
    ):
        raise NetworkPolicyError("network_context_required", 409)
    if not settings.flags.model_access_v1 or not settings.flags.network_modes_v1:
        raise NetworkPolicyError("network_modes_unavailable", 503)
    if container.session_message_store is None or container.chat_attachment_job_service is None:
        raise NetworkPolicyError("network_policy_unavailable", 503)
    sessions = SessionMessageService(
        container.session_message_store, owned_mode=True, actor_id=context.actor_id
    )
    expected = SourceVersionRefV1(
        kind="attachment",
        source_id=original_attachment_source_id(job.source_attachment_ref),
        version=f"sha256:{job.content_sha256}",
        content_hash=job.content_sha256,
    )

    def job_is_current():
        try:
            sessions.current_revision(context.conversation_session_id)
            current = container.chat_attachment_job_service.get_job(
                job.job_id,
                actor_id=job.actor_id,
                session_id=job.session_id,
            )
        except (SessionNotFound, ChatAttachmentJobNotFound):
            return False
        return (
            current.status == "processing"
            and current.network_context == context
            and current.source_attachment_ref == job.source_attachment_ref
            and current.content_sha256 == job.content_sha256
            and current.size_bytes == job.size_bytes
            and datetime.now(UTC) < datetime.fromisoformat(current.deadline_at)
        )

    def runtime_matches(actor):
        try:
            current = network_runtime(container, principal, actor)
        except HTTPException:
            return False
        return (
            current.release_id == context.release_id
            and current.data_profile_version == context.data_profile_version
            and current.source_binding_version == context.source_binding_version
        )

    network = network_control_service(
        request,
        settings,
        container,
        original_purpose_authorized=lambda call, actor: (
            call.context == context
            and call.binding.purpose == "ocr"
            and actor.actor_id == context.actor_id
            and job_is_current()
            and runtime_matches(actor)
        ),
    )
    actor, _ = network._identity(
        context.actor_id, context.auth_session_id, context.authorization_revision
    )
    if not job_is_current() or not runtime_matches(actor):
        raise NetworkPolicyError("network_context_changed", 409)
    snapshot = network.models.load(context.model_access_release_id)
    sources = build_network_source_service(
        container,
        settings,
        network.models,
        network.current_actor,
        original_scope_contains=lambda call, source, kb: (
            call.context == context and kb is None and source == expected
        ),
        snapshot=snapshot,
    )

    def trusted_sources(purpose, evidence):
        if purpose != "ocr" or evidence is not None or not job_is_current():
            raise NetworkPolicyError("network_permission_denied")
        actual = sources.original_attachment_source(
            actor_id=job.actor_id,
            session_id=job.session_id,
            attachment_ref=job.source_attachment_ref,
        )
        if actual != expected:
            raise NetworkPolicyError("source_version_changed", 409)
        return ModelCallSources(input_sources=(expected,))

    runtime = ModelRequestRuntime(
        context,
        network.models,
        network,
        sources,
        trusted_sources,
        task_deadline=datetime.fromisoformat(job.deadline_at),
    )
    with published_model_scope(runtime.resolve):
        yield
