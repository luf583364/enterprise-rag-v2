"""Build the immutable QueryEnvelope exclusively from trusted server context."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from app.domain.context.session_store import SessionNotFound
from app.domain.identity.models import IdentityPrincipal
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryEnvelopeV2,
    QueryEnvelopeV3,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
    SalesDataQueryV1,
    LogisticsDataQueryV1,
    StructuredDataQueryEnvelopeV1,
    PeriodDataQueryV1,
)
from app.schemas.chat_ingress import ChatIngressRequest, ChatIngressRequestV2, ChatIngressRequestV3

IDENTITY_CONTEXT_VERSION = "identity.v1"


class OwnedSessionRevisionSource(Protocol):
    def current_revision(self, session_id: str) -> int: ...


class QueryEnvelopeAuthenticationRequired(PermissionError):
    pass


class QueryEnvelopeSessionDenied(PermissionError):
    pass


class QueryEnvelopeNetworkContextRequired(ValueError):
    pass


class QueryEnvelopeService:
    """No HTTP/session/database implementation leaks across this boundary."""

    def __init__(
        self,
        *,
        locale: str = "zh-CN",
        timezone: str = "Asia/Shanghai",
        identity_version: str = IDENTITY_CONTEXT_VERSION,
    ) -> None:
        self._locale = locale
        self._timezone = timezone
        self._identity_version = identity_version

    def build_data_query(
        self,
        ingress: SalesDataQueryV1 | LogisticsDataQueryV1 | PeriodDataQueryV1,
        *,
        principal: IdentityPrincipal,
        authorization_context: AuthorizationContext,
        runtime_snapshot: RuntimeSnapshot,
        request_id: str,
        root_span_id: str,
        received_at: datetime,
    ) -> StructuredDataQueryEnvelopeV1:
        if principal.user_id != authorization_context.actor_id:
            raise QueryEnvelopeAuthenticationRequired("authorization actor mismatch")
        return StructuredDataQueryEnvelopeV1(
            request_context=RequestContext(
                request_id=request_id,
                trace_id=request_id,
                root_span_id=root_span_id,
                received_at=received_at,
            ),
            actor_context=ActorContext(
                actor_id=principal.user_id,
                role=principal.role.value,
                authorization_revision=authorization_context.authorization_revision,
                formal_role_keys=authorization_context.role_keys,
                department=principal.department,
                primary_department_id=principal.primary_department_id,
                auth_session_id=principal.session_id,
                identity_version=self._identity_version,
            ),
            query_input=QueryInput(
                raw_query=ingress.model_dump_json(),
                locale=self._locale,
                timezone=self._timezone,
            ),
            workspace_preference="business",
            requested_resources=RequestedResources(selection_mode="all_authorized"),
            delivery_preference=DeliveryPreference(mode="analysis", stream=False),
            runtime_snapshot=runtime_snapshot,
            replay_policy=ReplayPolicy(
                trace_detail_level="standard", restricted_snapshot_enabled=False
            ),
            data_query=ingress,
        )

    def build(
        self,
        ingress: ChatIngressRequest | ChatIngressRequestV2 | ChatIngressRequestV3,
        *,
        principal: IdentityPrincipal | None,
        authorization_context: AuthorizationContext | None = None,
        session_revisions: OwnedSessionRevisionSource | None,
        runtime_snapshot: RuntimeSnapshot,
        request_id: str,
        root_span_id: str,
        restricted_snapshot_enabled: bool,
        received_at: datetime | None = None,
        network_context: ResolvedNetworkContextV1 | None = None,
    ) -> QueryEnvelope:
        if (
            isinstance(ingress, ChatIngressRequestV2)
            and ingress.delivery_preference.mode != "report"
        ):
            raise ValueError("historical AnalysisOutput selection requires report delivery")
        if principal is None:
            raise QueryEnvelopeAuthenticationRequired(
                "QueryEnvelope requires a server-authenticated principal"
            )
        if session_revisions is None:
            raise QueryEnvelopeSessionDenied(
                "QueryEnvelope requires an actor-owned session revision source"
            )
        try:
            revision = session_revisions.current_revision(ingress.conversation_session_id)
        except SessionNotFound as exc:
            # Ownership mismatch and absence intentionally share one result.
            raise QueryEnvelopeSessionDenied(
                "conversation session is unavailable to this actor"
            ) from exc

        if isinstance(ingress, ChatIngressRequestV3) and (
            network_context is None
            or network_context.answer_method != ingress.answer_method
            or network_context.network_binding_revision != ingress.expected_network_binding_revision
        ):
            raise QueryEnvelopeNetworkContextRequired("network_context_required")

        envelope = QueryEnvelope(
            request_context=RequestContext(
                request_id=request_id,
                trace_id=request_id,
                root_span_id=root_span_id,
                received_at=received_at or datetime.now(UTC),
                client_correlation_id=ingress.client_correlation_id,
            ),
            actor_context=ActorContext(
                actor_id=principal.user_id,
                role=principal.role.value,
                authorization_revision=(
                    authorization_context.authorization_revision
                    if authorization_context is not None
                    else 0
                ),
                formal_role_keys=(
                    authorization_context.role_keys if authorization_context is not None else ()
                ),
                department=principal.department,
                primary_department_id=principal.primary_department_id,
                auth_session_id=principal.session_id,
                identity_version=self._identity_version,
            ),
            conversation_context=ConversationContext(
                conversation_session_id=ingress.conversation_session_id,
                message_store_revision=revision,
            ),
            query_input=QueryInput(
                raw_query=ingress.message,
                locale=self._locale,
                timezone=self._timezone,
            ),
            workspace_preference=ingress.workspace_preference,
            requested_resources=_ordinary_chat_requested_resources(
                ingress,
                network_context=network_context,
            ),
            delivery_preference=DeliveryPreference(
                mode=ingress.delivery_preference.mode,
                stream=ingress.delivery_preference.stream,
                export_formats=ingress.delivery_preference.export_formats,
            ),
            runtime_snapshot=runtime_snapshot,
            replay_policy=ReplayPolicy(
                trace_detail_level="standard",
                restricted_snapshot_enabled=restricted_snapshot_enabled,
            ),
        )
        if isinstance(ingress, ChatIngressRequestV3):
            assert network_context is not None
            return QueryEnvelopeV3(
                **envelope.model_dump(exclude={"schema_version"}),
                network_context=network_context,
                requested_analysis_output_ref=ingress.requested_analysis_output_ref,
            )
        if network_context is not None:
            raise ValueError("network context requires versioned ingress")
        if not isinstance(ingress, ChatIngressRequestV2):
            return envelope
        return QueryEnvelopeV2(
            **envelope.model_dump(exclude={"schema_version"}),
            requested_analysis_output_ref=ingress.requested_analysis_output_ref,
        )


def _ordinary_chat_requested_resources(
    ingress: ChatIngressRequest,
    *,
    network_context: ResolvedNetworkContextV1 | None = None,
) -> RequestedResources:
    """Discard client KB/document selectors at the production trust boundary.

    Temporary chat attachments remain explicit because their actor/session
    ownership was already established by the server attachment service. KB and
    document authority comes exclusively from the request-pinned ScopeGrant.
    """

    if network_context is not None and network_context.answer_method == "web_search":
        return RequestedResources()

    attachment_refs = ingress.requested_resources.attachment_refs
    selection_mode = "scoped" if attachment_refs else "all_authorized"
    return RequestedResources(
        selection_mode=selection_mode,
        knowledge_base_ids=(),
        document_ids=(),
        attachment_refs=attachment_refs,
    )
