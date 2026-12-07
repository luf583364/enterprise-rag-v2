from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError, model_validator

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContext,
    ArtifactAccessDenied,
    ArtifactCapacityExceeded,
    ArtifactIntegrityError,
    ArtifactNotFound,
    ArtifactTypeMismatch,
    ModelArtifactCodec,
    RequestScopedArtifactResolver,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

NOW = datetime(2026, 7, 31, 10, 0, tzinfo=UTC)
ALL_STAGES = frozenset(
    {
        "query_routing",
        "execution",
        "evidence",
        "analysis",
        "delivery",
        "persist_delivery",
        "emit_delivery",
    }
)


class _Artifact(ContractModel):
    artifact_id: str
    revision: int
    value: str


class _OtherArtifact(ContractModel):
    artifact_id: str
    revision: int


class _HashedArtifact(ContractModel):
    artifact_id: str
    revision: int
    value: str
    content_hash: str

    @classmethod
    def create(cls, *, artifact_id: str, value: str) -> "_HashedArtifact":
        return cls(
            artifact_id=artifact_id,
            revision=1,
            value=value,
            content_hash=canonical_sha256(
                {"artifact_id": artifact_id, "revision": 1, "value": value}
            ),
        )

    @model_validator(mode="after")
    def _hash_matches_content(self) -> "_HashedArtifact":
        expected = canonical_sha256(
            {
                "artifact_id": self.artifact_id,
                "revision": self.revision,
                "value": self.value,
            }
        )
        if self.content_hash != expected:
            raise ValueError("content hash mismatch")
        return self


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _codec() -> ModelArtifactCodec[_Artifact]:
    return ModelArtifactCodec(
        artifact_kind="test-artifact.v1",
        model_type=_Artifact,
        ref_builder=lambda value: ArtifactRef(
            artifact_id=value.artifact_id,
            revision=value.revision,
            artifact_hash=canonical_sha256(value),
        ),
        producer_stages=ALL_STAGES,
        consumer_stages=ALL_STAGES,
        scope_required=False,
    )


def _request(*, actor_id: str = "user-1", run_id: str = "run-1") -> RequestRef:
    return RequestRef(
        request_id="req-1",
        trace_id="req-1",
        agent_run_id=run_id,
        actor_id=actor_id,
        workspace="knowledge",
        query_envelope_hash="1" * 64,
        context_packet_id="context-1",
        context_packet_revision=1,
    )


def _runtime(*, release_id: str = "release-1") -> RuntimeRef:
    return RuntimeRef(
        release_id=release_id,
        runtime_data_profile_id="validation",
        runtime_data_profile_version="validation-v1",
        capability_registry_version="cap-v1",
        source_binding_version="source-v1",
        policy_snapshot_version="policy-v1",
    )


def _grant(*, expires_at: datetime | None = None, grant_hash: str = "2" * 64) -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-1",
        grant_version="v1",
        grant_hash=grant_hash,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=expires_at or NOW + timedelta(minutes=5),
    )


def _access(
    *,
    stage: str = "execution",
    request: RequestRef | None = None,
    grant: ScopeGrantRef | None = None,
    runtime: RuntimeRef | None = None,
) -> ArtifactAccessContext:
    return ArtifactAccessContext(
        request_ref=request or _request(),
        scope_grant_ref=_grant() if grant is None and stage != "query_routing" else grant,
        runtime_ref=runtime or _runtime(),
        stage=stage,
    )


def test_resolver_round_trips_exact_type_ref_and_binding_idempotently() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    artifact = _Artifact(artifact_id="artifact-1", revision=1, value="受治理内容")
    access = _access()

    ref = resolver.put("test-artifact.v1", artifact, access=access)

    assert resolver.put("test-artifact.v1", artifact, access=access) == ref
    restored = resolver.resolve(
        ref,
        expected_kind="test-artifact.v1",
        expected_type=_Artifact,
        access=access,
    )
    assert restored == artifact
    assert restored is not artifact


def test_resolver_rejects_hash_type_actor_scope_and_runtime_mismatch() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    artifact = _Artifact(artifact_id="artifact-1", revision=1, value="secret")
    access = _access()
    ref = resolver.put("test-artifact.v1", artifact, access=access)

    with pytest.raises(ArtifactIntegrityError, match="hash"):
        resolver.resolve(
            ref.model_copy(update={"artifact_hash": "f" * 64}),
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=access,
        )
    with pytest.raises(ArtifactTypeMismatch):
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_OtherArtifact,
            access=access,
        )
    with pytest.raises(ArtifactAccessDenied, match="request binding"):
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=_access(request=_request(actor_id="user-2")),
        )
    with pytest.raises(ArtifactAccessDenied, match="ScopeGrant"):
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=_access(grant=_grant(grant_hash="e" * 64)),
        )
    with pytest.raises(ArtifactAccessDenied, match="runtime"):
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=_access(runtime=_runtime(release_id="release-2")),
        )


