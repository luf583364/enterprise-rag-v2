"""Governed full-artifact access behind checkpoint-safe references.

The included resolver is deliberately request-scoped and in-memory. It proves
the access/hash/type contract for the current service runtime, but it is not a
durable Artifact Store and cannot support resume after a process restart.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Generic, Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr
from app.domain.retrieval.planner import RetrievalIndexBinding
from app.domain.table_facts.models import TableFact

ArtifactStage = Literal[
    "query_routing",
    "execution",
    "evidence",
    "analysis",
    "delivery",
    "persist_delivery",
    "emit_delivery",
]
TArtifact = TypeVar("TArtifact", bound=BaseModel)
AUTHORIZED_KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_KIND = "authorized_knowledge_base_catalog_snapshot"


class ArtifactResolverError(RuntimeError):
    pass


class ArtifactNotFound(ArtifactResolverError):
    pass


class ArtifactAccessDenied(ArtifactResolverError):
    pass


class ArtifactIntegrityError(ArtifactResolverError):
    pass


class ArtifactTypeMismatch(ArtifactResolverError):
    pass


class ArtifactCapacityExceeded(ArtifactResolverError):
    pass


class ArtifactAccessContext(ContractModel):
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef | None = None
    runtime_ref: RuntimeRef
    stage: ArtifactStage

    @model_validator(mode="after")
    def _scope_matches_stage(self) -> "ArtifactAccessContext":
        if self.stage != "query_routing" and self.scope_grant_ref is None:
            raise ValueError(f"{self.stage} Artifact access requires ScopeGrant")
        return self


@dataclass(frozen=True)
class ModelArtifactCodec(Generic[TArtifact]):
    """Explicit type/ref adapter; no resolver guesses domain hash semantics."""

    artifact_kind: str
    model_type: type[TArtifact]
    ref_builder: Callable[[TArtifact], ArtifactRef]
    producer_stages: frozenset[ArtifactStage]
    consumer_stages: frozenset[ArtifactStage]
    scope_required: bool = True

    def __post_init__(self) -> None:
        if not self.artifact_kind.strip():
            raise ValueError("artifact kind must be non-empty")
        if not issubclass(self.model_type, BaseModel):
            raise TypeError("artifact model type must be a Pydantic model")
        if not self.producer_stages or not self.consumer_stages:
            raise ValueError("Artifact codec stage allowlists must be non-empty")

    def to_ref(self, value: BaseModel) -> ArtifactRef:
        if type(value) is not self.model_type:
            raise ArtifactTypeMismatch(f"{self.artifact_kind} requires {self.model_type.__name__}")
        return self.ref_builder(value)


@dataclass(frozen=True)
class ResolvedKnowledgeBaseRetrievalArtifacts:
    """Server-only physical bindings for one immutable snapshot ref."""

    snapshot_ref: KnowledgeBaseSnapshotRef
    document_index_binding: RetrievalIndexBinding
    document_chunk_ids: tuple[str, ...]
    table_fact_index_version_id: str
    table_facts: tuple[TableFact, ...]
    content_version_manifest: tuple[ContentVersionManifestItem, ...]

    def __post_init__(self) -> None:
        if self.document_index_binding.index_version != self.snapshot_ref.document_index_version_id:
            raise ArtifactIntegrityError("document index binding does not match snapshot")
        if self.document_chunk_ids != tuple(sorted(set(self.document_chunk_ids))):
            raise ArtifactIntegrityError("document chunk IDs must be sorted and unique")
        if self.table_fact_index_version_id != self.snapshot_ref.table_fact_index_version_id:
            raise ArtifactIntegrityError("table-fact index binding does not match snapshot")
        fact_ids = tuple(item.fact_id for item in self.table_facts)
        if len(fact_ids) != len(set(fact_ids)):
            raise ArtifactIntegrityError("table-fact artifact contains duplicate facts")
        if any(item.kb_id != self.snapshot_ref.kb_id for item in self.table_facts):
            raise ArtifactIntegrityError("table-fact artifact exceeds snapshot KB scope")
        document_ids = tuple(item.document_id for item in self.content_version_manifest)
        if document_ids != tuple(sorted(set(document_ids))):
            raise ArtifactIntegrityError("content version manifest must be sorted and unique")
        if any(not item.enabled for item in self.content_version_manifest):
            raise ArtifactIntegrityError("retrieval manifest cannot contain disabled documents")
        if any(item.file_id not in set(document_ids) for item in self.table_facts):
            raise ArtifactIntegrityError("table-fact artifact exceeds content version manifest")


@dataclass(frozen=True)
class KnowledgeBaseSnapshotDocumentLineageInspection:
    """Safe exact-ContentVersion projection available before backend reads."""

    snapshot_ref: KnowledgeBaseSnapshotRef
    content_manifest_hash: str
    content_version_manifest: tuple[ContentVersionManifestItem, ...]

    def __post_init__(self) -> None:
        if len(self.content_manifest_hash) != 64 or any(
            char not in "0123456789abcdef" for char in self.content_manifest_hash
        ):
            raise ArtifactIntegrityError("content manifest hash must be lowercase SHA-256")
        document_ids = tuple(item.document_id for item in self.content_version_manifest)
        if document_ids != tuple(sorted(set(document_ids))):
            raise ArtifactIntegrityError("content version manifest must be sorted and unique")
        if any(not item.enabled for item in self.content_version_manifest):
            raise ArtifactIntegrityError("lineage inspection cannot contain disabled documents")


@runtime_checkable
class KnowledgeBaseSnapshotArtifactResolver(Protocol):
    """Resolve immutable index artifacts without reading an active pointer."""

    def inspect_snapshot_document_lineage(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> KnowledgeBaseSnapshotDocumentLineageInspection: ...

    def resolve_knowledge_base_snapshot(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts: ...


def authorized_knowledge_base_snapshot_codec() -> ModelArtifactCodec[
    AuthorizedKnowledgeBaseCatalogSnapshot
]:
    """Codec for the full request artifact; checkpoints keep only its ref."""

    return ModelArtifactCodec(
        artifact_kind=AUTHORIZED_KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_KIND,
        model_type=AuthorizedKnowledgeBaseCatalogSnapshot,
        ref_builder=lambda snapshot: ArtifactRef(
            artifact_id=snapshot.snapshot_id,
            revision=1,
            artifact_hash=snapshot.snapshot_hash,
        ),
        producer_stages=frozenset({"execution"}),
        consumer_stages=frozenset({"execution", "evidence", "analysis", "delivery"}),
    )


@runtime_checkable
class ArtifactResolver(Protocol):
    def put(
        self,
        artifact_kind: NonEmptyStr,
        artifact: BaseModel,
        *,
        access: ArtifactAccessContext,
    ) -> ArtifactRef: ...

    def resolve(
        self,
        ref: ArtifactRef,
        *,
        expected_kind: NonEmptyStr,
        expected_type: type[TArtifact],
        access: ArtifactAccessContext,
    ) -> TArtifact: ...

    def release(self, agent_run_id: str, *, runtime_ref: RuntimeRef) -> None:
        """Delete all request-local material for one completed AgentRun."""


@dataclass(frozen=True)
class _StoredArtifact:
    artifact_kind: str
    ref: ArtifactRef
    payload: bytes
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef | None
    runtime_ref: RuntimeRef
    expires_at: datetime

    @property
    def byte_size(self) -> int:
        return len(self.payload)


class RequestScopedArtifactResolver:
    """Bounded in-memory resolver with identity, scope and integrity checks."""

    def __init__(
        self,
        codecs: Iterable[ModelArtifactCodec],
        *,
        clock: Callable[[], datetime] | None = None,
        ttl_seconds: int = 300,
        max_entries: int = 1_024,
        max_entries_per_run: int = 128,
        max_entry_bytes: int = 2 * 1024 * 1024,
        max_bytes: int = 64 * 1024 * 1024,
        max_bytes_per_run: int = 8 * 1024 * 1024,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("Artifact TTL must be positive")
        if max_entries <= 0 or max_entries_per_run <= 0:
            raise ValueError("Artifact capacities must be positive")
        if max_entries_per_run > max_entries:
            raise ValueError("per-run Artifact capacity cannot exceed global capacity")
        if min(max_entry_bytes, max_bytes, max_bytes_per_run) <= 0:
            raise ValueError("Artifact byte capacities must be positive")
        if max_entry_bytes > max_bytes_per_run or max_bytes_per_run > max_bytes:
            raise ValueError("Artifact byte capacities must be monotonically bounded")
        codec_values = tuple(codecs)
        by_kind = {codec.artifact_kind: codec for codec in codec_values}
        if len(by_kind) != len(codec_values):
            raise ValueError("Artifact codec kinds must be unique")
        self._codecs = by_kind
        self._clock = clock or (lambda: datetime.now(UTC))
        self._ttl = timedelta(seconds=ttl_seconds)
        self._max_entries = max_entries
        self._max_entries_per_run = max_entries_per_run
        self._max_entry_bytes = max_entry_bytes
        self._max_bytes = max_bytes
        self._max_bytes_per_run = max_bytes_per_run
        self._entries: dict[tuple[str, str, int], _StoredArtifact] = {}
        self._lock = RLock()

    def put(
        self,
        artifact_kind: str,
        artifact: BaseModel,
        *,
        access: ArtifactAccessContext,
    ) -> ArtifactRef:
        codec = self._codec(artifact_kind)
        self._authorize_stage(codec, access, producing=True)
        ref = codec.to_ref(artifact)
        payload = artifact.model_dump_json().encode("utf-8")
        if len(payload) > self._max_entry_bytes:
            raise ArtifactCapacityExceeded("per-entry Artifact byte capacity exceeded")
        restored = codec.model_type.model_validate_json(payload)
        if codec.to_ref(restored) != ref:
            raise ArtifactIntegrityError("serialized Artifact does not match its ref")
        now = self._now()
        self._validate_active_scope(access, now=now)
        key = (access.request_ref.agent_run_id, ref.artifact_id, ref.revision)
        with self._lock:
            self._purge_expired(now)
            existing = self._entries.get(key)
            if existing is not None:
                self._assert_binding(existing, access)
                if existing.ref != ref:
                    raise ArtifactIntegrityError("Artifact identity reused with different hash")
                if existing.artifact_kind != artifact_kind:
                    raise ArtifactTypeMismatch("Artifact identity reused with different kind")
                if existing.payload != payload:
                    raise ArtifactIntegrityError("Artifact ref reused with different value")
                return existing.ref
            if len(self._entries) >= self._max_entries:
                raise ArtifactCapacityExceeded("global Artifact capacity exceeded")
            run_count = sum(item[0] == access.request_ref.agent_run_id for item in self._entries)
            if run_count >= self._max_entries_per_run:
                raise ArtifactCapacityExceeded("per-run Artifact capacity exceeded")
            current_bytes = sum(item.byte_size for item in self._entries.values())
            if current_bytes + len(payload) > self._max_bytes:
                raise ArtifactCapacityExceeded("global Artifact byte capacity exceeded")
            run_bytes = sum(
                item.byte_size
                for key, item in self._entries.items()
                if key[0] == access.request_ref.agent_run_id
            )
            if run_bytes + len(payload) > self._max_bytes_per_run:
                raise ArtifactCapacityExceeded("per-run Artifact byte capacity exceeded")
            grant_expiry = (
                access.scope_grant_ref.expires_at
                if access.scope_grant_ref is not None
                else now + self._ttl
            )
            self._entries[key] = _StoredArtifact(
                artifact_kind=artifact_kind,
                ref=ref,
                payload=payload,
                request_ref=access.request_ref,
                scope_grant_ref=access.scope_grant_ref,
                runtime_ref=access.runtime_ref,
                expires_at=min(now + self._ttl, grant_expiry),
            )
        return ref

    def resolve(
        self,
        ref: ArtifactRef,
        *,
        expected_kind: str,
        expected_type: type[TArtifact],
        access: ArtifactAccessContext,
    ) -> TArtifact:
        codec = self._codec(expected_kind)
        self._authorize_stage(codec, access, producing=False)
        if codec.model_type is not expected_type:
            raise ArtifactTypeMismatch("expected model type does not match Artifact codec")
        now = self._now()
        self._validate_active_scope(access, now=now)
        key = (access.request_ref.agent_run_id, ref.artifact_id, ref.revision)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                raise ArtifactNotFound("Artifact ref was not found for this AgentRun")
            if entry.expires_at <= now:
                self._entries.pop(key, None)
                raise ArtifactAccessDenied("Artifact access expired")
            self._assert_binding(entry, access)
            if entry.artifact_kind != expected_kind:
                raise ArtifactTypeMismatch("Artifact kind mismatch")
            if entry.ref != ref:
                raise ArtifactIntegrityError("Artifact hash mismatch")
            restored = codec.model_type.model_validate_json(entry.payload)
            actual_ref = codec.to_ref(restored)
            if actual_ref != entry.ref:
                raise ArtifactIntegrityError("stored Artifact no longer matches its ref")
            if type(restored) is not expected_type:
                raise ArtifactTypeMismatch("stored Artifact model type mismatch")
            return restored

    def release(self, agent_run_id: str, *, runtime_ref: RuntimeRef) -> None:
        with self._lock:
            keys = [
                key
                for key, value in self._entries.items()
                if key[0] == agent_run_id and value.runtime_ref == runtime_ref
            ]
            for key in keys:
                self._entries.pop(key, None)

    def _codec(self, artifact_kind: str) -> ModelArtifactCodec:
        codec = self._codecs.get(artifact_kind)
        if codec is None:
            raise ArtifactTypeMismatch(f"unsupported Artifact kind: {artifact_kind}")
        return codec

    def _assert_binding(
        self,
        entry: _StoredArtifact,
        access: ArtifactAccessContext,
    ) -> None:
        if entry.request_ref != access.request_ref:
            raise ArtifactAccessDenied("Artifact request binding mismatch")
        if entry.runtime_ref != access.runtime_ref:
            raise ArtifactAccessDenied("Artifact runtime binding mismatch")
        if entry.scope_grant_ref is not None and entry.scope_grant_ref != access.scope_grant_ref:
            raise ArtifactAccessDenied("Artifact ScopeGrant binding mismatch")

    def _authorize_stage(
        self,
        codec: ModelArtifactCodec,
        access: ArtifactAccessContext,
        *,
        producing: bool,
    ) -> None:
        allowed = codec.producer_stages if producing else codec.consumer_stages
        if access.stage not in allowed:
            operation = "producer" if producing else "consumer"
            raise ArtifactAccessDenied(f"Artifact {operation} stage is not allowlisted")
        if codec.scope_required and access.scope_grant_ref is None:
            raise ArtifactAccessDenied("Artifact kind requires ScopeGrant binding")

    def _validate_active_scope(
        self,
        access: ArtifactAccessContext,
        *,
        now: datetime,
    ) -> None:
        grant = access.scope_grant_ref
        if grant is None:
            return
        if not grant.issued_at <= now < grant.expires_at:
            raise ArtifactAccessDenied("ScopeGrant expired or not yet active")

    def _purge_expired(self, now: datetime) -> None:
        keys = [key for key, value in self._entries.items() if value.expires_at <= now]
        for key in keys:
            self._entries.pop(key, None)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Artifact Resolver clock must be timezone-aware")
        return value
