"""SQLite persistence for immutable knowledge-base version/release contracts.

This adapter owns only control-plane persistence. Activation events deliberately
have no standalone write method; Batch 4 will append them only inside the same
transaction as the knowledge-base pointer CAS.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.domain.knowledge_base.baseline import (
    BaselineImportPlanV1,
    KnowledgeBaseBaselineError,
)
from app.domain.knowledge_base.change_jobs import KnowledgeBaseChangeJob
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseActivationConflict,
    KnowledgeBaseActivationAuthorizationDenied,
    KnowledgeBaseActivationTemporaryError,
    KnowledgeBaseActivationValidationError,
    KnowledgeBaseEmergencyDisabledError,
    KnowledgeBaseNotFoundError,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseCandidateIndexPairCandidate,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileDraftCandidate,
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexCandidate,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
    KnowledgeBaseReleaseCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
    ProfileIndexMember,
    validate_release_bindings,
    validate_release_reference_bindings,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    DocumentRevisionRow,
    IndexVersionRow,
    IngestionJobRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseProfileDraftRow,
    KnowledgeBaseProfileIndexMemberRow,
    KnowledgeBaseProfileIndexVersionRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
    OutboxRow,
    RoleCapabilityRow,
    RoleRow,
    UserRow,
    UserRoleAssignmentRow,
)

_T = TypeVar("_T")
_DOCUMENT_INDEX_SCHEMA = "knowledge-base-document-index-version.v1"


class KnowledgeBaseVersionStoreConflict(ValueError):
    """A scoped ID, version number, or idempotency key conflicts."""


class SqliteKnowledgeBaseVersionStore:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[str], str] = lambda prefix: f"{prefix}-{uuid4().hex}",
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._id_factory = id_factory

    def add_document(self, kb_id: str, document: KnowledgeBaseDocument) -> None:
        _require_owner(kb_id, document.kb_id)
        existing = self.get_document(kb_id, document.document_id)
        if _idempotent(existing, document, "document"):
            return
        with self._sessions() as session:
            session.add(
                KnowledgeBaseDocumentRow(
                    kb_id=kb_id,
                    document_id=document.document_id,
                    schema_version=document.schema_version,
                    created_at=document.created_at.isoformat(),
                    tombstoned_at=_iso(document.tombstoned_at),
                    emergency_disabled=document.emergency_disabled,
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_document(kb_id, document.document_id),
                document,
                "document",
            )

    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseDocumentRow, (kb_id, document_id))
            if row is None:
                return None
            return KnowledgeBaseDocument(
                schema_version=row.schema_version,
                document_id=row.document_id,
                kb_id=row.kb_id,
                created_at=row.created_at,
                tombstoned_at=row.tombstoned_at,
                emergency_disabled=row.emergency_disabled,
            )

    def add_revision(self, kb_id: str, revision: DocumentRevision) -> None:
        _require_owner(kb_id, revision.kb_id)
        existing = self.get_revision(kb_id, revision.revision_id)
        if _idempotent(existing, revision, "revision"):
            return
        with self._sessions() as session:
            session.add(
                DocumentRevisionRow(
                    kb_id=kb_id,
                    revision_id=revision.revision_id,
                    document_id=revision.document_id,
                    schema_version=revision.schema_version,
                    revision_number=revision.revision_number,
                    content_hash=revision.content_hash,
                    byte_size=revision.byte_size,
                    media_type=revision.media_type,
                    storage_ref=revision.storage_ref,
                    created_at=revision.created_at.isoformat(),
                    retain_until=revision.retain_until.isoformat(),
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_revision(kb_id, revision.revision_id),
                revision,
                "revision",
            )

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None:
        with self._sessions() as session:
            row = session.get(DocumentRevisionRow, (kb_id, revision_id))
            if row is None:
                return None
            return DocumentRevision(
                schema_version=row.schema_version,
                revision_id=row.revision_id,
                document_id=row.document_id,
                kb_id=row.kb_id,
                revision_number=row.revision_number,
                content_hash=row.content_hash,
                byte_size=row.byte_size,
                media_type=row.media_type,
                storage_ref=row.storage_ref,
                created_at=row.created_at,
                retain_until=row.retain_until,
            )

    def add_content_version(self, kb_id: str, version: KnowledgeBaseContentVersion) -> None:
        _require_owner(kb_id, version.kb_id)
        existing = self.get_content_version(kb_id, version.content_version_id)
        if _idempotent(existing, version, "content version"):
            return

        with self._sessions() as session:
            try:
                row = KnowledgeBaseContentVersionRow(
                    kb_id=kb_id,
                    content_version_id=version.content_version_id,
                    schema_version=version.schema_version,
                    version=version.version,
                    # Children must be inserted before a terminal parent becomes immutable.
                    status="building",
                    manifest_hash=version.manifest_hash,
                    created_at=version.created_at.isoformat(),
                    retain_until=version.retain_until.isoformat(),
                    failure_code=None,
                )
                session.add(row)
                session.flush()
                for ordinal, item in enumerate(version.manifest):
                    session.add(
                        KnowledgeBaseContentManifestItemRow(
                            kb_id=kb_id,
                            content_version_id=version.content_version_id,
                            document_id=item.document_id,
                            revision_id=item.revision_id,
                            revision_number=item.revision_number,
                            content_hash=item.content_hash,
                            display_name=item.display_name,
                            enabled=item.enabled,
                            ordinal=ordinal,
                        )
                    )
                session.flush()
                row.status = version.status
                row.failure_code = version.failure_code
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                _resolve_or_raise(
                    lambda: self.get_content_version(kb_id, version.content_version_id),
                    version,
                    "content version",
                    exc,
                )

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseContentVersionRow, (kb_id, content_version_id))
            if row is None:
                return None
            items = session.scalars(
                select(KnowledgeBaseContentManifestItemRow)
                .where(
                    KnowledgeBaseContentManifestItemRow.kb_id == kb_id,
                    KnowledgeBaseContentManifestItemRow.content_version_id == content_version_id,
                )
                .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
            ).all()
            version = KnowledgeBaseContentVersion(
                schema_version=row.schema_version,
                content_version_id=row.content_version_id,
                kb_id=row.kb_id,
                version=row.version,
                status=row.status,
                manifest=tuple(
                    ContentVersionManifestItem(
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        revision_number=item.revision_number,
                        content_hash=item.content_hash,
                        display_name=item.display_name,
                        enabled=item.enabled,
                    )
                    for item in items
                ),
                created_at=row.created_at,
                retain_until=row.retain_until,
                failure_code=row.failure_code,
            )
            if version.manifest_hash != row.manifest_hash:
                raise KnowledgeBaseVersionStoreConflict("content manifest hash mismatch")
            return version

    def add_document_index_version(
        self, kb_id: str, version: KnowledgeBaseDocumentIndexVersion
    ) -> None:
        _require_owner(kb_id, version.kb_id)
        existing = self.get_document_index_version(kb_id, version.document_index_version_id)
        if _idempotent(existing, version, "document index version"):
            return
        with self._sessions() as session:
            session.add(
                IndexVersionRow(
                    index_id=version.document_index_version_id,
                    kb_id=kb_id,
                    version=version.version,
                    collection=None,
                    status=version.status,
                    embedding_fingerprint=version.embedding_fingerprint,
                    chunk_count=version.chunk_count,
                    validation_json=None,
                    created_at=version.created_at.isoformat(),
                    activated_at=None,
                    schema_version=version.schema_version,
                    content_version_id=version.content_version_id,
                    content_manifest_hash=version.content_manifest_hash,
                    artifact_hash=version.artifact_hash,
                    ready_at=_iso(version.ready_at),
                    retain_until=version.retain_until.isoformat(),
                    failure_code=version.failure_code,
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_document_index_version(kb_id, version.document_index_version_id),
                version,
                "document index version",
            )

    def get_document_index_version(
        self, kb_id: str, document_index_version_id: str
    ) -> KnowledgeBaseDocumentIndexVersion | None:
        with self._sessions() as session:
            row = session.get(IndexVersionRow, document_index_version_id)
            if row is None or row.kb_id != kb_id or row.schema_version != _DOCUMENT_INDEX_SCHEMA:
                return None
            return KnowledgeBaseDocumentIndexVersion(
                schema_version=row.schema_version,
                document_index_version_id=row.index_id,
                kb_id=row.kb_id,
                content_version_id=row.content_version_id,
                version=row.version,
                status=row.status,
                content_manifest_hash=row.content_manifest_hash,
                artifact_hash=row.artifact_hash,
                embedding_fingerprint=row.embedding_fingerprint,
                chunk_count=row.chunk_count,
                created_at=row.created_at,
                ready_at=row.ready_at,
                retain_until=row.retain_until,
                failure_code=row.failure_code,
            )

    def add_table_fact_index_version(
        self, kb_id: str, version: KnowledgeBaseTableFactIndexVersion
    ) -> None:
        _require_owner(kb_id, version.kb_id)
        existing = self.get_table_fact_index_version(kb_id, version.table_fact_index_version_id)
        if _idempotent(existing, version, "table-fact index version"):
            return
        with self._sessions() as session:
            session.add(
                KnowledgeBaseTableFactIndexVersionRow(
                    kb_id=kb_id,
                    table_fact_index_version_id=version.table_fact_index_version_id,
                    schema_version=version.schema_version,
                    content_version_id=version.content_version_id,
                    version=version.version,
                    status=version.status,
                    content_manifest_hash=version.content_manifest_hash,
                    artifact_hash=version.artifact_hash,
                    fact_count=version.fact_count,
                    created_at=version.created_at.isoformat(),
                    ready_at=_iso(version.ready_at),
                    retain_until=version.retain_until.isoformat(),
                    failure_code=version.failure_code,
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_table_fact_index_version(
                    kb_id, version.table_fact_index_version_id
                ),
                version,
                "table-fact index version",
            )

    def get_table_fact_index_version(
        self, kb_id: str, table_fact_index_version_id: str
    ) -> KnowledgeBaseTableFactIndexVersion | None:
        with self._sessions() as session:
            row = session.get(
                KnowledgeBaseTableFactIndexVersionRow,
                (kb_id, table_fact_index_version_id),
            )
            if row is None:
                return None
            return KnowledgeBaseTableFactIndexVersion(
                schema_version=row.schema_version,
                table_fact_index_version_id=row.table_fact_index_version_id,
                kb_id=row.kb_id,
                content_version_id=row.content_version_id,
                version=row.version,
                status=row.status,
                content_manifest_hash=row.content_manifest_hash,
                artifact_hash=row.artifact_hash,
                fact_count=row.fact_count,
                created_at=row.created_at,
                ready_at=row.ready_at,
                retain_until=row.retain_until,
                failure_code=row.failure_code,
            )

    def add_candidate_index_versions(
        self,
        kb_id: str,
        document_version: KnowledgeBaseDocumentIndexVersion,
        table_fact_version: KnowledgeBaseTableFactIndexVersion,
    ) -> None:
        """Insert the candidate document/table terminal pair atomically."""

        _require_candidate_index_pair(kb_id, document_version, table_fact_version)
        content_version = self.get_content_version(kb_id, document_version.content_version_id)
        if (
            content_version is None
            or content_version.status != "ready"
            or content_version.manifest_hash != document_version.content_manifest_hash
        ):
            raise KnowledgeBaseVersionStoreConflict(
                "candidate index pair content manifest binding conflict"
            )
        existing_document = self.get_document_index_version(
            kb_id,
            document_version.document_index_version_id,
        )
        existing_table = self.get_table_fact_index_version(
            kb_id,
            table_fact_version.table_fact_index_version_id,
        )
        if existing_document == document_version and existing_table == table_fact_version:
            return
        if existing_document is not None or existing_table is not None:
            raise KnowledgeBaseVersionStoreConflict("candidate index pair ID conflict")

        with self._sessions() as session:
            session.add(_document_index_row(kb_id, document_version))
            session.add(_table_fact_index_row(kb_id, table_fact_version))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                existing_document = self.get_document_index_version(
                    kb_id,
                    document_version.document_index_version_id,
                )
                existing_table = self.get_table_fact_index_version(
                    kb_id,
                    table_fact_version.table_fact_index_version_id,
                )
                if existing_document == document_version and existing_table == table_fact_version:
                    return
                raise KnowledgeBaseVersionStoreConflict(
                    "candidate index pair version or binding conflict"
                ) from exc

    def add_candidate_index_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseCandidateIndexPairCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> tuple[KnowledgeBaseDocumentIndexVersion, KnowledgeBaseTableFactIndexVersion]:
        """Authorize, allocate one pair version, and persist under one write lock."""

        _require_owner(kb_id, candidate.kb_id)
        candidate_baseline = candidate.ready_at or candidate.created_at
        if candidate.retain_until < candidate_baseline + timedelta(days=360):
            raise KnowledgeBaseVersionStoreConflict("candidate index retention is too short")
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                _revalidate_workflow_authorization(
                    session,
                    kb_id=kb_id,
                    action="build_candidate_indexes",
                    authorization=authorization,
                    expected_state=expected_state,
                    current_time=_utc_datetime(self._clock()),
                )
                existing_document = _load_document_index_version(
                    session,
                    kb_id,
                    candidate.document_index_version_id,
                )
                existing_table = _load_table_fact_index_version(
                    session,
                    kb_id,
                    candidate.table_fact_index_version_id,
                )
                if existing_document is not None or existing_table is not None:
                    if _candidate_pair_matches(
                        existing_document,
                        existing_table,
                        candidate,
                    ):
                        session.rollback()
                        return existing_document, existing_table
                    raise KnowledgeBaseVersionStoreConflict("candidate index pair ID conflict")

                content = _load_content_version(session, kb_id, candidate.content_version_id)
                if (
                    content is None
                    or content.status != "ready"
                    or content.manifest_hash != candidate.content_manifest_hash
                ):
                    raise KnowledgeBaseVersionStoreConflict(
                        "candidate index pair content manifest binding conflict"
                    )
                document_max = int(
                    session.scalar(
                        select(func.max(IndexVersionRow.version)).where(
                            IndexVersionRow.kb_id == kb_id,
                        )
                    )
                    or 0
                )
                table_max = int(
                    session.scalar(
                        select(func.max(KnowledgeBaseTableFactIndexVersionRow.version)).where(
                            KnowledgeBaseTableFactIndexVersionRow.kb_id == kb_id
                        )
                    )
                    or 0
                )
                next_version = max(document_max, table_max) + 1
                document_version, table_fact_version = _number_candidate_index_pair(
                    candidate,
                    next_version,
                )
                session.add(_document_index_row(kb_id, document_version))
                session.add(_table_fact_index_row(kb_id, table_fact_version))
                session.commit()
                return document_version, table_fact_version
            except KnowledgeBaseActivationAuthorizationDenied:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseVersionStoreConflict(
                    "candidate index pair version or binding conflict"
                ) from exc
            except Exception:
                session.rollback()
                raise

    def add_profile_draft(self, kb_id: str, draft: KnowledgeBaseProfileDraft) -> None:
        _require_owner(kb_id, draft.kb_id)
        existing = self.get_profile_draft(kb_id, draft.profile_draft_id)
        if _idempotent(existing, draft, "profile draft"):
            return
        with self._sessions() as session:
            session.add(
                KnowledgeBaseProfileDraftRow(
                    kb_id=kb_id,
                    profile_draft_id=draft.profile_draft_id,
                    schema_version=draft.schema_version,
                    name=draft.name,
                    description=draft.description,
                    routing_terms_json=list(draft.routing_terms),
                    business_domains_json=list(draft.business_domains),
                    entity_types_json=list(draft.entity_types),
                    created_at=draft.created_at.isoformat(),
                    created_by=draft.created_by,
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_profile_draft(kb_id, draft.profile_draft_id),
                draft,
                "profile draft",
            )

    def create_profile_draft(
        self,
        kb_id: str,
        *,
        name: str,
        description: str,
        routing_terms: tuple[str, ...],
        business_domains: tuple[str, ...],
        entity_types: tuple[str, ...],
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseProfileDraft:
        """Create only an unapproved draft under current exact-session authority."""

        semantic = KnowledgeBaseProfileDraftCandidate(
            name=name,
            description=description,
            routing_terms=routing_terms,
            business_domains=business_domains,
            entity_types=entity_types,
        )
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                _revalidate_workflow_authorization(
                    session,
                    kb_id=kb_id,
                    action="create_profile_draft",
                    authorization=authorization,
                    expected_state=expected_state,
                    current_time=_utc_datetime(self._clock()),
                )
                draft = KnowledgeBaseProfileDraft(
                    profile_draft_id=self._id_factory("profile-draft"),
                    kb_id=kb_id,
                    name=semantic.name,
                    description=semantic.description,
                    routing_terms=semantic.routing_terms,
                    business_domains=semantic.business_domains,
                    entity_types=semantic.entity_types,
                    created_at=_utc_datetime(self._clock()),
                    created_by=authorization.actor_id,
                )
                session.add(_profile_draft_row(draft))
                session.commit()
                return draft
            except KnowledgeBaseActivationAuthorizationDenied:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseVersionStoreConflict("profile draft ID conflict") from exc
            except Exception:
                session.rollback()
                raise

    def get_profile_draft(
        self, kb_id: str, profile_draft_id: str
    ) -> KnowledgeBaseProfileDraft | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseProfileDraftRow, (kb_id, profile_draft_id))
            if row is None:
                return None
            return KnowledgeBaseProfileDraft(
                schema_version=row.schema_version,
                profile_draft_id=row.profile_draft_id,
                kb_id=row.kb_id,
                name=row.name,
                description=row.description,
                routing_terms=tuple(row.routing_terms_json),
                business_domains=tuple(row.business_domains_json),
                entity_types=tuple(row.entity_types_json),
                created_at=row.created_at,
                created_by=row.created_by,
            )

    def add_profile_version(self, kb_id: str, version: KnowledgeBaseProfileVersion) -> None:
        _require_owner(kb_id, version.kb_id)
        existing = self.get_profile_version(kb_id, version.profile_version_id)
        if _idempotent(existing, version, "profile version"):
            return
        with self._sessions() as session:
            session.add(
                KnowledgeBaseProfileVersionRow(
                    kb_id=kb_id,
                    profile_version_id=version.profile_version_id,
                    schema_version=version.schema_version,
                    version=version.version,
                    name=version.name,
                    description=version.description,
                    routing_terms_json=list(version.routing_terms),
                    business_domains_json=list(version.business_domains),
                    entity_types_json=list(version.entity_types),
                    approved_by=version.approved_by,
                    approved_at=version.approved_at.isoformat(),
                    retain_until=version.retain_until.isoformat(),
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_profile_version(kb_id, version.profile_version_id),
                version,
                "profile version",
            )

    def publish_profile_version(
        self,
        kb_id: str,
        *,
        profile_draft_id: str,
        expected_profile_draft_hash: str,
        human_confirmed: bool,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseProfileVersion:
        """Publish the exact stored draft with server-owned approval metadata."""

        if human_confirmed is not True:
            raise KnowledgeBaseActivationAuthorizationDenied()
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                _revalidate_workflow_authorization(
                    session,
                    kb_id=kb_id,
                    action="publish_profile_version",
                    authorization=authorization,
                    expected_state=expected_state,
                    current_time=_utc_datetime(self._clock()),
                )
                draft = _load_profile_draft(session, kb_id, profile_draft_id)
                if draft is None or draft.draft_hash != expected_profile_draft_hash:
                    raise KnowledgeBaseVersionStoreConflict("profile draft confirmation conflict")
                next_version = (
                    int(
                        session.scalar(
                            select(func.max(KnowledgeBaseProfileVersionRow.version)).where(
                                KnowledgeBaseProfileVersionRow.kb_id == kb_id
                            )
                        )
                        or 0
                    )
                    + 1
                )
                approved_at = _utc_datetime(self._clock())
                version = KnowledgeBaseProfileVersion(
                    profile_version_id=self._id_factory("profile-version"),
                    kb_id=kb_id,
                    version=next_version,
                    name=draft.name,
                    description=draft.description,
                    routing_terms=draft.routing_terms,
                    business_domains=draft.business_domains,
                    entity_types=draft.entity_types,
                    approved_by=authorization.actor_id,
                    approved_at=approved_at,
                    retain_until=approved_at + timedelta(days=360),
                )
                session.add(_profile_version_row(version))
                session.commit()
                return version
            except KnowledgeBaseActivationAuthorizationDenied:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseVersionStoreConflict(
                    "profile version number or ID conflict"
                ) from exc
            except Exception:
                session.rollback()
                raise

    def get_profile_version(
        self, kb_id: str, profile_version_id: str
    ) -> KnowledgeBaseProfileVersion | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseProfileVersionRow, (kb_id, profile_version_id))
            if row is None:
                return None
            return KnowledgeBaseProfileVersion(
                schema_version=row.schema_version,
                profile_version_id=row.profile_version_id,
                kb_id=row.kb_id,
                version=row.version,
                name=row.name,
                description=row.description,
                routing_terms=tuple(row.routing_terms_json),
                business_domains=tuple(row.business_domains_json),
                entity_types=tuple(row.entity_types_json),
                approved_by=row.approved_by,
                approved_at=row.approved_at,
                retain_until=row.retain_until,
            )

    def add_profile_index_version(
        self,
        candidate: KnowledgeBaseProfileIndexCandidate,
        *,
        authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
    ) -> KnowledgeBaseProfileIndexVersion:
        """Authorize, allocate the global number, and insert under one SQLite write lock."""

        with self._sessions() as session:
            try:
                _begin_immediate(session)
                _revalidate_profile_index_authorization(
                    session,
                    authorization=authorization,
                    current_time=_utc_datetime(self._clock()),
                )
                existing = _load_profile_index_version(session, candidate.profile_index_version_id)
                if existing is not None:
                    if _profile_index_candidate_matches(existing, candidate):
                        session.rollback()
                        return existing
                    raise KnowledgeBaseVersionStoreConflict(
                        "profile index version id conflicts with existing content"
                    )
                for member in candidate.members:
                    if (
                        session.get(
                            KnowledgeBaseProfileVersionRow,
                            (member.kb_id, member.profile_version_id),
                        )
                        is None
                    ):
                        raise KnowledgeBaseVersionStoreConflict(
                            "profile index member profile version not found"
                        )
                next_version = (
                    int(
                        session.scalar(
                            select(func.max(KnowledgeBaseProfileIndexVersionRow.version))
                        )
                        or 0
                    )
                    + 1
                )
                version = KnowledgeBaseProfileIndexVersion(
                    profile_index_version_id=candidate.profile_index_version_id,
                    version=next_version,
                    status=candidate.status,
                    members=candidate.members,
                    artifact_hash=candidate.artifact_hash,
                    embedding_fingerprint=candidate.embedding_fingerprint,
                    created_at=candidate.created_at,
                    ready_at=candidate.ready_at,
                    retain_until=candidate.retain_until,
                    failure_code=candidate.failure_code,
                )
                row = KnowledgeBaseProfileIndexVersionRow(
                    profile_index_version_id=version.profile_index_version_id,
                    schema_version=version.schema_version,
                    version=version.version,
                    status="building",
                    artifact_hash=None,
                    embedding_fingerprint=version.embedding_fingerprint,
                    created_at=version.created_at.isoformat(),
                    ready_at=None,
                    retain_until=version.retain_until.isoformat(),
                    failure_code=None,
                )
                session.add(row)
                session.flush()
                for ordinal, member in enumerate(version.members):
                    session.add(
                        KnowledgeBaseProfileIndexMemberRow(
                            profile_index_version_id=version.profile_index_version_id,
                            kb_id=member.kb_id,
                            profile_version_id=member.profile_version_id,
                            ordinal=ordinal,
                        )
                    )
                session.flush()
                row.status = version.status
                row.artifact_hash = version.artifact_hash
                row.ready_at = _iso(version.ready_at)
                row.failure_code = version.failure_code
                session.commit()
                return version
            except KnowledgeBaseActivationAuthorizationDenied:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                existing = self.get_profile_index_version(candidate.profile_index_version_id)
                if existing is not None and _profile_index_candidate_matches(existing, candidate):
                    return existing
                raise KnowledgeBaseVersionStoreConflict(
                    "profile index version conflicts with existing content"
                ) from exc
            except Exception:
                session.rollback()
                raise

    def get_profile_index_version(
        self, profile_index_version_id: str
    ) -> KnowledgeBaseProfileIndexVersion | None:
        with self._sessions() as session:
            return _load_profile_index_version(session, profile_index_version_id)

    def add_release(self, kb_id: str, release: KnowledgeBaseRelease) -> None:
        _require_owner(kb_id, release.kb_id)
        existing = self.get_release(kb_id, release.release_id)
        if _idempotent(existing, release, "release"):
            return
        content = self.get_content_version(kb_id, release.content_version_id)
        document_index = self.get_document_index_version(kb_id, release.document_index_version_id)
        table_index = self.get_table_fact_index_version(kb_id, release.table_fact_index_version_id)
        profile = self.get_profile_version(kb_id, release.profile_version_id)
        profile_index = self.get_profile_index_version(release.profile_index_version_id)
        if any(
            item is None for item in (content, document_index, table_index, profile, profile_index)
        ):
            raise KnowledgeBaseVersionStoreConflict("release binding not found")
        if release.status == "ready":
            validate_release_bindings(
                release=release,
                content_version=content,
                document_index_version=document_index,
                table_fact_index_version=table_index,
                profile_version=profile,
                profile_index_version=profile_index,
            )
        else:
            validate_release_reference_bindings(
                release=release,
                content_version=content,
                document_index_version=document_index,
                table_fact_index_version=table_index,
                profile_version=profile,
                profile_index_version=profile_index,
            )
        with self._sessions() as session:
            session.add(
                KnowledgeBaseReleaseRow(
                    kb_id=kb_id,
                    release_id=release.release_id,
                    schema_version=release.schema_version,
                    release_number=release.release_number,
                    status=release.status,
                    content_version_id=release.content_version_id,
                    document_index_version_id=release.document_index_version_id,
                    table_fact_index_version_id=release.table_fact_index_version_id,
                    profile_version_id=release.profile_version_id,
                    profile_index_version_id=release.profile_index_version_id,
                    manifest_hash=release.manifest_hash,
                    created_at=release.created_at.isoformat(),
                    ready_at=_iso(release.ready_at),
                    retain_until=release.retain_until.isoformat(),
                    failure_code=release.failure_code,
                )
            )
            _commit_or_resolve(
                session,
                lambda: self.get_release(kb_id, release.release_id),
                release,
                "release",
            )

    def add_release_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseReleaseCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseRelease:
        """Authorize, allocate the per-KB number, and persist one terminal Release."""

        _require_owner(kb_id, candidate.kb_id)
        candidate_baseline = candidate.ready_at or candidate.created_at
        if candidate.retain_until < candidate_baseline + timedelta(days=360):
            raise KnowledgeBaseVersionStoreConflict("release candidate retention is too short")
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                _revalidate_workflow_authorization(
                    session,
                    kb_id=kb_id,
                    action="build_release",
                    authorization=authorization,
                    expected_state=expected_state,
                    current_time=_utc_datetime(self._clock()),
                )
                existing = _load_release(session, kb_id, candidate.release_id)
                if existing is not None:
                    if _release_candidate_matches(existing, candidate):
                        session.rollback()
                        return existing
                    raise KnowledgeBaseVersionStoreConflict("release candidate ID conflict")

                next_release_number = (
                    int(
                        session.scalar(
                            select(func.max(KnowledgeBaseReleaseRow.release_number)).where(
                                KnowledgeBaseReleaseRow.kb_id == kb_id
                            )
                        )
                        or 0
                    )
                    + 1
                )
                release = candidate.numbered(next_release_number)
                content = _load_content_version(session, kb_id, release.content_version_id)
                document_index = _load_document_index_version(
                    session,
                    kb_id,
                    release.document_index_version_id,
                )
                table_index = _load_table_fact_index_version(
                    session,
                    kb_id,
                    release.table_fact_index_version_id,
                )
                profile = _load_profile_version(session, kb_id, release.profile_version_id)
                profile_index = _load_profile_index_version(
                    session,
                    release.profile_index_version_id,
                )
                if any(
                    item is None
                    for item in (content, document_index, table_index, profile, profile_index)
                ):
                    raise KnowledgeBaseVersionStoreConflict("release binding not found")
                if release.status == "ready":
                    validate_release_bindings(
                        release=release,
                        content_version=content,
                        document_index_version=document_index,
                        table_fact_index_version=table_index,
                        profile_version=profile,
                        profile_index_version=profile_index,
                    )
                else:
                    validate_release_reference_bindings(
                        release=release,
                        content_version=content,
                        document_index_version=document_index,
                        table_fact_index_version=table_index,
                        profile_version=profile,
                        profile_index_version=profile_index,
                    )
                session.add(_release_row(release))
                session.commit()
                return release
            except KnowledgeBaseActivationAuthorizationDenied:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseVersionStoreConflict(
                    "release number or binding conflict"
                ) from exc
            except Exception:
                session.rollback()
                raise

    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseReleaseRow, (kb_id, release_id))
            if row is None:
                return None
            release = KnowledgeBaseRelease(
                schema_version=row.schema_version,
                release_id=row.release_id,
                kb_id=row.kb_id,
                release_number=row.release_number,
                status=row.status,
                content_version_id=row.content_version_id,
                document_index_version_id=row.document_index_version_id,
                table_fact_index_version_id=row.table_fact_index_version_id,
                profile_version_id=row.profile_version_id,
                profile_index_version_id=row.profile_index_version_id,
                created_at=row.created_at,
                ready_at=row.ready_at,
                retain_until=row.retain_until,
                failure_code=row.failure_code,
            )
            if release.manifest_hash != row.manifest_hash:
                raise KnowledgeBaseVersionStoreConflict("release manifest hash mismatch")
            return release

    def get_active_release(self, kb_id: str) -> KnowledgeBaseRelease | None:
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None or kb.status != "active":
                return None
            if kb.migration_state == "legacy" and kb.active_release_id is None:
                return None
            if kb.migration_state != "release_v1" or kb.active_release_id is None:
                raise KnowledgeBaseVersionStoreConflict("active release pointer state is invalid")
            active_release_id = kb.active_release_id
        release = self.get_release(kb_id, active_release_id)
        if release is None:
            raise KnowledgeBaseVersionStoreConflict("active release binding not found")
        if release.status != "ready":
            raise KnowledgeBaseVersionStoreConflict("active release must be ready")
        return release

    def list_releases(
        self,
        kb_id: str,
        *,
        limit: int,
    ) -> tuple[KnowledgeBaseRelease, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(KnowledgeBaseReleaseRow)
                .where(KnowledgeBaseReleaseRow.kb_id == kb_id)
                .order_by(
                    KnowledgeBaseReleaseRow.release_number.desc(),
                    KnowledgeBaseReleaseRow.release_id,
                )
                .limit(limit)
            ).all()
            releases = tuple(_to_release(row) for row in rows)
            for release, row in zip(releases, rows, strict=True):
                if release.manifest_hash != row.manifest_hash:
                    raise KnowledgeBaseVersionStoreConflict("release manifest hash mismatch")
            return releases

    def list_activation_events(
        self,
        kb_id: str,
        *,
        limit: int,
    ) -> tuple[KnowledgeBaseActivationEvent, ...]:
        with self._sessions() as session:
            rows = session.scalars(
                select(KnowledgeBaseActivationEventRow)
                .where(KnowledgeBaseActivationEventRow.kb_id == kb_id)
                .order_by(
                    KnowledgeBaseActivationEventRow.occurred_at.desc(),
                    KnowledgeBaseActivationEventRow.activation_event_id.desc(),
                )
                .limit(limit)
            ).all()
            return tuple(_to_activation_event(row) for row in rows)

    def get_activation_event(
        self, kb_id: str, activation_event_id: str
    ) -> KnowledgeBaseActivationEvent | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseActivationEventRow, (kb_id, activation_event_id))
            return _to_activation_event(row) if row is not None else None

    def activate_release_cas(
        self,
        kb_id: str,
        event: KnowledgeBaseActivationEvent,
        *,
        expected_active_release_id: str | None,
        authorization: KnowledgeBaseReleaseAuthorizationBinding,
    ) -> KnowledgeBaseActivationEvent:
        """Revalidate mutable state and switch the pointer in one write transaction."""

        if event.kb_id != kb_id or event.previous_release_id != expected_active_release_id:
            raise KnowledgeBaseActivationConflict()
        if event.retain_until < event.occurred_at + timedelta(days=360):
            raise KnowledgeBaseActivationValidationError(
                "KNOWLEDGE_BASE_ACTIVATION_RETENTION_TOO_SHORT"
            )
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                kb = session.get(KnowledgeBaseRow, kb_id)
                if kb is None or kb.status != "active":
                    raise KnowledgeBaseNotFoundError()
                if kb.emergency_disabled:
                    raise KnowledgeBaseEmergencyDisabledError()
                _revalidate_release_authorization(
                    session,
                    kb=kb,
                    event=event,
                    authorization=authorization,
                    current_time=_utc_datetime(self._clock()),
                )
                if (
                    kb.active_release_id != expected_active_release_id
                    or kb.row_version != event.expected_row_version
                ):
                    raise KnowledgeBaseActivationConflict()
                if expected_active_release_id is None:
                    if kb.migration_state != "legacy":
                        raise KnowledgeBaseActivationConflict()
                elif kb.migration_state != "release_v1":
                    raise KnowledgeBaseActivationConflict()

                try:
                    release = _load_release_for_activation(session, kb_id, event.release_id)
                    _validate_activation_lineage(session, release)
                except KnowledgeBaseActivationValidationError:
                    raise
                except ValueError as exc:
                    raise KnowledgeBaseActivationValidationError(
                        "KNOWLEDGE_BASE_RELEASE_BINDING_INVALID"
                    ) from exc
                if event.action == "rollback":
                    prior_activation_event_id = session.scalar(
                        select(KnowledgeBaseActivationEventRow.activation_event_id)
                        .where(
                            KnowledgeBaseActivationEventRow.kb_id == kb_id,
                            KnowledgeBaseActivationEventRow.release_id == event.release_id,
                        )
                        .limit(1)
                    )
                    if prior_activation_event_id is None:
                        raise KnowledgeBaseActivationValidationError(
                            "KNOWLEDGE_BASE_ROLLBACK_TARGET_NOT_PREVIOUSLY_ACTIVE"
                        )

                kb.active_release_id = release.release_id
                kb.migration_state = "release_v1"
                kb.row_version = event.resulting_row_version
                kb.updated_at = event.occurred_at.isoformat()
                session.add(_activation_event_row(event))
                session.add(
                    OutboxRow(
                        kind="release_op",
                        payload_json=_activation_audit_payload(event),
                        created_at=event.occurred_at.isoformat(),
                        attempts=0,
                    )
                )
                session.commit()
                return event
            except (
                KnowledgeBaseActivationConflict,
                KnowledgeBaseActivationValidationError,
                KnowledgeBaseEmergencyDisabledError,
                KnowledgeBaseNotFoundError,
                KnowledgeBaseActivationAuthorizationDenied,
            ):
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseActivationConflict() from exc
            except OperationalError as exc:
                session.rollback()
                raise KnowledgeBaseActivationTemporaryError() from exc
            except Exception:
                session.rollback()
                raise

    def import_baseline_cas(
        self,
        plan: BaselineImportPlanV1,
        *,
        documents: tuple[KnowledgeBaseDocument, ...],
        revisions: tuple[DocumentRevision, ...],
        content_version: KnowledgeBaseContentVersion,
    ) -> KnowledgeBaseContentVersion:
        """Atomically import only a verified legacy content baseline."""

        _require_baseline_payload(plan, documents, revisions, content_version)
        with self._sessions() as session:
            try:
                _begin_immediate(session)
                existing = _load_content_version(session, plan.kb_id, plan.content_version_id)
                if existing is not None:
                    _require_existing_baseline(
                        session,
                        plan,
                        existing,
                    )
                    session.rollback()
                    return existing

                kb = session.get(KnowledgeBaseRow, plan.kb_id)
                if kb is None or kb.status != "active":
                    raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_KB_NOT_ACTIVE")
                if kb.emergency_disabled:
                    raise KnowledgeBaseBaselineError(
                        "KNOWLEDGE_BASE_BASELINE_KB_EMERGENCY_DISABLED"
                    )
                if (
                    kb.migration_state != "legacy"
                    or kb.active_release_id is not None
                    or kb.row_version != plan.expected_kb_row_version
                ):
                    raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_KB_DRIFT")
                if _baseline_lineage_exists(session, plan.kb_id):
                    raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PARTIAL_LINEAGE")
                _require_baseline_source_rows(session, plan)

                for document in documents:
                    session.add(_baseline_document_row(document))
                session.flush()
                for revision in revisions:
                    session.add(_baseline_revision_row(revision))
                session.flush()
                content_row = KnowledgeBaseContentVersionRow(
                    kb_id=plan.kb_id,
                    content_version_id=content_version.content_version_id,
                    schema_version=content_version.schema_version,
                    version=content_version.version,
                    status="building",
                    manifest_hash=content_version.manifest_hash,
                    created_at=content_version.created_at.isoformat(),
                    retain_until=content_version.retain_until.isoformat(),
                    failure_code=None,
                )
                session.add(content_row)
                session.flush()
                for ordinal, item in enumerate(content_version.manifest):
                    session.add(
                        KnowledgeBaseContentManifestItemRow(
                            kb_id=plan.kb_id,
                            content_version_id=content_version.content_version_id,
                            document_id=item.document_id,
                            revision_id=item.revision_id,
                            revision_number=item.revision_number,
                            content_hash=item.content_hash,
                            display_name=item.display_name,
                            enabled=item.enabled,
                            ordinal=ordinal,
                        )
                    )
                session.flush()
                content_row.status = "ready"
                session.commit()
                return content_version
            except KnowledgeBaseBaselineError:
                session.rollback()
                raise
            except IntegrityError as exc:
                session.rollback()
                with self._sessions() as replay_session:
                    existing = _load_content_version(
                        replay_session,
                        plan.kb_id,
                        plan.content_version_id,
                    )
                    if existing is not None:
                        _require_existing_baseline(
                            replay_session,
                            plan,
                            existing,
                        )
                        return existing
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_COMMIT_CONFLICT") from exc
            except OperationalError as exc:
                session.rollback()
                raise KnowledgeBaseBaselineError(
                    "KNOWLEDGE_BASE_BASELINE_TEMPORARY_FAILURE"
                ) from exc
            except Exception:
                session.rollback()
                raise

    def create(self, kb_id: str, job: KnowledgeBaseChangeJob) -> KnowledgeBaseChangeJob:
        _require_owner(kb_id, job.kb_id)
        existing = self.get(kb_id, job.change_job_id)
        if existing is not None:
            if existing == job:
                return existing
            raise KnowledgeBaseVersionStoreConflict("change job ID conflict")
        by_key = self.get_by_idempotency_key(kb_id, job.idempotency_key)
        if by_key is not None:
            if by_key == job:
                return by_key
            raise KnowledgeBaseVersionStoreConflict("change job idempotency conflict")
        with self._sessions() as session:
            session.add(
                KnowledgeBaseChangeJobRow(
                    kb_id=kb_id,
                    change_job_id=job.change_job_id,
                    schema_version=job.schema_version,
                    idempotency_key=job.idempotency_key,
                    status=job.status,
                    change_json=job.change.model_dump(mode="json"),
                    attempt_count=job.attempt_count,
                    max_attempts=job.max_attempts,
                    base_content_version_id=job.base_content_version_id,
                    result_content_version_id=job.result_content_version_id,
                    created_at=job.created_at.isoformat(),
                    updated_at=job.updated_at.isoformat(),
                    started_at=_iso(job.started_at),
                    completed_at=_iso(job.completed_at),
                    error_json=job.error.model_dump(mode="json") if job.error else None,
                )
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                by_id = self.get(kb_id, job.change_job_id)
                by_key = self.get_by_idempotency_key(kb_id, job.idempotency_key)
                if by_id == job or by_key == job:
                    return job
                raise KnowledgeBaseVersionStoreConflict("change job idempotency conflict") from exc
        return job

    def get(self, kb_id: str, change_job_id: str) -> KnowledgeBaseChangeJob | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            return _to_change_job(row) if row is not None else None

    def get_by_idempotency_key(
        self, kb_id: str, idempotency_key: str
    ) -> KnowledgeBaseChangeJob | None:
        with self._sessions() as session:
            row = session.scalars(
                select(KnowledgeBaseChangeJobRow).where(
                    KnowledgeBaseChangeJobRow.kb_id == kb_id,
                    KnowledgeBaseChangeJobRow.idempotency_key == idempotency_key,
                )
            ).first()
            return _to_change_job(row) if row is not None else None


def _to_change_job(row: KnowledgeBaseChangeJobRow) -> KnowledgeBaseChangeJob:
    return KnowledgeBaseChangeJob(
        schema_version=row.schema_version,
        change_job_id=row.change_job_id,
        kb_id=row.kb_id,
        idempotency_key=row.idempotency_key,
        status=row.status,
        change=row.change_json,
        attempt_count=row.attempt_count,
        max_attempts=row.max_attempts,
        base_content_version_id=row.base_content_version_id,
        result_content_version_id=row.result_content_version_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
        error=row.error_json,
    )


def _require_baseline_payload(
    plan: BaselineImportPlanV1,
    documents: tuple[KnowledgeBaseDocument, ...],
    revisions: tuple[DocumentRevision, ...],
    content_version: KnowledgeBaseContentVersion,
) -> None:
    items = plan.items
    if len(documents) != len(items) or len(revisions) != len(items):
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BINDING_INVALID")
    if (
        content_version.kb_id != plan.kb_id
        or content_version.content_version_id != plan.content_version_id
        or content_version.version != 1
        or content_version.status != "ready"
        or content_version.failure_code is not None
        or content_version.retain_until < content_version.created_at + timedelta(days=360)
    ):
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BINDING_INVALID")
    expected_manifest = tuple(
        ContentVersionManifestItem(
            document_id=item.document_id,
            revision_id=item.revision_id,
            revision_number=1,
            content_hash=item.content_hash,
            display_name=item.display_name,
            enabled=True,
        )
        for item in items
    )
    if content_version.manifest != expected_manifest:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BINDING_INVALID")
    for item, document, revision in zip(items, documents, revisions, strict=True):
        if (
            document.kb_id != plan.kb_id
            or document.document_id != item.document_id
            or document.created_at != content_version.created_at
            or document.tombstoned_at is not None
            or document.emergency_disabled
            or revision.kb_id != plan.kb_id
            or revision.document_id != item.document_id
            or revision.revision_id != item.revision_id
            or revision.revision_number != 1
            or revision.content_hash != item.content_hash
            or revision.byte_size != item.byte_size
            or revision.media_type != item.media_type
            or revision.storage_ref != f"sha256/{item.content_hash[:2]}/{item.content_hash}"
            or revision.created_at != content_version.created_at
            or revision.retain_until != content_version.retain_until
        ):
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BINDING_INVALID")


def _require_baseline_source_rows(session: object, plan: BaselineImportPlanV1) -> None:
    rows = session.scalars(
        select(IngestionJobRow)
        .where(IngestionJobRow.kb_id == plan.kb_id)
        .order_by(IngestionJobRow.file_id)
    ).all()
    if len(rows) != len(plan.items):
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")
    for row, item in zip(rows, plan.items, strict=True):
        source_time = _parse_aware_datetime(row.updated_at or row.created_at)
        if (
            row.job_id != item.job_id
            or row.file_id != item.document_id
            or row.file_name != item.display_name
            or (row.content_type or "application/octet-stream") != item.media_type
            or row.content_hash != item.content_hash
            or row.status != "ready"
            or row.enabled is not True
            or source_time != item.source_updated_at
        ):
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")


def _baseline_lineage_exists(session: object, kb_id: str) -> bool:
    scoped_types = (
        KnowledgeBaseDocumentRow,
        DocumentRevisionRow,
        KnowledgeBaseContentVersionRow,
        KnowledgeBaseTableFactIndexVersionRow,
        KnowledgeBaseProfileDraftRow,
        KnowledgeBaseProfileVersionRow,
        KnowledgeBaseReleaseRow,
        KnowledgeBaseActivationEventRow,
        KnowledgeBaseChangeJobRow,
    )
    for row_type in scoped_types:
        if session.scalars(select(row_type).where(row_type.kb_id == kb_id).limit(1)).first():
            return True
    document_index = session.scalars(
        select(IndexVersionRow)
        .where(
            IndexVersionRow.kb_id == kb_id,
            IndexVersionRow.schema_version == _DOCUMENT_INDEX_SCHEMA,
        )
        .limit(1)
    ).first()
    profile_member = session.scalars(
        select(KnowledgeBaseProfileIndexMemberRow)
        .where(KnowledgeBaseProfileIndexMemberRow.kb_id == kb_id)
        .limit(1)
    ).first()
    return document_index is not None or profile_member is not None


def _require_existing_baseline(
    session: object,
    plan: BaselineImportPlanV1,
    existing: KnowledgeBaseContentVersion,
) -> None:
    expected_manifest = tuple(
        ContentVersionManifestItem(
            document_id=item.document_id,
            revision_id=item.revision_id,
            revision_number=1,
            content_hash=item.content_hash,
            display_name=item.display_name,
            enabled=True,
        )
        for item in plan.items
    )
    if (
        existing.kb_id != plan.kb_id
        or existing.content_version_id != plan.content_version_id
        or existing.version != 1
        or existing.status != "ready"
        or existing.failure_code is not None
        or existing.retain_until < existing.created_at + timedelta(days=360)
        or existing.manifest != expected_manifest
    ):
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
    for item in plan.items:
        row = session.get(
            KnowledgeBaseDocumentRow,
            (plan.kb_id, item.document_id),
        )
        if row is None:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
        document = _to_baseline_document(row)
        revision_row = session.get(
            DocumentRevisionRow,
            (plan.kb_id, item.revision_id),
        )
        if revision_row is None:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
        revision = _to_baseline_revision(revision_row)
        if (
            document.kb_id != plan.kb_id
            or document.document_id != item.document_id
            or document.created_at != existing.created_at
            or document.tombstoned_at is not None
            or document.emergency_disabled
            or revision.kb_id != plan.kb_id
            or revision.document_id != item.document_id
            or revision.revision_id != item.revision_id
            or revision.revision_number != 1
            or revision.content_hash != item.content_hash
            or revision.byte_size != item.byte_size
            or revision.media_type != item.media_type
            or revision.storage_ref != f"sha256/{item.content_hash[:2]}/{item.content_hash}"
            or revision.created_at != existing.created_at
            or revision.retain_until != existing.retain_until
        ):
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")


def _load_content_version(
    session: object,
    kb_id: str,
    content_version_id: str,
) -> KnowledgeBaseContentVersion | None:
    row = session.get(KnowledgeBaseContentVersionRow, (kb_id, content_version_id))
    if row is None:
        return None
    item_rows = session.scalars(
        select(KnowledgeBaseContentManifestItemRow)
        .where(
            KnowledgeBaseContentManifestItemRow.kb_id == kb_id,
            KnowledgeBaseContentManifestItemRow.content_version_id == content_version_id,
        )
        .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
    ).all()
    version = KnowledgeBaseContentVersion(
        schema_version=row.schema_version,
        content_version_id=row.content_version_id,
        kb_id=row.kb_id,
        version=row.version,
        status=row.status,
        manifest=tuple(
            ContentVersionManifestItem(
                document_id=item.document_id,
                revision_id=item.revision_id,
                revision_number=item.revision_number,
                content_hash=item.content_hash,
                display_name=item.display_name,
                enabled=item.enabled,
            )
            for item in item_rows
        ),
        created_at=row.created_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )
    if version.manifest_hash != row.manifest_hash:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
    return version


def _baseline_document_row(document: KnowledgeBaseDocument) -> KnowledgeBaseDocumentRow:
    return KnowledgeBaseDocumentRow(
        kb_id=document.kb_id,
        document_id=document.document_id,
        schema_version=document.schema_version,
        created_at=document.created_at.isoformat(),
        tombstoned_at=None,
        emergency_disabled=False,
    )


def _baseline_revision_row(revision: DocumentRevision) -> DocumentRevisionRow:
    return DocumentRevisionRow(
        kb_id=revision.kb_id,
        revision_id=revision.revision_id,
        document_id=revision.document_id,
        schema_version=revision.schema_version,
        revision_number=revision.revision_number,
        content_hash=revision.content_hash,
        byte_size=revision.byte_size,
        media_type=revision.media_type,
        storage_ref=revision.storage_ref,
        created_at=revision.created_at.isoformat(),
        retain_until=revision.retain_until.isoformat(),
    )


def _to_baseline_document(row: KnowledgeBaseDocumentRow) -> KnowledgeBaseDocument:
    return KnowledgeBaseDocument(
        schema_version=row.schema_version,
        document_id=row.document_id,
        kb_id=row.kb_id,
        created_at=row.created_at,
        tombstoned_at=row.tombstoned_at,
        emergency_disabled=row.emergency_disabled,
    )


def _to_baseline_revision(row: DocumentRevisionRow) -> DocumentRevision:
    return DocumentRevision(
        schema_version=row.schema_version,
        revision_id=row.revision_id,
        document_id=row.document_id,
        kb_id=row.kb_id,
        revision_number=row.revision_number,
        content_hash=row.content_hash,
        byte_size=row.byte_size,
        media_type=row.media_type,
        storage_ref=row.storage_ref,
        created_at=row.created_at,
        retain_until=row.retain_until,
    )


def _parse_aware_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")
    return parsed


def _load_release_for_activation(
    session: object,
    kb_id: str,
    release_id: str,
) -> KnowledgeBaseRelease:
    row = session.get(KnowledgeBaseReleaseRow, (kb_id, release_id))
    if row is None:
        raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_NOT_FOUND")
    release = _to_release(row)
    if release.manifest_hash != row.manifest_hash:
        raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_BINDING_INVALID")
    return release


def _load_document_index_version(
    session: object,
    kb_id: str,
    document_index_version_id: str,
) -> KnowledgeBaseDocumentIndexVersion | None:
    row = session.get(IndexVersionRow, document_index_version_id)
    if row is None or row.kb_id != kb_id or row.schema_version != _DOCUMENT_INDEX_SCHEMA:
        return None
    return KnowledgeBaseDocumentIndexVersion(
        schema_version=row.schema_version,
        document_index_version_id=row.index_id,
        kb_id=row.kb_id,
        content_version_id=row.content_version_id,
        version=row.version,
        status=row.status,
        content_manifest_hash=row.content_manifest_hash,
        artifact_hash=row.artifact_hash,
        embedding_fingerprint=row.embedding_fingerprint,
        chunk_count=row.chunk_count,
        created_at=row.created_at,
        ready_at=row.ready_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )


def _load_table_fact_index_version(
    session: object,
    kb_id: str,
    table_fact_index_version_id: str,
) -> KnowledgeBaseTableFactIndexVersion | None:
    row = session.get(
        KnowledgeBaseTableFactIndexVersionRow,
        (kb_id, table_fact_index_version_id),
    )
    if row is None:
        return None
    return KnowledgeBaseTableFactIndexVersion(
        schema_version=row.schema_version,
        table_fact_index_version_id=row.table_fact_index_version_id,
        kb_id=row.kb_id,
        content_version_id=row.content_version_id,
        version=row.version,
        status=row.status,
        content_manifest_hash=row.content_manifest_hash,
        artifact_hash=row.artifact_hash,
        fact_count=row.fact_count,
        created_at=row.created_at,
        ready_at=row.ready_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )


def _load_profile_draft(
    session: object,
    kb_id: str,
    profile_draft_id: str,
) -> KnowledgeBaseProfileDraft | None:
    row = session.get(KnowledgeBaseProfileDraftRow, (kb_id, profile_draft_id))
    if row is None:
        return None
    return KnowledgeBaseProfileDraft(
        schema_version=row.schema_version,
        profile_draft_id=row.profile_draft_id,
        kb_id=row.kb_id,
        name=row.name,
        description=row.description,
        routing_terms=tuple(row.routing_terms_json),
        business_domains=tuple(row.business_domains_json),
        entity_types=tuple(row.entity_types_json),
        created_at=row.created_at,
        created_by=row.created_by,
    )


def _load_profile_version(
    session: object,
    kb_id: str,
    profile_version_id: str,
) -> KnowledgeBaseProfileVersion | None:
    row = session.get(KnowledgeBaseProfileVersionRow, (kb_id, profile_version_id))
    if row is None:
        return None
    return KnowledgeBaseProfileVersion(
        schema_version=row.schema_version,
        profile_version_id=row.profile_version_id,
        kb_id=row.kb_id,
        version=row.version,
        name=row.name,
        description=row.description,
        routing_terms=tuple(row.routing_terms_json),
        business_domains=tuple(row.business_domains_json),
        entity_types=tuple(row.entity_types_json),
        approved_by=row.approved_by,
        approved_at=row.approved_at,
        retain_until=row.retain_until,
    )


def _load_release(
    session: object,
    kb_id: str,
    release_id: str,
) -> KnowledgeBaseRelease | None:
    row = session.get(KnowledgeBaseReleaseRow, (kb_id, release_id))
    if row is None:
        return None
    release = _to_release(row)
    if release.manifest_hash != row.manifest_hash:
        raise KnowledgeBaseVersionStoreConflict("release manifest hash mismatch")
    return release


def _revalidate_workflow_authorization(
    session: object,
    *,
    kb_id: str,
    action: str,
    authorization: KnowledgeBaseWorkflowAuthorizationBinding,
    expected_state: KnowledgeBaseWorkflowExpectedState,
    current_time: datetime,
) -> KnowledgeBaseRow:
    """Re-open exact session, formal capability/owner, and KB head under the write lock."""

    if (
        not isinstance(authorization, KnowledgeBaseWorkflowAuthorizationBinding)
        or authorization.kb_id != kb_id
        or authorization.action != action
        or authorization.credential_kind != "auth_session"
        or authorization.auth_session_id is None
        or not isinstance(expected_state, KnowledgeBaseWorkflowExpectedState)
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    user = session.get(UserRow, authorization.actor_id)
    auth_session = session.get(AuthSessionRow, authorization.auth_session_id)
    if (
        user is None
        or not user.is_active
        or auth_session is None
        or auth_session.user_id != authorization.actor_id
        or auth_session.revoked_at is not None
        or _utc_datetime(auth_session.expires_at) <= current_time
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    kb = session.get(KnowledgeBaseRow, kb_id)
    if kb is None or kb.status != "active":
        raise KnowledgeBaseNotFoundError()
    if kb.emergency_disabled:
        raise KnowledgeBaseEmergencyDisabledError()
    if (
        not _user_has_capability(
            session, authorization.actor_id, "knowledge.release.manage", current_time
        )
        and kb.owner_actor_id != authorization.actor_id
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    if (
        kb.active_release_id != expected_state.active_release_id
        or kb.row_version != expected_state.row_version
        or (kb.active_release_id is None and kb.migration_state != "legacy")
        or (kb.active_release_id is not None and kb.migration_state != "release_v1")
    ):
        raise KnowledgeBaseVersionStoreConflict("knowledge base workflow head conflict")
    return kb


def _revalidate_release_authorization(
    session: object,
    *,
    kb: KnowledgeBaseRow,
    event: KnowledgeBaseActivationEvent,
    authorization: KnowledgeBaseReleaseAuthorizationBinding,
    current_time: datetime,
) -> None:
    """Re-open mutable identity, formal capability, and owner inside the write lock."""

    if (
        not isinstance(authorization, KnowledgeBaseReleaseAuthorizationBinding)
        or authorization.actor_id != event.actor_id
        or authorization.action != event.action
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    if authorization.credential_kind == "legacy_api_key":
        raise KnowledgeBaseActivationAuthorizationDenied()
    auth_session_id = authorization.auth_session_id
    if auth_session_id is None:
        raise KnowledgeBaseActivationAuthorizationDenied()
    user = session.get(UserRow, authorization.actor_id)
    auth_session = session.get(AuthSessionRow, auth_session_id)
    if (
        user is None
        or not user.is_active
        or auth_session is None
        or auth_session.user_id != authorization.actor_id
        or auth_session.revoked_at is not None
        or _utc_datetime(auth_session.expires_at) <= current_time
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    if (
        not _user_has_capability(
            session, authorization.actor_id, "knowledge.release.activate", current_time
        )
        and kb.owner_actor_id != authorization.actor_id
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()


def _utc_datetime(value: object) -> datetime:
    if not isinstance(value, datetime):
        raise KnowledgeBaseActivationAuthorizationDenied()
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _revalidate_profile_index_authorization(
    session: object,
    *,
    authorization: KnowledgeBaseProfileIndexAuthorizationBinding,
    current_time: datetime,
) -> None:
    """Require the exact current formal Capability while the global write lock is held."""

    if (
        not isinstance(authorization, KnowledgeBaseProfileIndexAuthorizationBinding)
        or authorization.action != "build_profile_index"
        or authorization.credential_kind != "auth_session"
        or authorization.auth_session_id is None
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    user = session.get(UserRow, authorization.actor_id)
    auth_session = session.get(AuthSessionRow, authorization.auth_session_id)
    if (
        user is None
        or not user.is_active
        or auth_session is None
        or auth_session.user_id != authorization.actor_id
        or auth_session.revoked_at is not None
        or _utc_datetime(auth_session.expires_at) <= current_time
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()
    if not _user_has_capability(
        session, authorization.actor_id, "knowledge.release.manage", current_time
    ):
        raise KnowledgeBaseActivationAuthorizationDenied()


def _user_has_capability(
    session: object,
    user_id: str,
    capability_key: str,
    current_time: datetime,
) -> bool:
    """Resolve one formal effective Capability under the caller's write lock."""

    statement = (
        select(RoleCapabilityRow.capability_key)
        .join(RoleRow, RoleRow.role_id == RoleCapabilityRow.role_id)
        .join(UserRoleAssignmentRow, UserRoleAssignmentRow.role_id == RoleRow.role_id)
        .where(
            UserRoleAssignmentRow.user_id == user_id,
            RoleCapabilityRow.capability_key == capability_key,
            RoleRow.status == "ACTIVE",
            (UserRoleAssignmentRow.valid_from.is_(None))
            | (UserRoleAssignmentRow.valid_from <= current_time),
            (UserRoleAssignmentRow.valid_until.is_(None))
            | (UserRoleAssignmentRow.valid_until > current_time),
        )
        .limit(1)
    )
    return session.scalar(statement) is not None


