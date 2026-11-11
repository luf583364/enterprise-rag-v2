"""Compatibility adapter between frozen ChatRequest and QueryEnvelope ingress."""

from __future__ import annotations

from app.domain.query_routing.query_envelope import QueryEnvelope, has_historical_analysis_ref
from app.schemas.chat import ChatRequest
from app.schemas.chat_ingress import (
    CHAT_INGRESS_CONTRACT_VERSION,
    CHAT_INGRESS_V2_CONTRACT_VERSION,
    CHAT_INGRESS_V3_CONTRACT_VERSION,
    ChatIngressRequest,
    ChatIngressRequestV2,
    ChatIngressRequestV3,
    DeliveryPreferenceInput,
    IngressHistoryTurn,
    RequestedResourcesInput,
)


class LegacyChatAdapterUnsupported(ValueError):
    pass


class LegacyChatIngressAdapter:
    """Preserve the old route while keeping trusted fields in QueryEnvelope."""

    def to_ingress(
        self, request: ChatRequest
    ) -> ChatIngressRequest | ChatIngressRequestV2 | ChatIngressRequestV3:
        requested_ids = tuple(request.resource_ids)
        if not requested_ids and request.kb_id:
            requested_ids = (request.kb_id,)
        selection_mode = request.resource_scope_mode
        if request.attachment_refs and not requested_ids:
            # QueryEnvelope carries refs through its bounded resource field.
            # The chat boundary validates actor/session ownership; Query
            # Routing then uses their presence only to select temporary,
            # no-tools attachment analysis (never a KB scope grant).
            selection_mode = "scoped"
        elif selection_mode is None:
            selection_mode = "scoped" if requested_ids or request.attachment_refs else "auto"
        values = {
            "contract_version": CHAT_INGRESS_CONTRACT_VERSION,
            "message": request.message,
            "conversation_session_id": request.session_id,
            "workspace_preference": request.workspace_mode,
            "requested_resources": RequestedResourcesInput(
                selection_mode=selection_mode,
                knowledge_base_ids=requested_ids,
                attachment_refs=tuple(request.attachment_refs),
            ),
            "delivery_preference": DeliveryPreferenceInput(
                mode=request.delivery_preference,
                stream=request.stream,
            ),
            "client_correlation_id": request.client_correlation_id,
            "clarification_resume": request.clarification_resume,
            "history": [
                IngressHistoryTurn(role=turn.role, content=turn.content) for turn in request.history
            ],
        }
        if any(
            getattr(request, key) is not None
            for key in (
                "network_contract_version",
                "answer_method",
                "expected_network_binding_revision",
            )
        ):
            return ChatIngressRequestV3(
                **{**values, "contract_version": CHAT_INGRESS_V3_CONTRACT_VERSION},
                network_contract_version=request.network_contract_version,
                answer_method=request.answer_method,
                expected_network_binding_revision=request.expected_network_binding_revision,
                requested_analysis_output_ref=request.requested_analysis_output_ref,
            )
        if request.requested_analysis_output_ref is None:
            return ChatIngressRequest(**values)
        return ChatIngressRequestV2(
            **{**values, "contract_version": CHAT_INGRESS_V2_CONTRACT_VERSION},
            requested_analysis_output_ref=request.requested_analysis_output_ref,
        )

    def to_legacy(
        self,
        envelope: QueryEnvelope,
        *,
        compatibility_request: ChatRequest,
        allow_multi_resource: bool = False,
    ) -> ChatRequest:
        resources = envelope.requested_resources
        if resources.document_ids:
            raise LegacyChatAdapterUnsupported(
                "legacy chat cannot honor document resource requests"
            )
        if len(resources.knowledge_base_ids) > 1 and not allow_multi_resource:
            raise LegacyChatAdapterUnsupported(
                "legacy chat supports at most one requested knowledge base"
            )
        return compatibility_request.model_copy(
            update={
                "message": envelope.query_input.raw_query,
                "session_id": envelope.conversation_context.conversation_session_id,
                "kb_id": (
                    resources.knowledge_base_ids[0] if resources.knowledge_base_ids else None
                ),
                # Ordinary chat transport keeps the legacy fields parseable,
                # but collection/KB authority is server-derived from the
                # request ScopeGrant rather than copied from the client.
                "collection_name": None,
                "resource_scope_mode": resources.selection_mode,
                "resource_ids": list(resources.knowledge_base_ids),
                "attachment_refs": list(resources.attachment_refs),
                "stream": envelope.delivery_preference.stream,
                "delivery_preference": envelope.delivery_preference.mode,
                "requested_analysis_output_ref": (
                    envelope.requested_analysis_output_ref
                    if has_historical_analysis_ref(envelope)
                    else None
                ),
                "workspace_mode": envelope.workspace_preference,
                "client_correlation_id": envelope.request_context.client_correlation_id,
            }
        )
