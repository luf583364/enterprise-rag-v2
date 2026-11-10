"""Title composition over the completed first turn in the existing owned store."""

from hashlib import sha256

from fastapi import HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import get_identity_service, require_authenticated_or_api_key
from app.api.network_grants import build_network_source_service
from app.api.network_policy import network_control_service, network_runtime
from app.application.model_access.chat_model_sources import (
    NETWORK_MESSAGE_SOURCES_KEY,
    StoredModelSourcesV1,
    message_source,
)
from app.application.conversation.conversation_title_service import ConversationTitleService
from app.application.model_access.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.model_access.model_access_runtime import PurposeModelUnavailable
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.conversation.server_memory_service import effective_server_memory_mode
from app.domain.identity.models import UserStatus
from app.domain.context.session_store import SessionNotFound
from app.infrastructure.llm.model_runtime_scope import legacy_model_scope, published_model_scope
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyStoreError,
    SQLiteNetworkPolicyStore,
)


def suggest_owned_title(
    request: Request,
    *,
    session_id,
    first_message,
    principal,
    sessions,
    title_service: ConversationTitleService,
    container,
    settings,
):
    # One existing transcript, no title-specific history or implicit new admission.
    messages = sessions.list_messages(session_id, limit=2)
    if getattr(container, "state_sessions", None) is None:
        raise NetworkPolicyError("network_policy_unavailable", 503)
    store = SQLiteNetworkPolicyStore(container.state_sessions)
    binding = store.get_owned_bindings(
        settings.canonical_organization_id, actor_id=principal.user_id
    ).get(session_id)
    if binding is None:
        identity = get_identity_service(settings)

        def check_legacy():
            try:
                current = require_authenticated_or_api_key(
                    request,
                    x_api_key=request.headers.get("X-API-Key", ""),
                    settings=settings,
                    identity_service=identity,
                )
            except HTTPException:
                raise NetworkPolicyError("network_permission_denied") from None
            actor = identity.authorization.resolve(current)
            if (
                current.user_id != principal.user_id
                or current.session_id != principal.session_id
                or actor.user_status is not UserStatus.ACTIVE
            ):
                raise NetworkPolicyError("network_permission_denied")
            try:
                sessions.list_messages(session_id, limit=1)
            except SessionNotFound:
                raise NetworkPolicyError("source_not_readable") from None
            if store.has_binding(session_id, actor_id=principal.user_id) or store.has_cutover(
                settings.canonical_organization_id
            ):
                raise NetworkPolicyError("network_context_required", 409)

        def authorize_legacy():
            try:
                check_legacy()
            except (SQLAlchemyError, NetworkPolicyStoreError):
                raise NetworkPolicyError("network_policy_unavailable", 503) from None

        authorize_legacy()
        with legacy_model_scope(authorize_legacy):
            return title_service.suggest(first_message)

    if not settings.flags.network_modes_v1 or not settings.flags.model_access_v1:
        raise NetworkPolicyError("network_modes_unavailable", 503)
    if effective_server_memory_mode(settings) != "primary":
        raise NetworkPolicyError("network_context_required", 409)
    saved, accepted, original = _first_turn_sources(
        messages, session_id, principal.user_id, first_message
    )
    context = saved.context
    if (
        principal.credential_kind != "auth_session"
        or principal.session_id != context.auth_session_id
        or context.workspace_id != settings.canonical_organization_id
        or context.answer_method != binding.answer_method
        or context.data_profile_version != binding.data_profile_version
        or context.network_binding_revision != binding.revision
        or context.recipient_set_hash != binding.recipient_set_hash
    ):
        raise NetworkPolicyError("network_context_changed", 409)

    def owned_messages():
        try:
            return sessions.list_messages(session_id, limit=2)
        except SessionNotFound:
            raise NetworkPolicyError("source_not_readable") from None

    def current_runtime_matches(actor):
        try:
            current_runtime = network_runtime(container, principal, actor)
        except HTTPException:
            raise NetworkPolicyError("network_policy_unavailable", 503) from None
        return (
            current_runtime.release_id == context.release_id
            and current_runtime.data_profile_version == context.data_profile_version
            and current_runtime.source_binding_version == context.source_binding_version
        )

    network = network_control_service(
        request,
        settings,
        container,
        original_purpose_authorized=lambda call, actor: (
            call.context == context
            and call.binding.purpose == "conversation_title"
            and actor.actor_id == context.actor_id
            and len(owned_messages()) == 2
            and current_runtime_matches(actor)
        ),
    )
    actor, _ = network._identity(
        context.actor_id, context.auth_session_id, context.authorization_revision
    )
    if not current_runtime_matches(actor):
        raise NetworkPolicyError("network_context_changed", 409)
    try:
        snapshot = network.models.load(context.model_access_release_id)
    except PurposeModelUnavailable:
        raise NetworkPolicyError("purpose_model_unavailable", 503) from None
    source_service = build_network_source_service(
        container,
        settings,
        network.models,
        network.current_actor,
        original_scope_contains=lambda call, source, _kb: (
            call.context == context and source in accepted.input_sources
        ),
        snapshot=snapshot,
    )

    def trusted_sources(purpose, _evidence):
        if purpose != "conversation_title":
            raise NetworkPolicyError("network_permission_denied")
        current = owned_messages()
        current_saved, current_sources, current_text = _first_turn_sources(
            current, session_id, principal.user_id, original
        )
        if current_saved != saved or current_sources != accepted or current_text != original:
            raise NetworkPolicyError("source_version_changed", 409)
        return accepted

    runtime = ModelRequestRuntime(context, network.models, network, source_service, trusted_sources)
    with published_model_scope(runtime.resolve):
        return title_service.suggest(original)


def _first_turn_sources(messages, session_id, actor_id, requested):
    if len(messages) != 2:
        raise NetworkPolicyError("network_title_source_unavailable", 409)
    user, assistant = messages
    if (
        user.role != "user"
        or user.ordinal != 1
        or assistant.role != "assistant"
        or assistant.ordinal != 2
        or user.content != requested.strip()
        or any(
            message.session_id != session_id
            or message.actor_id != actor_id
            or message.delivery_status != "complete"
            or message.error_code is not None
            for message in messages
        )
    ):
        raise NetworkPolicyError("network_title_source_unavailable", 409)
    try:
        saved = StoredModelSourcesV1.model_validate(
            (assistant.structured_result or {}).get(NETWORK_MESSAGE_SOURCES_KEY)
        )
    except ValidationError:
        raise NetworkPolicyError("source_lineage_unresolved") from None
    source = message_source(user)
    fact = next(
        (item for item in saved.sources.conversation_sources if item.source == source), None
    )
    if (
        saved.context.conversation_session_id != session_id
        or saved.context.actor_id != actor_id
        or saved.context.request_id != assistant.request_id
        or saved.content_hash != sha256(assistant.content.encode()).hexdigest()
        or source not in saved.sources.input_sources
        or fact is None
        or fact.parents
        or not fact.lineage_resolved
        or not fact.in_request_scope
        or not fact.currently_readable
    ):
        raise NetworkPolicyError("source_lineage_unresolved")
    # The title prompt uses only original user text. Assistant/document text is
    # never fed to it, so no derived content is promoted to a newly admitted turn.
    return (
        saved,
        ModelCallSources(input_sources=(source,), conversation_sources=(fact,)),
        user.content,
    )
