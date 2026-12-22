"""Capture one authorization-bound, immutable KB Release catalog snapshot."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from pydantic import Field

from app.domain.knowledge_base.business_date_review import (
    ReleaseBusinessDateReviewV1,
    ReleaseDocumentReviewV2,
    ReleaseDocumentReviewV4,
)
from app.domain.knowledge_base.documents import KnowledgeBaseContentVersion
from app.domain.knowledge_base.errors import (
    KnowledgeBaseSnapshotError,
    LegacyKnowledgeBaseMixError,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    validate_release_bindings,
)
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


@dataclass(frozen=True)
class AuthorizedKnowledgeBaseSnapshotRecord:
    """One row-set read inside the source's single consistency transaction."""

    knowledge_base: KnowledgeBase
    release: KnowledgeBaseRelease
    content_version: KnowledgeBaseContentVersion
    document_index_version: KnowledgeBaseDocumentIndexVersion
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion
    profile_version: KnowledgeBaseProfileVersion
    profile_index_version: KnowledgeBaseProfileIndexVersion
    tombstoned_manifest_documents: tuple[str, ...] = ()


class AuthorizedKnowledgeBaseSnapshotSource(Protocol):
    """Read exactly these authorized KBs in one consistent read transaction.

    Implementations must query with the supplied IDs as the database predicate;
    they must not enumerate a global catalog and filter it in application code.
    """

    def read_authorized_release_records(
        self,
        knowledge_base_ids: tuple[str, ...],
    ) -> tuple[AuthorizedKnowledgeBaseSnapshotRecord, ...]: ...

    def list_published_release_ids(self) -> tuple[str, ...]:
        """Return only platform-visible, active Release candidates.

        This global catalog read is reserved for the platform-manager's
        read-only administration view. Ordinary retrieval continues to use
        ``read_authorized_release_records`` with ScopeGrant-authorized IDs.
        """


class AuthorizedKnowledgeBaseRoutingMetadata(ContractModel):
    """Safe, ephemeral Profile projection used only by resource selection."""

    kb_id: NonEmptyStr = Field(max_length=64)
    name: NonEmptyStr = Field(max_length=256)
    routing_terms: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)


@dataclass(frozen=True)
class AuthorizedKnowledgeBaseSnapshotCapture:
    """Full snapshot artifact plus non-checkpointed safe routing metadata."""

    snapshot: AuthorizedKnowledgeBaseCatalogSnapshot
    routing_metadata: tuple[AuthorizedKnowledgeBaseRoutingMetadata, ...]
    document_identities: tuple[AuthorizedDocumentIdentityV1, ...] = ()


