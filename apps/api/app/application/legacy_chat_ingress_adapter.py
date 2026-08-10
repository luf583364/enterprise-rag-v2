"""Compatibility adapter between frozen ChatRequest and QueryEnvelope ingress."""

from __future__ import annotations

from app.domain.query_routing.query_envelope import QueryEnvelope
from app.schemas.chat import ChatRequest
from app.schemas.chat_ingress import (
    CHAT_INGRESS_CONTRACT_VERSION,
    ChatIngressRequest,
    DeliveryPreferenceInput,
    IngressHistoryTurn,
    RequestedResourcesInput,
)


class LegacyChatAdapterUnsupported(ValueError):
    pass


class LegacyChatIngressAdapter:
    """Preserve the old route while keeping trusted fields in QueryEnvelope."""

    def to_ingress(self, request: ChatRequest) -> ChatIngressRequest:
        requested_ids = tuple(request.resource_ids)
        if not requested_ids and request.kb_id:
            requested_ids = (request.kb_id,)
        selection_mode = request.resource_scope_mode
        if selection_mode is None:
            selection_mode = "scoped" if requested_ids else "auto"
        return ChatIngressRequest(
            contract_version=CHAT_INGRESS_CONTRACT_VERSION,
            message=request.message,
            conversation_session_id=request.session_id,
            workspace_preference=request.workspace_mode,
            requested_resources=RequestedResourcesInput(
                selection_mode=selection_mode,
                knowledge_base_ids=requested_ids,
            ),
            delivery_preference=DeliveryPreferenceInput(
                mode="answer",
                stream=request.stream,
            ),
            client_correlation_id=request.client_correlation_id,
            clarification_resume=request.clarification_resume,
            history=[
                IngressHistoryTurn(role=turn.role, content=turn.content) for turn in request.history
            ],
        )

    def to_legacy(
        self,
        envelope: QueryEnvelope,
        *,
        compatibility_request: ChatRequest,
        allow_multi_resource: bool = False,
    ) -> ChatRequest:
        resources = envelope.requested_resources
        if resources.document_ids or resources.attachment_refs:
            raise LegacyChatAdapterUnsupported(
                "legacy chat cannot honor document or attachment resource requests"
            )
        if len(resources.knowledge_base_ids) > 1 and not allow_multi_resource:
            raise LegacyChatAdapterUnsupported(
                "legacy chat supports at most one requested knowledge base"
            )
        workspace = envelope.workspace_preference
        if workspace == "auto":
            workspace = compatibility_request.workspace_mode
        return compatibility_request.model_copy(
            update={
                "message": envelope.query_input.raw_query,
                "session_id": envelope.conversation_context.conversation_session_id,
                "kb_id": (
                    resources.knowledge_base_ids[0] if resources.knowledge_base_ids else None
                ),
                "resource_scope_mode": resources.selection_mode,
                "resource_ids": list(resources.knowledge_base_ids),
                "stream": envelope.delivery_preference.stream,
                "workspace_mode": workspace,
                "client_correlation_id": envelope.request_context.client_correlation_id,
            }
        )
