from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from zlib import compress as zlib_compress

import pytest
from pydantic import Field, model_validator

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactAccessDenied,
    ArtifactCapacityExceeded,
    ArtifactIntegrityError,
    ArtifactNotFound,
    ArtifactTypeMismatch,
    RequestScopedArtifactResolver,
    VersionedModelArtifactCodec,
)
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

NOW = datetime(2026, 8, 21, 9, 0, tzinfo=UTC)
SCHEMA = "test-versioned-artifact.v1"


class _VersionedArtifact(ContractModel):
    schema_version: Literal[SCHEMA] = SCHEMA
    artifact_id: str
    revision: int = Field(default=1, ge=1)
    value: str
    content_hash: str

    @classmethod
    def create(cls, artifact_id: str, value: str) -> "_VersionedArtifact":
        payload = {
            "schema_version": SCHEMA,
            "artifact_id": artifact_id,
            "revision": 1,
            "value": value,
        }
        return cls(**payload, content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_closed(self) -> "_VersionedArtifact":
        payload = self.model_dump(mode="json", exclude={"content_hash"})
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("versioned test Artifact hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.artifact_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _OtherArtifact(ContractModel):
    schema_version: Literal["other.v1"] = "other.v1"
    artifact_id: str


class _CheckpointStateV3(ContractModel):
    artifact_ref: VersionedArtifactRefV1


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _codec() -> VersionedModelArtifactCodec:
    return VersionedModelArtifactCodec(
        artifact_kind=SCHEMA,
        artifact_schema_version=SCHEMA,
        model_type=_VersionedArtifact,
        ref_type=VersionedArtifactRefV1,
        ref_builder=lambda value, _access: value.to_ref(),
        producer_stages=frozenset({"analysis"}),
        consumer_stages=frozenset({"analysis", "delivery"}),
    )


def _request(*, run_id: str = "run-v3", actor_id: str = "owner-1") -> RequestRef:
    return RequestRef(
        request_id="request-v3",
        trace_id="request-v3",
        agent_run_id=run_id,
        actor_id=actor_id,
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context-v3",
        context_packet_revision=1,
    )


def _grant(*, grant_hash: str = "2" * 64, expires_in: int = 1_800) -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-v3",
        grant_version="v1",
        grant_hash=grant_hash,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(seconds=expires_in),
    )


def _runtime(*, release_id: str = "release-v3") -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id=release_id,
        runtime_data_profile_refs=(
            VersionedArtifactRefV1(
                artifact_id="profile-v3",
                artifact_schema_version="single-source-data-profile.v1",
                revision=1,
                artifact_hash="3" * 64,
            ),
        ),
        capability_registry_version="capabilities-v3",
        source_binding_versions=("binding-v3",),
        policy_snapshot_version="policies-v3",
    )


def _access(
    *,
    stage: str = "analysis",
    request: RequestRef | None = None,
    grant: ScopeGrantRef | None = None,
    runtime: RuntimeLineageRefV1 | None = None,
) -> ArtifactAccessContextV3:
    return ArtifactAccessContextV3(
        request_ref=request or _request(),
        scope_grant_ref=grant or _grant(),
        runtime_lineage_ref=runtime or _runtime(),
        stage=stage,
    )


def _entry(resolver: RequestScopedArtifactResolver):
    return next(value for key, value in resolver._entries.items() if key[0] == "v3")


def _entry_key(resolver: RequestScopedArtifactResolver):
    return next(key for key in resolver._entries if key[0] == "v3")


def test_bound_v3_round_trips_exact_ref_compressed_and_idempotent() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    bound = resolver.bind_v3(_access())
    artifact = _VersionedArtifact.create("artifact-v3", "x" * 4_096)

    ref = bound.put(SCHEMA, artifact)
    stored = _entry(resolver)

    assert ref == artifact.to_ref()
    assert len(stored.compressed_payload) < stored.uncompressed_size
    assert bound.put(SCHEMA, artifact) == ref
    assert bound.resolve(ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact) == artifact
    assert resolver._entry_count_by_run == {"run-v3": 1}
    assert resolver._resident_bytes == len(stored.compressed_payload)
    assert resolver._v3_uncompressed_bytes == stored.uncompressed_size
    with pytest.raises(TypeError):
        bound.put(SCHEMA, artifact, access=_access())  # type: ignore[call-arg]


