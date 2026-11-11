"""Published content scopes for entity associations, backed by existing KB release metadata."""

import re

from pydantic import BaseModel, ConfigDict

from app.domain.entity_registry.associations import AssociationDefinition, DocumentEntityScope
from app.domain.query_routing.hashing import canonical_sha256


class AssociationDocumentChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_span: str
    text: str
    truncated: bool
    candidate_entity_ids: tuple[str, ...] = ()


class AssociationDocumentPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kb_id: str
    document_id: str
    display_name: str
    revision_id: str
    release_id: str
    content_hash: str
    chunks: tuple[AssociationDocumentChunk, ...]


class DocumentAssociationService:
    def __init__(
        self, *, registry, operations, versions, artifacts, vector_store, document_available
    ):
        self.registry, self.operations, self.versions = registry, operations, versions
        self.artifacts, self.vector_store = artifacts, vector_store
        self.document_available = document_available

    def _current(self, kb_id, document_id):
        if not self.document_available(kb_id, document_id):
            raise ValueError("ASSOCIATION_DOCUMENT_UNAVAILABLE")
        release = self.versions.get_active_release(kb_id)
        if release is None or release.status != "ready":
            raise ValueError("ASSOCIATION_DOCUMENT_UNPUBLISHED")
        content = self.versions.get_content_version(kb_id, release.content_version_id)
        item = (
            next(
                (
                    item
                    for item in content.manifest
                    if item.document_id == document_id and item.enabled
                ),
                None,
            )
            if content
            else None
        )
        if item is None:
            raise ValueError("ASSOCIATION_DOCUMENT_UNAVAILABLE")
        return release, content, item

    def validate_current(self, definition):
        """Metadata-only check for identity resolution; content is read by execution."""
        scope = definition.document_scope
        if scope is None:
            return ("ASSOCIATION_KIND_UNSUPPORTED",)
        try:
            release, _, item = self._current(scope.kb_id, scope.document_id)
        except ValueError as exc:
            return (str(exc),)
        if (release.release_id, item.revision_id, item.content_hash) != (
            scope.release_id,
            scope.revision_id,
            scope.content_hash,
        ):
            return ("ASSOCIATION_DOCUMENT_VERSION_CHANGED",)
        if definition.source_versions != {scope.kb_id: scope.release_id}:
            return ("ASSOCIATION_SOURCE_CHANGED",)
        return ()

    def validate(self, definition):
        errors = self.validate_current(definition)
        if errors:
            return errors
        scope = definition.document_scope
        # Publication checks exact span existence; retrieval independently rechecks scope and revision.
        try:
            records = self._records(scope.kb_id, scope.document_id)
        except ValueError as exc:
            return (str(exc),)
        spans = {str(record.metadata.get("source_span") or "") for record in records}
        if not set(scope.source_spans) <= spans:
            return ("ASSOCIATION_CONTENT_SCOPE_MISSING",)
        return ()

    def _records(self, kb_id, document_id):
        release, content, item = self._current(kb_id, document_id)
        inspection, backend_ref = self.artifacts.resolve_document_index_artifact(
            kb_id, release.document_index_version_id
        )
        if (
            inspection.kb_id != kb_id
            or inspection.content_version_id != content.content_version_id
            or document_id not in inspection.document_ids
        ):
            raise ValueError("ASSOCIATION_DOCUMENT_INDEX_CHANGED")
        records = tuple(self.vector_store.list_by_file(backend_ref, document_id, kb_id=kb_id))
        expected = {
            "kb_id": kb_id,
            "document_id": document_id,
            "revision_id": item.revision_id,
            "revision_content_hash": item.content_hash,
            "content_version_id": content.content_version_id,
            "content_manifest_hash": content.manifest_hash,
            "enabled": True,
        }
        if (
            not records
            or len(records) > 2000
            or any(
                any(record.metadata.get(key) != value for key, value in expected.items())
                for record in records
            )
        ):
            raise ValueError("ASSOCIATION_DOCUMENT_INDEX_CHANGED")
        if self._current(kb_id, document_id)[0].release_id != release.release_id:
            raise ValueError("ASSOCIATION_DOCUMENT_VERSION_CHANGED")
        return records

    def preview(self, kb_id, document_id, *, actor):
        catalog = self.operations.get_document_catalog(kb_id, actor_id=actor.actor_id, role=actor)
        item = next(
            (
                item
                for item in catalog.documents
                if item.document_id == document_id and item.enabled and item.status == "active"
            ),
            None,
        )
        if item is None:
            raise ValueError("ASSOCIATION_DOCUMENT_UNAVAILABLE")
        records = self._records(kb_id, document_id)
        release, _, current = self._current(kb_id, document_id)
        if (
            item.revision_id != current.revision_id
            or catalog.active_release_id != release.release_id
        ):
            raise ValueError("ASSOCIATION_DOCUMENT_VERSION_CHANGED")
        entities = [item for item in self.registry.list_drafts() if item.enabled]
        chunks = []
        for record in records:
            span = str(record.metadata.get("source_span") or "")
            if not span:
                continue
            text = str(record.text)
            # Candidate mentions are an aid to review, never an identity or approval decision.
            matches = tuple(
                entity.entity_id
                for entity in entities
                if any(
                    re.search(r"(?<![\w-])" + re.escape(token) + r"(?![\w-])", text, re.IGNORECASE)
                    for token in (entity.canonical_name, *(alias.value for alias in entity.aliases))
                )
            )
            chunks.append(
                AssociationDocumentChunk(
                    source_span=span,
                    text=text[:4000],
                    truncated=len(text) > 4000,
                    candidate_entity_ids=matches,
                )
            )
        # Recheck access after loading text, before returning any preview to the administrator.
        latest = self.operations.get_document_catalog(kb_id, actor_id=actor.actor_id, role=actor)
        if latest.active_release_id != release.release_id:
            raise ValueError("ASSOCIATION_DOCUMENT_VERSION_CHANGED")
        return AssociationDocumentPreview(
            kb_id=kb_id,
            document_id=document_id,
            display_name=item.display_name,
            revision_id=current.revision_id,
            release_id=release.release_id,
            content_hash=current.content_hash,
            chunks=tuple(chunks),
        )

    def draft(self, scope: DocumentEntityScope, *, basis: str):
        return AssociationDefinition(
            association_id="document."
            + canonical_sha256((scope.entity_id, scope.document_id, scope.heading))[:24],
            display_name=scope.heading,
            basis=basis,
            document_scope=scope,
            source_versions={scope.kb_id: scope.release_id},
        )
