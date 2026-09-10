"""Request-scoped authorization intersection for semantic Goals."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.application.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.policy import GOAL_CAPABILITY_REQUIREMENTS
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.query_routing.query_envelope import QueryEnvelope, RequestedResources
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    SourceBindingVersionedScopeRegistryProvider,
)
from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID


def lf_authorization_source(subject_ref: str | None) -> str | None:
    """Existing governed source binding for an approved semantic subject."""
    if subject_ref is None:
        return None
    return {
        "sales_order": LF_SALES_SOURCE_ID,
        "logistics_shipment": LF_LOGISTICS_SOURCE_ID,
    }[subject_ref]


_BUSINESS_DATA_GOALS = frozenset(
    {
        "business.order.lookup",
        "business.descriptive_analysis",
        "business.comparison",
    }
)


class AuthorizedScopeService:
    """Intersect trusted identity, registries, resolved bindings and user requests."""

    def __init__(
        self,
        registry: AgentRunRegistry,
        *,
        registry_provider: ScopeRegistryProvider | None = None,
        temporary_attachment_scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        attachment_full_text_analysis_enabled: bool = False,
        attachment_targeted_retrieval_enabled: bool = False,
        ttl_seconds: int = 300,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("scope grant ttl must be positive")
        self._registry_provider = registry_provider or StaticScopeRegistryProvider(registry)
        self._temporary_attachment_scope_resolver = temporary_attachment_scope_resolver
        self._attachment_full_text_analysis_enabled = attachment_full_text_analysis_enabled
        self._attachment_targeted_retrieval_enabled = attachment_targeted_retrieval_enabled
        self._ttl_seconds = ttl_seconds

    def authorize(
        self,
        *,
        envelope: QueryEnvelope,
        goal_types: tuple[str, ...],
        resolved: ResolvedUnderstanding,
        grant_id: str,
        issued_at: datetime,
        data_profile_version: str | None = None,
        source_binding_version: str | None = None,
        lf_subject_ref: str | None = None,
    ) -> AuthorizedScopeGrant:
        if lf_subject_ref is not None:
            from app.application.lf_runtime_closure import lf_runtime_versions_for_source

            source_id = lf_authorization_source(lf_subject_ref)
            assert source_id is not None
            versions = lf_runtime_versions_for_source(source_id)
            if data_profile_version is not None or source_binding_version is not None:
                raise ValueError("LF subject binding cannot override explicit versions")
            data_profile_version, source_binding_version = versions
        requested_goals = tuple(sorted(set(goal_types)))
        if not requested_goals:
            raise ValueError("authorization requires at least one requested goal")

        context = ScopeRegistryContext(
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=envelope.actor_context.authorization_revision,
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            primary_department_id=envelope.actor_context.primary_department_id,
        )
        registry = (
            self._registry_provider.snapshot_for_source_binding_version(
                envelope.runtime_snapshot.source_binding_version,
                context,
            )
            if isinstance(
                self._registry_provider,
                SourceBindingVersionedScopeRegistryProvider,
            )
            else self._registry_provider.snapshot(context)
        )
        role_policy = registry.role_policy(envelope.actor_context.role)
        resource_scope = self._knowledge_resource_scope(
            envelope.requested_resources,
            registry=registry,
        )
        authorized_goals: set[str] = set()
        authorized_capabilities: set[str] = set()
        authorized_sources: set[str] = set()
        authorized_entities: set[str] = set()
        entity_limited = False
        uses_policy_refs = False
        structured_file_lookup_authorized = False
        temporary_attachment_scope = None
        requested_resource_scope = bool(
            envelope.requested_resources.knowledge_base_ids
            or envelope.requested_resources.document_ids
            or envelope.requested_resources.attachment_refs
        )
        knowledge_goal_requested = "knowledge.question_answer" in requested_goals

        for goal_type in requested_goals:
            required_capabilities = GOAL_CAPABILITY_REQUIREMENTS.get(goal_type)
            if required_capabilities is None or role_policy is None:
                continue
            if not required_capabilities.issubset(role_policy.capabilities):
                continue

            goal_sources: set[str] = set()
            goal_entities: set[str] = set()
            if goal_type in {
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                TEMPORARY_ATTACHMENT_TARGETED_GOAL,
            }:
                expected_capability = (
                    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID
                    if goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                    else TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID
                )
                enabled = (
                    self._attachment_targeted_retrieval_enabled
                    if goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                    else self._attachment_full_text_analysis_enabled
                )
                if (
                    required_capabilities != frozenset({expected_capability})
                    or not enabled
                    or self._temporary_attachment_scope_resolver is None
                    or requested_goals != (goal_type,)
                    or envelope.requested_resources.knowledge_base_ids
                    or envelope.requested_resources.document_ids
                ):
                    continue
                try:
                    resolved_attachment_scope = self._temporary_attachment_scope_resolver.resolve(
                        actor_id=envelope.actor_context.actor_id,
                        session_id=envelope.conversation_context.conversation_session_id,
                        attachment_refs=envelope.requested_resources.attachment_refs,
                    )
                except TemporaryAttachmentScopeResolutionError:
                    # Ownership, absence, and malformed manifests intentionally
                    # collapse to the ordinary authorization-denial shape.
                    continue
                requested_attachment_refs = tuple(
                    sorted(envelope.requested_resources.attachment_refs)
                )
                resolved_attachment_refs = tuple(
                    binding.attachment_ref
                    for binding in resolved_attachment_scope.manifest_bindings
                )
                if resolved_attachment_refs != requested_attachment_refs:
                    continue
                temporary_attachment_scope = resolved_attachment_scope
                goal_sources.add(TEMPORARY_ATTACHMENT_SOURCE_ID)
            elif goal_type == "knowledge.question_answer":
                if not resource_scope.goal_available:
                    continue
                goal_sources.update(resource_scope.source_ids)
            elif (
                goal_type == "business.order.lookup"
                and requested_resource_scope
                and resource_scope.goal_available
                and "knowledge_search" in role_policy.capabilities
            ):
                # A business-shaped question over an explicitly selected KB
                # is a structured-file lookup, not a database lookup.  Keep
                # the business intent while binding execution to the
                # authorized knowledge source and its table-fact index.
                goal_sources.update(resource_scope.source_ids)
                authorized_capabilities.add("knowledge_search")
                structured_file_lookup_authorized = True
            elif goal_type in _BUSINESS_DATA_GOALS:
                business_scope = self._business_scope(
                    resolved,
                    role_policy,
                    registry=registry,
                )
                if not business_scope.goal_available:
                    continue
                goal_sources.update(business_scope.source_ids)
                goal_entities.update(business_scope.entity_ids)
                entity_limited = entity_limited or business_scope.limited
                uses_policy_refs = True

            authorized_goals.add(goal_type)
            authorized_capabilities.update(required_capabilities)
            authorized_sources.update(goal_sources)
            authorized_entities.update(goal_entities)

        limitations: set[str] = set()
        if authorized_goals != set(requested_goals):
            limitations.add("AUTHORIZED_GOALS_LIMITED")
        if (
            (knowledge_goal_requested or structured_file_lookup_authorized)
            and resource_scope.limited
        ) or entity_limited:
            limitations.add("REQUESTED_RESOURCES_LIMITED")

        if not authorized_goals:
            outcome = "denied"
            authorized_capabilities.clear()
            authorized_sources.clear()
            authorized_entities.clear()
            knowledge_base_ids: tuple[str, ...] = ()
            document_ids: tuple[str, ...] = ()
            attachment_refs: tuple[str, ...] = ()
            row_policy_refs: tuple[str, ...] = ()
            field_policy_refs: tuple[str, ...] = ()
            limitation_codes: tuple[str, ...] = ()
            denied_reason_codes = ("SCOPE_NOT_AVAILABLE",)
        else:
            outcome = "partial" if limitations else "full"
            knowledge_goal_authorized = "knowledge.question_answer" in authorized_goals
            knowledge_base_ids = (
                resource_scope.knowledge_base_ids if knowledge_goal_authorized else ()
            )
            document_ids = resource_scope.document_ids if knowledge_goal_authorized else ()
            attachment_refs = resource_scope.attachment_refs if knowledge_goal_authorized else ()
            if structured_file_lookup_authorized:
                knowledge_base_ids = resource_scope.knowledge_base_ids
                document_ids = resource_scope.document_ids
                attachment_refs = resource_scope.attachment_refs
            if {
                TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                TEMPORARY_ATTACHMENT_TARGETED_GOAL,
            } & authorized_goals:
                if temporary_attachment_scope is None:
                    raise ValueError("authorized temporary attachment scope is unavailable")
                attachment_refs = tuple(
                    binding.attachment_ref
                    for binding in temporary_attachment_scope.manifest_bindings
                )
            row_policy_refs = (
                tuple(sorted(role_policy.row_policy_refs))
                if uses_policy_refs and role_policy is not None
                else ()
            )
            field_policy_refs = (
                tuple(sorted(role_policy.field_policy_refs))
                if uses_policy_refs and role_policy is not None
                else ()
            )
            limitation_codes = tuple(sorted(limitations))
            denied_reason_codes = ()

        runtime = envelope.runtime_snapshot
        return AuthorizedScopeGrant(
            grant_id=grant_id,
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace=_workspace(requested_goals),
            capability_registry_version=runtime.capability_registry_version,
            data_profile_version=data_profile_version or runtime.data_profile_version,
            source_binding_version=source_binding_version or runtime.source_binding_version,
            requested_goal_types=requested_goals,
            authorized_goal_types=tuple(sorted(authorized_goals)),
            authorized_capability_ids=tuple(sorted(authorized_capabilities)),
            authorized_source_ids=tuple(sorted(authorized_sources)),
            authorized_entity_ids=tuple(sorted(authorized_entities)),
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            attachment_refs=attachment_refs,
            row_policy_refs=row_policy_refs,
            field_policy_refs=field_policy_refs,
            scope_outcome=outcome,
            limitation_codes=limitation_codes,
            denied_reason_codes=denied_reason_codes,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=self._ttl_seconds),
        )

    def bind_execution_plan(
        self,
        plan: ExecutionPlan,
        *,
        grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        route_plan_id: str,
        route_plan_revision: int,
        route_plan_hash: str,
    ) -> ExecutionPlan:
        """Bind an approved plan to this exact request grant; never re-authorize by role."""

        from app.application.execution_control_context import bind_execution_plan

        return bind_execution_plan(
            plan,
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            route_plan_id=route_plan_id,
            route_plan_revision=route_plan_revision,
            route_plan_hash=route_plan_hash,
        )

    def _knowledge_resource_scope(
        self,
        requested: RequestedResources,
        *,
        registry: AgentRunRegistry,
    ) -> "_KnowledgeResourceScope":
        sources = registry.enabled_sources("knowledge")
        allowed_kbs = set().union(*(source.knowledge_base_ids for source in sources))
        allowed_documents = set().union(*(source.document_ids for source in sources))
        allowed_attachments = set().union(*(source.attachment_refs for source in sources))
        requested_any = bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        knowledge_base_ids = tuple(
            sorted(
                set(requested.knowledge_base_ids) & allowed_kbs if requested_any else allowed_kbs
            )
        )
        document_ids = tuple(
            sorted(
                set(requested.document_ids) & allowed_documents
                if requested_any
                else allowed_documents
            )
        )
        attachment_refs = tuple(
            sorted(
                set(requested.attachment_refs) & allowed_attachments
                if requested_any
                else allowed_attachments
            )
        )
        authorized_any = bool(knowledge_base_ids or document_ids or attachment_refs)
        limited = requested_any and (
            len(knowledge_base_ids) != len(requested.knowledge_base_ids)
            or len(document_ids) != len(requested.document_ids)
            or len(attachment_refs) != len(requested.attachment_refs)
        )
        source_ids = {
            source.source_id
            for source in sources
            if not requested_any
            or _source_contains_any(
                source,
                knowledge_base_ids=knowledge_base_ids,
                document_ids=document_ids,
                attachment_refs=attachment_refs,
            )
        }
        return _KnowledgeResourceScope(
            goal_available=bool(source_ids) and (not requested_any or authorized_any),
            source_ids=source_ids,
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            attachment_refs=attachment_refs,
            limited=limited,
        )

    def _business_scope(
        self,
        resolved: ResolvedUnderstanding,
        role_policy: RolePolicy,
        *,
        registry: AgentRunRegistry,
    ) -> "_BusinessScope":
        binding = resolved.source_binding
        if (
            binding is None
            or binding.status != "enabled"
            or registry.enabled_source(binding.binding_id) is None
            or not role_policy.row_policy_refs
            or not role_policy.field_policy_refs
        ):
            return _BusinessScope(goal_available=False)
        if not resolved.entity_refs:
            return _BusinessScope(
                goal_available=True,
                source_ids={binding.binding_id},
            )
        entity_ids = {
            entity.entity_id
            for entity in resolved.entity_refs
            if registry.entity_is_bound_to_source(entity.entity_id, binding.binding_id)
        }
        return _BusinessScope(
            goal_available=bool(entity_ids),
            source_ids={binding.binding_id} if entity_ids else set(),
            entity_ids=entity_ids,
            limited=len(entity_ids) != len(resolved.entity_refs),
        )


class _KnowledgeResourceScope:
    def __init__(
        self,
        *,
        goal_available: bool,
        source_ids: set[str],
        knowledge_base_ids: tuple[str, ...],
        document_ids: tuple[str, ...],
        attachment_refs: tuple[str, ...],
        limited: bool,
    ) -> None:
        self.goal_available = goal_available
        self.source_ids = source_ids
        self.knowledge_base_ids = knowledge_base_ids
        self.document_ids = document_ids
        self.attachment_refs = attachment_refs
        self.limited = limited


class _BusinessScope:
    def __init__(
        self,
        *,
        goal_available: bool,
        source_ids: set[str] | None = None,
        entity_ids: set[str] | None = None,
        limited: bool = False,
    ) -> None:
        self.goal_available = goal_available
        self.source_ids = source_ids or set()
        self.entity_ids = entity_ids or set()
        self.limited = limited


def _source_contains_any(
    source: SourceRegistration,
    *,
    knowledge_base_ids: tuple[str, ...],
    document_ids: tuple[str, ...],
    attachment_refs: tuple[str, ...],
) -> bool:
    return bool(
        set(knowledge_base_ids) & source.knowledge_base_ids
        or set(document_ids) & source.document_ids
        or set(attachment_refs) & source.attachment_refs
    )


def _workspace(goal_types: tuple[str, ...]) -> str:
    has_knowledge = any(item.startswith("knowledge.") for item in goal_types)
    has_business = any(
        item.startswith("business.") or item.startswith("delivery.") for item in goal_types
    )
    if has_knowledge and has_business:
        return "hybrid"
    if has_business:
        return "business"
    if has_knowledge:
        return "knowledge"
    return "conversation"
