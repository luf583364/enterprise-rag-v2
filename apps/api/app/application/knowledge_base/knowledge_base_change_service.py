"""Application service for immutable knowledge-base content changes.

The service owns deterministic manifest transformation and safe retry semantics.
The SQLite adapter owns the atomic transaction; no index or active Release is
changed in this batch.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from threading import Lock, RLock
from typing import Protocol

from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    DeleteDocumentChange,
    KnowledgeBaseChangeJob,
    RenameDocumentChange,
    ReplaceDocumentChange,
    RestoreDocumentChange,
    SafeChangeJobError,
    SetDocumentEnabledChange,
)
from app.domain.knowledge_base.documents import (
    MAX_DOCUMENTS_PER_KNOWLEDGE_BASE,
    ContentVersionManifestItem,
    DeletedKnowledgeBaseFile,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseBaselineRequiredError,
    KnowledgeBaseChangeError,
    KnowledgeBaseChangeConflict,
    KnowledgeBaseChangeIdempotencyConflict,
    KnowledgeBaseChangeTemporaryError,
    KnowledgeBaseDocumentNotFoundError,
    KnowledgeBaseDocumentTombstonedError,
    KnowledgeBaseDuplicateContentError,
)
from app.domain.knowledge_base.ports import (
    KnowledgeBaseAtomicChangeStore,
    KnowledgeBaseChangeCommit,
    KnowledgeBaseChangeHead,
)
from app.domain.query_routing.hashing import canonical_sha256


class StoredRevisionBlobLike(Protocol):
    storage_ref: str
    content_hash: str
    byte_size: int


class RevisionBlobStore(Protocol):
    def read_revision_blob(
        self, kb_id: str, storage_ref: str, *, expected_content_hash: str
    ) -> bytes: ...

    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> StoredRevisionBlobLike: ...


_LOCKS_GUARD = Lock()
_KB_LOCKS: dict[str, RLock] = {}
_RETRYABLE_REVISION_BLOB_ERROR_CODES = frozenset(
    {
        "REVISION_BLOB_DIRECTORY_CREATE_FAILED",
        "REVISION_BLOB_TEMP_CREATE_FAILED",
        "REVISION_BLOB_TEMP_WRITE_FAILED",
        "REVISION_BLOB_TEMP_CLEANUP_FAILED",
        "REVISION_BLOB_PUBLISH_FAILED",
        "REVISION_BLOB_READ_FAILED",
        "REVISION_BLOB_PATH_RESOLUTION_FAILED",
        "REVISION_BLOB_PATH_INSPECTION_FAILED",
        "REVISION_BLOB_ROOT_RESOLUTION_FAILED",
    }
)
_SAFE_NONRETRYABLE_CHANGE_MESSAGES = {
    "KNOWLEDGE_BASE_NOT_FOUND": "knowledge_base.change.not_found",
    "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND": "knowledge_base.change.document_not_found",
    "KNOWLEDGE_BASE_DOCUMENT_TOMBSTONED": "knowledge_base.change.document_tombstoned",
    "KNOWLEDGE_BASE_BASELINE_REQUIRED": "knowledge_base.change.baseline_required",
    "KNOWLEDGE_BASE_EMERGENCY_DISABLED": "knowledge_base.change.emergency_disabled",
    "KNOWLEDGE_BASE_CONTENT_VERSION_CONFLICT": ("knowledge_base.change.content_version_conflict"),
    "KNOWLEDGE_BASE_DUPLICATE_CONTENT": "knowledge_base.change.duplicate_content",
}


class KnowledgeBaseChangeService:
    def __init__(
        self,
        store: KnowledgeBaseAtomicChangeStore,
        blobs: RevisionBlobStore,
        *,
        clock: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str],
        retention_days: int = 360,
    ) -> None:
        if retention_days < 1:
            raise ValueError("retention_days must be positive")
        self._store = store
        self._blobs = blobs
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._new_id = id_factory
        self._retention = timedelta(days=retention_days)

    def add_document(
        self,
        kb_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        display_name: str,
        media_type: str,
        max_attempts: int = 3,
    ) -> KnowledgeBaseChangeJob:
        content_hash = hashlib.sha256(content).hexdigest()
        request_fingerprint = _request_fingerprint(
            change_type="add_document",
            document_id=None,
            content_hash=content_hash,
            display_name=display_name,
            media_type=media_type,
            enabled=None,
            max_attempts=max_attempts,
        )
        with _lock_for(kb_id):
            existing = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if existing is not None:
                self._require_request_fingerprint(existing, request_fingerprint)
                self._match_existing_add(
                    existing,
                    content_hash=content_hash,
                    display_name=display_name,
                    max_attempts=max_attempts,
                )
                if _terminal(existing):
                    return existing
                job = existing
            else:
                head = self._preflight(kb_id)
                self._require_unique_content_hash(head, content_hash)
                now = self._now()
                job = KnowledgeBaseChangeJob(
                    change_job_id=self._new_id(),
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="queued",
                    change=AddDocumentChange(
                        document_id=self._new_id(),
                        revision_id=self._new_id(),
                        content_hash=content_hash,
                        display_name=display_name,
                    ),
                    attempt_count=0,
                    max_attempts=max_attempts,
                    created_at=now,
                    updated_at=now,
                )
                job = self._store.create_bound(
                    kb_id,
                    job,
                    request_fingerprint=request_fingerprint,
                )
                self._require_request_fingerprint(job, request_fingerprint)
                self._match_existing_add(
                    job,
                    content_hash=content_hash,
                    display_name=display_name,
                    max_attempts=max_attempts,
                )
                if _terminal(job):
                    return job

            # Add intentionally carries no base ID in the frozen v1 Job
            # contract. Its execution transaction inherits the then-current
            # ready head and CAS-protects that exact head.
            head = self._preflight(kb_id)
            self._require_unique_content_hash(head, content_hash)
            return self._run_attempt(
                job,
                lambda attempted, now: self._prepare_add(
                    attempted,
                    head,
                    content=content,
                    media_type=media_type,
                    occurred_at=now,
                ),
            )

    def replace_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        content: bytes,
        media_type: str,
        max_attempts: int = 3,
    ) -> KnowledgeBaseChangeJob:
        content_hash = hashlib.sha256(content).hexdigest()
        request_fingerprint = _request_fingerprint(
            change_type="replace_document",
            document_id=document_id,
            content_hash=content_hash,
            display_name=None,
            media_type=media_type,
            enabled=None,
            max_attempts=max_attempts,
        )
        with _lock_for(kb_id):
            existing = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if existing is not None:
                self._require_request_fingerprint(existing, request_fingerprint)
                self._match_existing_replace(
                    existing,
                    document_id=document_id,
                    content_hash=content_hash,
                    max_attempts=max_attempts,
                )
                if _terminal(existing):
                    return existing
                job = existing
                self._preflight(kb_id)
                base = self._base_for_existing(job)
            else:
                current = self._preflight(kb_id)
                base, item = self._require_live_item(current, document_id)
                now = self._now()
                job = KnowledgeBaseChangeJob(
                    change_job_id=self._new_id(),
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="queued",
                    change=ReplaceDocumentChange(
                        document_id=document_id,
                        base_revision_id=item.revision_id,
                        revision_id=self._new_id(),
                        content_hash=content_hash,
                    ),
                    attempt_count=0,
                    max_attempts=max_attempts,
                    base_content_version_id=base.content_version_id,
                    created_at=now,
                    updated_at=now,
                )
                job = self._store.create_bound(
                    kb_id,
                    job,
                    request_fingerprint=request_fingerprint,
                )
                self._require_request_fingerprint(job, request_fingerprint)
                self._match_existing_replace(
                    job,
                    document_id=document_id,
                    content_hash=content_hash,
                    max_attempts=max_attempts,
                )
                if _terminal(job):
                    return job
                base = self._base_for_existing(job)
            return self._run_attempt(
                job,
                lambda attempted, now: self._prepare_replace(
                    attempted,
                    base,
                    content=content,
                    media_type=media_type,
                    occurred_at=now,
                ),
            )

    def rename_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        display_name: str,
        max_attempts: int = 3,
    ) -> KnowledgeBaseChangeJob:
        request_fingerprint = _request_fingerprint(
            change_type="rename_document",
            document_id=document_id,
            content_hash=None,
            display_name=display_name,
            media_type=None,
            enabled=None,
            max_attempts=max_attempts,
        )
        with _lock_for(kb_id):
            existing = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if existing is not None:
                self._require_request_fingerprint(existing, request_fingerprint)
                self._match_existing_rename(
                    existing,
                    document_id=document_id,
                    display_name=display_name,
                    max_attempts=max_attempts,
                )
                if _terminal(existing):
                    return existing
                job = existing
                self._preflight(kb_id)
                base = self._base_for_existing(job)
            else:
                current = self._preflight(kb_id)
                base, _item = self._require_live_item(current, document_id)
                now = self._now()
                job = KnowledgeBaseChangeJob(
                    change_job_id=self._new_id(),
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="queued",
                    change=RenameDocumentChange(
                        document_id=document_id,
                        display_name=display_name,
                    ),
                    attempt_count=0,
                    max_attempts=max_attempts,
                    base_content_version_id=base.content_version_id,
                    created_at=now,
                    updated_at=now,
                )
                job = self._store.create_bound(
                    kb_id,
                    job,
                    request_fingerprint=request_fingerprint,
                )
                self._require_request_fingerprint(job, request_fingerprint)
                self._match_existing_rename(
                    job,
                    document_id=document_id,
                    display_name=display_name,
                    max_attempts=max_attempts,
                )
                if _terminal(job):
                    return job
                base = self._base_for_existing(job)
            return self._run_attempt(
                job,
                lambda attempted, now: self._prepare_rename(
                    attempted,
                    base,
                    occurred_at=now,
                ),
            )

    def set_document_enabled(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        enabled: bool,
        max_attempts: int = 3,
    ) -> KnowledgeBaseChangeJob:
        request_fingerprint = _request_fingerprint(
            change_type="set_document_enabled",
            document_id=document_id,
            content_hash=None,
            display_name=None,
            media_type=None,
            enabled=enabled,
            max_attempts=max_attempts,
        )
        with _lock_for(kb_id):
            existing = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if existing is not None:
                self._require_request_fingerprint(existing, request_fingerprint)
                self._match_existing_set_enabled(
                    existing,
                    document_id=document_id,
                    enabled=enabled,
                    max_attempts=max_attempts,
                )
                if _terminal(existing):
                    return existing
                job = existing
                self._preflight(kb_id)
                base = self._base_for_existing(job)
            else:
                current = self._preflight(kb_id)
                base, _item = self._require_live_item(current, document_id)
                now = self._now()
                job = KnowledgeBaseChangeJob(
                    change_job_id=self._new_id(),
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="queued",
                    change=SetDocumentEnabledChange(
                        document_id=document_id,
                        enabled=enabled,
                    ),
                    attempt_count=0,
                    max_attempts=max_attempts,
                    base_content_version_id=base.content_version_id,
                    created_at=now,
                    updated_at=now,
                )
                job = self._store.create_bound(
                    kb_id,
                    job,
                    request_fingerprint=request_fingerprint,
                )
                self._require_request_fingerprint(job, request_fingerprint)
                self._match_existing_set_enabled(
                    job,
                    document_id=document_id,
                    enabled=enabled,
                    max_attempts=max_attempts,
                )
                if _terminal(job):
                    return job
                base = self._base_for_existing(job)
            return self._run_attempt(
                job,
                lambda attempted, now: self._prepare_set_enabled(
                    attempted,
                    base,
                    occurred_at=now,
                ),
            )

    def delete_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        idempotency_key: str,
        max_attempts: int = 3,
    ) -> KnowledgeBaseChangeJob:
        request_fingerprint = _request_fingerprint(
            change_type="delete_document",
            document_id=document_id,
            content_hash=None,
            display_name=None,
            media_type=None,
            enabled=None,
            max_attempts=max_attempts,
        )
        with _lock_for(kb_id):
            existing = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if existing is not None:
                self._require_request_fingerprint(existing, request_fingerprint)
                self._match_existing_delete(
                    existing,
                    document_id=document_id,
                    max_attempts=max_attempts,
                )
                if _terminal(existing):
                    return existing
                job = existing
                self._preflight(kb_id)
                base = self._base_for_existing(job)
            else:
                current = self._preflight(kb_id)
                base, _item = self._require_live_item(current, document_id)
                now = self._now()
                job = KnowledgeBaseChangeJob(
                    change_job_id=self._new_id(),
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="queued",
                    change=DeleteDocumentChange(document_id=document_id),
                    attempt_count=0,
                    max_attempts=max_attempts,
                    base_content_version_id=base.content_version_id,
                    created_at=now,
                    updated_at=now,
                )
                job = self._store.create_bound(
                    kb_id,
                    job,
                    request_fingerprint=request_fingerprint,
                )
                self._require_request_fingerprint(job, request_fingerprint)
                self._match_existing_delete(
                    job,
                    document_id=document_id,
                    max_attempts=max_attempts,
                )
                if _terminal(job):
                    return job
                base = self._base_for_existing(job)
            return self._run_attempt(
                job,
                lambda attempted, now: self._prepare_delete(
                    attempted,
                    base,
                    occurred_at=now,
                ),
            )

    def list_deleted_files(
        self, kb_id: str, *, offset: int, limit: int
    ) -> tuple[DeletedKnowledgeBaseFile, ...]:
        return self._store.list_deleted_files(kb_id, offset=offset, limit=limit)

    def restore_document(
        self,
        kb_id: str,
        document_id: str,
        *,
        source_content_version_id: str,
        idempotency_key: str,
    ) -> KnowledgeBaseChangeJob:
        change = RestoreDocumentChange(
            document_id=document_id, source_content_version_id=source_content_version_id
        )
        fingerprint = canonical_sha256(change)
        with _lock_for(kb_id):
            job = self._store.get_by_idempotency_key(kb_id, idempotency_key)
            if job is None:
                head = self._preflight(kb_id)
                deleted = self._store.get_deleted_file(kb_id, document_id)
                if deleted is None:
                    raise KnowledgeBaseDocumentNotFoundError()
                if (
                    head.content_version is None
                    or deleted.source_content_version_id != source_content_version_id
                ):
                    raise KnowledgeBaseChangeConflict()
                now = self._now()
                job = self._store.create_bound(
                    kb_id,
                    KnowledgeBaseChangeJob(
                        change_job_id=self._new_id(),
                        kb_id=kb_id,
                        idempotency_key=idempotency_key,
                        status="queued",
                        change=change,
                        attempt_count=0,
                        max_attempts=3,
                        base_content_version_id=head.content_version.content_version_id,
                        created_at=now,
                        updated_at=now,
                    ),
                    request_fingerprint=fingerprint,
                )
            self._require_request_fingerprint(job, fingerprint)
            if _terminal(job):
                return job
            return self._run_attempt(job, self._prepare_restore)

    def _prepare_restore(
        self, job: KnowledgeBaseChangeJob, now: datetime
    ) -> KnowledgeBaseChangeCommit:
        change = job.change
        assert isinstance(change, RestoreDocumentChange)
        base = self._base_for_existing(job)
        previous = self._store.get_content_version(job.kb_id, change.source_content_version_id)
        if previous is None:
            raise KnowledgeBaseChangeConflict()
        item = _manifest_item(previous, change.document_id)
        head = self._head_from_base(job.kb_id, base)
        self._require_unique_content_hash(head, item.content_hash)
        revision = self._store.get_revision(job.kb_id, item.revision_id)
        if (
            revision is None
            or revision.document_id != item.document_id
            or revision.kb_id != job.kb_id
            or revision.content_hash != item.content_hash
            or revision.revision_number != item.revision_number
        ):
            raise KnowledgeBaseChangeConflict()
        original = self._blobs.read_revision_blob(
            job.kb_id, revision.storage_ref, expected_content_hash=item.content_hash
        )
        if (
            len(original) != revision.byte_size
            or hashlib.sha256(original).hexdigest() != item.content_hash
        ):
            raise KnowledgeBaseChangeConflict()
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=base.content_version_id,
            document=None,
            revision=None,
            content_version=self._new_content_version(head, [*base.manifest, item], now),
        )

    def _preflight(self, kb_id: str) -> KnowledgeBaseChangeHead:
        head = self._store.inspect_head(kb_id)
        if head.content_version is None and head.has_legacy_documents:
            raise KnowledgeBaseBaselineRequiredError()
        return head

    def _base_for_existing(self, job: KnowledgeBaseChangeJob) -> KnowledgeBaseContentVersion:
        base_id = job.base_content_version_id
        if base_id is None:
            raise KnowledgeBaseChangeConflict()
        base = self._store.get_content_version(job.kb_id, base_id)
        if base is None:
            raise KnowledgeBaseChangeConflict()
        return base

    def _require_live_item(
        self, head: KnowledgeBaseChangeHead, document_id: str
    ) -> tuple[KnowledgeBaseContentVersion, ContentVersionManifestItem]:
        if head.content_version is None:
            raise KnowledgeBaseDocumentNotFoundError()
        document = self._store.get_document(head.kb_id, document_id)
        if document is None:
            raise KnowledgeBaseDocumentNotFoundError()
        if document.tombstoned_at is not None:
            raise KnowledgeBaseDocumentTombstonedError()
        item = next(
            (item for item in head.content_version.manifest if item.document_id == document_id),
            None,
        )
        if item is None:
            raise KnowledgeBaseDocumentNotFoundError()
        return head.content_version, item

    def _require_unique_content_hash(
        self,
        head: KnowledgeBaseChangeHead,
        content_hash: str,
    ) -> None:
        content_version = head.content_version
        if content_version is not None and any(
            item.content_hash == content_hash for item in content_version.manifest
        ):
            raise KnowledgeBaseDuplicateContentError()

    def _run_attempt(
        self,
        job: KnowledgeBaseChangeJob,
        prepare: Callable[[KnowledgeBaseChangeJob, datetime], KnowledgeBaseChangeCommit],
    ) -> KnowledgeBaseChangeJob:
        now = self._now()
        attempted = self._store.begin_attempt(job.kb_id, job.change_job_id, occurred_at=now)
        if _terminal(attempted):
            return attempted
        try:
            return self._store.commit_success(prepare(attempted, now))
        except Exception as exc:  # mapped to an allowlisted, payload-free error
            error = self._safe_error(exc)
            return self._store.record_attempt_failure(
                job.kb_id,
                job.change_job_id,
                expected_attempt_count=attempted.attempt_count,
                occurred_at=self._now(),
                error=error,
            )

    def _prepare_add(
        self,
        job: KnowledgeBaseChangeJob,
        head: KnowledgeBaseChangeHead,
        *,
        content: bytes,
        media_type: str,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeCommit:
        assert isinstance(job.change, AddDocumentChange)
        manifest = list(head.content_version.manifest if head.content_version else ())
        if len(manifest) >= MAX_DOCUMENTS_PER_KNOWLEDGE_BASE:
            raise ValueError("knowledge base document limit reached")
        blob = self._blobs.save_revision_blob(
            job.kb_id,
            content,
            expected_content_hash=job.change.content_hash,
        )
        _require_blob_binding(
            blob,
            expected_content_hash=job.change.content_hash,
            expected_byte_size=len(content),
        )
        document = KnowledgeBaseDocument(
            document_id=job.change.document_id,
            kb_id=job.kb_id,
            created_at=job.created_at,
        )
        revision = DocumentRevision(
            revision_id=job.change.revision_id,
            document_id=job.change.document_id,
            kb_id=job.kb_id,
            revision_number=1,
            content_hash=blob.content_hash,
            byte_size=blob.byte_size,
            media_type=media_type,
            storage_ref=blob.storage_ref,
            created_at=occurred_at,
            retain_until=occurred_at + self._retention,
        )
        manifest.append(
            ContentVersionManifestItem(
                document_id=document.document_id,
                revision_id=revision.revision_id,
                revision_number=revision.revision_number,
                content_hash=revision.content_hash,
                display_name=job.change.display_name,
                enabled=True,
            )
        )
        content_version = self._new_content_version(head, manifest, occurred_at)
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=(
                head.content_version.content_version_id if head.content_version else None
            ),
            document=document,
            revision=revision,
            content_version=content_version,
        )

    def _prepare_replace(
        self,
        job: KnowledgeBaseChangeJob,
        base: KnowledgeBaseContentVersion,
        *,
        content: bytes,
        media_type: str,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeCommit:
        assert isinstance(job.change, ReplaceDocumentChange)
        item = _manifest_item(base, job.change.document_id)
        if item.revision_id != job.change.base_revision_id:
            raise KnowledgeBaseChangeConflict()
        blob = self._blobs.save_revision_blob(
            job.kb_id,
            content,
            expected_content_hash=job.change.content_hash,
        )
        _require_blob_binding(
            blob,
            expected_content_hash=job.change.content_hash,
            expected_byte_size=len(content),
        )
        revision = DocumentRevision(
            revision_id=job.change.revision_id,
            document_id=job.change.document_id,
            kb_id=job.kb_id,
            revision_number=item.revision_number + 1,
            content_hash=blob.content_hash,
            byte_size=blob.byte_size,
            media_type=media_type,
            storage_ref=blob.storage_ref,
            created_at=occurred_at,
            retain_until=occurred_at + self._retention,
        )
        replacement = item.model_copy(
            update={
                "revision_id": revision.revision_id,
                "revision_number": revision.revision_number,
                "content_hash": revision.content_hash,
            }
        )
        content_version = self._new_content_version(
            self._head_from_base(job.kb_id, base),
            [
                replacement if value.document_id == item.document_id else value
                for value in base.manifest
            ],
            occurred_at,
        )
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=base.content_version_id,
            document=None,
            revision=revision,
            content_version=content_version,
        )

    def _prepare_rename(
        self,
        job: KnowledgeBaseChangeJob,
        base: KnowledgeBaseContentVersion,
        *,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeCommit:
        assert isinstance(job.change, RenameDocumentChange)
        item = _manifest_item(base, job.change.document_id)
        renamed = item.model_copy(update={"display_name": job.change.display_name})
        version = self._new_content_version(
            self._head_from_base(job.kb_id, base),
            [
                renamed if value.document_id == item.document_id else value
                for value in base.manifest
            ],
            occurred_at,
        )
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=base.content_version_id,
            document=None,
            revision=None,
            content_version=version,
        )

    def _prepare_delete(
        self,
        job: KnowledgeBaseChangeJob,
        base: KnowledgeBaseContentVersion,
        *,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeCommit:
        assert isinstance(job.change, DeleteDocumentChange)
        _manifest_item(base, job.change.document_id)
        version = self._new_content_version(
            self._head_from_base(job.kb_id, base),
            [item for item in base.manifest if item.document_id != job.change.document_id],
            occurred_at,
        )
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=base.content_version_id,
            document=None,
            revision=None,
            content_version=version,
            tombstoned_at=occurred_at,
        )

    def _prepare_set_enabled(
        self,
        job: KnowledgeBaseChangeJob,
        base: KnowledgeBaseContentVersion,
        *,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeCommit:
        assert isinstance(job.change, SetDocumentEnabledChange)
        item = _manifest_item(base, job.change.document_id)
        updated = item.model_copy(update={"enabled": job.change.enabled})
        version = self._new_content_version(
            self._head_from_base(job.kb_id, base),
            [
                updated if value.document_id == item.document_id else value
                for value in base.manifest
            ],
            occurred_at,
        )
        return KnowledgeBaseChangeCommit(
            kb_id=job.kb_id,
            change_job_id=job.change_job_id,
            expected_attempt_count=job.attempt_count,
            expected_head_content_version_id=base.content_version_id,
            document=None,
            revision=None,
            content_version=version,
        )

    def _head_from_base(
        self, kb_id: str, base: KnowledgeBaseContentVersion
    ) -> KnowledgeBaseChangeHead:
        current = self._store.inspect_head(kb_id)
        return KnowledgeBaseChangeHead(
            kb_id=kb_id,
            migration_state=current.migration_state,
            has_legacy_documents=current.has_legacy_documents,
            content_version=base,
            next_content_version_number=current.next_content_version_number,
        )

    def _new_content_version(
        self,
        head: KnowledgeBaseChangeHead,
        manifest: list[ContentVersionManifestItem],
        occurred_at: datetime,
    ) -> KnowledgeBaseContentVersion:
        return KnowledgeBaseContentVersion(
            content_version_id=self._new_id(),
            kb_id=head.kb_id,
            version=head.next_content_version_number,
            status="ready",
            manifest=tuple(sorted(manifest, key=lambda item: item.document_id)),
            created_at=occurred_at,
            retain_until=occurred_at + self._retention,
        )

    def _safe_error(self, exc: Exception) -> SafeChangeJobError:
        code = getattr(exc, "code", "")
        if isinstance(exc, KnowledgeBaseChangeTemporaryError):
            return SafeChangeJobError(
                code=exc.code,
                message_key="knowledge_base.change.temporary_failure",
                retryable=True,
                internal_error_ref=self._new_id(),
            )
        if isinstance(exc, KnowledgeBaseChangeError) and code in (
            _SAFE_NONRETRYABLE_CHANGE_MESSAGES
        ):
            return SafeChangeJobError(
                code=code,
                message_key=_SAFE_NONRETRYABLE_CHANGE_MESSAGES[code],
                retryable=False,
                internal_error_ref=self._new_id(),
            )
        retryable = isinstance(exc, OSError) or code in _RETRYABLE_REVISION_BLOB_ERROR_CODES
        if retryable:
            return SafeChangeJobError(
                code="KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE",
                message_key="knowledge_base.change.temporary_failure",
                retryable=True,
                internal_error_ref=self._new_id(),
            )
        return SafeChangeJobError(
            code="KNOWLEDGE_BASE_CHANGE_FAILED",
            message_key="knowledge_base.change.failed",
            retryable=False,
            internal_error_ref=self._new_id(),
        )

    def _require_request_fingerprint(self, job: KnowledgeBaseChangeJob, expected: str) -> None:
        if self._store.get_request_fingerprint(job.kb_id, job.change_job_id) != expected:
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _match_existing_add(
        self,
        job: KnowledgeBaseChangeJob,
        *,
        content_hash: str,
        display_name: str,
        max_attempts: int,
    ) -> None:
        change = job.change
        if not (
            isinstance(change, AddDocumentChange)
            and change.content_hash == content_hash
            and change.display_name == display_name
            and job.max_attempts == max_attempts
        ):
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _match_existing_replace(
        self,
        job: KnowledgeBaseChangeJob,
        *,
        document_id: str,
        content_hash: str,
        max_attempts: int,
    ) -> None:
        change = job.change
        if not (
            isinstance(change, ReplaceDocumentChange)
            and change.document_id == document_id
            and change.content_hash == content_hash
            and job.max_attempts == max_attempts
        ):
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _match_existing_rename(
        self,
        job: KnowledgeBaseChangeJob,
        *,
        document_id: str,
        display_name: str,
        max_attempts: int,
    ) -> None:
        change = job.change
        if not (
            isinstance(change, RenameDocumentChange)
            and change.document_id == document_id
            and change.display_name == display_name
            and job.max_attempts == max_attempts
        ):
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _match_existing_delete(
        self,
        job: KnowledgeBaseChangeJob,
        *,
        document_id: str,
        max_attempts: int,
    ) -> None:
        change = job.change
        if not (
            isinstance(change, DeleteDocumentChange)
            and change.document_id == document_id
            and job.max_attempts == max_attempts
        ):
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _match_existing_set_enabled(
        self,
        job: KnowledgeBaseChangeJob,
        *,
        document_id: str,
        enabled: bool,
        max_attempts: int,
    ) -> None:
        change = job.change
        if not (
            isinstance(change, SetDocumentEnabledChange)
            and change.document_id == document_id
            and change.enabled is enabled
            and job.max_attempts == max_attempts
        ):
            raise KnowledgeBaseChangeIdempotencyConflict()

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value


def _manifest_item(
    version: KnowledgeBaseContentVersion, document_id: str
) -> ContentVersionManifestItem:
    item = next((item for item in version.manifest if item.document_id == document_id), None)
    if item is None:
        raise KnowledgeBaseDocumentNotFoundError()
    return item


def _require_blob_binding(
    blob: StoredRevisionBlobLike,
    *,
    expected_content_hash: str,
    expected_byte_size: int,
) -> None:
    if blob.content_hash != expected_content_hash or blob.byte_size != expected_byte_size:
        raise ValueError("revision blob adapter returned inconsistent metadata")


def _terminal(job: KnowledgeBaseChangeJob) -> bool:
    return job.status in {"succeeded", "failed", "cancelled"}


def _lock_for(kb_id: str) -> RLock:
    with _LOCKS_GUARD:
        return _KB_LOCKS.setdefault(kb_id, RLock())


def _request_fingerprint(
    *,
    change_type: str,
    document_id: str | None,
    content_hash: str | None,
    display_name: str | None,
    media_type: str | None,
    enabled: bool | None,
    max_attempts: int,
) -> str:
    return canonical_sha256(
        {
            "change_type": change_type,
            "document_id": document_id,
            "content_hash": content_hash,
            "display_name": display_name,
            "media_type": media_type,
            "enabled": enabled,
            "max_attempts": max_attempts,
        }
    )
