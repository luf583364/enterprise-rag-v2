"""Validate then import immutable legacy content without creating a Release."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from app.domain.knowledge_base.baseline import (
    BaselineImportPlanV1,
    KnowledgeBaseBaselineError,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)


class LegacyBaselineSource(Protocol):
    def inspect(self, kb_id: str, *, inspected_at: datetime) -> BaselineImportPlanV1: ...

    def read_document(self, kb_id: str, document_id: str) -> bytes: ...


class RevisionBlobPublisher(Protocol):
    def save_revision_blob(
        self,
        kb_id: str,
        data: bytes,
        *,
        expected_content_hash: str | None = None,
    ) -> object: ...


class BaselineContentStore(Protocol):
    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None: ...

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None: ...

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None: ...

    def import_baseline_cas(
        self,
        plan: BaselineImportPlanV1,
        *,
        documents: tuple[KnowledgeBaseDocument, ...],
        revisions: tuple[DocumentRevision, ...],
        content_version: KnowledgeBaseContentVersion,
    ) -> KnowledgeBaseContentVersion: ...


class KnowledgeBaseBaselineService:
    """Imports only a content baseline; indexes, profiles and activation stay separate."""

    def __init__(
        self,
        *,
        source: LegacyBaselineSource,
        blobs: RevisionBlobPublisher,
        store: BaselineContentStore,
        now: Callable[[], datetime],
    ) -> None:
        self._source = source
        self._blobs = blobs
        self._store = store
        self._now = now

    def inspect(self, kb_id: str) -> BaselineImportPlanV1:
        inspected_at = self._aware_now()
        try:
            plan = self._source.inspect(kb_id, inspected_at=inspected_at)
        except KnowledgeBaseBaselineError:
            raise
        except Exception as exc:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_INVALID") from exc
        if not isinstance(plan, BaselineImportPlanV1) or plan.kb_id != kb_id:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_INVALID")
        return plan

    def apply(
        self,
        plan: BaselineImportPlanV1,
        *,
        expected_plan_hash: str,
    ) -> KnowledgeBaseContentVersion:
        if expected_plan_hash != plan.plan_hash:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
        existing = self._store.get_content_version(plan.kb_id, plan.content_version_id)
        if existing is not None:
            self._assert_existing_matches(plan, existing, self._store)
            return existing

        current = self.inspect(plan.kb_id)
        if current.plan_hash != plan.plan_hash:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")

        # First pass is read-only. A missing or changed late item therefore
        # cannot leave earlier Revision blobs behind.
        for item in plan.items:
            payload = self._read_and_verify(plan.kb_id, item.document_id, item.content_hash)
            if len(payload) != item.byte_size:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")

        published: list[tuple[object, bytes]] = []
        for item in plan.items:
            payload = self._read_and_verify(plan.kb_id, item.document_id, item.content_hash)
            if len(payload) != item.byte_size:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")
            try:
                blob = self._blobs.save_revision_blob(
                    plan.kb_id,
                    payload,
                    expected_content_hash=item.content_hash,
                )
            except Exception as exc:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BLOB_FAILED") from exc
            if (
                getattr(blob, "content_hash", None) != item.content_hash
                or getattr(blob, "byte_size", None) != item.byte_size
                or not isinstance(getattr(blob, "storage_ref", None), str)
            ):
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_BLOB_FAILED")
            published.append((blob, payload))

        created_at = self._aware_now()
        retain_until = created_at + timedelta(days=360)
        documents = tuple(
            KnowledgeBaseDocument(
                document_id=item.document_id,
                kb_id=plan.kb_id,
                created_at=created_at,
            )
            for item in plan.items
        )
        revisions = tuple(
            DocumentRevision(
                revision_id=item.revision_id,
                document_id=item.document_id,
                kb_id=plan.kb_id,
                revision_number=1,
                content_hash=item.content_hash,
                byte_size=item.byte_size,
                media_type=item.media_type,
                storage_ref=getattr(blob, "storage_ref"),
                created_at=created_at,
                retain_until=retain_until,
            )
            for item, (blob, _payload) in zip(plan.items, published, strict=True)
        )
        content_version = KnowledgeBaseContentVersion(
            content_version_id=plan.content_version_id,
            kb_id=plan.kb_id,
            version=1,
            status="ready",
            manifest=tuple(
                ContentVersionManifestItem(
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    revision_number=1,
                    content_hash=item.content_hash,
                    display_name=item.display_name,
                    enabled=True,
                )
                for item in plan.items
            ),
            created_at=created_at,
            retain_until=retain_until,
        )
        try:
            return self._store.import_baseline_cas(
                plan,
                documents=documents,
                revisions=revisions,
                content_version=content_version,
            )
        except KnowledgeBaseBaselineError:
            raise
        except Exception as exc:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_COMMIT_FAILED") from exc

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_CLOCK_INVALID")
        return value

    def _read_and_verify(self, kb_id: str, document_id: str, expected_hash: str) -> bytes:
        try:
            payload = self._source.read_document(kb_id, document_id)
        except Exception as exc:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT") from exc
        if not isinstance(payload, bytes) or hashlib.sha256(payload).hexdigest() != expected_hash:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_DRIFT")
        return payload

    @staticmethod
    def _assert_existing_matches(
        plan: BaselineImportPlanV1,
        existing: KnowledgeBaseContentVersion,
        store: BaselineContentStore,
    ) -> None:
        expected = tuple(
            (
                item.document_id,
                item.revision_id,
                1,
                item.content_hash,
                item.display_name,
                True,
            )
            for item in plan.items
        )
        actual = tuple(
            (
                item.document_id,
                item.revision_id,
                item.revision_number,
                item.content_hash,
                item.display_name,
                item.enabled,
            )
            for item in existing.manifest
        )
        if (
            existing.kb_id != plan.kb_id
            or existing.content_version_id != plan.content_version_id
            or existing.version != 1
            or existing.status != "ready"
            or existing.failure_code is not None
            or existing.retain_until < existing.created_at + timedelta(days=360)
            or actual != expected
        ):
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
        for item in plan.items:
            document = store.get_document(plan.kb_id, item.document_id)
            revision = store.get_revision(plan.kb_id, item.revision_id)
            if (
                document is None
                or document.kb_id != plan.kb_id
                or document.document_id != item.document_id
                or document.created_at != existing.created_at
                or document.tombstoned_at is not None
                or document.emergency_disabled
                or revision is None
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