def _load_profile_index_version(
    session: object,
    profile_index_version_id: str,
) -> KnowledgeBaseProfileIndexVersion | None:
    row = session.get(KnowledgeBaseProfileIndexVersionRow, profile_index_version_id)
    if row is None:
        return None
    members = session.scalars(
        select(KnowledgeBaseProfileIndexMemberRow)
        .where(
            KnowledgeBaseProfileIndexMemberRow.profile_index_version_id == profile_index_version_id
        )
        .order_by(KnowledgeBaseProfileIndexMemberRow.ordinal)
    ).all()
    return KnowledgeBaseProfileIndexVersion(
        schema_version=row.schema_version,
        profile_index_version_id=row.profile_index_version_id,
        version=row.version,
        status=row.status,
        members=tuple(
            ProfileIndexMember(
                kb_id=member.kb_id,
                profile_version_id=member.profile_version_id,
            )
            for member in members
        ),
        artifact_hash=row.artifact_hash,
        embedding_fingerprint=row.embedding_fingerprint,
        created_at=row.created_at,
        ready_at=row.ready_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )


def _profile_index_candidate_matches(
    version: KnowledgeBaseProfileIndexVersion,
    candidate: KnowledgeBaseProfileIndexCandidate,
) -> bool:
    return (
        version.profile_index_version_id == candidate.profile_index_version_id
        and version.status == candidate.status
        and version.members == candidate.members
        and version.artifact_hash == candidate.artifact_hash
        and version.embedding_fingerprint == candidate.embedding_fingerprint
        and version.created_at == candidate.created_at
        and version.ready_at == candidate.ready_at
        and version.retain_until == candidate.retain_until
        and version.failure_code == candidate.failure_code
    )


