"""Governed full-artifact access behind checkpoint-safe references.

The included resolver is deliberately request-scoped and in-memory. It proves
the access/hash/type contract for the current service runtime, but it is not a
durable Artifact Store and cannot support resume after a process restart.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import RLock
from typing import Generic, Literal, Protocol, TypeVar, runtime_checkable
from zlib import compress as zlib_compress
from zlib import decompressobj as zlib_decompressobj

from pydantic import BaseModel, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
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
TVersionedArtifact = TypeVar("TVersionedArtifact", bound=BaseModel)
TVersionedRef = TypeVar("TVersionedRef", bound=VersionedArtifactRefV1)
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


class ArtifactAccessContextV3(ContractModel):
    """Exact request/scope/runtime binding captured once by the orchestrator."""

    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    stage: ArtifactStage

    @model_validator(mode="after")
    def _scope_is_required(self) -> "ArtifactAccessContextV3":
        if self.stage == "query_routing":
            raise ValueError("V3 versioned Artifact access begins after Query Routing")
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
class VersionedModelArtifactCodec(Generic[TVersionedArtifact, TVersionedRef]):
    """Exact V3 model/ref adapter; schema and ref subtype are never inferred."""

    artifact_kind: str
    artifact_schema_version: str
    model_type: type[TVersionedArtifact]
    ref_type: type[TVersionedRef]
    ref_builder: Callable[[TVersionedArtifact, ArtifactAccessContextV3], TVersionedRef]
    producer_stages: frozenset[ArtifactStage]
    consumer_stages: frozenset[ArtifactStage]

    def __post_init__(self) -> None:
        if not self.artifact_kind.strip() or not self.artifact_schema_version.strip():
            raise ValueError("versioned Artifact kind and schema must be non-empty")
        if not issubclass(self.model_type, BaseModel):
            raise TypeError("versioned Artifact model type must be a Pydantic model")
        if not issubclass(self.ref_type, VersionedArtifactRefV1):
            raise TypeError("versioned Artifact ref type must extend VersionedArtifactRefV1")
        if not self.producer_stages or not self.consumer_stages:
            raise ValueError("versioned Artifact codec stage allowlists must be non-empty")
        schema_field = self.model_type.model_fields.get("schema_version")
        if schema_field is not None and schema_field.default != self.artifact_schema_version:
            raise ValueError("versioned Artifact codec schema does not match its model")

    def to_ref(
        self,
        value: BaseModel,
        access: ArtifactAccessContextV3,
    ) -> TVersionedRef:
        if type(value) is not self.model_type:
            raise ArtifactTypeMismatch(
                f"{self.artifact_kind} requires exact {self.model_type.__name__}"
            )
        ref = self.ref_builder(value, access)
        if type(ref) is not self.ref_type:
            raise ArtifactTypeMismatch(
                f"{self.artifact_kind} requires exact {self.ref_type.__name__}"
            )
        if ref.artifact_schema_version != self.artifact_schema_version:
            raise ArtifactTypeMismatch("versioned Artifact ref schema mismatch")
        return ref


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


@runtime_checkable
class ArtifactResolverV3(Protocol):
    def bind_v3(self, access: ArtifactAccessContextV3) -> "BoundArtifactResolverV3": ...

    def release_v3(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None: ...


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


@dataclass(frozen=True)
class _StoredArtifactV3:
    artifact_kind: str
    ref: VersionedArtifactRefV1
    compressed_payload: bytes
    serialized_sha256: str
    uncompressed_size: int
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    expires_at: datetime
    encoding: Literal["zlib"] = "zlib"

    @property
    def byte_size(self) -> int:
        return len(self.compressed_payload)


class BoundArtifactResolverV3:
    """Node-facing resolver session with immutable orchestrator-owned bindings."""

    __slots__ = ("_access", "_resolver")

    def __init__(
        self,
        resolver: "RequestScopedArtifactResolver",
        access: ArtifactAccessContextV3,
    ) -> None:
        self._resolver = resolver
        self._access = access

    def put(
        self,
        artifact_kind: str,
        artifact: BaseModel,
    ) -> VersionedArtifactRefV1:
        return self._resolver._put_v3(artifact_kind, artifact, access=self._access)

    def resolve(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_kind: str,
        expected_type: type[TVersionedArtifact],
    ) -> TVersionedArtifact:
        return self._resolver._resolve_v3(
            ref,
            expected_kind=expected_kind,
            expected_type=expected_type,
            access=self._access,
        )


class RequestScopedArtifactResolver:
    """Bounded in-memory resolver with identity, scope and integrity checks."""

    def __init__(
        self,
        codecs: Iterable[ModelArtifactCodec | VersionedModelArtifactCodec],
        *,
        clock: Callable[[], datetime] | None = None,
        ttl_seconds: int = 300,
        max_entries: int = 1_024,
        max_entries_per_run: int = 128,
        max_entry_bytes: int = 2 * 1024 * 1024,
        max_bytes: int = 64 * 1024 * 1024,
        max_bytes_per_run: int = 8 * 1024 * 1024,
        v3_ttl_seconds: int = 900,
        v3_max_uncompressed_entry_bytes: int = 64 * 1024 * 1024,
        v3_max_uncompressed_bytes_per_run: int = 256 * 1024 * 1024,
        v3_max_uncompressed_bytes: int = 1024 * 1024 * 1024,
        v3_max_compressed_entry_bytes: int = 2 * 1024 * 1024,
        v3_max_compressed_bytes_per_run: int = 8 * 1024 * 1024,
        v3_max_compressed_bytes: int = 64 * 1024 * 1024,
        v3_max_inflight_uncompressed_bytes: int = 128 * 1024 * 1024,
        v3_max_inflight_resolutions: int = 2,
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
        if v3_ttl_seconds <= 0:
            raise ValueError("V3 Artifact TTL must be positive")
        if (
            min(
                v3_max_uncompressed_entry_bytes,
                v3_max_uncompressed_bytes_per_run,
                v3_max_uncompressed_bytes,
                v3_max_compressed_entry_bytes,
                v3_max_compressed_bytes_per_run,
                v3_max_compressed_bytes,
                v3_max_inflight_uncompressed_bytes,
                v3_max_inflight_resolutions,
            )
            <= 0
        ):
            raise ValueError("V3 Artifact capacities must be positive")
        if not (
            v3_max_uncompressed_entry_bytes
            <= v3_max_uncompressed_bytes_per_run
            <= v3_max_uncompressed_bytes
        ):
            raise ValueError("V3 logical capacities must be monotonically bounded")
        if not (
            v3_max_compressed_entry_bytes
            <= v3_max_compressed_bytes_per_run
            <= v3_max_compressed_bytes
        ):
            raise ValueError("V3 compressed capacities must be monotonically bounded")
        if v3_max_uncompressed_entry_bytes > v3_max_inflight_uncompressed_bytes:
            raise ValueError("V3 inflight bytes must admit one maximum-size Artifact")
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
        self._v3_ttl = timedelta(seconds=v3_ttl_seconds)
        self._v3_max_uncompressed_entry_bytes = v3_max_uncompressed_entry_bytes
        self._v3_max_uncompressed_bytes_per_run = v3_max_uncompressed_bytes_per_run
        self._v3_max_uncompressed_bytes = v3_max_uncompressed_bytes
        self._v3_max_compressed_entry_bytes = v3_max_compressed_entry_bytes
        self._v3_max_compressed_bytes_per_run = v3_max_compressed_bytes_per_run
        self._v3_max_compressed_bytes = v3_max_compressed_bytes
        self._v3_max_inflight_uncompressed_bytes = v3_max_inflight_uncompressed_bytes
        self._v3_max_inflight_resolutions = v3_max_inflight_resolutions
        self._entries: dict[tuple[object, ...], _StoredArtifact | _StoredArtifactV3] = {}
        self._entry_count_by_run: dict[str, int] = {}
        self._resident_bytes = 0
        self._resident_bytes_by_run: dict[str, int] = {}
        self._v3_uncompressed_bytes = 0
        self._v3_uncompressed_bytes_by_run: dict[str, int] = {}
        self._v3_inflight_uncompressed_bytes = 0
        self._v3_inflight_resolutions = 0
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
                if not isinstance(existing, _StoredArtifact):
                    raise ArtifactTypeMismatch("Artifact identity reused across ref families")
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
            run_count = self._entry_count_by_run.get(access.request_ref.agent_run_id, 0)
            if run_count >= self._max_entries_per_run:
                raise ArtifactCapacityExceeded("per-run Artifact capacity exceeded")
            if self._resident_bytes + len(payload) > self._max_bytes:
                raise ArtifactCapacityExceeded("global Artifact byte capacity exceeded")
            run_bytes = self._resident_bytes_by_run.get(access.request_ref.agent_run_id, 0)
            if run_bytes + len(payload) > self._max_bytes_per_run:
                raise ArtifactCapacityExceeded("per-run Artifact byte capacity exceeded")
            grant_expiry = (
                access.scope_grant_ref.expires_at
                if access.scope_grant_ref is not None
                else now + self._ttl
            )
            entry = _StoredArtifact(
                artifact_kind=artifact_kind,
                ref=ref,
                payload=payload,
                request_ref=access.request_ref,
                scope_grant_ref=access.scope_grant_ref,
                runtime_ref=access.runtime_ref,
                expires_at=min(now + self._ttl, grant_expiry),
            )
            self._entries[key] = entry
            self._record_entry_added(access.request_ref.agent_run_id, entry)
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
            if not isinstance(entry, _StoredArtifact):
                raise ArtifactTypeMismatch("Artifact ref family mismatch")
            if entry.expires_at <= now:
                self._remove_entry(key)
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

    def bind_v3(self, access: ArtifactAccessContextV3) -> BoundArtifactResolverV3:
        """Bind immutable authority once; node calls cannot replace any binding."""

        resolved = ArtifactAccessContextV3.model_validate(
            access.model_dump(mode="python", round_trip=True)
        )
        self._validate_active_scope_v3(resolved, now=self._now())
        return BoundArtifactResolverV3(self, resolved)

    def _put_v3(
        self,
        artifact_kind: str,
        artifact: BaseModel,
        *,
        access: ArtifactAccessContextV3,
    ) -> VersionedArtifactRefV1:
        codec = self._codec_v3(artifact_kind)
        self._authorize_stage_v3(codec, access, producing=True)
        ref = codec.to_ref(artifact, access)
        serialized = artifact.model_dump_json().encode("utf-8")
        logical_size = len(serialized)
        if logical_size > self._v3_max_uncompressed_entry_bytes:
            raise ArtifactCapacityExceeded("V3 per-entry logical byte capacity exceeded")
        restored = codec.model_type.model_validate_json(serialized)
        if codec.to_ref(restored, access) != ref:
            raise ArtifactIntegrityError("serialized V3 Artifact does not match its ref")
        compressed = zlib_compress(serialized)
        if len(compressed) > self._v3_max_compressed_entry_bytes:
            raise ArtifactCapacityExceeded("V3 per-entry compressed byte capacity exceeded")
        serialized_hash = sha256(serialized).hexdigest()
        now = self._now()
        self._validate_active_scope_v3(access, now=now)
        run_id = access.request_ref.agent_run_id
        key = self._v3_key(run_id, ref)
        entry = _StoredArtifactV3(
            artifact_kind=artifact_kind,
            ref=ref,
            compressed_payload=compressed,
            serialized_sha256=serialized_hash,
            uncompressed_size=logical_size,
            request_ref=access.request_ref,
            scope_grant_ref=access.scope_grant_ref,
            runtime_lineage_ref=access.runtime_lineage_ref,
            expires_at=min(now + self._v3_ttl, access.scope_grant_ref.expires_at),
        )
        with self._lock:
            self._purge_expired(now)
            existing = self._entries.get(key)
            if existing is not None:
                if not isinstance(existing, _StoredArtifactV3):
                    raise ArtifactTypeMismatch("V3 Artifact identity reused across ref families")
                self._assert_binding_v3(existing, access)
                if existing.ref != ref:
                    raise ArtifactIntegrityError("V3 Artifact identity reused with different hash")
                if existing.artifact_kind != artifact_kind:
                    raise ArtifactTypeMismatch("V3 Artifact identity reused with different kind")
                if (
                    existing.compressed_payload != entry.compressed_payload
                    or existing.serialized_sha256 != entry.serialized_sha256
                    or existing.uncompressed_size != entry.uncompressed_size
                ):
                    raise ArtifactIntegrityError("V3 Artifact ref reused with different value")
                return existing.ref
            self._require_v3_capacity(run_id, entry)
            self._entries[key] = entry
            self._record_entry_added(run_id, entry)
        return ref

    def _resolve_v3(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_kind: str,
        expected_type: type[TVersionedArtifact],
        access: ArtifactAccessContextV3,
    ) -> TVersionedArtifact:
        codec = self._codec_v3(expected_kind)
        self._authorize_stage_v3(codec, access, producing=False)
        if codec.model_type is not expected_type:
            raise ArtifactTypeMismatch("expected V3 model type does not match Artifact codec")
        if type(ref) is not codec.ref_type:
            raise ArtifactTypeMismatch("expected V3 ref type does not match Artifact codec")
        if ref.artifact_schema_version != codec.artifact_schema_version:
            raise ArtifactTypeMismatch("expected V3 ref schema does not match Artifact codec")
        now = self._now()
        self._validate_active_scope_v3(access, now=now)
        key = self._v3_key(access.request_ref.agent_run_id, ref)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                raise ArtifactNotFound("V3 Artifact ref was not found for this AgentRun")
            if not isinstance(entry, _StoredArtifactV3):
                raise ArtifactTypeMismatch("V3 Artifact ref family mismatch")
            if entry.expires_at <= now:
                self._remove_entry(key)
                raise ArtifactAccessDenied("V3 Artifact access expired")
            self._assert_binding_v3(entry, access)
            if entry.artifact_kind != expected_kind:
                raise ArtifactTypeMismatch("V3 Artifact kind mismatch")
            if entry.ref != ref:
                raise ArtifactIntegrityError("V3 Artifact hash mismatch")
            self._reserve_v3_inflight(entry.uncompressed_size)
        try:
            serialized = self._decompress_v3(entry)
            restored = codec.model_type.model_validate_json(serialized)
            if type(restored) is not expected_type:
                raise ArtifactTypeMismatch("stored V3 Artifact model type mismatch")
            if codec.to_ref(restored, access) != entry.ref:
                raise ArtifactIntegrityError("stored V3 Artifact no longer matches its ref")
            return restored
        finally:
            self._release_v3_inflight(entry.uncompressed_size)

    def release(self, agent_run_id: str, *, runtime_ref: RuntimeRef) -> None:
        with self._lock:
            keys = [
                key
                for key, value in self._entries.items()
                if isinstance(value, _StoredArtifact)
                and value.request_ref.agent_run_id == agent_run_id
                and value.runtime_ref == runtime_ref
            ]
            for key in keys:
                self._remove_entry(key)

    def release_v3(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        resolved_lineage = RuntimeLineageRefV1.model_validate(
            runtime_lineage_ref.model_dump(mode="python", round_trip=True)
        )
        with self._lock:
            keys = [
                key
                for key, value in self._entries.items()
                if isinstance(value, _StoredArtifactV3)
                and value.request_ref.agent_run_id == agent_run_id
                and value.runtime_lineage_ref == resolved_lineage
            ]
            for key in keys:
                self._remove_entry(key)

    def _codec(self, artifact_kind: str) -> ModelArtifactCodec:
        codec = self._codecs.get(artifact_kind)
        if codec is None or not isinstance(codec, ModelArtifactCodec):
            raise ArtifactTypeMismatch(f"unsupported Artifact kind: {artifact_kind}")
        return codec

    def _codec_v3(self, artifact_kind: str) -> VersionedModelArtifactCodec:
        codec = self._codecs.get(artifact_kind)
        if codec is None or not isinstance(codec, VersionedModelArtifactCodec):
            raise ArtifactTypeMismatch(f"unsupported V3 Artifact kind: {artifact_kind}")
        return codec

    @staticmethod
    def _v3_key(
        run_id: str,
        ref: VersionedArtifactRefV1,
    ) -> tuple[object, ...]:
        return (
            "v3",
            run_id,
            ref.artifact_schema_version,
            ref.artifact_id,
            ref.revision,
        )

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

    def _assert_binding_v3(
        self,
        entry: _StoredArtifactV3,
        access: ArtifactAccessContextV3,
    ) -> None:
        if entry.request_ref != access.request_ref:
            raise ArtifactAccessDenied("V3 Artifact request binding mismatch")
        if entry.runtime_lineage_ref != access.runtime_lineage_ref:
            raise ArtifactAccessDenied("V3 Artifact runtime lineage mismatch")
        if entry.scope_grant_ref != access.scope_grant_ref:
            raise ArtifactAccessDenied("V3 Artifact ScopeGrant binding mismatch")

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

    @staticmethod
    def _authorize_stage_v3(
        codec: VersionedModelArtifactCodec,
        access: ArtifactAccessContextV3,
        *,
        producing: bool,
    ) -> None:
        allowed = codec.producer_stages if producing else codec.consumer_stages
        if access.stage not in allowed:
            operation = "producer" if producing else "consumer"
            raise ArtifactAccessDenied(f"V3 Artifact {operation} stage is not allowlisted")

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

    @staticmethod
    def _validate_active_scope_v3(
        access: ArtifactAccessContextV3,
        *,
        now: datetime,
    ) -> None:
        grant = access.scope_grant_ref
        if not grant.issued_at <= now < grant.expires_at:
            raise ArtifactAccessDenied("V3 ScopeGrant expired or not yet active")

    def _require_v3_capacity(self, run_id: str, entry: _StoredArtifactV3) -> None:
        if len(self._entries) >= self._max_entries:
            raise ArtifactCapacityExceeded("global Artifact capacity exceeded")
        if self._entry_count_by_run.get(run_id, 0) >= self._max_entries_per_run:
            raise ArtifactCapacityExceeded("per-run Artifact capacity exceeded")
        if self._resident_bytes + entry.byte_size > self._v3_max_compressed_bytes:
            raise ArtifactCapacityExceeded("V3 global compressed byte capacity exceeded")
        if (
            self._resident_bytes_by_run.get(run_id, 0) + entry.byte_size
            > self._v3_max_compressed_bytes_per_run
        ):
            raise ArtifactCapacityExceeded("V3 per-run compressed byte capacity exceeded")
        if self._v3_uncompressed_bytes + entry.uncompressed_size > self._v3_max_uncompressed_bytes:
            raise ArtifactCapacityExceeded("V3 global logical byte capacity exceeded")
        if (
            self._v3_uncompressed_bytes_by_run.get(run_id, 0) + entry.uncompressed_size
            > self._v3_max_uncompressed_bytes_per_run
        ):
            raise ArtifactCapacityExceeded("V3 per-run logical byte capacity exceeded")

    def _record_entry_added(
        self,
        run_id: str,
        entry: _StoredArtifact | _StoredArtifactV3,
    ) -> None:
        self._entry_count_by_run[run_id] = self._entry_count_by_run.get(run_id, 0) + 1
        self._resident_bytes += entry.byte_size
        self._resident_bytes_by_run[run_id] = (
            self._resident_bytes_by_run.get(run_id, 0) + entry.byte_size
        )
        if isinstance(entry, _StoredArtifactV3):
            self._v3_uncompressed_bytes += entry.uncompressed_size
            self._v3_uncompressed_bytes_by_run[run_id] = (
                self._v3_uncompressed_bytes_by_run.get(run_id, 0) + entry.uncompressed_size
            )

    def _remove_entry(self, key: tuple[object, ...]) -> None:
        entry = self._entries.pop(key, None)
        if entry is None:
            return
        run_id = entry.request_ref.agent_run_id
        self._decrement_counter(self._entry_count_by_run, run_id, 1)
        self._resident_bytes -= entry.byte_size
        self._decrement_counter(self._resident_bytes_by_run, run_id, entry.byte_size)
        if isinstance(entry, _StoredArtifactV3):
            self._v3_uncompressed_bytes -= entry.uncompressed_size
            self._decrement_counter(
                self._v3_uncompressed_bytes_by_run,
                run_id,
                entry.uncompressed_size,
            )

    @staticmethod
    def _decrement_counter(values: dict[str, int], key: str, amount: int) -> None:
        remaining = values.get(key, 0) - amount
        if remaining < 0:
            raise ArtifactIntegrityError("Artifact capacity counter underflow")
        if remaining:
            values[key] = remaining
        else:
            values.pop(key, None)

    def _reserve_v3_inflight(self, uncompressed_size: int) -> None:
        if self._v3_inflight_resolutions >= self._v3_max_inflight_resolutions:
            raise ArtifactCapacityExceeded("V3 inflight resolution capacity exceeded")
        if (
            self._v3_inflight_uncompressed_bytes + uncompressed_size
            > self._v3_max_inflight_uncompressed_bytes
        ):
            raise ArtifactCapacityExceeded("V3 inflight logical byte capacity exceeded")
        self._v3_inflight_resolutions += 1
        self._v3_inflight_uncompressed_bytes += uncompressed_size

    def _release_v3_inflight(self, uncompressed_size: int) -> None:
        with self._lock:
            self._v3_inflight_resolutions -= 1
            self._v3_inflight_uncompressed_bytes -= uncompressed_size
            if self._v3_inflight_resolutions < 0 or self._v3_inflight_uncompressed_bytes < 0:
                raise ArtifactIntegrityError("V3 inflight capacity counter underflow")

    def _decompress_v3(self, entry: _StoredArtifactV3) -> bytes:
        if entry.encoding != "zlib":
            raise ArtifactIntegrityError("unsupported V3 Artifact encoding")
        if entry.uncompressed_size > self._v3_max_uncompressed_entry_bytes:
            raise ArtifactCapacityExceeded("V3 stored logical size exceeds current capacity")
        if len(entry.compressed_payload) > self._v3_max_compressed_entry_bytes:
            raise ArtifactCapacityExceeded("V3 stored compressed size exceeds current capacity")
        decompressor = zlib_decompressobj()
        try:
            serialized = decompressor.decompress(
                entry.compressed_payload,
                entry.uncompressed_size + 1,
            )
        except Exception as exc:
            raise ArtifactIntegrityError("V3 Artifact decompression failed") from exc
        if len(serialized) > entry.uncompressed_size or decompressor.unconsumed_tail:
            raise ArtifactCapacityExceeded("V3 Artifact expanded beyond its declared size")
        if not decompressor.eof:
            raise ArtifactIntegrityError("V3 Artifact compressed stream is truncated")
        if decompressor.unused_data:
            raise ArtifactIntegrityError("V3 Artifact compressed stream has trailing data")
        if len(serialized) != entry.uncompressed_size:
            raise ArtifactIntegrityError("V3 Artifact declared size mismatch")
        if sha256(serialized).hexdigest() != entry.serialized_sha256:
            raise ArtifactIntegrityError("V3 Artifact serialized hash mismatch")
        return serialized

    def _purge_expired(self, now: datetime) -> None:
        keys = [key for key, value in self._entries.items() if value.expires_at <= now]
        for key in keys:
            self._remove_entry(key)

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Artifact Resolver clock must be timezone-aware")
        return value
