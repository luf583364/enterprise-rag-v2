"""Resolve existing governed source identities; administer explicit egress grants."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from hashlib import sha256

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.domain.context.chat_attachment_catalog import AttachmentCatalogRepository
from app.domain.context.temporary_attachment_scope import (
    TemporaryAttachmentManifestBindingV1,
    owner_session_binding_hash,
)
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.documents import is_live_document_revision_binding
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.ports import KnowledgeBaseReleaseStore
from app.domain.network_policy.contracts import (
    ORIGINAL_ATTACHMENT_SOURCE_PREFIX,
    EgressCallV1,
    EgressGrantCreateV1,
    EgressGrantStatusWriteV1,
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
    SkillPackageSourceV1,
    original_attachment_source_id,
)
from app.domain.network_policy.grant_selection import (
    EgressRecipientChoicesV1,
    EgressSourceChoicePageV1,
    EgressSourceChoiceV1,
)
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)


class NetworkSourceService:
    def __init__(
        self,
        store: SQLiteNetworkPolicyStore,
        versions: KnowledgeBaseReleaseStore,
        attachments: TemporaryAttachmentScopeResolver,
        *,
        current_actor: Callable[[str], AuthorizationContext],
        readable_kb_ids: Callable[[AuthorizationContext], tuple[str, ...]],
        document_readable: Callable[[AuthorizationContext, str, str], bool],
        original_scope_contains: Callable[[EgressCallV1, SourceVersionRefV1, str | None], bool],
        current_destination_bindings: Callable[[], tuple[PurposeDestinationBindingV1, ...]],
        attachment_session_id: Callable[[str, str], str | None] | None = None,
        read_attachment_original: Callable[[str, str, str], tuple[ChatAttachmentRecord, bytes]]
        | None = None,
        attachment_catalog: AttachmentCatalogRepository | None = None,
        kb_display_name: Callable[[AuthorizationContext, str], str] | None = None,
        current_recipients: Callable[[], EgressRecipientChoicesV1] | None = None,
    ):
        self.store, self.versions, self.attachments = store, versions, attachments
        self.current_actor = current_actor
        self.readable_kb_ids, self.document_readable = readable_kb_ids, document_readable
        self.original_scope_contains = original_scope_contains
        self.current_destination_bindings = current_destination_bindings
        self.attachment_session_id = attachment_session_id
        self.read_attachment_original = read_attachment_original
        self.attachment_catalog = attachment_catalog
        self.kb_display_name = kb_display_name
        self.current_recipients = current_recipients

    def _actor(self, actor_id: str, *, manage: bool = False) -> AuthorizationContext:
        actor = self.current_actor(actor_id)
        if (
            actor.actor_id != actor_id
            or actor.user_status is not UserStatus.ACTIVE
            or (manage and not actor.has_capability("network.egress_grant.manage"))
        ):
            raise NetworkPolicyError("network_permission_denied")
        return actor

    def _document(
        self, actor: AuthorizationContext, document_id: str, kb_id: str | None = None
    ) -> tuple[SourceVersionRefV1, str] | None:
        # The opaque document ID is not a KB selector. Only current readable
        # manifests may locate it; ambiguous logical identities fail closed.
        matches = [
            (source, candidate)
            for source, candidate, _name in self._document_items(actor, kb_id, document_id)
        ]
        return matches[0] if len(matches) == 1 else None

    def _document_items(
        self,
        actor: AuthorizationContext,
        kb_id: str | None = None,
        document_id: str | None = None,
    ) -> Iterator[tuple[SourceVersionRefV1, str, str]]:
        for candidate in self.readable_kb_ids(actor):
            if kb_id is not None and candidate != kb_id:
                continue
            release = self.versions.get_active_release(candidate)
            if release is None or release.kb_id != candidate or release.status != "ready":
                continue
            content = self.versions.get_content_version(candidate, release.content_version_id)
            if content is None or content.kb_id != candidate or content.status != "ready":
                continue
            for item in content.manifest:
                if (
                    document_id is not None and item.document_id != document_id
                ) or not item.enabled:
                    continue
                if not self.document_readable(actor, candidate, item.document_id):
                    continue
                document = self.versions.get_document(candidate, item.document_id)
                revision = self.versions.get_revision(candidate, item.revision_id)
                if is_live_document_revision_binding(
                    kb_id=candidate, item=item, document=document, revision=revision
                ):
                    yield (
                        SourceVersionRefV1(
                            kind="document",
                            source_id=item.document_id,
                            version=revision.revision_id,
                            content_hash=revision.content_hash,
                        ),
                        candidate,
                        item.display_name,
                    )

    def source_choices(
        self,
        *,
        actor_id: str,
        source_kind: str,
        kb_id: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> EgressSourceChoicePageV1:
        actor = self._actor(actor_id, manage=True)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise NetworkPolicyError("network_request_invalid", 422)
        if source_kind == "document":
            if not kb_id or status is not None or session_id is not None:
                raise NetworkPolicyError("network_request_invalid", 422)
            if kb_id not in self.readable_kb_ids(actor):
                raise NetworkPolicyError("source_not_readable")
            name = self.kb_display_name(actor, kb_id) if self.kb_display_name else kb_id
            choices = sorted(
                (
                    EgressSourceChoiceV1(
                        source_kind="document",
                        source_id=source.source_id,
                        display_name=label,
                        scope_id=kb_id,
                        scope_display_name=name,
                        status="published",
                    )
                    for source, _kb, label in self._document_items(actor, kb_id)
                ),
                key=lambda item: item.source_id,
            )
            if cursor is not None:
                if cursor not in {item.source_id for item in choices}:
                    raise NetworkPolicyError("network_request_invalid", 422)
                choices = [item for item in choices if item.source_id > cursor]
        elif source_kind == "attachment":
            if kb_id is not None or status not in {"uploaded", "ready"}:
                raise NetworkPolicyError("network_request_invalid", 422)
            if self.attachment_catalog is None:
                raise NetworkPolicyError("network_policy_unavailable", 503)
            after = None
            if cursor is not None:
                if not cursor.startswith(ORIGINAL_ATTACHMENT_SOURCE_PREFIX):
                    raise NetworkPolicyError("network_request_invalid", 422)
                entry = self.attachment_catalog.get(
                    cursor.removeprefix(ORIGINAL_ATTACHMENT_SOURCE_PREFIX), actor_id
                )
                if (
                    entry is None
                    or entry.state != status
                    or (session_id is not None and entry.record.session_id != session_id)
                ):
                    raise NetworkPolicyError("network_request_invalid", 422)
                after = (entry.record.created_at, entry.record.attachment_ref)
            entries = self.attachment_catalog.list_entries(
                actor_id,
                status=status,
                session_id=session_id,
                after=after,
                limit=limit + 1,
            )
            choices = [
                EgressSourceChoiceV1(
                    source_kind="attachment",
                    source_id=original_attachment_source_id(entry.record.attachment_ref),
                    display_name=entry.record.file_name,
                    scope_id=entry.record.session_id,
                    scope_display_name=entry.session_title or "未命名会话",
                    status=entry.state,
                )
                for entry in entries
            ]
        else:
            raise NetworkPolicyError("network_request_invalid", 422)
        return EgressSourceChoicePageV1(
            items=tuple(choices[:limit]),
            next_cursor=choices[limit - 1].source_id if len(choices) > limit else None,
        )

    def resolve_grant_source(
        self, *, actor_id: str, source_kind: str, source_id: str
    ) -> SourceVersionRefV1:
        actor = self._actor(actor_id, manage=True)
        if source_kind == "attachment" and not source_id.startswith(
            ORIGINAL_ATTACHMENT_SOURCE_PREFIX
        ):
            raise NetworkPolicyError("network_request_invalid", 422)
        return self._source(actor, None, source_kind, source_id)

    def recipient_choices(self, *, actor_id: str) -> EgressRecipientChoicesV1:
        self._actor(actor_id, manage=True)
        if self.current_recipients is None:
            raise NetworkPolicyError("network_policy_unavailable", 503)
        return self.current_recipients()

    def document_source(
        self, lineage: KnowledgeBaseEvidenceLineageV1, *, actor_id: str
    ) -> SourceVersionRefV1:
        """Project a pinned document lineage using the file hash, never its chunk hash."""
        result = self._document(self._actor(actor_id), lineage.document_id, lineage.kb_id)
        if (
            result is None
            or result[0].version != lineage.document_revision_id
            or result[0].content_hash != lineage.content_hash
        ):
            raise NetworkPolicyError("source_version_changed")
        release = self.versions.get_release(lineage.kb_id, lineage.kb_release_id)
        content = self.versions.get_content_version(lineage.kb_id, lineage.content_version_id)
        if (
            release is None
            or content is None
            or release.kb_id != lineage.kb_id
            or release.release_id != lineage.kb_release_id
            or release.status != "ready"
            or content.kb_id != lineage.kb_id
            or content.content_version_id != lineage.content_version_id
            or content.status != "ready"
            or release.content_version_id != lineage.content_version_id
            or release.document_index_version_id != lineage.document_index_version_id
            or (
                lineage.source_kind == "table_fact"
                and (release.table_fact_index_version_id != lineage.table_fact_index_version_id)
            )
            or not any(
                item.enabled
                and item.document_id == result[0].source_id
                and item.revision_id == result[0].version
                and item.content_hash == result[0].content_hash
                for item in content.manifest
            )
        ):
            raise NetworkPolicyError("source_lineage_unresolved")
        return result[0]

    @staticmethod
    def attachment_source(binding: TemporaryAttachmentManifestBindingV1) -> SourceVersionRefV1:
        return SourceVersionRefV1(
            kind="attachment",
            source_id=binding.attachment_ref,
            version=binding.manifest_hash,
            content_hash=binding.content_hash,
        )

    def _attachment(self, actor_id: str, session_id: str, source_id: str) -> SourceVersionRefV1:
        resolved = self.attachments.resolve(
            actor_id=actor_id, session_id=session_id, attachment_refs=(source_id,)
        )
        return self.attachment_source(resolved.manifest_bindings[0])

    def original_attachment_source(
        self, *, actor_id: str, session_id: str, attachment_ref: str
    ) -> SourceVersionRefV1:
        """Read the owned original independently of extraction/job retention."""
        self._actor(actor_id)
        if self.read_attachment_original is None:
            raise NetworkPolicyError("source_not_readable")
        try:
            record, original = self.read_attachment_original(attachment_ref, actor_id, session_id)
        except (ChatAttachmentNotFound, OSError, ValueError):
            raise NetworkPolicyError("source_not_readable") from None
        if (
            record.attachment_ref != attachment_ref
            or record.actor_id != actor_id
            or record.session_id != session_id
            or not original
            or record.size_bytes != len(original)
        ):
            raise NetworkPolicyError("source_not_readable")
        digest = sha256(original).hexdigest()
        return SourceVersionRefV1(
            kind="attachment",
            source_id=original_attachment_source_id(attachment_ref),
            version=f"sha256:{digest}",
            content_hash=digest,
        )

    def source_authorizations(
        self,
        call: EgressCallV1,
        *,
        document_lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...] = (),
        attachment_bindings: tuple[TemporaryAttachmentManifestBindingV1, ...] = (),
        conversation_sources: tuple[SourceAuthorizationV1, ...] = (),
        synthetic_sources: tuple[SourceAuthorizationV1, ...] = (),
        business_sources: tuple[SourceAuthorizationV1, ...] = (),
        skill_sources: tuple[SkillPackageSourceV1, ...] = (),
    ) -> tuple[SourceAuthorizationV1, ...]:
        """Arguments come from pinned server evidence/turn context, never request JSON.

        Conversation facts must be supplied by the existing owned turn resolver,
        including all parents. Database roots retain their non-exportable kind.
        """
        actor = self._actor(call.context.actor_id)
        if actor.authorization_revision != call.context.authorization_revision:
            raise NetworkPolicyError("network_permission_denied")
        facts: dict[tuple[str, str, str, str], SourceAuthorizationV1] = {}
        for source in call.input_sources:
            facts[_key(source)] = _denied(source)
            if source.kind == "attachment" and source.source_id.startswith(
                ORIGINAL_ATTACHMENT_SOURCE_PREFIX
            ):
                current = self.original_attachment_source(
                    actor_id=actor.actor_id,
                    session_id=call.context.conversation_session_id,
                    attachment_ref=source.source_id.removeprefix(ORIGINAL_ATTACHMENT_SOURCE_PREFIX),
                )
                facts[_key(source)] = SourceAuthorizationV1(
                    source=source,
                    in_request_scope=self.original_scope_contains(call, source, None),
                    currently_readable=current == source,
                    lineage_resolved=current == source,
                )
        for lineage in document_lineages:
            source = self.document_source(lineage, actor_id=actor.actor_id)
            facts[_key(source)] = SourceAuthorizationV1(
                source=source,
                in_request_scope=self.original_scope_contains(call, source, lineage.kb_id),
                currently_readable=True,
                lineage_resolved=True,
            )
        for binding in attachment_bindings:
            source = self.attachment_source(binding)
            if binding.owner_session_binding_hash != owner_session_binding_hash(
                actor_id=actor.actor_id, session_id=call.context.conversation_session_id
            ):
                raise NetworkPolicyError("source_not_readable")
            current = self._attachment(
                actor.actor_id, call.context.conversation_session_id, source.source_id
            )
            # Only the freshly verified manifest may acquire its original parent.
            parents = ()
            if current == source:
                parent = self.original_attachment_source(
                    actor_id=actor.actor_id,
                    session_id=call.context.conversation_session_id,
                    attachment_ref=binding.attachment_ref,
                )
                parents = (parent,)
                facts[_key(parent)] = SourceAuthorizationV1(
                    source=parent,
                    in_request_scope=self.original_scope_contains(call, parent, None),
                    currently_readable=True,
                    lineage_resolved=True,
                )
            facts[_key(source)] = SourceAuthorizationV1(
                source=source,
                in_request_scope=self.original_scope_contains(call, source, None),
                currently_readable=current == source,
                lineage_resolved=current == source,
                parents=parents,
            )
        for fact in conversation_sources:
            if fact.source.kind not in {
                "conversation_turn",
                "database_record",
                "analytics_summary",
            }:
                raise NetworkPolicyError("source_lineage_unresolved")
            facts[_key(fact.source)] = fact.model_copy(
                update={
                    "in_request_scope": fact.in_request_scope
                    and self.original_scope_contains(call, fact.source, None),
                }
            )
        for fact in synthetic_sources:
            if fact.source.kind != "synthetic_tool_observation" or fact.parents:
                raise NetworkPolicyError("source_lineage_unresolved")
            facts[_key(fact.source)] = fact.model_copy(
                update={
                    "in_request_scope": fact.in_request_scope
                    and self.original_scope_contains(call, fact.source, None),
                }
            )
        for fact in business_sources:
            if fact.source.kind != "business_tool_observation" or fact.parents:
                raise NetworkPolicyError("source_lineage_unresolved")
            facts[_key(fact.source)] = fact.model_copy(
                update={
                    "in_request_scope": fact.in_request_scope
                    and self.original_scope_contains(call, fact.source, None),
                }
            )
        for fact in skill_sources:
            try:
                fact = SkillPackageSourceV1.model_validate(fact.model_dump())
            except ValueError:
                raise NetworkPolicyError("source_lineage_unresolved") from None
            if _key(fact.source) in facts and facts[_key(fact.source)] != _denied(fact.source):
                raise NetworkPolicyError("source_lineage_unresolved")
            facts[_key(fact.source)] = SourceAuthorizationV1(
                source=fact.source,
                in_request_scope=fact.in_request_scope
                and self.original_scope_contains(call, fact.source, None),
                currently_readable=fact.currently_readable,
                lineage_resolved=fact.lineage_resolved,
            )
        # Missing parents remain absent: the domain policy recursively refuses
        # them instead of promoting a derived conversation turn to user text.
        return tuple(facts.values())

    def _source(
        self, actor: AuthorizationContext, session_id: str | None, kind: str, source_id: str
    ) -> SourceVersionRefV1:
        if kind == "document":
            result = self._document(actor, source_id)
            if result is not None:
                return result[0]
        elif kind == "attachment":
            if session_id is None and self.attachment_session_id is not None:
                session_id = self.attachment_session_id(actor.actor_id, source_id)
            if session_id:
                if source_id.startswith(ORIGINAL_ATTACHMENT_SOURCE_PREFIX):
                    return self.original_attachment_source(
                        actor_id=actor.actor_id,
                        session_id=session_id,
                        attachment_ref=source_id.removeprefix(ORIGINAL_ATTACHMENT_SOURCE_PREFIX),
                    )
                return self._attachment(actor.actor_id, session_id, source_id)
        raise NetworkPolicyError("source_not_readable")

    def _grant_binding(self, payload: EgressGrantCreateV1) -> None:
        if payload.expires_at is not None and payload.expires_at <= datetime.now(UTC):
            raise NetworkPolicyError("network_request_invalid", 422)
        if not any(
            binding.destination_id == payload.destination_id
            and binding.destination_revision == payload.destination_revision
            and binding.purpose == payload.purpose
            and binding.network_mode == "connected"
            for binding in self.current_destination_bindings()
        ):
            raise NetworkPolicyError("destination_revision_changed", 409)

    def create_grant(
        self,
        scope: NetworkPolicyScope,
        payload: EgressGrantCreateV1,
        *,
        actor_id: str,
        session_id: str | None = None,
        request_id: str,
        trace_id: str,
    ) -> ScopedEgressGrantV1:
        actor = self._actor(actor_id, manage=True)
        current = self._source(actor, session_id, payload.source_kind, payload.source_id)
        if (
            current.version != payload.source_version
            or current.content_hash != payload.content_hash
        ):
            raise NetworkPolicyError("source_version_changed", 409)
        self._grant_binding(payload)
        return self.store.create_grant(
            scope, payload, actor_id=actor_id, request_id=request_id, trace_id=trace_id
        )

    def list_grants(
        self,
        scope: NetworkPolicyScope,
        *,
        actor_id: str,
        session_id: str | None = None,
        source_kind: str | None = None,
        source_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict:
        actor = self._actor(actor_id, manage=True)
        page = self.store.list_grants(
            scope, source_kind=source_kind, source_id=source_id, limit=limit, cursor=cursor
        )
        visible = []
        for grant in page["items"]:
            try:
                self._source(actor, session_id, grant.source_kind, grant.source_id)
            except (NetworkPolicyError, ValueError):
                continue
            visible.append(grant)
        return {"items": tuple(visible), "next_cursor": page["next_cursor"]}

    def set_grant_status(
        self,
        scope: NetworkPolicyScope,
        grant_id: str,
        payload: EgressGrantStatusWriteV1,
        *,
        actor_id: str,
        session_id: str | None = None,
        request_id: str,
        trace_id: str,
    ) -> ScopedEgressGrantV1:
        actor = self._actor(actor_id, manage=True)
        grant = self.store.get_grant(scope, grant_id)
        if grant is None:
            raise NetworkPolicyError("egress_grant_not_found", 404)
        if payload.status == "ACTIVE":
            current = self._source(actor, session_id, grant.source_kind, grant.source_id)
            if (
                current.version != grant.source_version
                or current.content_hash != grant.content_hash
            ):
                raise NetworkPolicyError("source_version_changed", 409)
            self._grant_binding(grant)
        return self.store.set_grant_status(
            scope,
            grant_id,
            payload.expected_revision,
            payload.status,
            actor_id=actor_id,
            request_id=request_id,
            trace_id=trace_id,
        )


def _key(source: SourceVersionRefV1) -> tuple[str, str, str, str]:
    return source.kind, source.source_id, source.version, source.content_hash


def _denied(source: SourceVersionRefV1) -> SourceAuthorizationV1:
    return SourceAuthorizationV1(
        source=source, in_request_scope=False, currently_readable=False, lineage_resolved=False
    )