def _validate_activation_lineage(session: object, release: KnowledgeBaseRelease) -> None:
    content_row = session.get(
        KnowledgeBaseContentVersionRow,
        (release.kb_id, release.content_version_id),
    )
    document_index_row = session.get(IndexVersionRow, release.document_index_version_id)
    table_index_row = session.get(
        KnowledgeBaseTableFactIndexVersionRow,
        (release.kb_id, release.table_fact_index_version_id),
    )
    profile_row = session.get(
        KnowledgeBaseProfileVersionRow,
        (release.kb_id, release.profile_version_id),
    )
    profile_index_row = session.get(
        KnowledgeBaseProfileIndexVersionRow,
        release.profile_index_version_id,
    )
    if any(
        row is None
        for row in (
            content_row,
            document_index_row,
            table_index_row,
            profile_row,
            profile_index_row,
        )
    ):
        raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_BINDING_INVALID")
    if (
        document_index_row.kb_id != release.kb_id
        or document_index_row.schema_version != _DOCUMENT_INDEX_SCHEMA
    ):
        raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_BINDING_INVALID")

    manifest_rows = session.scalars(
        select(KnowledgeBaseContentManifestItemRow)
        .where(
            KnowledgeBaseContentManifestItemRow.kb_id == release.kb_id,
            KnowledgeBaseContentManifestItemRow.content_version_id == release.content_version_id,
        )
        .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
    ).all()
    content = KnowledgeBaseContentVersion(
        schema_version=content_row.schema_version,
        content_version_id=content_row.content_version_id,
        kb_id=content_row.kb_id,
        version=content_row.version,
        status=content_row.status,
        manifest=tuple(
            ContentVersionManifestItem(
                document_id=item.document_id,
                revision_id=item.revision_id,
                revision_number=item.revision_number,
                content_hash=item.content_hash,
                display_name=item.display_name,
                enabled=item.enabled,
            )
            for item in manifest_rows
        ),
        created_at=content_row.created_at,
        retain_until=content_row.retain_until,
        failure_code=content_row.failure_code,
    )
    if content.manifest_hash != content_row.manifest_hash:
        raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_BINDING_INVALID")
    document_index = KnowledgeBaseDocumentIndexVersion(
        schema_version=document_index_row.schema_version,
        document_index_version_id=document_index_row.index_id,
        kb_id=document_index_row.kb_id,
        content_version_id=document_index_row.content_version_id,
        version=document_index_row.version,
        status=document_index_row.status,
        content_manifest_hash=document_index_row.content_manifest_hash,
        artifact_hash=document_index_row.artifact_hash,
        embedding_fingerprint=document_index_row.embedding_fingerprint,
        chunk_count=document_index_row.chunk_count,
        created_at=document_index_row.created_at,
        ready_at=document_index_row.ready_at,
        retain_until=document_index_row.retain_until,
        failure_code=document_index_row.failure_code,
    )
    table_index = KnowledgeBaseTableFactIndexVersion(
        schema_version=table_index_row.schema_version,
        table_fact_index_version_id=table_index_row.table_fact_index_version_id,
        kb_id=table_index_row.kb_id,
        content_version_id=table_index_row.content_version_id,
        version=table_index_row.version,
        status=table_index_row.status,
        content_manifest_hash=table_index_row.content_manifest_hash,
        artifact_hash=table_index_row.artifact_hash,
        fact_count=table_index_row.fact_count,
        created_at=table_index_row.created_at,
        ready_at=table_index_row.ready_at,
        retain_until=table_index_row.retain_until,
        failure_code=table_index_row.failure_code,
    )
    profile = KnowledgeBaseProfileVersion(
        schema_version=profile_row.schema_version,
        profile_version_id=profile_row.profile_version_id,
        kb_id=profile_row.kb_id,
        version=profile_row.version,
        name=profile_row.name,
        description=profile_row.description,
        routing_terms=tuple(profile_row.routing_terms_json),
        business_domains=tuple(profile_row.business_domains_json),
        entity_types=tuple(profile_row.entity_types_json),
        approved_by=profile_row.approved_by,
        approved_at=profile_row.approved_at,
        retain_until=profile_row.retain_until,
    )
    member_rows = session.scalars(
        select(KnowledgeBaseProfileIndexMemberRow)
        .where(
            KnowledgeBaseProfileIndexMemberRow.profile_index_version_id
            == release.profile_index_version_id
        )
        .order_by(KnowledgeBaseProfileIndexMemberRow.ordinal)
    ).all()
    profile_index = KnowledgeBaseProfileIndexVersion(
        schema_version=profile_index_row.schema_version,
        profile_index_version_id=profile_index_row.profile_index_version_id,
        version=profile_index_row.version,
        status=profile_index_row.status,
        members=tuple(
            ProfileIndexMember(
                kb_id=member.kb_id,
                profile_version_id=member.profile_version_id,
            )
            for member in member_rows
        ),
        artifact_hash=profile_index_row.artifact_hash,
        embedding_fingerprint=profile_index_row.embedding_fingerprint,
        created_at=profile_index_row.created_at,
        ready_at=profile_index_row.ready_at,
        retain_until=profile_index_row.retain_until,
        failure_code=profile_index_row.failure_code,
    )
    try:
        validate_release_bindings(
            release=release,
            content_version=content,
            document_index_version=document_index,
            table_fact_index_version=table_index,
            profile_version=profile,
            profile_index_version=profile_index,
        )
    except ValueError as exc:
        raise KnowledgeBaseActivationValidationError(
            "KNOWLEDGE_BASE_RELEASE_BINDING_INVALID"
        ) from exc

    for item in content.manifest:
        document_row = session.get(
            KnowledgeBaseDocumentRow,
            (release.kb_id, item.document_id),
        )
        revision_row = session.get(
            DocumentRevisionRow,
            (release.kb_id, item.revision_id),
        )
        if (
            document_row is None
            or document_row.tombstoned_at is not None
            or document_row.emergency_disabled
        ):
            raise KnowledgeBaseActivationValidationError(
                "KNOWLEDGE_BASE_RELEASE_DOCUMENT_UNAVAILABLE"
            )
        if (
            revision_row is None
            or revision_row.document_id != item.document_id
            or revision_row.revision_number != item.revision_number
            or revision_row.content_hash != item.content_hash
        ):
            raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_BINDING_INVALID")


