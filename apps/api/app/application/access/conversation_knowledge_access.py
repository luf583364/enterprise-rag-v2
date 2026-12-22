"""Authorize stored knowledge excerpts against current source and document access."""

from collections.abc import Callable, Iterable
from dataclasses import replace
from sqlalchemy.exc import SQLAlchemyError

from app.application.access.knowledge_base_access_guard import (
    ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
)
from app.domain.context.session_store import StoredConversationMessage
from app.domain.identity.models import IdentityPrincipal, UserStatus
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.query_routing.scope_registry_provider import ScopeRegistryVersionUnavailable
from app.schemas.chat import ChatTurn


class ConversationKnowledgeAccess:
    def __init__(
        self,
        resolve_readable_documents: Callable[[set[str]], set[str]] | None,
    ) -> None:
        self._resolve_readable_documents = resolve_readable_documents

    def project(
        self, messages: Iterable[StoredConversationMessage]
    ) -> tuple[tuple[StoredConversationMessage, ...], int]:
        messages = tuple(messages)
        requirements = tuple(_knowledge_documents(message) for message in messages)
        requested = {doc for docs in requirements for doc in docs if doc is not None}
        readable = (
            self._resolve_readable_documents(requested)
            if requested and self._resolve_readable_documents is not None
            else set()
        )
        projected = tuple(
            replace(
                message, content="知识库来源当前不可访问。", citations=[], structured_result=None
            )
            if message.unbound_assistant_recall or not docs.issubset(readable)
            else message
            for message, docs in zip(messages, requirements, strict=True)
        )
        denied = sum(before is not after for before, after in zip(messages, projected, strict=True))
        return projected, denied

    def for_context(
        self, messages: Iterable[StoredConversationMessage]
    ) -> tuple[StoredConversationMessage, ...]:
        messages = tuple(messages)
        projected, _ = self.project(messages)
        return tuple(
            before for before, after in zip(messages, projected, strict=True) if before is after
        )

    def permits_documents(self, document_ids: set[str]) -> bool:
        return not document_ids or (
            self._resolve_readable_documents is not None
            and document_ids.issubset(self._resolve_readable_documents(document_ids))
        )


def _knowledge_documents(message: StoredConversationMessage) -> set[str | None]:
    return {
        item.get("file_id") if isinstance(item.get("file_id"), str) else None
        for item in _knowledge_citations(message)
    }


def conversation_history_turn(message: StoredConversationMessage) -> ChatTurn:
    turn = ChatTurn(role=message.role, content=message.content)
    turn._knowledge_citations = _knowledge_citations(message)
    return turn


def _knowledge_citations(message: StoredConversationMessage) -> tuple[dict, ...]:
    if message.role != "assistant":
        return ()
    view = (message.structured_result or {}).get("answer_view_model") or {}
    citations = [*(message.citations or []), *(view.get("citations") or [])]
    # Legacy citations without source_type use the wire contract's chunk default.
    return tuple(
        item
        for item in citations
        if isinstance(item, dict) and item.get("source_type", "chunk") in {"chunk", "table_fact"}
    )


def current_conversation_knowledge_access(
    principal: IdentityPrincipal | None,
    *,
    identities,
    registry_provider,
    documents,
) -> ConversationKnowledgeAccess:
    if (
        principal is None
        or principal.credential_kind != "auth_session"
        or not principal.session_id
        or registry_provider is None
        or documents is None
    ):
        return ConversationKnowledgeAccess(None)

    reader = ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
        registry_provider=registry_provider, identity_reader=identities.store
    )

    def resolve(document_ids: set[str]) -> set[str]:
        try:
            actor = identities.authorization.resolve(principal)
            if actor.user_status is not UserStatus.ACTIVE or not actor.has_capability(
                "knowledge.query.execute"
            ):
                return set()
            current = reader.inspect_current_authorization(
                grant_id="conversation-history",
                actor_id=actor.actor_id,
                role=principal.role.value,
                workspace="knowledge",
                authorization_revision=actor.authorization_revision,
                auth_session_id=principal.session_id,
                identity_version="identity.v1",
            )
            if not current.grant_active:
                return set()
            owners = documents.resolve_document_owners(document_ids)
            live = documents.readable_document_locations(set(owners))
        except (KnowledgeBaseReleaseError, ScopeRegistryVersionUnavailable, SQLAlchemyError):
            return set()
        return {
            doc
            for doc, kb in owners.items()
            if (kb, doc) in live
            and any(
                binding.kb_id == kb and (not binding.document_ids or doc in binding.document_ids)
                for binding in current.source_knowledge_base_bindings
            )
        }

    return ConversationKnowledgeAccess(resolve)
