"""Compose published chat models from existing owned memory and resource guards."""

from app.api.network_grants import build_network_source_service
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.analysis.analytics_summary_scope import current_analytics_summary
from app.application.execution.execution_planning_model_sources import (
    current_execution_planning_scope,
)
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.application.observability.runtime_snapshot_provider import _source_binding_version
from app.application.conversation.server_memory_service import PreparedServerMemory
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings
from app.domain.network_policy.contracts import TurnAdmissionV1, original_attachment_source_id
from app.domain.context.session_store import SessionNotFound
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope


def prepare_chat_models(
    container,
    settings: Settings,
    envelope: QueryEnvelopeV3,
    prepared: PreparedServerMemory,
    network: NetworkPolicyService,
    sessions: SessionMessageService,
) -> tuple[ModelRequestRuntime, ChatModelSources]:
    context = envelope.network_context
    actor = envelope.actor_context
    registry = container.scope_registry_provider.snapshot(
        ScopeRegistryContext(
            actor_id=actor.actor_id,
            role=actor.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=actor.authorization_revision,
            auth_session_id=actor.auth_session_id,
            identity_version=actor.identity_version,
            primary_department_id=actor.primary_department_id,
        )
    )
    if (
        _source_binding_version(container.scope_registry_provider, registry)
        != context.source_binding_version
    ):
        raise NetworkPolicyError("network_context_changed", 409)
    allowed_kbs = frozenset(
        kb
        for source in registry.sources
        if source.status == "enabled"
        for kb in source.knowledge_base_ids
    )
    requested = envelope.requested_resources
    holder = []

    def original_scope_contains(call, source, kb_id):
        if call.context != context:
            return False
        if source.kind in {"synthetic_tool_observation", "business_tool_observation"}:
            require_owned()
            scoped = current_execution_planning_scope()
            guard = getattr(container, "data_query_model_access", None)
            if (
                not settings.flags.dynamic_analysis_execution_v1
                or scoped is None
                or guard is None
                or (
                    source.kind == "business_tool_observation"
                    and not settings.flags.business_planning_inputs_v1
                )
                or not scoped.require_call(call, source)
            ):
                return False
            current_registry = container.scope_registry_provider.snapshot(
                ScopeRegistryContext(
                    actor_id=actor.actor_id,
                    role=actor.role,
                    workspace_preference=envelope.workspace_preference,
                    authorization_revision=actor.authorization_revision,
                    auth_session_id=actor.auth_session_id,
                    identity_version=actor.identity_version,
                    primary_department_id=actor.primary_department_id,
                )
            )
            if (
                _source_binding_version(container.scope_registry_provider, current_registry)
                != context.source_binding_version
            ):
                raise NetworkPolicyError("network_context_changed", 409)
            try:
                guard(envelope, scoped.metric_ids, stage="analysis_planning_egress")
            except PermissionError:
                raise NetworkPolicyError("source_not_readable") from None
            return True
        if source.kind == "analytics_summary":
            scoped = current_analytics_summary()
            guard = getattr(container, "data_query_model_access", None)
            if (
                not settings.flags.analytics_summary_egress_v1
                or scoped is None
                or guard is None
                or call.analytics_summary is None
                or scoped.summary != call.analytics_summary.summary
                or source != scoped.summary.source
            ):
                return False
            current_registry = container.scope_registry_provider.snapshot(
                ScopeRegistryContext(
                    actor_id=actor.actor_id,
                    role=actor.role,
                    workspace_preference=envelope.workspace_preference,
                    authorization_revision=actor.authorization_revision,
                    auth_session_id=actor.auth_session_id,
                    identity_version=actor.identity_version,
                    primary_department_id=actor.primary_department_id,
                )
            )
            if (
                _source_binding_version(container.scope_registry_provider, current_registry)
                != context.source_binding_version
            ):
                raise NetworkPolicyError("network_context_changed", 409)
            try:
                guard(envelope, scoped.summary.metric_ids, stage="analytics_summary_egress")
            except PermissionError:
                raise NetworkPolicyError("source_not_readable") from None
            return True
        if kb_id is not None:
            return (
                kb_id in allowed_kbs
                and (
                    requested.selection_mode != "scoped"
                    or bool(requested.knowledge_base_ids or requested.document_ids)
                )
                and (not requested.knowledge_base_ids or kb_id in requested.knowledge_base_ids)
                and (not requested.document_ids or source.source_id in requested.document_ids)
            )
        if not holder:
            return False
        observed = holder[0].observed
        return (
            source in observed.input_sources
            or any(source == fact.source for fact in observed.conversation_sources)
            or source.kind == "attachment"
            and any(
                source.source_id == original_attachment_source_id(binding.attachment_ref)
                for binding in observed.attachment_bindings
            )
        )

    snapshot = network.models.load(context.model_access_release_id)
    source_service = build_network_source_service(
        container,
        settings,
        network.models,
        network.current_actor,
        original_scope_contains=original_scope_contains,
        snapshot=snapshot,
    )
    attachments = ()
    if requested.attachment_refs:
        attachments = container.temporary_attachment_scope_resolver.resolve(
            actor_id=actor.actor_id,
            session_id=context.conversation_session_id,
            attachment_refs=requested.attachment_refs,
        ).manifest_bindings

    def require_owned():
        try:
            sessions.current_revision(context.conversation_session_id)
        except SessionNotFound:
            raise NetworkPolicyError("source_not_readable") from None

    sources = ChatModelSources(
        context,
        prepared,
        source_service,
        require_owned=require_owned,
        attachments=attachments,
        query_envelope_hash=canonical_sha256(envelope),
        summary_egress_enabled=settings.flags.analytics_summary_egress_v1,
        order_grade_enabled=settings.flags.lf_order_grade_detail_v1,
    )
    holder.append(sources)

    def trusted_sources(purpose, evidence):
        if purpose != "analysis_planning":
            return sources.for_model(purpose, evidence)
        scoped = current_execution_planning_scope()
        if not settings.flags.dynamic_analysis_execution_v1 or scoped is None:
            raise NetworkPolicyError("egress_source_denied")
        from app.application.execution.business_planning_inputs import BusinessPlanningModelScope

        if (
            type(scoped) is BusinessPlanningModelScope
            and not settings.flags.business_planning_inputs_v1
        ):
            raise NetworkPolicyError("egress_source_denied")
        require_owned()
        return scoped.for_model(purpose, evidence)

    runtime = ModelRequestRuntime(
        context,
        network.models,
        network,
        source_service,
        trusted_sources,
        reasoning_effort=prepared.request.reasoning_effort,
    )
    network.store.record_turn_admission(
        NetworkPolicyScope(context.workspace_id, context.data_profile_version),
        TurnAdmissionV1(
            source=sources.user_source,
            request_id=context.request_id,
            session_id=context.conversation_session_id,
            network_binding_revision=context.network_binding_revision,
            recipient_set_hash=context.recipient_set_hash,
            purposes=tuple(
                sorted(
                    {
                        item.purpose
                        for item in snapshot.policy_bindings(
                            context.answer_method,
                            context.answer_model_entry_id,
                        )
                    }
                )
            ),
        ),
        actor_id=context.actor_id,
        request_id=context.request_id,
        trace_id=context.trace_id,
    )
    return runtime, sources