def _to_release(row: KnowledgeBaseReleaseRow) -> KnowledgeBaseRelease:
    return KnowledgeBaseRelease(
        schema_version=row.schema_version,
        release_id=row.release_id,
        kb_id=row.kb_id,
        release_number=row.release_number,
        status=row.status,
        content_version_id=row.content_version_id,
        document_index_version_id=row.document_index_version_id,
        table_fact_index_version_id=row.table_fact_index_version_id,
        profile_version_id=row.profile_version_id,
        profile_index_version_id=row.profile_index_version_id,
        created_at=row.created_at,
        ready_at=row.ready_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )


def _to_activation_event(row: KnowledgeBaseActivationEventRow) -> KnowledgeBaseActivationEvent:
    return KnowledgeBaseActivationEvent(
        schema_version=row.schema_version,
        activation_event_id=row.activation_event_id,
        kb_id=row.kb_id,
        action=row.action,
        previous_release_id=row.previous_release_id,
        release_id=row.release_id,
        expected_row_version=row.expected_row_version,
        resulting_row_version=row.resulting_row_version,
        actor_id=row.actor_id,
        reason=row.reason,
        occurred_at=row.occurred_at,
        retain_until=row.retain_until,
    )


def _activation_event_row(event: KnowledgeBaseActivationEvent) -> KnowledgeBaseActivationEventRow:
    return KnowledgeBaseActivationEventRow(
        kb_id=event.kb_id,
        activation_event_id=event.activation_event_id,
        schema_version=event.schema_version,
        action=event.action,
        previous_release_id=event.previous_release_id,
        release_id=event.release_id,
        expected_row_version=event.expected_row_version,
        resulting_row_version=event.resulting_row_version,
        actor_id=event.actor_id,
        reason=event.reason,
        occurred_at=event.occurred_at.isoformat(),
        retain_until=event.retain_until.isoformat(),
    )


