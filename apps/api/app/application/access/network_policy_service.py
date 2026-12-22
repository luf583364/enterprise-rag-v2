"""Bind disclosed recipients to owned sessions and recheck policy before each call."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Callable

from sqlalchemy.exc import SQLAlchemyError

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.model_access.model_access_runtime import (
    ModelAccessRuntime,
    PublishedModelSnapshot,
    PurposeModelUnavailable,
)
from app.domain.context.session_store import SessionType, StoredConversationSession
from app.domain.identity.models import StoredSession, UserStatus
from app.domain.network_policy.contracts import (
    AnswerModelOptionV1,
    AnswerMethodAvailabilityV1,
    EgressCallV1,
    EgressDecisionV1,
    NetworkAvailabilityV1,
    NetworkModelSummaryV1,
    NetworkPolicyFactsV1,
    NetworkPreferenceV1,
    ResolvedNetworkContextV1,
    SessionNetworkBindingV1,
    SourceAuthorizationV1,
    AttachmentModelPreauthorizationRuleV1,
    AttachmentModelPreauthorizationV1,
    AttachmentPreauthorizationRecipientV1,
)
from app.domain.network_policy.policy import authorize_egress, attachment_preauthorization
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationDenied
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.infrastructure.model_access_secrets import ModelAccessSecretUnavailable
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    NetworkPolicyStoreError,
    SQLiteNetworkPolicyStore,
)


class NetworkPolicyError(EgressPolicyDenied):
    def __init__(self, code: str, status: int = 403):
        self.code, self.status = code, status
        super().__init__(code)


class NetworkPolicyService:
    def __init__(
        self,
        store: SQLiteNetworkPolicyStore,
        models: ModelAccessRuntime,
        *,
        current_actor: Callable[[str], AuthorizationContext],
        current_auth_session: Callable[[str], StoredSession | None],
        source_authorizations: Callable[[EgressCallV1], tuple[SourceAuthorizationV1, ...]],
        original_purpose_authorized: Callable[[EgressCallV1, AuthorizationContext], bool],
        required_purposes: tuple[str, ...] = ("answer",),
        network_modes_enabled: Callable[[], bool] = lambda: False,
        model_access_enabled: Callable[[], bool] = lambda: False,
        web_search_enabled: Callable[[], bool] = lambda: False,
        conversation_model_selection_enabled: Callable[[], bool] = lambda: False,
        attachment_preauthorizations: Callable[
            [], tuple[AttachmentModelPreauthorizationRuleV1, ...]
        ] = lambda: (),
    ):
        self.store, self.models = store, models
        self.current_actor, self.current_auth_session = current_actor, current_auth_session
        self.source_authorizations = source_authorizations
        self.original_purpose_authorized = original_purpose_authorized
        self.required_purposes = required_purposes
        self.network_modes_enabled, self.model_access_enabled = (
            network_modes_enabled,
            model_access_enabled,
        )
        self.web_search_enabled = web_search_enabled
        self.conversation_model_selection_enabled = conversation_model_selection_enabled
        self.attachment_preauthorizations = attachment_preauthorizations

    def _attachment_policies(self, scope):
        return tuple(
            sorted(
                (
                    rule
                    for rule in self.attachment_preauthorizations()
                    if rule.workspace_id == scope.workspace_id
                    and rule.data_profile_version == scope.data_profile_version
                ),
                key=lambda rule: rule.model_dump_json(),
            )
        )

    def _attachment_policy_hint(self, scope, methods):
        rules = self._attachment_policies(scope)
        recipients = {}
        applicable = {}
        for method in methods:
            if method.answer_method != "cloud" or not method.available:
                continue
            for recipient in method.recipients:
                for rule in rules:
                    if (rule.destination_id, rule.destination_revision) != (
                        recipient.destination_id,
                        recipient.destination_revision,
                    ):
                        continue
                    purposes = set(rule.purposes).intersection(recipient.purposes)
                    if purposes:
                        key = (rule.destination_id, rule.destination_revision)
                        recipients.setdefault(key, set()).update(purposes)
                        applicable[rule.model_dump_json()] = rule
        if not recipients:
            return None
        return AttachmentModelPreauthorizationV1(
            policy_hash=hashlib.sha256(
                json.dumps(
                    [rule.model_dump(mode="json") for _, rule in sorted(applicable.items())],
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest(),
            recipients=tuple(
                AttachmentPreauthorizationRecipientV1(
                    destination_id=key[0],
                    destination_revision=key[1],
                    purposes=tuple(sorted(purposes)),
                )
                for key, purposes in sorted(recipients.items())
            ),
        )

    def _credential_ready(self, snapshot, connection, verified: set[str]) -> bool:
        # Scoped to one frozen publication evaluation. Never retain credential material.
        if connection.connection_id not in verified:
            if not self.models.secret(snapshot, connection):
                return False
            verified.add(connection.connection_id)
        return True

    def _answer_model_options(
        self,
        snapshot: PublishedModelSnapshot,
        method: str,
        actor: AuthorizationContext,
        verified: set[str] | None = None,
    ) -> tuple[AnswerModelOptionV1, ...]:
        if verified is None:
            verified = set()
        if not self.conversation_model_selection_enabled():
            return ()
        _, default_model, _ = snapshot.model_binding("answer", method)
        result = []
        for model in snapshot.release.models:
            if model.model_kind != "chat":
                continue
            try:
                connection, _, _ = snapshot.model_binding("answer", method, model.model_entry_id)
                destination = self.models.destination(connection)
                if method == "intranet" and destination.network_mode != "intranet":
                    continue
                if destination.network_mode == "connected" and not actor.has_capability(
                    "network.external_model.use"
                ):
                    continue
                if connection.adapter_id != "ollama" and not self._credential_ready(
                    snapshot, connection, verified
                ):
                    continue
            except (
                PurposeModelUnavailable,
                DestinationDenied,
                ModelAccessSecretUnavailable,
                ModelAccessStoreError,
            ):
                continue
            from app.domain.model_access.reasoning import reasoning_levels

            result.append(
                AnswerModelOptionV1(
                    reasoning_levels=reasoning_levels(connection.provider_key, model.model_id),
                    reasoning_effort=model.reasoning_effort,
                    model_entry_id=model.model_entry_id,
                    display_name=model.display_name,
                    model_id=model.model_id,
                    is_default=model.model_entry_id == default_model.model_entry_id,
                    provider_key=connection.provider_key,
                    provider_display_name=connection.display_name,
                    logo_asset_id=connection.logo_asset_id,
                )
            )
        return tuple(result)

    def _selected_answer_model(
        self, preference: NetworkPreferenceV1, method: AnswerMethodAvailabilityV1
    ) -> str | None:
        if not self.conversation_model_selection_enabled():
            if preference.answer_model_entry_id is not None:
                raise NetworkPolicyError("network_request_invalid", 422)
            return None
        selected = preference.answer_model_entry_id
        if selected is None:
            selected = next(
                (item.model_entry_id for item in method.answer_model_options if item.is_default),
                None,
            )
        if selected is None or not any(
            item.model_entry_id == selected for item in method.answer_model_options
        ):
            raise NetworkPolicyError("purpose_model_unavailable", 503)
        return selected

    def _scope(self, profile_version: str) -> NetworkPolicyScope:
        # The model store is keyed by the physical profile (e.g. smoke); source
        # permission and conversation bindings use the runtime version instead.
        return NetworkPolicyScope(self.models.scope.workspace_id, profile_version)

    def _identity(
        self,
        actor_id: str,
        auth_session_id: str,
        expected_revision: int | None = None,
    ) -> tuple[AuthorizationContext, StoredSession]:
        actor, auth = self.current_actor(actor_id), self.current_auth_session(auth_session_id)
        now = datetime.now(UTC)
        if (
            actor.actor_id != actor_id
            or actor.user_status is not UserStatus.ACTIVE
            or auth is None
            or auth.session_id != auth_session_id
            or auth.user_id != actor_id
            or auth.revoked_at is not None
            or auth.created_at.tzinfo is None
            or auth.expires_at.tzinfo is None
            or auth.created_at > now
            or auth.expires_at <= now
            or (expected_revision is not None and actor.authorization_revision != expected_revision)
        ):
            raise NetworkPolicyError("network_permission_denied")
        # resolve_actor may label a persisted actor; a freshly checked live
        # interactive session above supplies the credential provenance here.
        return replace(actor, credential_kind="auth_session"), auth

    def _method(
        self,
        snapshot: PublishedModelSnapshot | None,
        method: str,
        actor: AuthorizationContext,
        selected_model: str | None = None,
        *,
        verified: set[str] | None = None,
    ):
        if verified is None:
            verified = set()
        code = None
        recipients, summaries, answer_models = (), (), ()
        if not self.network_modes_enabled():
            code = "network_modes_unavailable"
        elif not self.model_access_enabled() or snapshot is None:
            code = "purpose_model_unavailable"
        elif method == "web_search" and not self.web_search_enabled():
            code = "web_search_unavailable"
        else:
            try:
                if method == "web_search" and not actor.has_capability("network.web_search.use"):
                    raise NetworkPolicyError("network_permission_denied")
                for purpose in self.required_purposes:
                    snapshot.model_binding(purpose, method, selected_model)
                recipients, _ = self.models.recipients(snapshot, method, selected_model)
                policies = {item.destination_id: item for item in self.models.destinations}
                if any(
                    policies[item.destination_id].network_mode == "connected"
                    and any(purpose != "web_search" for purpose in item.purposes)
                    for item in recipients
                ):
                    if not actor.has_capability("network.external_model.use"):
                        raise NetworkPolicyError("network_permission_denied")
                result = []
                for binding in snapshot.policy_bindings(method, selected_model):
                    if binding.purpose == "web_search":
                        connection = next(
                            item
                            for item in snapshot.release.connections
                            if item.connection_id == binding.connection_id
                        )
                        if connection.credential_configured and not self._credential_ready(
                            snapshot, connection, verified
                        ):
                            raise PurposeModelUnavailable()
                        continue
                    connection, model, _ = snapshot.model_binding(
                        binding.purpose, method, selected_model
                    )
                    if connection.adapter_id != "ollama" and not self._credential_ready(
                        snapshot, connection, verified
                    ):
                        raise PurposeModelUnavailable()
                    result.append(
                        NetworkModelSummaryV1(
                            purpose_id=binding.purpose,
                            display_name=model.display_name,
                            model_id=model.model_id,
                            model_kind=model.model_kind,
                        )
                    )
                summaries = tuple(result)
                answer_models = self._answer_model_options(snapshot, method, actor, verified)
            except NetworkPolicyError as exc:
                code = exc.code
            except (
                PurposeModelUnavailable,
                DestinationDenied,
                ModelAccessSecretUnavailable,
                ModelAccessStoreError,
            ):
                code = "purpose_model_unavailable"
        return AnswerMethodAvailabilityV1(
            answer_method=method,
            available=code is None,
            reason_code=code,
            recipients=recipients if code is None else (),
            model_summary=summaries if code is None else (),
            answer_model_options=answer_models if code is None else (),
        )

    def _availability(self, actor, auth_session_id, runtime, session_id=None):
        if actor.credential_kind != "auth_session":
            raise NetworkPolicyError("network_permission_denied")
        actor, _ = self._identity(actor.actor_id, auth_session_id, actor.authorization_revision)
        scope = self._scope(runtime.data_profile_version)
        state = self.store.get_state(scope)
        binding = (
            self.store.get_binding(scope, session_id, actor_id=actor.actor_id)
            if session_id
            else None
        )
        if (
            session_id
            and binding is None
            and self.store.has_binding(session_id, actor_id=actor.actor_id)
        ):
            raise NetworkPolicyError("network_context_changed", 409)
        try:
            snapshot = self.models.freeze() if self.model_access_enabled() else None
        except PurposeModelUnavailable:
            snapshot = None
        verified: set[str] = set()
        methods = tuple(
            self._method(
                snapshot,
                method,
                actor,
                binding.answer_model_entry_id
                if binding
                and binding.answer_method == method
                and self.conversation_model_selection_enabled()
                else None,
                verified=verified,
            )
            for method in ("intranet", "cloud", "web_search")
        )
        attachment_policy = self._attachment_policy_hint(scope, methods)
        if binding is not None and attachment_policy is not None:
            try:
                # A current publication cannot stand in for an owned session's disclosed recipient set.
                if (
                    snapshot is None
                    or binding.answer_method != "cloud"
                    or self.models.recipients(
                        snapshot, binding.answer_method, binding.answer_model_entry_id
                    )[1]
                    != binding.recipient_set_hash
                ):
                    attachment_policy = None
            except (PurposeModelUnavailable, DestinationDenied):
                attachment_policy = None
        availability = self._availability_payload(
            actor,
            auth_session_id,
            runtime,
            snapshot,
            state,
            methods,
            attachment_policy,
            binding.revision if binding else None,
        )
        return availability, snapshot, state, binding

    def _availability_payload(
        self,
        actor,
        auth_session_id,
        runtime,
        snapshot,
        state,
        methods,
        attachment_policy,
        binding_revision,
    ) -> NetworkAvailabilityV1:
        scope = self._scope(runtime.data_profile_version)
        material = [
            scope.workspace_id,
            runtime.model_dump(mode="json"),
            actor.actor_id,
            auth_session_id,
            actor.authorization_revision,
            state,
            self.store.has_cutover(scope.workspace_id),
            snapshot.release.release_id if snapshot else None,
            snapshot.activation_revision if snapshot else None,
            [method.model_dump(mode="json") for method in methods],
            attachment_policy.model_dump(mode="json") if attachment_policy else None,
        ]
        revision = hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        default = next(
            (
                name
                for name in ("cloud", "intranet")
                if any(item.answer_method == name and item.available for item in methods)
            ),
            None,
        )
        return NetworkAvailabilityV1(
            availability_revision=revision,
            default_answer_method=default,
            methods=methods,
            network_binding_revision=binding_revision,
            attachment_preauthorization=attachment_policy,
        )

    def availability(
        self,
        actor: AuthorizationContext,
        auth_session_id: str,
        runtime: RuntimeSnapshot,
        session_id: str | None = None,
    ) -> NetworkAvailabilityV1:
        return self._availability(actor, auth_session_id, runtime, session_id)[0]

    def create_session(
        self,
        preference: NetworkPreferenceV1,
        actor: AuthorizationContext,
        auth_session_id: str,
        runtime: RuntimeSnapshot,
        *,
        session_type: SessionType,
        title: str,
        request_id: str,
        trace_id: str,
        session_id: str | None = None,
    ) -> tuple[StoredConversationSession, SessionNetworkBindingV1]:
        availability, snapshot, state, _ = self._availability(actor, auth_session_id, runtime)
        if preference.expected_availability_revision != availability.availability_revision:
            raise NetworkPolicyError("network_availability_changed", 409)
        method = next(
            item for item in availability.methods if item.answer_method == preference.answer_method
        )
        if not method.available or snapshot is None:
            raise NetworkPolicyError(
                method.reason_code or "purpose_model_unavailable",
                403 if method.reason_code == "network_permission_denied" else 503,
            )
        selected_model = self._selected_answer_model(preference, method)
        _, recipient_hash = self.models.recipients(
            snapshot, preference.answer_method, selected_model
        )
        self._identity(actor.actor_id, auth_session_id, actor.authorization_revision)
        try:
            return self.store.create_bound_session(
                self._scope(runtime.data_profile_version),
                actor_id=actor.actor_id,
                session_type=session_type,
                title=title,
                answer_method=preference.answer_method,
                answer_model_entry_id=selected_model,
                recipient_set_hash=recipient_hash,
                request_id=request_id,
                trace_id=trace_id,
                session_id=session_id,
                expected_policy_revision=state["revision"],
                expected_model_activation_revision=snapshot.activation_revision,
                model_data_profile_id=self.models.scope.data_profile_id,
            )
        except NetworkPolicyStoreError as exc:
            raise NetworkPolicyError(exc.code, 409) from None

    def update_session_binding(
        self,
        preference: NetworkPreferenceV1,
        actor: AuthorizationContext,
        auth_session_id: str,
        runtime: RuntimeSnapshot,
        *,
        session_id: str,
        expected_binding_revision: int,
        request_id: str,
        trace_id: str,
    ) -> tuple[StoredConversationSession, SessionNetworkBindingV1, NetworkAvailabilityV1 | None]:
        availability, snapshot, state, previous = self._availability(
            actor, auth_session_id, runtime, session_id
        )
        if preference.expected_availability_revision != availability.availability_revision:
            raise NetworkPolicyError("network_availability_changed", 409)
        method = next(
            item for item in availability.methods if item.answer_method == preference.answer_method
        )
        if not method.available or snapshot is None:
            raise NetworkPolicyError(
                method.reason_code or "purpose_model_unavailable",
                403 if method.reason_code == "network_permission_denied" else 503,
            )
        selected_model = self._selected_answer_model(preference, method)
        _, recipient_hash = self.models.recipients(
            snapshot, preference.answer_method, selected_model
        )
        actor, _ = self._identity(actor.actor_id, auth_session_id, actor.authorization_revision)
        confirmed = None
        if previous is not None and previous.revision == expected_binding_revision:
            # A non-default selection changes the named recipients for that method only.
            # Reset the old method to its default and disclose the newly bound selection.
            methods = []
            for item in availability.methods:
                name = item.answer_method
                default = next(
                    (opt.model_entry_id for opt in item.answer_model_options if opt.is_default),
                    None,
                )
                old = previous.answer_model_entry_id if name == previous.answer_method else None
                new = selected_model if name == preference.answer_method else None
                if (old or default) != (new or default):
                    item = self._method(snapshot, name, actor, new)
                methods.append(item)
            hint = None
            if preference.answer_method == "cloud":
                hint = self._attachment_policy_hint(
                    self._scope(runtime.data_profile_version), methods
                )
            confirmed = self._availability_payload(
                actor,
                auth_session_id,
                runtime,
                snapshot,
                state,
                tuple(methods),
                hint,
                expected_binding_revision + 1,
            )
        try:
            record, binding = self.store.update_session_binding(
                self._scope(runtime.data_profile_version),
                session_id,
                actor_id=actor.actor_id,
                answer_method=preference.answer_method,
                answer_model_entry_id=selected_model,
                recipient_set_hash=recipient_hash,
                expected_binding_revision=expected_binding_revision,
                expected_policy_revision=state["revision"],
                expected_model_activation_revision=snapshot.activation_revision,
                model_data_profile_id=self.models.scope.data_profile_id,
                request_id=request_id,
                trace_id=trace_id,
            )
        except NetworkPolicyStoreError as exc:
            raise NetworkPolicyError(exc.code, 409) from None
        if (
            binding.revision != expected_binding_revision + 1
            or binding.answer_method != preference.answer_method
            or binding.answer_model_entry_id != selected_model
            or binding.recipient_set_hash != recipient_hash
        ):
            confirmed = None
        return record, binding, confirmed

    def resolve_context(
        self,
        actor: AuthorizationContext,
        auth_session_id: str,
        runtime: RuntimeSnapshot,
        *,
        session_id: str,
        request_id: str,
        trace_id: str,
        contract_version: str | None = None,
        answer_method: str | None = None,
        expected_binding_revision: int | None = None,
    ) -> ResolvedNetworkContextV1 | None:
        scope = self._scope(runtime.data_profile_version)
        binding = self.store.get_binding(scope, session_id, actor_id=actor.actor_id)
        ever_bound = self.store.has_binding(session_id, actor_id=actor.actor_id)
        explicit = any(
            value is not None
            for value in (contract_version, answer_method, expected_binding_revision)
        )
        if not self.network_modes_enabled() and (explicit or ever_bound):
            raise NetworkPolicyError("network_modes_unavailable", 503)
        if not explicit:
            if ever_bound or self.store.has_cutover(scope.workspace_id):
                raise NetworkPolicyError("network_context_required", 409)
            return None
        if any(
            value is None for value in (contract_version, answer_method, expected_binding_revision)
        ):
            raise NetworkPolicyError("network_context_required", 409)
        if (
            contract_version != "network-policy.v1"
            or answer_method not in {"intranet", "cloud", "web_search"}
            or type(expected_binding_revision) is not int
            or expected_binding_revision < 0
        ):
            raise NetworkPolicyError("network_request_invalid", 422)
        if binding is None:
            raise NetworkPolicyError(
                "network_context_changed" if ever_bound else "network_context_required", 409
            )
        if binding.answer_method != answer_method or binding.revision != expected_binding_revision:
            raise NetworkPolicyError("network_context_changed", 409)
        if actor.credential_kind != "auth_session":
            raise NetworkPolicyError("network_permission_denied")
        actor, _ = self._identity(actor.actor_id, auth_session_id, actor.authorization_revision)
        try:
            snapshot = self.models.freeze()
            selected_model = (
                binding.answer_model_entry_id
                if self.conversation_model_selection_enabled()
                else None
            )
            method = self._method(snapshot, answer_method, actor, selected_model)
            if not method.available:
                raise NetworkPolicyError(
                    method.reason_code or "purpose_model_unavailable",
                    403 if method.reason_code == "network_permission_denied" else 503,
                )
            selected_model = (
                binding.answer_model_entry_id
                if self.conversation_model_selection_enabled()
                else None
            )
            if selected_model is not None and not any(
                item.model_entry_id == selected_model for item in method.answer_model_options
            ):
                raise NetworkPolicyError("purpose_model_unavailable", 503)
            if (
                self.models.recipients(snapshot, answer_method, selected_model)[1]
                != binding.recipient_set_hash
            ):
                raise NetworkPolicyError("network_context_changed", 409)
        except (PurposeModelUnavailable, DestinationDenied):
            raise NetworkPolicyError("purpose_model_unavailable", 503) from None
        return ResolvedNetworkContextV1(
            schema_version="resolved-network-context.v1",
            request_id=request_id,
            trace_id=trace_id,
            actor_id=actor.actor_id,
            auth_session_id=auth_session_id,
            workspace_id=scope.workspace_id,
            conversation_session_id=session_id,
            network_binding_revision=binding.revision,
            answer_method=answer_method,
            answer_model_entry_id=selected_model,
            recipient_set_hash=binding.recipient_set_hash,
            release_id=runtime.release_id,
            data_profile_version=runtime.data_profile_version,
            source_binding_version=runtime.source_binding_version,
            model_access_release_id=snapshot.release.release_id,
            authorization_revision=actor.authorization_revision,
            network_policy_revision=self.store.get_state(scope)["revision"],
        )

    def _grants(self, scope, sources):
        grants = {}
        for kind, source_id in {
            (item.source.kind, item.source.source_id)
            for item in sources
            if item.source.kind in {"document", "attachment"}
        }:
            cursor = None
            while True:
                page = self.store.list_grants(
                    scope, source_kind=kind, source_id=source_id, limit=100, cursor=cursor
                )
                grants.update((grant.grant_id, grant) for grant in page["items"])
                if len(grants) > 1000:
                    raise NetworkPolicyError("egress_source_denied")
                cursor = page["next_cursor"]
                if cursor is None:
                    break
        return tuple(grants.values())

    def authorize_call(
        self,
        call: EgressCallV1,
        *,
        source_authorizations: Callable[[EgressCallV1], tuple[SourceAuthorizationV1, ...]]
        | None = None,
    ) -> EgressDecisionV1:
        context = call.context
        scope = self._scope(context.data_profile_version)
        revision = self.store.get_state(scope)["revision"]
        attachment_approvals = ()
        try:
            if not self.network_modes_enabled() or not self.model_access_enabled():
                raise NetworkPolicyError("network_modes_unavailable", 503)
            if context.answer_method == "web_search" and not self.web_search_enabled():
                raise NetworkPolicyError("web_search_unavailable", 503)
            if context.workspace_id != scope.workspace_id:
                raise NetworkPolicyError("network_context_changed", 409)
            actor, auth = self._identity(
                context.actor_id, context.auth_session_id, context.authorization_revision
            )
            if not self.original_purpose_authorized(call, actor):
                raise NetworkPolicyError("network_permission_denied")
            binding = self.store.get_binding(
                scope, context.conversation_session_id, actor_id=actor.actor_id
            )
            if binding is None or binding.revision != context.network_binding_revision:
                raise NetworkPolicyError("network_context_changed", 409)
            snapshot = self.models.load(context.model_access_release_id)
            if (
                self.models.recipients(
                    snapshot,
                    context.answer_method,
                    context.answer_model_entry_id,
                )[1]
                != context.recipient_set_hash
            ):
                raise NetworkPolicyError("network_context_changed", 409)
            sources = (source_authorizations or self.source_authorizations)(call)
            attachment_rules = self._attachment_policies(scope)
            attachment_approvals = tuple(
                sorted(
                    (
                        (item.source, rule)
                        for item in sources
                        if (
                            rule := attachment_preauthorization(
                                item, context, call.binding, attachment_rules
                            )
                        )
                        is not None
                    ),
                    key=lambda item: (item[0].source_id, item[0].version, item[0].content_hash),
                )
            )
            preauthorized_sources = {source for source, _ in attachment_approvals}
            facts = NetworkPolicyFactsV1(
                workspace_id=scope.workspace_id,
                data_profile_version=scope.data_profile_version,
                network_policy_revision=revision,
                session_binding=binding,
                purpose_bindings=snapshot.policy_bindings(
                    context.answer_method,
                    context.answer_model_entry_id,
                ),
                destinations=self.models.destinations,
                disabled_connection_ids=self.models.store.get_state(self.models.scope)[
                    "disabled_connection_ids"
                ],
                sources=sources,
                grants=self._grants(
                    scope,
                    tuple(
                        item
                        for item in sources
                        if item.source not in preauthorized_sources
                        and not (
                            item.source.kind == "attachment"
                            and item.parents
                            and all(parent in preauthorized_sources for parent in item.parents)
                        )
                    ),
                ),
                attachment_preauthorizations=attachment_rules,
                turn_admissions=self.store.get_source_turn_admissions(
                    scope,
                    context.conversation_session_id,
                    tuple(
                        item.source for item in sources if item.source.kind == "conversation_turn"
                    ),
                    actor_id=actor.actor_id,
                ),
                original_purpose_authorized=True,
                audit_available=True,
            )
            decision = authorize_egress(
                call, facts, actor=actor, auth_session=auth, now=datetime.now(UTC)
            )
        except (
            NetworkPolicyError,
            PurposeModelUnavailable,
            DestinationDenied,
            ModelAccessSecretUnavailable,
            ModelAccessStoreError,
            NetworkPolicyStoreError,
        ) as exc:
            decision = EgressDecisionV1(
                outcome="deny",
                reason_code=getattr(exc, "code", "egress_destination_denied"),
                policy_revision=revision,
                checked_at=datetime.now(UTC),
                call_id=call.call_id,
            )
        try:
            decision = self.store.record_decision(
                scope,
                decision,
                actor_id=context.actor_id,
                request_id=context.request_id,
                trace_id=context.trace_id,
                **(
                    {"attachment_approvals": attachment_approvals, "attachment_call": call}
                    if attachment_approvals
                    else {}
                ),
                **({"analytics_summary": call.analytics_summary} if call.analytics_summary else {}),
                **(
                    {"synthetic_planning": call.synthetic_planning, "synthetic_planning_call": call}
                    if call.synthetic_planning
                    else {}
                ),
                **({"business_planning_call": call} if call.business_planning else {}),
            )
        except (SQLAlchemyError, NetworkPolicyStoreError):
            raise NetworkPolicyError("required_audit_unavailable", 503) from None
        if decision.outcome == "deny":
            status = (
                503
                if decision.reason_code
                in {
                    "network_modes_unavailable",
                    "web_search_unavailable",
                    "purpose_model_unavailable",
                    "MODEL_CONNECTION_DISABLED",
                }
                else 409
                if decision.reason_code
                in {"network_context_changed", "source_version_changed", "revision_conflict"}
                else 403
            )
            raise NetworkPolicyError(decision.reason_code, status)
        return decision