def test_query_routing_artifact_can_gain_scope_but_data_artifact_cannot_omit_it() -> None:
    resolver = RequestScopedArtifactResolver((_codec(),), clock=lambda: NOW)
    artifact = _Artifact(artifact_id="query-1", revision=1, value="request payload")
    routing_access = _access(stage="query_routing", grant=None)
    ref = resolver.put("test-artifact.v1", artifact, access=routing_access)

    assert (
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=_access(),
        )
        == artifact
    )
    with pytest.raises(ValueError, match="requires ScopeGrant"):
        ArtifactAccessContext(
            request_ref=_request(),
            scope_grant_ref=None,
            runtime_ref=_runtime(),
            stage="evidence",
        )


def test_resolver_revalidates_expiry_and_release_removes_request_material() -> None:
    clock = _Clock()
    resolver = RequestScopedArtifactResolver((_codec(),), clock=clock)
    access = _access(grant=_grant(expires_at=NOW + timedelta(seconds=5)))
    ref = resolver.put(
        "test-artifact.v1",
        _Artifact(artifact_id="artifact-1", revision=1, value="secret"),
        access=access,
    )

    clock.now = NOW + timedelta(seconds=6)
    with pytest.raises(ArtifactAccessDenied, match="expired"):
        resolver.resolve(
            ref,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=access,
        )

    clock.now = NOW
    second = resolver.put(
        "test-artifact.v1",
        _Artifact(artifact_id="artifact-2", revision=1, value="secret"),
        access=_access(),
    )
    resolver.release("run-1", runtime_ref=_runtime())
    with pytest.raises(ArtifactNotFound):
        resolver.resolve(
            second,
            expected_kind="test-artifact.v1",
            expected_type=_Artifact,
            access=_access(),
        )


def test_resolver_capacity_is_bounded_per_run_and_globally() -> None:
    resolver = RequestScopedArtifactResolver(
        (_codec(),),
        clock=lambda: NOW,
        max_entries=2,
        max_entries_per_run=1,
    )
    resolver.put(
        "test-artifact.v1",
        _Artifact(artifact_id="artifact-1", revision=1, value="one"),
        access=_access(),
    )
    with pytest.raises(ArtifactCapacityExceeded, match="per-run"):
        resolver.put(
            "test-artifact.v1",
            _Artifact(artifact_id="artifact-2", revision=1, value="two"),
            access=_access(),
        )
    resolver.put(
        "test-artifact.v1",
        _Artifact(artifact_id="artifact-3", revision=1, value="three"),
        access=_access(request=_request(run_id="run-2")),
    )
    with pytest.raises(ArtifactCapacityExceeded, match="global"):
        resolver.put(
            "test-artifact.v1",
            _Artifact(artifact_id="artifact-4", revision=1, value="four"),
            access=_access(request=_request(run_id="run-3")),
        )


def test_resolver_enforces_codec_stage_allowlists_and_byte_limits() -> None:
    restricted_codec = ModelArtifactCodec(
        artifact_kind="restricted-artifact.v1",
        model_type=_Artifact,
        ref_builder=lambda value: ArtifactRef(
            artifact_id=value.artifact_id,
            revision=value.revision,
            artifact_hash=canonical_sha256(value),
        ),
        producer_stages=frozenset({"execution"}),
        consumer_stages=frozenset({"evidence"}),
        scope_required=True,
    )
    resolver = RequestScopedArtifactResolver(
        (restricted_codec,),
        clock=lambda: NOW,
        max_entry_bytes=128,
        max_bytes_per_run=256,
        max_bytes=512,
    )
    artifact = _Artifact(artifact_id="artifact-1", revision=1, value="small")
    ref = resolver.put("restricted-artifact.v1", artifact, access=_access(stage="execution"))

    with pytest.raises(ArtifactAccessDenied, match="consumer stage"):
        resolver.resolve(
            ref,
            expected_kind="restricted-artifact.v1",
            expected_type=_Artifact,
            access=_access(stage="delivery"),
        )
    assert (
        resolver.resolve(
            ref,
            expected_kind="restricted-artifact.v1",
            expected_type=_Artifact,
            access=_access(stage="evidence"),
        )
        == artifact
    )

    with pytest.raises(ArtifactCapacityExceeded, match="per-entry"):
        resolver.put(
            "restricted-artifact.v1",
            _Artifact(artifact_id="artifact-2", revision=1, value="x" * 500),
            access=_access(stage="execution"),
        )


def test_resolver_revalidates_model_copy_tampering_before_storage() -> None:
    codec = ModelArtifactCodec(
        artifact_kind="hashed-artifact.v1",
        model_type=_HashedArtifact,
        ref_builder=lambda value: ArtifactRef(
            artifact_id=value.artifact_id,
            revision=value.revision,
            artifact_hash=value.content_hash,
        ),
        producer_stages=frozenset({"analysis"}),
        consumer_stages=frozenset({"delivery"}),
        scope_required=True,
    )
    resolver = RequestScopedArtifactResolver((codec,), clock=lambda: NOW)
    original = _HashedArtifact.create(artifact_id="analysis-1", value="verified")
    tampered = original.model_copy(update={"value": "unverified"})

    with pytest.raises(ValidationError, match="content hash mismatch"):
        resolver.put(
            "hashed-artifact.v1",
            tampered,
            access=_access(stage="analysis"),
        )