def _activation_audit_payload(event: KnowledgeBaseActivationEvent) -> dict[str, object]:
    action = event.action
    return {
        "request_id": event.activation_event_id,
        "workspace_trace_id": None,
        "ts": event.occurred_at.isoformat(),
        "db_slot": "knowledge_base_control_plane",
        "query_id": f"knowledge_base_release_{action}",
        "release_id": event.release_id,
        "source_version": event.activation_event_id,
        "query_type": "release_op",
        "slot_keys": ["kb_id", "release_id", "row_version"],
        "row_count": 1,
        "outcome": "ok",
        "reason": (
            "KNOWLEDGE_BASE_RELEASE_ACTIVATED"
            if action == "activate"
            else "KNOWLEDGE_BASE_RELEASE_ROLLED_BACK"
        ),
        "latency_ms": 0,
        "schema_version": 1,
    }


def _begin_immediate(session: object) -> None:
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _require_candidate_index_pair(
    kb_id: str,
    document: KnowledgeBaseDocumentIndexVersion,
    table: KnowledgeBaseTableFactIndexVersion,
) -> None:
    _require_owner(kb_id, document.kb_id)
    _require_owner(kb_id, table.kb_id)
    if (
        document.status not in {"ready", "failed"}
        or table.status != document.status
        or table.content_version_id != document.content_version_id
        or table.content_manifest_hash != document.content_manifest_hash
        or table.version != document.version
        or table.created_at != document.created_at
        or table.ready_at != document.ready_at
        or table.retain_until != document.retain_until
    ):
        raise KnowledgeBaseVersionStoreConflict(
            "candidate index pair must share one terminal content binding"
        )


