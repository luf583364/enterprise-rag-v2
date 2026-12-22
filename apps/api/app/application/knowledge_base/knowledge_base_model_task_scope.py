"""Trusted, audited model scope for one candidate knowledge-base document."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import uuid4

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.knowledge_base.releases import (
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)
from app.domain.identity.models import StoredSession, UserStatus
from app.domain.ingestion.parsers.advanced import OcrEngine
from app.domain.network_policy.contracts import (
    EgressDecisionV1,
    MAX_EGRESS_WIRE_BYTES,
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.policy import contains_obvious_credentials
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)


@dataclass(frozen=True)
class KnowledgeBaseDocumentSourceBindingV1:
    kind: Literal["document"]
    source_id: str
    version: str
    content_hash: str


@dataclass(frozen=True)
class KnowledgeBaseDocumentModelTaskV1:
    kb_id: str
    content_version_id: str
    content_manifest_hash: str
    document_id: str
    revision_id: str
    source: KnowledgeBaseDocumentSourceBindingV1
    authorization: KnowledgeBaseWorkflowAuthorizationBinding
    expected_state: KnowledgeBaseWorkflowExpectedState


class KnowledgeBaseDocumentModelScopeFactory(Protocol):
    def __call__(self, task: KnowledgeBaseDocumentModelTaskV1) -> AbstractContextManager[None]: ...


CurrentDocumentTask = Callable[
    [KnowledgeBaseDocumentModelTaskV1], KnowledgeBaseDocumentModelTaskV1 | None
]
CandidateEmbeddingProviderFactory = Callable[
    [KnowledgeBaseDocumentModelTaskV1, Callable[[str], None]], EmbeddingProvider
]
CandidateOcrProviderFactory = Callable[
    [KnowledgeBaseDocumentModelTaskV1, Callable[[object], None]], OcrEngine
]


class KnowledgeBaseCandidateDocumentModelScopeFactory:
    """Authorize each candidate-document embedding send without a chat session."""

    def __init__(
        self,
        *,
        store: SQLiteNetworkPolicyStore,
        scope: NetworkPolicyScope,
        embedding_binding: PurposeDestinationBindingV1,
        current_actor: Callable[[str], AuthorizationContext],
        current_auth_session: Callable[[str], StoredSession | None],
        current_document_task: CurrentDocumentTask,
        provider_factory: CandidateEmbeddingProviderFactory,
        ocr_binding: PurposeDestinationBindingV1 | None = None,
        ocr_provider_factory: CandidateOcrProviderFactory | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        call_id_factory: Callable[[], str] = lambda: uuid4().hex,
    ) -> None:
        self._store = store
        self._scope = scope
        self._binding = embedding_binding
        self._ocr_binding = ocr_binding
        self._current_actor = current_actor
        self._current_auth_session = current_auth_session
        self._current_document_task = current_document_task
        self._provider_factory = provider_factory
        self._ocr_provider_factory = ocr_provider_factory
        self._clock = clock
        self._call_id_factory = call_id_factory

    @contextmanager
    def __call__(self, task: KnowledgeBaseDocumentModelTaskV1) -> Iterator[None]:
        provider = self._provider_factory(
            task,
            lambda prompt: self._authorize(task, prompt),
        )
        ocr_provider = None

        def resolve(purpose: str, evidence: object) -> EmbeddingProvider | OcrEngine:
            nonlocal ocr_provider
            if evidence is not None:
                raise EgressPolicyDenied("purpose_model_unavailable")
            if purpose == "embedding":
                return provider
            if (
                purpose == "ocr"
                and self._ocr_binding is not None
                and self._ocr_provider_factory is not None
            ):
                if ocr_provider is None:
                    ocr_provider = self._ocr_provider_factory(
                        task, lambda image: self._authorize_ocr(task, image)
                    )
                return ocr_provider
            raise EgressPolicyDenied("purpose_model_unavailable")

        with published_model_scope(resolve):
            yield

    def authorize_profile(
        self,
        task: KnowledgeBaseDocumentModelTaskV1,
        prompt: str,
        binding: PurposeDestinationBindingV1,
    ) -> None:
        self._authorize(task, prompt, purpose="document_topics", binding=binding)

    def profile_tasks_with_grant(
        self,
        tasks: tuple[KnowledgeBaseDocumentModelTaskV1, ...],
        binding: PurposeDestinationBindingV1,
    ) -> tuple[KnowledgeBaseDocumentModelTaskV1, ...]:
        allowed = []
        for task in tasks:
            try:
                self.authorize_profile(task, "", binding)
            except EgressPolicyDenied as exc:
                if exc.code != "egress_source_denied":
                    raise
            else:
                allowed.append(task)
        return tuple(allowed)

    def review_topic_send(
        self,
        task: KnowledgeBaseDocumentModelTaskV1,
        prompt: str,
        binding: PurposeDestinationBindingV1,
        confirmation_id: str | None,
    ) -> tuple[str, Callable[[str], None] | None]:
        if binding.network_mode != "connected" or binding.purpose != "document_topics":
            raise EgressPolicyDenied("purpose_model_unavailable")
        proof = canonical_sha256(
            [
                "candidate_document_topics",
                task.authorization.model_dump(),
                task.expected_state.model_dump(),
                task.kb_id,
                task.content_version_id,
                task.content_manifest_hash,
                task.document_id,
                task.revision_id,
                task.source.content_hash,
                binding.model_dump(),
                hashlib.sha256(prompt.encode()).hexdigest(),
            ]
        )
        reason = self._reason_for_purpose(
            task,
            prompt,
            self._clock(),
            binding=binding,
            purpose="document_topics",
            admin_topic_review=True,
        )
        if reason:
            raise EgressPolicyDenied(reason)
        event = self._store.topic_confirmation(
            self._scope,
            actor_id=task.authorization.actor_id,
            proof=proof,
            document_id=task.document_id,
            destination_id=binding.destination_id,
            confirmation_id=confirmation_id,
        )
        if confirmation_id is None:
            return event, None

        def authorize(actual_prompt: str) -> None:
            if actual_prompt != prompt:
                raise EgressPolicyDenied("egress_source_denied")
            self._authorize(
                task,
                actual_prompt,
                purpose="document_topics",
                binding=binding,
                topic_confirmation_id=confirmation_id,
            )

        return event, authorize

    def _authorize(
        self,
        task: KnowledgeBaseDocumentModelTaskV1,
        prompt: str,
        *,
        purpose: Literal["embedding", "document_topics"] = "embedding",
        binding: PurposeDestinationBindingV1 | None = None,
        topic_confirmation_id: str | None = None,
    ) -> None:
        call_id = self._call_id_factory()
        prefix = "kb-candidate" if purpose == "embedding" else "kb-candidate-profile"
        request_id = topic_confirmation_id or _audit_id(
            prefix, task.content_version_id, task.document_id
        )
        trace_id = _audit_id("kb-document", task.kb_id, task.content_manifest_hash)
        try:
            policy_revision = self._store.get_state(self._scope)["revision"]
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None

        now = self._clock()
        reason = self._reason_for_purpose(
            task,
            prompt,
            now,
            binding=binding or self._binding,
            purpose=purpose,
            admin_topic_review=topic_confirmation_id is not None,
        )
        decision = EgressDecisionV1(
            outcome="deny" if reason else "allow",
            reason_code=reason or "egress_allowed",
            policy_revision=policy_revision,
            checked_at=now,
            call_id=call_id,
        )
        try:
            decision = self._store.record_decision(
                self._scope,
                decision,
                actor_id=task.authorization.actor_id,
                request_id=request_id,
                trace_id=trace_id,
            )
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None
        if decision.outcome != "allow":
            raise EgressPolicyDenied(decision.reason_code)

    def _authorize_ocr(self, task: KnowledgeBaseDocumentModelTaskV1, image: object) -> None:
        call_id = self._call_id_factory()
        request_id = _audit_id("kb-candidate-ocr", task.content_version_id, task.document_id)
        trace_id = _audit_id("kb-document", task.kb_id, task.content_manifest_hash)
        try:
            policy_revision = self._store.get_state(self._scope)["revision"]
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None

        now = self._clock()
        reason = self._reason_for_purpose(
            task,
            "",
            now,
            binding=self._ocr_binding,
            purpose="ocr",
        )
        media_source = getattr(image, "source", None)
        if reason is None:
            if (
                media_source is None
                or getattr(media_source, "kind", None) != "document"
                or getattr(media_source, "source_id", None) != task.source.source_id
                or getattr(media_source, "version", None) != task.source.version
                or getattr(media_source, "content_hash", None) != task.source.content_hash
            ):
                reason = "source_version_changed"
            elif (
                type(getattr(image, "wire_bytes", None)) is not int
                or not 0 < image.wire_bytes <= MAX_EGRESS_WIRE_BYTES
            ):
                reason = "egress_budget_exceeded"
        decision = EgressDecisionV1(
            outcome="deny" if reason else "allow",
            reason_code=reason or "egress_allowed",
            policy_revision=policy_revision,
            checked_at=now,
            call_id=call_id,
        )
        try:
            decision = self._store.record_decision(
                self._scope,
                decision,
                actor_id=task.authorization.actor_id,
                request_id=request_id,
                trace_id=trace_id,
            )
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None
        if decision.outcome != "allow":
            raise EgressPolicyDenied(decision.reason_code)

    def _reason_for_purpose(
        self,
        task: KnowledgeBaseDocumentModelTaskV1,
        prompt: str,
        now: datetime,
        *,
        binding: PurposeDestinationBindingV1 | None,
        purpose: Literal["embedding", "ocr", "document_topics"],
        admin_topic_review: bool = False,
    ) -> str | None:
        authorization = task.authorization
        source = task.source
        if (
            now.tzinfo is None
            or now.utcoffset() is None
            or authorization.action != "build_candidate_indexes"
            or authorization.kb_id != task.kb_id
            or authorization.credential_kind != "auth_session"
            or authorization.auth_session_id is None
        ):
            return "network_permission_denied"
        if (
            source.kind != "document"
            or source.source_id != task.document_id
            or source.version != task.revision_id
            or len(source.content_hash) != 64
            or any(character not in "0123456789abcdef" for character in source.content_hash)
        ):
            return "source_version_changed"
        if (
            binding is None
            or binding.purpose != purpose
            or (binding.network_mode != "connected" and purpose == "ocr")
        ):
            return "purpose_model_unavailable"
        external = binding.network_mode == "connected"
        if admin_topic_review and (not external or purpose != "document_topics"):
            return "purpose_model_unavailable"

        try:
            actor = self._current_actor(authorization.actor_id)
            auth_session = self._current_auth_session(authorization.auth_session_id)
        except Exception:
            return "network_permission_denied"
        if (
            actor.actor_id != authorization.actor_id
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability("knowledge.release.manage")
            or (admin_topic_review and not actor.has_capability("network.egress_grant.manage"))
            or (external and not actor.has_capability("network.external_model.use"))
            or auth_session is None
            or auth_session.session_id != authorization.auth_session_id
            or auth_session.user_id != authorization.actor_id
            or auth_session.revoked_at is not None
            or auth_session.created_at.tzinfo is None
            or auth_session.expires_at.tzinfo is None
            or auth_session.created_at > now
            or auth_session.expires_at <= now
        ):
            return "network_permission_denied"

        try:
            if self._current_document_task(task) != task:
                return "source_version_changed"
            require_grants = external and not admin_topic_review
            grants = self._document_grants(source.source_id) if require_grants else ()
        except Exception:
            return "network_policy_unavailable"
        if require_grants and not any(
            grant.source_kind == "document"
            and grant.source_id == source.source_id
            and grant.source_version == source.version
            and grant.content_hash == source.content_hash
            and grant.destination_id == binding.destination_id
            and grant.destination_revision == binding.destination_revision
            and grant.purpose == purpose
            and grant.status == "ACTIVE"
            and grant.approved_at <= now
            and grant.revoked_at is None
            and (grant.expires_at is None or grant.expires_at > now)
            for grant in grants
        ):
            return "egress_source_denied"
        if len(prompt.encode("utf-8")) > MAX_EGRESS_WIRE_BYTES:
            return "egress_budget_exceeded"
        if contains_obvious_credentials(prompt):
            return "sensitive_input_detected"
        return None

    def _document_grants(self, source_id: str) -> tuple[ScopedEgressGrantV1, ...]:
        grants: list[ScopedEgressGrantV1] = []
        cursor = None
        while True:
            page = self._store.list_grants(
                self._scope,
                source_kind="document",
                source_id=source_id,
                limit=100,
                cursor=cursor,
            )
            grants.extend(page["items"])
            if len(grants) > 1000:
                raise EgressPolicyDenied("egress_source_denied")
            cursor = page["next_cursor"]
            if cursor is None:
                return tuple(grants)


def _audit_id(prefix: str, *parts: str) -> str:
    material = "\x1f".join(parts).encode()
    return f"{prefix}-{hashlib.sha256(material).hexdigest()}"


__all__ = [
    "CandidateEmbeddingProviderFactory",
    "CandidateOcrProviderFactory",
    "CurrentDocumentTask",
    "KnowledgeBaseCandidateDocumentModelScopeFactory",
    "KnowledgeBaseDocumentModelScopeFactory",
    "KnowledgeBaseDocumentModelTaskV1",
    "KnowledgeBaseDocumentSourceBindingV1",
]
