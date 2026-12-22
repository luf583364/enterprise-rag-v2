"""Immutable business-date publication reviews, scoped to active KB Releases."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from sqlalchemy.exc import IntegrityError

from app.domain.knowledge_base.business_date_review import (
    DocumentBusinessDateReviewV1,
    DocumentTopicReviewV1,
    ReleaseBusinessDateReviewV1,
    ReleaseDocumentReviewV2,
    ReleaseDocumentReviewV3,
    ReleaseDocumentReviewV4,
    ValidityTerm,
)
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    KnowledgeBaseSnapshotRef,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    DocumentRevisionRow,
    ReleaseBusinessDateReviewRow,
)


@dataclass(frozen=True)
class _CatalogReviewIdentity:
    kb_id: str
    kb_release_id: str
    content_version_id: str
    document_index_version_id: str
    document_id: str
    document_revision_id: str
    content_hash: str
    source_kind: Literal["catalog"] = "catalog"
    table_fact_index_version_id: None = None


class SqliteReleaseBusinessDateReviewStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def save(self, review: ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2) -> None:
        """Seal exact reviewed revisions before activation; never overwrite."""
        with self._sessions() as session:
            release = session.get(KnowledgeBaseReleaseRow, (review.kb_id, review.release_id))
            kb = session.get(KnowledgeBaseRow, review.kb_id)
            content = session.get(
                KnowledgeBaseContentVersionRow, (review.kb_id, review.content_version_id)
            )
            if (
                release is None
                or kb is None
                or content is None
                or kb.active_release_id == review.release_id
                or release.status != "ready"
                or release.manifest_hash != review.release_manifest_hash
                or release.content_version_id != review.content_version_id
                or content.manifest_hash != review.content_manifest_hash
            ):
                raise ValueError("BUSINESS_DATE_REVIEW_RELEASE_MISMATCH")
            entries = (
                *review.entries,
                *(review.topic_entries if isinstance(review, ReleaseDocumentReviewV2) else ()),
                *(review.title_entries if isinstance(review, ReleaseDocumentReviewV4) else ()),
            )
            for item in entries:
                manifest = session.get(
                    KnowledgeBaseContentManifestItemRow,
                    (review.kb_id, review.content_version_id, item.document_id),
                )
                if (
                    manifest is None
                    or manifest.revision_id != item.revision_id
                    or manifest.content_hash != item.content_hash
                ):
                    raise ValueError("BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH")
            session.add(
                ReleaseBusinessDateReviewRow(
                    kb_id=review.kb_id,
                    release_id=review.release_id,
                    schema_version=review.schema_version,
                    release_manifest_hash=review.release_manifest_hash,
                    content_version_id=review.content_version_id,
                    content_manifest_hash=review.content_manifest_hash,
                    payload_json=review.model_dump(mode="json"),
                    review_hash=review.review_hash,
                )
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ValueError("BUSINESS_DATE_REVIEW_ALREADY_SEALED") from exc

    def active_date_for(self, lineage: KnowledgeBaseEvidenceLineageV1) -> date | None:
        """An absent review/date stays unknown; inconsistent stored proof fails closed."""
        result = self._date_entry(self._active_review_for(lineage), lineage.document_id)
        return result[0].effective_date if result else None

    def active_topics_for(self, lineage: KnowledgeBaseEvidenceLineageV1) -> tuple[str, ...] | None:
        """Only reviewed labels from the exact current document revision are usable."""
        observed = self.active_topic_review_for(lineage)
        return observed[0].topics if observed is not None else None

    def active_topic_review_for(
        self,
        lineage: KnowledgeBaseEvidenceLineageV1,
    ) -> tuple[DocumentTopicReviewV1, str] | None:
        """Return the reviewed labels and their immutable Release review hash."""
        review = self._active_review_for(lineage)
        if not isinstance(review, ReleaseDocumentReviewV2):
            return None
        item = next(
            (entry for entry in review.topic_entries if entry.document_id == lineage.document_id),
            None,
        )
        return (item, review.review_hash) if item is not None else None

    def active_topic_review_for_identity(
        self,
        identity: AuthorizedDocumentIdentityV1,
        ref: KnowledgeBaseSnapshotRef,
    ) -> tuple[DocumentTopicReviewV1, str] | None:
        """Catalog metadata has no chunk identity; verify its exact Release anchor."""
        review = self._active_review_for_identity(identity, ref)
        if not isinstance(review, ReleaseDocumentReviewV2):
            return None
        item = next(
            (entry for entry in review.topic_entries if entry.document_id == identity.document_id),
            None,
        )
        return (item, review.review_hash) if item is not None else None

    def active_date_review_for_identity(
        self,
        identity: AuthorizedDocumentIdentityV1,
        ref: KnowledgeBaseSnapshotRef,
    ) -> tuple[DocumentBusinessDateReviewV1, str] | None:
        """Revision blobs use the same exact active Release review, without chunk lineage."""
        return self._date_entry(
            self._active_review_for_identity(identity, ref), identity.document_id
        )

    @staticmethod
    def _date_entry(review, document_id: str) -> tuple[DocumentBusinessDateReviewV1, str] | None:
        if review is None:
            return None
        item = next((entry for entry in review.entries if entry.document_id == document_id), None)
        if item and isinstance(review, ReleaseDocumentReviewV3):
            if not review.in_validity_window(
                item, datetime.now(timezone(timedelta(hours=8))).date()
            ):
                return None
        return (item, review.review_hash) if item is not None else None

    def _active_review_for_identity(
        self,
        identity: AuthorizedDocumentIdentityV1,
        ref: KnowledgeBaseSnapshotRef,
    ) -> ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2 | None:
        if (identity.kb_id, identity.release_id) != (ref.kb_id, ref.release_id):
            raise ValueError("BUSINESS_DATE_REVIEW_RELEASE_MISMATCH")
        lookup = _CatalogReviewIdentity(
            kb_id=identity.kb_id,
            kb_release_id=identity.release_id,
            content_version_id=ref.content_version_id,
            document_index_version_id=ref.document_index_version_id,
            document_id=identity.document_id,
            document_revision_id=identity.revision_id,
            content_hash=identity.content_hash,
        )
        return self._active_review_for(lookup)

    def publication_dates(
        self,
        kb_id: str,
        release_id: str,
        release_hash: str,
        content_id: str,
        content_hash: str,
    ) -> dict[tuple[str, str, str], tuple[date, ValidityTerm | None]]:
        review = self.publication_review(kb_id, release_id, release_hash, content_id, content_hash)
        terms = review.validity_terms if isinstance(review, ReleaseDocumentReviewV3) else {}
        return (
            {
                (e.document_id, e.revision_id, e.content_hash): (
                    e.effective_date,
                    terms.get(e.document_id),
                )
                for e in review.entries
            }
            if review is not None
            else {}
        )

    def publication_topics(
        self, kb_id: str, release_id: str, release_hash: str, content_id: str, content_hash: str
    ):
        review = self.publication_review(kb_id, release_id, release_hash, content_id, content_hash)
        return (
            {(e.document_id, e.revision_id, e.content_hash): e.topics for e in review.topic_entries}
            if isinstance(review, ReleaseDocumentReviewV2)
            else {}
        )

    def publication_review(self, kb_id, release_id, release_hash, content_id, content_hash):
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None or kb.active_release_id != release_id:
                raise ValueError("BUSINESS_DATE_REVIEW_RELEASE_MISMATCH")
            row = session.get(ReleaseBusinessDateReviewRow, (kb_id, release_id))
            if row is None:
                return None
            if (row.release_manifest_hash, row.content_version_id, row.content_manifest_hash) != (
                release_hash,
                content_id,
                content_hash,
            ):
                raise ValueError("BUSINESS_DATE_REVIEW_CONTENT_MISMATCH")
            return self._sealed_review(row)

    @staticmethod
    def _sealed_review(
        row: ReleaseBusinessDateReviewRow,
    ) -> ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2:
        review_type = {
            "release-business-date-review.v1": ReleaseBusinessDateReviewV1,
            "release-document-review.v2": ReleaseDocumentReviewV2,
            "release-document-review.v3": ReleaseDocumentReviewV3,
            "release-document-review.v4": ReleaseDocumentReviewV4,
        }.get(row.schema_version)
        if review_type is None:
            raise ValueError("BUSINESS_DATE_REVIEW_VERSION_UNSUPPORTED")
        review = review_type.model_validate(row.payload_json)
        if (
            review.schema_version != row.schema_version
            or review.review_hash != row.review_hash
            or (
                review.kb_id,
                review.release_id,
                review.release_manifest_hash,
                review.content_version_id,
                review.content_manifest_hash,
            )
            != (
                row.kb_id,
                row.release_id,
                row.release_manifest_hash,
                row.content_version_id,
                row.content_manifest_hash,
            )
        ):
            raise ValueError("BUSINESS_DATE_REVIEW_HASH_MISMATCH")
        return review

    def _active_review_for(
        self,
        lineage: KnowledgeBaseEvidenceLineageV1 | _CatalogReviewIdentity,
    ) -> ReleaseBusinessDateReviewV1 | ReleaseDocumentReviewV2 | None:
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, lineage.kb_id)
            if kb is None or kb.active_release_id != lineage.kb_release_id:
                return None
            release = session.get(KnowledgeBaseReleaseRow, (lineage.kb_id, lineage.kb_release_id))
            row = session.get(ReleaseBusinessDateReviewRow, (lineage.kb_id, lineage.kb_release_id))
            if row is None:
                return None
            if (
                release is None
                or release.status != "ready"
                or release.manifest_hash != row.release_manifest_hash
                or release.content_version_id != row.content_version_id
                or lineage.content_version_id != row.content_version_id
                or lineage.document_index_version_id != release.document_index_version_id
                or (
                    lineage.source_kind == "table_fact"
                    and lineage.table_fact_index_version_id != release.table_fact_index_version_id
                )
            ):
                raise ValueError("BUSINESS_DATE_REVIEW_RELEASE_MISMATCH")
            content = session.get(
                KnowledgeBaseContentVersionRow, (lineage.kb_id, row.content_version_id)
            )
            if content is None or content.manifest_hash != row.content_manifest_hash:
                raise ValueError("BUSINESS_DATE_REVIEW_CONTENT_MISMATCH")
            review = self._sealed_review(row)
            entries = (
                *review.entries,
                *(review.topic_entries if isinstance(review, ReleaseDocumentReviewV2) else ()),
                *(review.title_entries if isinstance(review, ReleaseDocumentReviewV4) else ()),
            )
            matched = tuple(entry for entry in entries if entry.document_id == lineage.document_id)
            if not matched:
                return None
            manifest = session.get(
                KnowledgeBaseContentManifestItemRow,
                (lineage.kb_id, row.content_version_id, lineage.document_id),
            )
            document = session.get(KnowledgeBaseDocumentRow, (lineage.kb_id, lineage.document_id))
            revision = session.get(
                DocumentRevisionRow, (lineage.kb_id, lineage.document_revision_id)
            )
            if (
                manifest is None
                or not manifest.enabled
                or document is None
                or document.tombstoned_at is not None
                or document.emergency_disabled
                or revision is None
                or revision.document_id != lineage.document_id
                or revision.content_hash != lineage.content_hash
                or (manifest.revision_id, manifest.content_hash)
                != (lineage.document_revision_id, lineage.content_hash)
                or any(
                    (item.revision_id, item.content_hash)
                    != (lineage.document_revision_id, lineage.content_hash)
                    for item in matched
                )
            ):
                raise ValueError("BUSINESS_DATE_REVIEW_DOCUMENT_MISMATCH")
            return review