def _document_index_row(
    kb_id: str,
    version: KnowledgeBaseDocumentIndexVersion,
) -> IndexVersionRow:
    return IndexVersionRow(
        index_id=version.document_index_version_id,
        kb_id=kb_id,
        version=version.version,
        collection=None,
        status=version.status,
        embedding_fingerprint=version.embedding_fingerprint,
        chunk_count=version.chunk_count,
        validation_json=None,
        created_at=version.created_at.isoformat(),
        activated_at=None,
        schema_version=version.schema_version,
        content_version_id=version.content_version_id,
        content_manifest_hash=version.content_manifest_hash,
        artifact_hash=version.artifact_hash,
        ready_at=_iso(version.ready_at),
        retain_until=version.retain_until.isoformat(),
        failure_code=version.failure_code,
    )


def _table_fact_index_row(
    kb_id: str,
    version: KnowledgeBaseTableFactIndexVersion,
) -> KnowledgeBaseTableFactIndexVersionRow:
    return KnowledgeBaseTableFactIndexVersionRow(
        kb_id=kb_id,
        table_fact_index_version_id=version.table_fact_index_version_id,
        schema_version=version.schema_version,
        content_version_id=version.content_version_id,
        version=version.version,
        status=version.status,
        content_manifest_hash=version.content_manifest_hash,
        artifact_hash=version.artifact_hash,
        fact_count=version.fact_count,
        created_at=version.created_at.isoformat(),
        ready_at=_iso(version.ready_at),
        retain_until=version.retain_until.isoformat(),
        failure_code=version.failure_code,
    )


