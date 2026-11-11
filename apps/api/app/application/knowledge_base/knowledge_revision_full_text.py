"""Read a scoped active KB revision without treating retrieval as full text.

The registered Goal adapter consumes this local read result. Its output is not
Evidence admission or an Analysis input. No storage reference or raw blob
leaves this module.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import PurePath
from typing import Protocol

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.agent_run.knowledge_revision_full_text import (
    KNOWLEDGE_FULLTEXT_CAPABILITY,
    KNOWLEDGE_FULLTEXT_OUTPUT,
    KnowledgeRevisionFullTextV2,
    KnowledgeRevisionTextChunkV2,
    RevisionSourceLocationV1,
)
from app.domain.ingestion.parsers.full_revision import FullRevisionParse, FullRevisionParseError
from app.domain.knowledge_base.documents import DocumentRevision, is_live_document_revision_binding
from app.domain.knowledge_base.ports import KnowledgeBaseVersionReader
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    KnowledgeBaseSnapshotRef,
)
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1

MAX_REVISION_FULLTEXT_BYTES = 10 * 1024 * 1024
MAX_REVISION_FULLTEXT_CHARS = 200_000
_TEXT_MEDIA_TYPES = frozenset(
    {
        "text/plain",
        "text/markdown",
        "text/x-markdown",
        "application/x-markdown",
    }
)


class RevisionBlobReader(Protocol):
    def read_revision_blob(
        self,
        kb_id: str,
        storage_ref: str,
        *,
        expected_content_hash: str,
    ) -> bytes: ...


class KnowledgeRevisionFullTextUnavailable(RuntimeError):
    """An ordinary per-Goal source/format limit; no source payload in the error."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class KnowledgeRevisionText:
    """Local complete decoded text, never a claim that Evidence has admitted it."""

    identity: AuthorizedDocumentIdentityV1
    release_ref: KnowledgeBaseSnapshotRef
    raw_byte_size: int
    decoded_text_hash: str
    document: ParsedDocument
    verified_at: datetime
    parser_name: str = "strict-utf8-revision-text"
    parser_version: str = "v1"
    full_text: KnowledgeRevisionFullTextV2 | None = None


