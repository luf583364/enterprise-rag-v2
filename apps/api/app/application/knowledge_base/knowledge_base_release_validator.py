"""Deep, read-only validation for immutable KB Release candidates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    ProfileIndexArtifactMember,
    PublishedProfileIndexArtifact,
)
from app.domain.knowledge_base.documents import (
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    TableFactIndexArtifactInspectionV1,
)
from app.infrastructure.embedding.base import PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    validate_release_bindings,
)


_BUILD_DEADLINE = timedelta(hours=4)

# Compatibility aliases keep one authoritative DTO definition in the domain module.
DocumentIndexArtifactInspection = DocumentIndexArtifactInspectionV1
TableFactIndexArtifactInspection = TableFactIndexArtifactInspectionV1


class KnowledgeBaseReleaseValidationError(KnowledgeBaseReleaseError):
    """Stable, payload-free candidate validation failure."""


class ReleaseValidationStore(Protocol):
    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None: ...

    def get_document_index_version(
        self, kb_id: str, document_index_version_id: str
    ) -> KnowledgeBaseDocumentIndexVersion | None: ...

    def get_table_fact_index_version(
        self, kb_id: str, table_fact_index_version_id: str
    ) -> KnowledgeBaseTableFactIndexVersion | None: ...

    def get_profile_version(
        self, kb_id: str, profile_version_id: str
    ) -> KnowledgeBaseProfileVersion | None: ...

    def get_profile_index_version(
        self, profile_index_version_id: str
    ) -> KnowledgeBaseProfileIndexVersion | None: ...

    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None: ...

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None: ...


class CandidateIndexArtifactInspector(Protocol):
    def get_document_index_artifact(
        self, kb_id: str, document_index_version_id: str
    ) -> DocumentIndexArtifactInspectionV1: ...

    def get_table_fact_index_artifact(
        self, kb_id: str, table_fact_index_version_id: str
    ) -> TableFactIndexArtifactInspectionV1: ...


class CandidateProfileIndexArtifactInspector(Protocol):
    def inspect(self, *, profile_index_version_id: str) -> PublishedProfileIndexArtifact: ...


@dataclass(frozen=True, slots=True)
class ValidatedKnowledgeBaseReleaseInputs:
    content_version: KnowledgeBaseContentVersion
    document_index_version: KnowledgeBaseDocumentIndexVersion
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion
    profile_version: KnowledgeBaseProfileVersion
    profile_index_version: KnowledgeBaseProfileIndexVersion
    document_artifact: DocumentIndexArtifactInspectionV1
    table_fact_artifact: TableFactIndexArtifactInspectionV1
    profile_artifact: PublishedProfileIndexArtifact


@dataclass(frozen=True, slots=True)
class _LoadedBindings:
    content_version: KnowledgeBaseContentVersion
    document_index_version: KnowledgeBaseDocumentIndexVersion
    table_fact_index_version: KnowledgeBaseTableFactIndexVersion
    profile_version: KnowledgeBaseProfileVersion
    profile_index_version: KnowledgeBaseProfileIndexVersion


class KnowledgeBaseReleaseValidator:
    def __init__(
        self,
        *,
        store: ReleaseValidationStore,
        artifact_inspector: CandidateIndexArtifactInspector,
        profile_artifact_inspector: CandidateProfileIndexArtifactInspector,
    ) -> None:
        self._store = store
        self._artifacts = artifact_inspector
        self._profile_artifacts = profile_artifact_inspector

    def validate(self, release: KnowledgeBaseRelease) -> ValidatedKnowledgeBaseReleaseInputs:
        bindings = self._load_bindings(release)
        self._validate_ready_bindings(release, bindings)
        self._validate_revisions_and_documents(bindings.content_version)
        document_artifact = self._inspect_document_artifact(release, bindings)
        table_fact_artifact = self._inspect_table_fact_artifact(release, bindings)
        profile_artifact = self._inspect_profile_artifact(bindings)
        self._validate_deadline(release)
        return ValidatedKnowledgeBaseReleaseInputs(
            content_version=bindings.content_version,
            document_index_version=bindings.document_index_version,
            table_fact_index_version=bindings.table_fact_index_version,
            profile_version=bindings.profile_version,
            profile_index_version=bindings.profile_index_version,
            document_artifact=document_artifact,
            table_fact_artifact=table_fact_artifact,
            profile_artifact=profile_artifact,
        )

    def _load_bindings(self, release: KnowledgeBaseRelease) -> _LoadedBindings:
        try:
            content = self._store.get_content_version(release.kb_id, release.content_version_id)
            document_index = self._store.get_document_index_version(
                release.kb_id, release.document_index_version_id
            )
            table_index = self._store.get_table_fact_index_version(
                release.kb_id, release.table_fact_index_version_id
            )
            profile = self._store.get_profile_version(release.kb_id, release.profile_version_id)
            profile_index = self._store.get_profile_index_version(release.profile_index_version_id)
        except Exception as exc:
            raise KnowledgeBaseReleaseValidationError(
                "RELEASE_VALIDATION_DEPENDENCY_FAILED"
            ) from exc
        if not isinstance(content, KnowledgeBaseContentVersion):
            raise KnowledgeBaseReleaseValidationError("CONTENT_VERSION_NOT_FOUND")
        if not isinstance(document_index, KnowledgeBaseDocumentIndexVersion):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_NOT_FOUND")
        if not isinstance(table_index, KnowledgeBaseTableFactIndexVersion):
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_NOT_FOUND")
        if not isinstance(profile, KnowledgeBaseProfileVersion):
            raise KnowledgeBaseReleaseValidationError("PROFILE_VERSION_NOT_APPROVED")
        if not isinstance(profile_index, KnowledgeBaseProfileIndexVersion):
            raise KnowledgeBaseReleaseValidationError("PROFILE_INDEX_NOT_FOUND")
        return _LoadedBindings(
            content_version=content,
            document_index_version=document_index,
            table_fact_index_version=table_index,
            profile_version=profile,
            profile_index_version=profile_index,
        )

    @staticmethod
    def _validate_ready_bindings(
        release: KnowledgeBaseRelease,
        bindings: _LoadedBindings,
    ) -> None:
        if (
            release.status != "ready"
            or bindings.content_version.status != "ready"
            or bindings.document_index_version.status != "ready"
            or bindings.table_fact_index_version.status != "ready"
            or bindings.profile_index_version.status != "ready"
        ):
            raise KnowledgeBaseReleaseValidationError("RELEASE_BINDINGS_NOT_READY")
        if (
            bindings.document_index_version.embedding_fingerprint
            != bindings.profile_index_version.embedding_fingerprint
        ):
            raise KnowledgeBaseReleaseValidationError("RELEASE_EMBEDDING_FINGERPRINT_MISMATCH")
        try:
            validate_release_bindings(
                release=release,
                content_version=bindings.content_version,
                document_index_version=bindings.document_index_version,
                table_fact_index_version=bindings.table_fact_index_version,
                profile_version=bindings.profile_version,
                profile_index_version=bindings.profile_index_version,
            )
        except ValueError as exc:
            raise KnowledgeBaseReleaseValidationError("RELEASE_BINDING_MISMATCH") from exc

    def _validate_revisions_and_documents(
        self, content_version: KnowledgeBaseContentVersion
    ) -> None:
        for item in content_version.manifest:
            try:
                document = self._store.get_document(content_version.kb_id, item.document_id)
                revision = self._store.get_revision(content_version.kb_id, item.revision_id)
            except Exception as exc:
                raise KnowledgeBaseReleaseValidationError(
                    "RELEASE_VALIDATION_DEPENDENCY_FAILED"
                ) from exc
            if not isinstance(document, KnowledgeBaseDocument):
                raise KnowledgeBaseReleaseValidationError("RELEASE_DOCUMENT_NOT_FOUND")
            if (
                document.kb_id != content_version.kb_id
                or document.document_id != item.document_id
                or document.tombstoned_at is not None
                or document.emergency_disabled
            ):
                raise KnowledgeBaseReleaseValidationError("RELEASE_DOCUMENT_UNAVAILABLE")
            if not isinstance(revision, DocumentRevision):
                raise KnowledgeBaseReleaseValidationError("REVISION_NOT_FOUND")
            if (
                revision.kb_id != content_version.kb_id
                or revision.document_id != item.document_id
                or revision.revision_id != item.revision_id
                or revision.revision_number != item.revision_number
                or revision.content_hash != item.content_hash
            ):
                raise KnowledgeBaseReleaseValidationError("REVISION_BINDING_MISMATCH")

    def _inspect_document_artifact(
        self,
        release: KnowledgeBaseRelease,
        bindings: _LoadedBindings,
    ) -> DocumentIndexArtifactInspectionV1:
        try:
            artifact = self._artifacts.get_document_index_artifact(
                release.kb_id, release.document_index_version_id
            )
        except Exception as exc:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_ARTIFACT_UNREADABLE") from exc
        if not isinstance(artifact, DocumentIndexArtifactInspectionV1):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_ARTIFACT_UNREADABLE")
        index = bindings.document_index_version
        content = bindings.content_version
        if (
            artifact.kb_id != release.kb_id
            or artifact.content_version_id != content.content_version_id
        ):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_BINDING_MISMATCH")
        if artifact.content_manifest_hash != content.manifest_hash:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_MANIFEST_MISMATCH")
        if (
            artifact.artifact_hash != index.artifact_hash
            or artifact.chunk_count != index.chunk_count
        ):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_ARTIFACT_MISMATCH")
        if artifact.embedded_chunk_count != artifact.chunk_count:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_EMBEDDING_INCOMPLETE")
        if (
            artifact.embedding_fingerprint is not None
            and artifact.embedding_fingerprint != index.embedding_fingerprint
        ):
            raise KnowledgeBaseReleaseValidationError(
                "DOCUMENT_INDEX_EMBEDDING_FINGERPRINT_MISMATCH"
            )
        if index.embedding_fingerprint.startswith(PUBLISHED_EMBEDDING_FINGERPRINT_PREFIX) and (
            artifact.embedding_fingerprint != index.embedding_fingerprint
            or artifact.model_access_embedding_snapshot is None
            or artifact.model_access_embedding_snapshot.embedding_fingerprint
            != index.embedding_fingerprint
        ):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_EMBEDDING_SNAPSHOT_MISSING")
        expected_document_ids = tuple(item.document_id for item in content.manifest if item.enabled)
        computed_unknown = tuple(sorted(set(artifact.document_ids) - set(expected_document_ids)))
        if computed_unknown or artifact.unknown_document_ids != computed_unknown:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_UNKNOWN_DOCUMENT")
        if artifact.document_ids != expected_document_ids:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_DOCUMENT_SET_MISMATCH")
        if expected_document_ids and artifact.chunk_count == 0:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_EMBEDDING_INCOMPLETE")
        if expected_document_ids and not artifact.smoke_document_ids:
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_SMOKE_TEST_FAILED")
        if not set(artifact.smoke_document_ids).issubset(expected_document_ids):
            raise KnowledgeBaseReleaseValidationError("DOCUMENT_INDEX_SMOKE_TEST_FAILED")
        return artifact

    def _inspect_table_fact_artifact(
        self,
        release: KnowledgeBaseRelease,
        bindings: _LoadedBindings,
    ) -> TableFactIndexArtifactInspectionV1:
        try:
            artifact = self._artifacts.get_table_fact_index_artifact(
                release.kb_id, release.table_fact_index_version_id
            )
        except Exception as exc:
            raise KnowledgeBaseReleaseValidationError(
                "TABLE_FACT_INDEX_ARTIFACT_UNREADABLE"
            ) from exc
        if not isinstance(artifact, TableFactIndexArtifactInspectionV1):
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_ARTIFACT_UNREADABLE")
        index = bindings.table_fact_index_version
        content = bindings.content_version
        if (
            artifact.kb_id != release.kb_id
            or artifact.content_version_id != content.content_version_id
        ):
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_BINDING_MISMATCH")
        if artifact.content_manifest_hash != content.manifest_hash:
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_MANIFEST_MISMATCH")
        if artifact.artifact_hash != index.artifact_hash or artifact.fact_count != index.fact_count:
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_ARTIFACT_MISMATCH")
        expected_document_ids = {item.document_id for item in content.manifest if item.enabled}
        computed_unknown = tuple(sorted(set(artifact.document_ids) - expected_document_ids))
        if computed_unknown or artifact.unknown_document_ids != computed_unknown:
            raise KnowledgeBaseReleaseValidationError("TABLE_FACT_INDEX_UNKNOWN_DOCUMENT")
        return artifact

    def _inspect_profile_artifact(
        self,
        bindings: _LoadedBindings,
    ) -> PublishedProfileIndexArtifact:
        profile_index = bindings.profile_index_version
        try:
            artifact = self._profile_artifacts.inspect(
                profile_index_version_id=profile_index.profile_index_version_id
            )
            profiles = tuple(
                self._store.get_profile_version(member.kb_id, member.profile_version_id)
                for member in profile_index.members
            )
        except Exception as exc:
            raise KnowledgeBaseReleaseValidationError("PROFILE_INDEX_ARTIFACT_UNREADABLE") from exc
        if not isinstance(artifact, PublishedProfileIndexArtifact) or any(
            not isinstance(profile, KnowledgeBaseProfileVersion) for profile in profiles
        ):
            raise KnowledgeBaseReleaseValidationError("PROFILE_INDEX_ARTIFACT_UNREADABLE")
        if any(
            profile.kb_id != member.kb_id or profile.profile_version_id != member.profile_version_id
            for member, profile in zip(profile_index.members, profiles, strict=True)
            if isinstance(profile, KnowledgeBaseProfileVersion)
        ):
            raise KnowledgeBaseReleaseValidationError("PROFILE_INDEX_ARTIFACT_MISMATCH")
        expected_members = tuple(
            ProfileIndexArtifactMember(
                kb_id=profile.kb_id,
                profile_version_id=profile.profile_version_id,
                profile_hash=profile.profile_hash,
            )
            for profile in profiles
            if isinstance(profile, KnowledgeBaseProfileVersion)
        )
        if (
            artifact.artifact_hash != profile_index.artifact_hash
            or artifact.embedded_member_count != len(profile_index.members)
            or artifact.members != expected_members
            or artifact.embedding_fingerprint != profile_index.embedding_fingerprint
            or not isinstance(artifact.backend_ref, str)
            or not artifact.backend_ref.strip()
        ):
            raise KnowledgeBaseReleaseValidationError("PROFILE_INDEX_ARTIFACT_MISMATCH")
        return artifact

    @staticmethod
    def _validate_deadline(release: KnowledgeBaseRelease) -> None:
        if release.ready_at is None or release.ready_at - release.created_at > _BUILD_DEADLINE:
            raise KnowledgeBaseReleaseValidationError("RELEASE_BUILD_DEADLINE_EXCEEDED")
        if release.retain_until < release.ready_at + timedelta(days=360):
            raise KnowledgeBaseReleaseValidationError("RELEASE_RETENTION_TOO_SHORT")