def _profile_draft_row(draft: KnowledgeBaseProfileDraft) -> KnowledgeBaseProfileDraftRow:
    return KnowledgeBaseProfileDraftRow(
        kb_id=draft.kb_id,
        profile_draft_id=draft.profile_draft_id,
        schema_version=draft.schema_version,
        name=draft.name,
        description=draft.description,
        routing_terms_json=list(draft.routing_terms),
        business_domains_json=list(draft.business_domains),
        entity_types_json=list(draft.entity_types),
        created_at=draft.created_at.isoformat(),
        created_by=draft.created_by,
    )


def _profile_version_row(version: KnowledgeBaseProfileVersion) -> KnowledgeBaseProfileVersionRow:
    return KnowledgeBaseProfileVersionRow(
        kb_id=version.kb_id,
        profile_version_id=version.profile_version_id,
        schema_version=version.schema_version,
        version=version.version,
        name=version.name,
        description=version.description,
        routing_terms_json=list(version.routing_terms),
        business_domains_json=list(version.business_domains),
        entity_types_json=list(version.entity_types),
        approved_by=version.approved_by,
        approved_at=version.approved_at.isoformat(),
        retain_until=version.retain_until.isoformat(),
    )


def _release_row(release: KnowledgeBaseRelease) -> KnowledgeBaseReleaseRow:
    return KnowledgeBaseReleaseRow(
        kb_id=release.kb_id,
        release_id=release.release_id,
        schema_version=release.schema_version,
        release_number=release.release_number,
        status=release.status,
        content_version_id=release.content_version_id,
        document_index_version_id=release.document_index_version_id,
        table_fact_index_version_id=release.table_fact_index_version_id,
        profile_version_id=release.profile_version_id,
        profile_index_version_id=release.profile_index_version_id,
        manifest_hash=release.manifest_hash,
        created_at=release.created_at.isoformat(),
        ready_at=_iso(release.ready_at),
        retain_until=release.retain_until.isoformat(),
        failure_code=release.failure_code,
    )