def test_v3_resolves_checkpoint_json_round_tripped_base_ref() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    bound = resolver.bind_v3(_access())
    artifact = _VersionedArtifact.create("checkpoint-artifact", "value")
    produced_ref = bound.put(SCHEMA, artifact)

    restored = _CheckpointStateV3.model_validate_json(
        _CheckpointStateV3(artifact_ref=produced_ref).model_dump_json()
    )

    assert type(restored.artifact_ref) is VersionedArtifactRefV1
    assert (
        bound.resolve(
            restored.artifact_ref,
            expected_kind=SCHEMA,
            expected_type=_VersionedArtifact,
        )
        == artifact
    )


def test_v3_binding_stage_lineage_scope_and_exact_release_are_closed() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    artifact = _VersionedArtifact.create("artifact-v3", "closed")
    ref = resolver.bind_v3(_access()).put(SCHEMA, artifact)

    with pytest.raises(ArtifactAccessDenied, match="consumer stage"):
        resolver.bind_v3(_access(stage="evidence")).resolve(
            ref,
            expected_kind=SCHEMA,
            expected_type=_VersionedArtifact,
        )
    for access, label in (
        (_access(request=_request(actor_id="other")), "request"),
        (_access(grant=_grant(grant_hash="4" * 64)), "ScopeGrant"),
        (_access(runtime=_runtime(release_id="other-release")), "runtime lineage"),
    ):
        with pytest.raises(ArtifactAccessDenied, match=label):
            resolver.bind_v3(access).resolve(
                ref,
                expected_kind=SCHEMA,
                expected_type=_VersionedArtifact,
            )

    resolver.release_v3("run-v3", runtime_lineage_ref=_runtime(release_id="other-release"))
    assert (
        resolver.bind_v3(_access()).resolve(
            ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact
        )
        == artifact
    )
    resolver.release_v3("run-v3", runtime_lineage_ref=_runtime())
    with pytest.raises(ArtifactNotFound):
        resolver.bind_v3(_access()).resolve(
            ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact
        )
    assert resolver._resident_bytes == resolver._v3_uncompressed_bytes == 0


def test_v3_ttl_is_900_seconds_but_never_exceeds_scope_expiry() -> None:
    clock = _Clock()
    resolver = RequestScopedArtifactResolver((_codec(),), clock=clock)
    long_access = _access(grant=_grant(expires_in=1_800))
    ref = resolver.bind_v3(long_access).put(SCHEMA, _VersionedArtifact.create("long", "value"))
    clock.now = NOW + timedelta(seconds=900)
    with pytest.raises(ArtifactAccessDenied, match="expired"):
        resolver.bind_v3(long_access).resolve(
            ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact
        )

    clock.now = NOW
    short_access = _access(grant=_grant(expires_in=5))
    short_ref = resolver.bind_v3(short_access).put(
        SCHEMA, _VersionedArtifact.create("short", "value")
    )
    clock.now = NOW + timedelta(seconds=6)
    with pytest.raises(ArtifactAccessDenied, match="ScopeGrant"):
        resolver.bind_v3(short_access).resolve(
            short_ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact
        )


def test_v3_enforces_logical_compressed_and_shared_entry_capacities() -> None:
    logical = RequestScopedArtifactResolver(
        (_codec(),),
        clock=lambda: NOW,
        v3_max_uncompressed_entry_bytes=256,
        v3_max_uncompressed_bytes_per_run=512,
        v3_max_uncompressed_bytes=1_024,
        v3_max_inflight_uncompressed_bytes=256,
    )
    with pytest.raises(ArtifactCapacityExceeded, match="logical"):
        logical.bind_v3(_access()).put(SCHEMA, _VersionedArtifact.create("large", "x" * 2_048))

    compressed = RequestScopedArtifactResolver(
        (_codec(),),
        clock=lambda: NOW,
        v3_max_compressed_entry_bytes=64,
        v3_max_compressed_bytes_per_run=128,
        v3_max_compressed_bytes=256,
    )
    with pytest.raises(ArtifactCapacityExceeded, match="compressed"):
        compressed.bind_v3(_access()).put(
            SCHEMA,
            _VersionedArtifact.create(
                "incompressible-enough",
                "0123456789abcdefghijklmnopqrstuvwxyz" * 32,
            ),
        )

    shared = RequestScopedArtifactResolver(
        (_codec(),), clock=lambda: NOW, max_entries=1, max_entries_per_run=1
    )
    shared.bind_v3(_access()).put(SCHEMA, _VersionedArtifact.create("one", "value"))
    with pytest.raises(ArtifactCapacityExceeded, match="per-run|global"):
        shared.bind_v3(_access()).put(SCHEMA, _VersionedArtifact.create("two", "value"))