class AuthorizedKnowledgeBaseSnapshotService:
    """Capture all and only the exact retrieval targets inside one ScopeGrant."""

    def __init__(
        self,
        source: AuthorizedKnowledgeBaseSnapshotSource,
        *,
        review_reader: Callable[
            [str, str, str, str, str], ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2 | None
        ]
        | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._source = source
        self._review_reader = review_reader
        self._clock = clock or (lambda: datetime.now(UTC))

    def capture(
        self,
        *,
        request_id: str,
        trace_id: str,
        grant: AuthorizedScopeGrant,
        retrieval_target_ids: tuple[str, ...],
        allow_structured_business_lookup: bool = False,
        include_document_identities: bool = False,
    ) -> AuthorizedKnowledgeBaseSnapshotCapture:
        self._require_grant(
            request_id=request_id,
            trace_id=trace_id,
            grant=grant,
            allow_structured_business_lookup=allow_structured_business_lookup,
        )
        if not retrieval_target_ids or retrieval_target_ids != tuple(
            sorted(set(retrieval_target_ids))
        ):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_TARGETS_INVALID")
        if not set(retrieval_target_ids).issubset(grant.knowledge_base_ids):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_TARGETS_OUTSIDE_SCOPE")
        captured_at = self._clock()
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_CLOCK_INVALID")
        if not grant.issued_at <= captured_at < grant.expires_at:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_GRANT_EXPIRED")

        requested_ids = retrieval_target_ids
        try:
            records = self._source.read_authorized_release_records(requested_ids)
        except KnowledgeBaseSnapshotError:
            raise
        except Exception as exc:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SOURCE_UNAVAILABLE") from exc
        by_id: dict[str, AuthorizedKnowledgeBaseSnapshotRecord] = {}
        for record in records:
            kb_id = record.knowledge_base.kb_id
            if kb_id in by_id:
                raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_DUPLICATE_KB")
            by_id[kb_id] = record
        if set(by_id) != set(requested_ids) or len(by_id) != len(requested_ids):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SCOPE_MISMATCH")

        refs: list[KnowledgeBaseSnapshotRef] = []
        metadata: list[AuthorizedKnowledgeBaseRoutingMetadata] = []
        document_identities: list[AuthorizedDocumentIdentityV1] = []
        for kb_id in requested_ids:
            record = by_id[kb_id]
            ref, routing = validate_authorized_knowledge_base_snapshot_record(record)
            refs.append(ref)
            metadata.append(routing)
            if include_document_identities:
                aliases = {}
                if self._review_reader is not None:
                    review = self._review_reader(
                        kb_id,
                        ref.release_id,
                        ref.release_manifest_hash,
                        ref.content_version_id,
                        record.content_version.manifest_hash,
                    )
                    if isinstance(review, ReleaseDocumentReviewV4):
                        aliases = {
                            (entry.document_id, entry.revision_id, entry.content_hash): entry.alias
                            for entry in review.title_entries
                        }
                for item in record.content_version.manifest:
                    if (
                        not item.enabled
                        or item.document_id in ref.excluded_document_ids
                        or (grant.document_ids and item.document_id not in grant.document_ids)
                    ):
                        continue
                    document_identities.append(
                        AuthorizedDocumentIdentityV1(
                            kb_id=kb_id,
                            release_id=ref.release_id,
                            document_id=item.document_id,
                            revision_id=item.revision_id,
                            content_hash=item.content_hash,
                            display_name=item.display_name,
                            reviewed_title=aliases.get(
                                (item.document_id, item.revision_id, item.content_hash)
                            ),
                        )
                    )

        snapshot_id = (
            "kb-snapshot-"
            + canonical_sha256(
                {
                    "request_id": request_id,
                    "trace_id": trace_id,
                    "scope_grant_id": grant.grant_id,
                    "scope_grant_hash": grant.grant_hash,
                    "captured_at": captured_at.isoformat(),
                    "knowledge_bases": [item.model_dump(mode="json") for item in refs],
                }
            )[:32]
        )
        try:
            snapshot = AuthorizedKnowledgeBaseCatalogSnapshot(
                snapshot_id=snapshot_id,
                request_id=request_id,
                trace_id=trace_id,
                scope_grant_id=grant.grant_id,
                scope_grant_hash=grant.grant_hash,
                knowledge_bases=tuple(refs),
                captured_at=captured_at,
                expires_at=grant.expires_at,
            )
        except ValueError as exc:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_INVALID") from exc
        return AuthorizedKnowledgeBaseSnapshotCapture(
            snapshot=snapshot,
            routing_metadata=tuple(metadata),
            document_identities=tuple(document_identities),
        )

    @staticmethod
    def _require_grant(
        *,
        request_id: str,
        trace_id: str,
        grant: AuthorizedScopeGrant,
        allow_structured_business_lookup: bool = False,
    ) -> None:
        if grant.scope_outcome == "denied":
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SCOPE_DENIED")
        if grant.request_id != request_id or grant.trace_id != trace_id:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_REQUEST_MISMATCH")
        knowledge_access = "knowledge.question_answer" in grant.authorized_goal_types
        structured_access = (
            allow_structured_business_lookup
            and "business.order.lookup" in grant.authorized_goal_types
        )
        if not knowledge_access and not structured_access:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_GOAL_NOT_AUTHORIZED")
        if "knowledge_search" not in grant.authorized_capability_ids:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_CAPABILITY_NOT_AUTHORIZED")
        if not grant.knowledge_base_ids:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SCOPE_EMPTY")


def validate_authorized_knowledge_base_snapshot_record(
    record: AuthorizedKnowledgeBaseSnapshotRecord,
) -> tuple[KnowledgeBaseSnapshotRef, AuthorizedKnowledgeBaseRoutingMetadata]:
    """Validate one exact active Release record without resolving an active index."""

    kb = record.knowledge_base
    release = record.release
    if kb.migration_state != "release_v1":
        raise LegacyKnowledgeBaseMixError()
    if kb.emergency_disabled:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_KB_UNAVAILABLE")
    if kb.active_release_id != release.release_id:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_ACTIVE_MISMATCH")
    if kb.kb_id != release.kb_id:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_SCOPE_MISMATCH")
    if release.status != "ready":
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY")
    try:
        validate_release_bindings(
            release=release,
            content_version=record.content_version,
            document_index_version=record.document_index_version,
            table_fact_index_version=record.table_fact_index_version,
            profile_version=record.profile_version,
            profile_index_version=record.profile_index_version,
        )
    except ValueError as exc:
        raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID") from exc
    ref = KnowledgeBaseSnapshotRef(
        kb_id=kb.kb_id,
        release_id=release.release_id,
        release_number=release.release_number,
        content_version_id=release.content_version_id,
        document_index_version_id=release.document_index_version_id,
        table_fact_index_version_id=release.table_fact_index_version_id,
        profile_version_id=release.profile_version_id,
        profile_index_version_id=release.profile_index_version_id,
        release_manifest_hash=release.manifest_hash,
        captured_row_version=kb.row_version,
        excluded_document_ids=record.tombstoned_manifest_documents,
    )
    profile = record.profile_version
    routing = AuthorizedKnowledgeBaseRoutingMetadata(
        kb_id=kb.kb_id,
        name=kb.name,
        routing_terms=profile.routing_terms,
        business_domains=profile.business_domains,
        entity_types=profile.entity_types,
    )
    return ref, routing