def _number_candidate_index_pair(
    candidate: KnowledgeBaseCandidateIndexPairCandidate,
    version: int,
) -> tuple[KnowledgeBaseDocumentIndexVersion, KnowledgeBaseTableFactIndexVersion]:
    document = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id=candidate.document_index_version_id,
        kb_id=candidate.kb_id,
        content_version_id=candidate.content_version_id,
        version=version,
        status=candidate.status,
        content_manifest_hash=candidate.content_manifest_hash,
        artifact_hash=candidate.document_artifact_hash,
        embedding_fingerprint=candidate.embedding_fingerprint,
        chunk_count=candidate.chunk_count,
        created_at=candidate.created_at,
        ready_at=candidate.ready_at,
        retain_until=candidate.retain_until,
        failure_code=candidate.failure_code,
    )
    table = KnowledgeBaseTableFactIndexVersion(
        table_fact_index_version_id=candidate.table_fact_index_version_id,
        kb_id=candidate.kb_id,
        content_version_id=candidate.content_version_id,
        version=version,
        status=candidate.status,
        content_manifest_hash=candidate.content_manifest_hash,
        artifact_hash=candidate.table_fact_artifact_hash,
        fact_count=candidate.fact_count,
        created_at=candidate.created_at,
        ready_at=candidate.ready_at,
        retain_until=candidate.retain_until,
        failure_code=candidate.failure_code,
    )
    return document, table


def _candidate_pair_matches(
    document: KnowledgeBaseDocumentIndexVersion | None,
    table: KnowledgeBaseTableFactIndexVersion | None,
    candidate: KnowledgeBaseCandidateIndexPairCandidate,
) -> bool:
    if document is None or table is None or document.version != table.version:
        return False
    expected_document, expected_table = _number_candidate_index_pair(
        candidate,
        document.version,
    )
    return document == expected_document and table == expected_table


def _release_candidate_matches(
    release: KnowledgeBaseRelease,
    candidate: KnowledgeBaseReleaseCandidate,
) -> bool:
    return release == candidate.numbered(release.release_number)


def _require_owner(expected_kb_id: str, actual_kb_id: str) -> None:
    if expected_kb_id != actual_kb_id:
        raise ValueError("explicit kb_id does not match the DTO kb_id")


def _iso(value: object | None) -> str | None:
    return value.isoformat() if value is not None else None


def _idempotent(existing: _T | None, expected: _T, label: str) -> bool:
    if existing is None:
        return False
    if existing == expected:
        return True
    raise KnowledgeBaseVersionStoreConflict(f"{label} ID conflict")


def _commit_or_resolve(
    session: object,
    getter: Callable[[], _T | None],
    expected: _T,
    label: str,
) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        _resolve_or_raise(getter, expected, label, exc)


def _resolve_or_raise(
    getter: Callable[[], _T | None],
    expected: _T,
    label: str,
    exc: IntegrityError,
) -> None:
    if getter() == expected:
        return
    raise KnowledgeBaseVersionStoreConflict(f"{label} version or binding conflict") from exc