class KnowledgeRevisionFullTextReader:
    def __init__(
        self,
        *,
        versions: KnowledgeBaseVersionReader,
        blobs: RevisionBlobReader,
        snapshots: AuthorizedKnowledgeBaseSnapshotService,
        access_tool: KnowledgeSearchTool,
        clock: Callable[[], datetime] | None = None,
        binary_parser: Callable[..., FullRevisionParse] | None = None,
    ):
        self._versions, self._blobs = versions, blobs
        self._snapshots, self._access_tool = snapshots, access_tool
        self._clock = clock or (lambda: datetime.now(UTC))
        self._binary_parser = binary_parser

    def read(
        self,
        scope: GoalKnowledgeScopeV1,
        identity: AuthorizedDocumentIdentityV1,
    ) -> KnowledgeRevisionText:
        revision, ref = self._require_current(scope, identity)
        if revision.byte_size > MAX_REVISION_FULLTEXT_BYTES:
            raise KnowledgeRevisionFullTextUnavailable("KNOWLEDGE_FULLTEXT_BYTE_LIMIT")
        media = revision.media_type.lower().split(";", 1)[0].strip()
        suffix = PurePath(identity.display_name).suffix.lower()
        binary = (media, suffix) in {
            ("application/pdf", ".pdf"),
            ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
        }
        if not (media in _TEXT_MEDIA_TYPES and suffix in {".txt", ".md"}) and not (
            binary and self._binary_parser is not None
        ):
            raise KnowledgeRevisionFullTextUnavailable(
                "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE"
            )
        try:
            raw = self._blobs.read_revision_blob(
                identity.kb_id,
                revision.storage_ref,
                expected_content_hash=identity.content_hash,
            )
        except Exception as exc:
            # Blob adapters own path/hash validation. Do not downgrade a failed
            # identity proof into an ordinary Goal failure or expose its path.
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_BLOB_UNVERIFIED") from exc
        if (
            not isinstance(raw, bytes)
            or len(raw) != revision.byte_size
            or sha256(raw).hexdigest() != identity.content_hash
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_BLOB_HASH_OR_SIZE_MISMATCH")
        if binary:
            return self._read_binary(raw, scope, identity, revision, ref)
        try:
            text = raw.decode("utf-8-sig", errors="strict")
        except UnicodeError as exc:
            raise KnowledgeRevisionFullTextUnavailable(
                "KNOWLEDGE_FULLTEXT_ENCODING_UNSUPPORTED"
            ) from exc
        if len(text) > MAX_REVISION_FULLTEXT_CHARS:
            raise KnowledgeRevisionFullTextUnavailable("KNOWLEDGE_FULLTEXT_CHAR_LIMIT")
        if not text.strip():
            raise KnowledgeRevisionFullTextUnavailable("KNOWLEDGE_FULLTEXT_SOURCE_EMPTY")
        current_revision, current_ref = self._require_current(scope, identity)
        if current_revision != revision or current_ref != ref:
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_REVISION_CHANGED")
        return KnowledgeRevisionText(
            identity=identity,
            release_ref=ref,
            raw_byte_size=len(raw),
            decoded_text_hash=sha256(text.encode("utf-8")).hexdigest(),
            verified_at=self._clock(),
            document=ParsedDocument(
                file_id=identity.document_id,
                file_name=identity.display_name,
                content_type=revision.media_type,
                blocks=[
                    ParsedBlock(
                        block_id="revision-text",
                        text=text,
                        source_span=f"revision:{identity.revision_id}:chars:0-{len(text)}",
                    )
                ],
            ),
        )

    def _read_binary(self, raw, scope, identity, revision, ref):
        try:
            parsed = self._binary_parser(
                raw,
                file_id=identity.document_id,
                file_name=identity.display_name,
                content_type=revision.media_type,
            )
        except FullRevisionParseError as exc:
            raise KnowledgeRevisionFullTextUnavailable(exc.code) from exc
        chunks, offset = [], 0
        for index, unit in enumerate(parsed.units, start=1):
            text = unit.text + "\n"
            if offset + len(text) > MAX_REVISION_FULLTEXT_CHARS:
                raise KnowledgeRevisionFullTextUnavailable("KNOWLEDGE_FULLTEXT_CHAR_LIMIT")
            location = RevisionSourceLocationV1(
                unit_index=index,
                page=unit.page,
                source_span=unit.source_span,
                table_id=unit.block_id if unit.kind == "table" else None,
            )
            for start in range(0, len(text), 4000):
                if len(chunks) >= 100:
                    raise KnowledgeRevisionFullTextUnavailable("KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT")
                part = text[start : start + 4000]
                chunks.append(
                    KnowledgeRevisionTextChunkV2(
                        ordinal=len(chunks) + 1,
                        char_start=offset + start,
                        char_end=offset + start + len(part),
                        text=part,
                        text_hash=sha256(part.encode("utf-8")).hexdigest(),
                        location=location,
                    )
                )
            offset += len(text)
        text = "".join(part.text for part in chunks)
        full = KnowledgeRevisionFullTextV2(
            identity=identity,
            release_ref=ref,
            raw_byte_size=len(raw),
            parser_name=parsed.parser_name,
            parser_version=parsed.parser_version,
            unit_count=len(parsed.units),
            decoded_text_hash=sha256(text.encode()).hexdigest(),
            decoded_char_count=len(text),
            chunks=tuple(chunks),
        )
        current_revision, current_ref = self._require_current(scope, identity)
        if current_revision != revision or current_ref != ref:
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_REVISION_CHANGED")
        return KnowledgeRevisionText(
            identity=identity,
            release_ref=ref,
            raw_byte_size=len(raw),
            decoded_text_hash=full.decoded_text_hash,
            verified_at=self._clock(),
            parser_name=parsed.parser_name,
            parser_version=parsed.parser_version,
            full_text=full,
            document=ParsedDocument(
                file_id=identity.document_id,
                file_name=identity.display_name,
                content_type=revision.media_type,
                blocks=list(parsed.units),
            ),
        )

    def _require_current(
        self,
        scope: GoalKnowledgeScopeV1,
        identity: AuthorizedDocumentIdentityV1,
    ) -> tuple[DocumentRevision, KnowledgeBaseSnapshotRef]:
        # Revalidate contracts even if an internal caller used model_copy.
        try:
            scope = GoalKnowledgeScopeV1.model_validate(scope.model_dump(mode="python"))
            identity = AuthorizedDocumentIdentityV1.model_validate(
                identity.model_dump(mode="python")
            )
            scope.require_current(self._clock())
        except (TypeError, ValueError) as exc:
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_SCOPE_INVALID") from exc
        sources = {item.kb_id: item for item in scope.sources}
        if (
            scope.node_scope.capability_id != KNOWLEDGE_FULLTEXT_CAPABILITY
            or scope.node_scope.output_type != KNOWLEDGE_FULLTEXT_OUTPUT
            or identity.kb_id not in sources
            or not scope.node_scope.goal_grant.document_ids
            or identity.document_id not in sources[identity.kb_id].document_ids
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_DOCUMENT_OUTSIDE_SCOPE")
        try:
            self._access_tool.revalidate_scope(scope)
            current = self._snapshots.capture(
                request_id=scope.grant.request_id,
                trace_id=scope.grant.trace_id,
                grant=scope.grant,
                retrieval_target_ids=tuple(sorted(sources)),
                include_document_identities=True,
            )
            refs = {item.kb_id: item for item in scope.snapshot.knowledge_bases}
            if {item.kb_id: item.ref_hash for item in current.snapshot.knowledge_bases} != {
                key: item.ref_hash for key, item in refs.items()
            } or identity not in current.document_identities:
                raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_ACTIVE_RELEASE_CHANGED")
            ref = refs[identity.kb_id]
            content = self._versions.get_content_version(identity.kb_id, ref.content_version_id)
            item = (
                next(
                    (
                        entry
                        for entry in content.manifest
                        if entry.document_id == identity.document_id and entry.enabled
                    ),
                    None,
                )
                if content
                else None
            )
            revision = self._versions.get_revision(identity.kb_id, identity.revision_id)
            document = self._versions.get_document(identity.kb_id, identity.document_id)
            if (
                content is None
                or content.status != "ready"
                or content.kb_id != identity.kb_id
                or content.content_version_id != ref.content_version_id
                or item is None
                or not is_live_document_revision_binding(
                    kb_id=identity.kb_id, item=item, document=document, revision=revision
                )
                or item.revision_id != identity.revision_id
                or item.content_hash != identity.content_hash
                or item.display_name != identity.display_name
            ):
                raise ExecutionScopeViolation("KNOWLEDGE_FULLTEXT_REVISION_BINDING_INVALID")
            return revision, ref
        except ExecutionScopeViolation:
            raise
        except Exception as exc:
            raise ExecutionScopeViolation(
                "KNOWLEDGE_FULLTEXT_ACCESS_OR_RELEASE_UNVERIFIED"
            ) from exc