@pytest.mark.parametrize(
    ("tamper", "message"),
    (
        (
            lambda entry: replace(entry, compressed_payload=entry.compressed_payload[:-1]),
            "truncated",
        ),
        (
            lambda entry: replace(entry, compressed_payload=entry.compressed_payload + b"trailing"),
            "trailing",
        ),
        (
            lambda entry: replace(
                entry,
                compressed_payload=entry.compressed_payload + entry.compressed_payload,
            ),
            "trailing",
        ),
        (lambda entry: replace(entry, uncompressed_size=entry.uncompressed_size + 1), "size"),
        (lambda entry: replace(entry, serialized_sha256="0" * 64), "hash"),
    ),
)
def test_v3_rejects_corrupt_zlib_envelope_and_releases_inflight(tamper, message) -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    bound = resolver.bind_v3(_access())
    artifact = _VersionedArtifact.create("artifact-v3", "x" * 2_048)
    ref = bound.put(SCHEMA, artifact)
    key = _entry_key(resolver)
    original = resolver._entries[key]
    resolver._entries[key] = tamper(original)

    with pytest.raises((ArtifactIntegrityError, ArtifactCapacityExceeded), match=message):
        bound.resolve(ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact)
    assert resolver._v3_inflight_resolutions == 0
    assert resolver._v3_inflight_uncompressed_bytes == 0

    resolver._entries[key] = original
    assert bound.resolve(ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact) == artifact


def test_v3_rejects_expansion_bomb_ref_schema_type_and_payload_tamper() -> None:
    resolver = RequestScopedArtifactResolver(
        (_codec(),),
        clock=lambda: NOW,
        v3_max_uncompressed_entry_bytes=1_024,
        v3_max_uncompressed_bytes_per_run=2_048,
        v3_max_uncompressed_bytes=4_096,
        v3_max_inflight_uncompressed_bytes=1_024,
    )
    bound = resolver.bind_v3(_access())
    artifact = _VersionedArtifact.create("artifact-v3", "safe")
    ref = bound.put(SCHEMA, artifact)
    key = _entry_key(resolver)
    original = resolver._entries[key]
    resolver._entries[key] = replace(
        original,
        compressed_payload=zlib_compress(b"x" * 10_000),
        uncompressed_size=512,
    )
    with pytest.raises(ArtifactCapacityExceeded, match="expanded"):
        bound.resolve(ref, expected_kind=SCHEMA, expected_type=_VersionedArtifact)

    resolver._entries[key] = original
    with pytest.raises(ArtifactTypeMismatch, match="model type"):
        bound.resolve(ref, expected_kind=SCHEMA, expected_type=_OtherArtifact)
    with pytest.raises(ArtifactTypeMismatch, match="ref type|schema"):
        bound.resolve(
            VersionedArtifactRefV1(
                artifact_id=ref.artifact_id,
                artifact_schema_version="other.v1",
                revision=ref.revision,
                artifact_hash=ref.artifact_hash,
            ),
            expected_kind=SCHEMA,
            expected_type=_VersionedArtifact,
        )

    tampered = artifact.model_copy(update={"value": "forged"})
    with pytest.raises(ValueError, match="hash mismatch"):
        bound.put(SCHEMA, tampered)


def test_v3_codec_rejects_wrong_schema_model_and_ref_subtype() -> None:
    with pytest.raises(ValueError, match="schema"):
        VersionedModelArtifactCodec(
            artifact_kind="wrong.v1",
            artifact_schema_version="wrong.v1",
            model_type=_VersionedArtifact,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=frozenset({"analysis"}),
            consumer_stages=frozenset({"delivery"}),
        )
    codec = _codec()
    with pytest.raises(ArtifactTypeMismatch, match="exact"):
        codec.to_ref(_OtherArtifact(artifact_id="other"), _access())
