"""Governed frozen-snapshot embedding for approved knowledge-base profiles."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol
from uuid import uuid4

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.knowledge_base_model_task_scope import (
    KnowledgeBaseDocumentSourceBindingV1,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    KnowledgeBaseProfileIndexBuilder,
    ProfileIndexArtifactPublisher,
    ProfileIndexVersionStore,
)
from app.domain.identity.models import StoredSession, UserStatus
from app.domain.knowledge_base.documents import (
    KnowledgeBaseContentVersion,
    is_live_document_revision_binding,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.errors import KnowledgeBaseOperationsError
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
    ProfileIndexFirstReleaseSource,
    ProfileIndexUpdatePrecondition,
)
from app.domain.model_access.embedding_snapshots import ModelAccessEmbeddingSnapshotBindingV1
from app.domain.network_policy.contracts import (
    EgressDecisionV1,
    MAX_EGRESS_WIRE_BYTES,
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.policy import contains_obvious_credentials
from app.infrastructure.embedding.base import EmbeddingProvider
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)


class FrozenProfileEmbeddingSnapshotRuntime(Protocol):
    binding: ModelAccessEmbeddingSnapshotBindingV1
    policy_binding: PurposeDestinationBindingV1

    def provider(self, authorize: Callable[[str], None]) -> EmbeddingProvider: ...


class FrozenProfileEmbeddingSnapshotResolver(Protocol):
    def resolve(
        self,
        snapshot_id: str,
        network_mode: str,
    ) -> FrozenProfileEmbeddingSnapshotRuntime: ...


class ProfileKnowledgeBaseRegistry(Protocol):
    def get(self, kb_id: str) -> KnowledgeBase | None: ...


class ProfileIndexSourceStore(ProfileIndexVersionStore, Protocol):
    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None: ...

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None: ...

    def get_document(self, kb_id: str, document_id: str) -> object | None: ...

    def get_revision(self, kb_id: str, revision_id: str) -> object | None: ...


@dataclass(frozen=True, slots=True)
class ProfileIndexKnowledgeBaseTaskV1:
    kb_id: str
    profile_version_id: str
    profile_hash: str
    active_release_id: str | None
    active_manifest_hash: str | None
    row_version: int
    content_version_id: str
    content_manifest_hash: str
    sources: tuple[KnowledgeBaseDocumentSourceBindingV1, ...]


@dataclass(frozen=True, slots=True)
class FrozenProfileIndexBuildRuntime:
    builder: KnowledgeBaseProfileIndexBuilder
    embedding_fingerprint: str
    revalidate: Callable[[], None]


class _ExactProfileEmbeddingProvider:
    def __init__(
        self,
        *,
        provider: EmbeddingProvider,
        expected_texts: tuple[str, ...],
        fingerprint: str,
    ) -> None:
        self._provider = provider
        self._expected_texts = expected_texts
        self.fingerprint = fingerprint

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if tuple(texts) != self._expected_texts:
            raise EgressPolicyDenied("source_version_changed")
        return self._provider.embed_documents(texts)

    def embed_query(self, _text: str) -> list[float]:
        raise EgressPolicyDenied("purpose_model_unavailable")


class _ProfileIndexEgressGuard:
    def __init__(
        self,
        *,
        store: SQLiteNetworkPolicyStore,
        scope: NetworkPolicyScope,
        registry: ProfileKnowledgeBaseRegistry,
        versions: ProfileIndexSourceStore,
        snapshot_resolver: FrozenProfileEmbeddingSnapshotResolver,
        snapshot: FrozenProfileEmbeddingSnapshotRuntime,
        tasks: tuple[ProfileIndexKnowledgeBaseTaskV1, ...],
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        current_actor: Callable[[str], AuthorizationContext],
        current_auth_session: Callable[[str], StoredSession | None],
        clock: Callable[[], datetime],
        call_id_factory: Callable[[], str],
    ) -> None:
        self._store = store
        self._scope = scope
        self._registry = registry
        self._versions = versions
        self._snapshots = snapshot_resolver
        self._snapshot = snapshot
        self._tasks = tasks
        self._authorization = authorization
        self._current_actor = current_actor
        self._current_auth_session = current_auth_session
        self._clock = clock
        self._call_id_factory = call_id_factory

    def authorize(self, prompt: str) -> None:
        now = self._clock()
        reason = self._reason(now, prompt=prompt)
        try:
            policy_revision = self._store.get_state(self._scope)["revision"]
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None
        material = "\x1f".join(
            f"{item.kb_id}:{item.profile_version_id}:{item.profile_hash}" for item in self._tasks
        )
        digest = hashlib.sha256(material.encode()).hexdigest()
        decision = EgressDecisionV1(
            outcome="deny" if reason else "allow",
            reason_code=reason or "egress_allowed",
            policy_revision=policy_revision,
            checked_at=now,
            call_id=self._call_id_factory(),
        )
        try:
            decision = self._store.record_decision(
                self._scope,
                decision,
                actor_id=self._authorization.actor_id,
                request_id=f"kb-profile-index-{digest}",
                trace_id=f"kb-profile-index-{digest}",
            )
        except Exception:
            raise EgressPolicyDenied("required_audit_unavailable") from None
        if decision.outcome != "allow":
            raise EgressPolicyDenied(decision.reason_code)

    def revalidate(self) -> None:
        reason = self._reason(self._clock(), prompt=None)
        if reason is not None:
            raise EgressPolicyDenied(reason)

    def _reason(self, now: datetime, *, prompt: str | None) -> str | None:
        authorization = self._authorization
        binding = self._snapshot.binding
        policy_binding = self._snapshot.policy_binding
        if (
            now.tzinfo is None
            or now.utcoffset() is None
            or authorization.action != "build_profile_index"
            or authorization.credential_kind != "auth_session"
            or authorization.auth_session_id is None
            or policy_binding.purpose != "embedding"
            or policy_binding.model_access_release_id != binding.model_access_snapshot_id
            or policy_binding.network_mode != binding.network_mode
        ):
            return "network_permission_denied"
        try:
            current_snapshot = self._snapshots.resolve(
                binding.model_access_snapshot_id,
                binding.network_mode,
            )
            actor = self._current_actor(authorization.actor_id)
            auth_session = self._current_auth_session(authorization.auth_session_id)
        except Exception:
            return "network_permission_denied"
        if current_snapshot.binding != binding:
            return "destination_revision_changed"
        if (
            actor.actor_id != authorization.actor_id
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability("knowledge.release.manage")
            or (
                binding.network_mode == "connected"
                and not actor.has_capability("network.external_model.use")
            )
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
        for task in self._tasks:
            if not self._task_is_current(task):
                return "source_version_changed"
            if binding.network_mode == "connected" and not self._all_sources_granted(
                task.sources,
                policy_binding,
                now,
            ):
                return "egress_source_denied"
        if prompt is not None:
            if len(prompt.encode("utf-8")) > MAX_EGRESS_WIRE_BYTES:
                return "egress_budget_exceeded"
            if contains_obvious_credentials(prompt):
                return "sensitive_input_detected"
        return None

    def _task_is_current(self, task: ProfileIndexKnowledgeBaseTaskV1) -> bool:
        kb = self._registry.get(task.kb_id)
        if (
            not isinstance(kb, KnowledgeBase)
            or kb.kb_id != task.kb_id
            or kb.emergency_disabled
            or kb.active_release_id != task.active_release_id
            or kb.row_version != task.row_version
        ):
            return False
        if task.active_release_id is not None:
            release = self._versions.get_release(task.kb_id, task.active_release_id)
            if (
                not isinstance(release, KnowledgeBaseRelease)
                or release.status != "ready"
                or release.manifest_hash != task.active_manifest_hash
                or release.content_version_id != task.content_version_id
            ):
                return False
        profile = self._versions.get_profile_version(task.kb_id, task.profile_version_id)
        content = self._versions.get_content_version(task.kb_id, task.content_version_id)
        if (
            not isinstance(profile, KnowledgeBaseProfileVersion)
            or profile.profile_hash != task.profile_hash
            or not isinstance(content, KnowledgeBaseContentVersion)
            or content.status != "ready"
            or content.manifest_hash != task.content_manifest_hash
        ):
            return False
        sources = _document_sources(self._versions, task.kb_id, content)
        return sources == task.sources

    def _all_sources_granted(
        self,
        sources: tuple[KnowledgeBaseDocumentSourceBindingV1, ...],
        binding: PurposeDestinationBindingV1,
        now: datetime,
    ) -> bool:
        for source in sources:
            grants = self._document_grants(source.source_id)
            if not any(
                grant.source_kind == "document"
                and grant.source_id == source.source_id
                and grant.source_version == source.version
                and grant.content_hash == source.content_hash
                and grant.destination_id == binding.destination_id
                and grant.destination_revision == binding.destination_revision
                and grant.purpose == "embedding"
                and grant.status == "ACTIVE"
                and grant.approved_at <= now
                and grant.revoked_at is None
                and (grant.expires_at is None or grant.expires_at > now)
                for grant in grants
            ):
                return False
        return bool(sources)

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


class FrozenSnapshotProfileIndexBuilderFactory:
    """Pin ProfileIndex construction to one immutable Embedding release."""

    def __init__(
        self,
        *,
        version_store: ProfileIndexSourceStore,
        registry: ProfileKnowledgeBaseRegistry,
        publisher: ProfileIndexArtifactPublisher,
        snapshot_resolver: FrozenProfileEmbeddingSnapshotResolver,
        network_policy_store: SQLiteNetworkPolicyStore,
        network_policy_scope: NetworkPolicyScope,
        current_actor: Callable[[str], AuthorizationContext],
        current_auth_session: Callable[[str], StoredSession | None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        call_id_factory: Callable[[], str] = lambda: uuid4().hex,
    ) -> None:
        self._versions = version_store
        self._registry = registry
        self._publisher = publisher
        self._snapshots = snapshot_resolver
        self._network_store = network_policy_store
        self._network_scope = network_policy_scope
        self._current_actor = current_actor
        self._current_auth_session = current_auth_session
        self._clock = clock
        self._call_id_factory = call_id_factory

    def create(
        self,
        *,
        model_access_snapshot_id: str,
        network_mode: Literal["intranet", "connected"],
        members: tuple[ProfileIndexMember, ...],
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
        first_release_source: ProfileIndexFirstReleaseSource | None = None,
        profile_update: ProfileIndexUpdatePrecondition | None = None,
    ) -> FrozenProfileIndexBuildRuntime:
        if profile_update is not None and (len(members) != 1 or first_release_source is not None):
            raise EgressPolicyDenied("source_version_changed")
        snapshot = self._snapshots.resolve(model_access_snapshot_id, network_mode)
        if first_release_source is not None and members != (
            ProfileIndexMember(
                kb_id=first_release_source.kb_id,
                profile_version_id=first_release_source.profile_version_id,
            ),
        ):
            raise EgressPolicyDenied("source_version_changed")
        profiles: list[KnowledgeBaseProfileVersion] = []
        tasks: list[ProfileIndexKnowledgeBaseTaskV1] = []
        for member in members:
            kb = self._registry.get(member.kb_id)
            profile = self._versions.get_profile_version(member.kb_id, member.profile_version_id)
            if (
                not isinstance(kb, KnowledgeBase)
                or kb.kb_id != member.kb_id
                or kb.emergency_disabled
                or not isinstance(profile, KnowledgeBaseProfileVersion)
                or profile.kb_id != member.kb_id
                or profile.profile_version_id != member.profile_version_id
            ):
                raise EgressPolicyDenied("source_version_changed")
            release = None
            if first_release_source is not None:
                if (
                    kb.active_release_id is not None
                    or kb.row_version != first_release_source.expected_row_version
                    or profile.profile_hash != first_release_source.profile_hash
                ):
                    raise EgressPolicyDenied("source_version_changed")
                content_version_id = first_release_source.content_version_id
            else:
                if kb.active_release_id is None:
                    raise EgressPolicyDenied("source_version_changed")
                release = self._versions.get_release(member.kb_id, kb.active_release_id)
                if (
                    not isinstance(release, KnowledgeBaseRelease)
                    or release.status != "ready"
                    or release.kb_id != kb.kb_id
                    or release.release_id != kb.active_release_id
                    or (
                        profile_update is None
                        and release.profile_version_id != member.profile_version_id
                    )
                ):
                    raise EgressPolicyDenied("source_version_changed")
                content_version_id = release.content_version_id
            content = self._versions.get_content_version(member.kb_id, content_version_id)
            if (
                not isinstance(content, KnowledgeBaseContentVersion)
                or content.status != "ready"
                or content.kb_id != member.kb_id
                or content.content_version_id != content_version_id
            ):
                raise EgressPolicyDenied("source_version_changed")
            if profile_update is not None and (
                kb.active_release_id != profile_update.expected_active_release_id
                or kb.row_version != profile_update.expected_row_version
                or content_version_id != profile_update.expected_content_version_id
                or content.manifest_hash != profile_update.expected_content_manifest_hash
            ):
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_WORKFLOW_CONFLICT")
            if (
                first_release_source is not None
                and content.manifest_hash != first_release_source.content_manifest_hash
            ):
                raise EgressPolicyDenied("source_version_changed")
            profiles.append(profile)
            tasks.append(
                ProfileIndexKnowledgeBaseTaskV1(
                    kb_id=member.kb_id,
                    profile_version_id=member.profile_version_id,
                    profile_hash=profile.profile_hash,
                    active_release_id=kb.active_release_id,
                    active_manifest_hash=release.manifest_hash if release is not None else None,
                    row_version=kb.row_version,
                    content_version_id=content.content_version_id,
                    content_manifest_hash=content.manifest_hash,
                    sources=_document_sources(self._versions, member.kb_id, content),
                )
            )
        from app.domain.knowledge_base.profile_routing import (
            build_profile_routing_document,
            canonical_profile_text,
        )

        expected_texts = tuple(
            canonical_profile_text(build_profile_routing_document(profile)) for profile in profiles
        )
        guard = _ProfileIndexEgressGuard(
            store=self._network_store,
            scope=self._network_scope,
            registry=self._registry,
            versions=self._versions,
            snapshot_resolver=self._snapshots,
            snapshot=snapshot,
            tasks=tuple(tasks),
            authorization=authorization,
            current_actor=self._current_actor,
            current_auth_session=self._current_auth_session,
            clock=self._clock,
            call_id_factory=self._call_id_factory,
        )
        provider = _ExactProfileEmbeddingProvider(
            provider=snapshot.provider(guard.authorize),
            expected_texts=expected_texts,
            fingerprint=snapshot.binding.embedding_fingerprint,
        )
        return FrozenProfileIndexBuildRuntime(
            builder=KnowledgeBaseProfileIndexBuilder(
                store=self._versions,
                publisher=self._publisher,
                embedding_provider=provider,
                now=self._clock,
            ),
            embedding_fingerprint=snapshot.binding.embedding_fingerprint,
            revalidate=guard.revalidate,
        )


def _document_sources(
    versions: ProfileIndexSourceStore,
    kb_id: str,
    content: KnowledgeBaseContentVersion,
) -> tuple[KnowledgeBaseDocumentSourceBindingV1, ...]:
    sources: list[KnowledgeBaseDocumentSourceBindingV1] = []
    for item in content.manifest:
        if not item.enabled:
            continue
        document = versions.get_document(kb_id, item.document_id)
        revision = versions.get_revision(kb_id, item.revision_id)
        if not is_live_document_revision_binding(
            kb_id=kb_id,
            item=item,
            document=document,
            revision=revision,
        ):
            raise EgressPolicyDenied("source_version_changed")
        sources.append(
            KnowledgeBaseDocumentSourceBindingV1(
                kind="document",
                source_id=item.document_id,
                version=item.revision_id,
                content_hash=item.content_hash,
            )
        )
    return tuple(sources)


__all__ = [
    "FrozenProfileIndexBuildRuntime",
    "FrozenSnapshotProfileIndexBuilderFactory",
    "ProfileIndexKnowledgeBaseTaskV1",
]
