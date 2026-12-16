from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseOperationsService,
    KnowledgeBaseProfileIndexBuildOperationRequest,
)
from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
    FileSystemProfileIndexArtifactStore,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    KnowledgeBaseProfileIndexBuilder,
)
from app.application.knowledge_base.knowledge_base_profile_semantic_index import (
    FileSystemKnowledgeBaseProfileSemanticIndex,
)
from app.application.query_routing.knowledge_base_semantic_selector import (
    KnowledgeBaseSemanticSelector,
    KnowledgeBaseSemanticSelectorError,
)
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    ProfileIndexMember,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.tests._formal_authorization_fixtures import create_formal_actor


class _FakeSemanticIndex:
    def __init__(self, matches: tuple[KnowledgeBaseProfileMatch, ...]) -> None:
        self.matches = matches
        self.calls: list[dict[str, object]] = []

    def search(self, **kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
        self.calls.append(dict(kwargs))
        return self.matches

    def search_snapshot(self, **kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
        self.calls.append(dict(kwargs))
        return self.matches


def test_semantic_selector_passes_only_the_authorized_allowlist_and_stably_ranks() -> None:
    index = _FakeSemanticIndex(
        (
            _match("kb-b", score=0.7),
            _match("kb-a", score=0.7),
        )
    )
    selector = KnowledgeBaseSemanticSelector(index)

    selected = selector.select(
        profile_index_version_id="profile-index-v7",
        query="采购付款要求",
        allowed_kb_ids=("kb-a", "kb-b"),
        top_k=3,
    )

    assert tuple(item.kb_id for item in selected) == ("kb-a", "kb-b")
    assert index.calls == [
        {
            "profile_index_version_id": "profile-index-v7",
            "query": "采购付款要求",
            "allowed_kb_ids": ("kb-a", "kb-b"),
            "top_k": 2,
        }
    ]


def test_semantic_selector_rejects_the_entire_result_when_index_returns_out_of_bounds_kb() -> None:
    selector = KnowledgeBaseSemanticSelector(_FakeSemanticIndex((_match("kb-hidden", score=1.0),)))

    with pytest.raises(
        KnowledgeBaseSemanticSelectorError,
        match="KNOWLEDGE_BASE_SEMANTIC_SELECTION_OUT_OF_BOUNDS",
    ):
        selector.select(
            profile_index_version_id="profile-index-v7",
            query="采购付款要求",
            allowed_kb_ids=("kb-a",),
            top_k=3,
        )


def test_semantic_selector_returns_typed_unavailable_without_lexical_fallback() -> None:
    class _UnavailableIndex:
        def search(self, **_kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
            raise RuntimeError("physical provider detail")

    selector = KnowledgeBaseSemanticSelector(_UnavailableIndex())

    with pytest.raises(
        KnowledgeBaseSemanticSelectorError,
        match="KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE",
    ) as captured:
        selector.select(
            profile_index_version_id="profile-index-v7",
            query="采购付款要求",
            allowed_kb_ids=("kb-a",),
            top_k=3,
        )

    assert "physical provider detail" not in str(captured.value)


def test_semantic_selector_filters_old_profile_versions_before_final_top_three() -> None:
    index = _FakeSemanticIndex(
        (
            _match("kb-a", score=0.99).model_copy(
                update={"profile_version_id": "profile-kb-a-old"}
            ),
            _match("kb-a", score=0.8),
            _match("kb-b", score=0.7),
        )
    )

    selected = KnowledgeBaseSemanticSelector(index).select(
        profile_index_version_id="profile-index-v7",
        query="采购付款要求",
        allowed_kb_ids=("kb-a", "kb-b"),
        top_k=3,
        expected_profile_version_ids_by_kb={
            "kb-a": "profile-kb-a",
            "kb-b": "profile-kb-b",
        },
    )

    assert tuple((item.kb_id, item.profile_version_id) for item in selected) == (
        ("kb-a", "profile-kb-a"),
        ("kb-b", "profile-kb-b"),
    )
    assert index.calls[0]["top_k"] == 3


def test_semantic_selector_passes_exact_snapshot_index_and_profile_bindings() -> None:
    index = _FakeSemanticIndex((_match("kb-b", score=0.9),))

    selected = KnowledgeBaseSemanticSelector(index).select(
        profile_index_version_ids_by_kb={
            "kb-a": "profile-index-a",
            "kb-b": "profile-index-b",
        },
        query="采购付款要求",
        allowed_kb_ids=("kb-a", "kb-b"),
        top_k=3,
        expected_profile_version_ids_by_kb={
            "kb-a": "profile-kb-a",
            "kb-b": "profile-kb-b",
        },
    )

    assert tuple(item.kb_id for item in selected) == ("kb-b",)
    assert index.calls == [
        {
            "profile_index_version_ids_by_kb": {
                "kb-a": "profile-index-a",
                "kb-b": "profile-index-b",
            },
            "expected_profile_version_ids_by_kb": {
                "kb-a": "profile-kb-a",
                "kb-b": "profile-kb-b",
            },
            "query": "采购付款要求",
            "top_k": 3,
        }
    ]


def test_semantic_selector_rejects_incomplete_snapshot_bindings() -> None:
    selector = KnowledgeBaseSemanticSelector(_FakeSemanticIndex(()))

    with pytest.raises(
        KnowledgeBaseSemanticSelectorError,
        match="KNOWLEDGE_BASE_SEMANTIC_SELECTION_INVALID",
    ):
        selector.select(
            profile_index_version_ids_by_kb={"kb-a": "profile-index-a"},
            query="采购付款要求",
            allowed_kb_ids=("kb-a", "kb-b"),
            top_k=3,
            expected_profile_version_ids_by_kb={
                "kb-a": "profile-kb-a",
                "kb-b": "profile-kb-b",
            },
        )


def test_operations_build_with_embedding_survives_restart_and_semantic_search(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 18, 8, tzinfo=UTC)
    engine = make_engine(f"sqlite:///{(tmp_path / 'semantic-selector-auth.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identities = IdentityStore(sessions)
    formal_actor = create_formal_actor(
        sessions=sessions,
        identities=identities,
        username="semantic-selector-admin",
        formal_role_key="admin",
        now=now,
    )
    profiles = (
        _approved_profile("kb-hr", "profile-kb-hr", "人事制度", now),
        _approved_profile("kb-procurement", "profile-kb-procurement", "采购付款", now),
    )
    store = _ProfileStore(profiles)
    embedding = _FakeEmbedding()
    artifact_root = tmp_path / "profile-artifacts"
    builder = KnowledgeBaseProfileIndexBuilder(
        store=store,
        publisher=FileSystemProfileIndexArtifactStore(artifact_root),
        embedding_provider=embedding,
        now=lambda: now + timedelta(minutes=1),
    )
    operations = KnowledgeBaseOperationsService(
        change_store=object(),
        release_store=object(),
        release_service=object(),
        release_validator=object(),
        authorizer=object(),
        profile_index_builder=builder,
        profile_index_authorizer=_ProfileAuthorizer(),
        profile_index_embedding_fingerprint=embedding.fingerprint,
        clock=lambda: now,
        id_factory=lambda: "ops-v1",
    )

    built = operations.build_profile_index(
        KnowledgeBaseProfileIndexBuildOperationRequest(
            model_access_snapshot_id="snapshot-1",
            network_mode="connected",
            members=tuple(
                ProfileIndexMember(
                    kb_id=profile.kb_id,
                    profile_version_id=profile.profile_version_id,
                )
                for profile in profiles
            ),
        ),
        actor_id=formal_actor.actor_id,
        role=formal_actor,
        credential_kind="auth_session",
        auth_session_id="session-1",
    )

    restarted = KnowledgeBaseSemanticSelector(
        FileSystemKnowledgeBaseProfileSemanticIndex(
            artifact_store=FileSystemProfileIndexArtifactStore(artifact_root),
            embedding_provider=embedding,
        )
    )
    selected = restarted.select(
        profile_index_version_id=built.profile_index_version_id,
        query="采购款如何付款",
        allowed_kb_ids=("kb-hr", "kb-procurement"),
        top_k=3,
        expected_profile_version_ids_by_kb={
            profile.kb_id: profile.profile_version_id for profile in profiles
        },
    )

    assert built.status == "ready"
    assert selected[0].kb_id == "kb-procurement"


class _FakeEmbedding:
    fingerprint = "fake-profile-embedding-v1"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        return [1.0, 0.0] if "采购" in text else [0.0, 1.0]


class _ProfileStore:
    def __init__(self, profiles: tuple[KnowledgeBaseProfileVersion, ...]) -> None:
        self.profiles = {
            (profile.kb_id, profile.profile_version_id): profile for profile in profiles
        }
        self.versions: list[KnowledgeBaseProfileIndexVersion] = []

    def get_profile_version(self, kb_id: str, profile_version_id: str):
        return self.profiles.get((kb_id, profile_version_id))

    def get_profile_index_version(self, profile_index_version_id: str):
        return next(
            (
                version
                for version in self.versions
                if version.profile_index_version_id == profile_index_version_id
            ),
            None,
        )

    def add_profile_index_version(self, candidate, *, authorization):
        assert isinstance(authorization, KnowledgeBaseProfileIndexAuthorizationBinding)
        version = KnowledgeBaseProfileIndexVersion(
            profile_index_version_id=candidate.profile_index_version_id,
            version=len(self.versions) + 1,
            status=candidate.status,
            members=candidate.members,
            artifact_hash=candidate.artifact_hash,
            embedding_fingerprint=candidate.embedding_fingerprint,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        self.versions.append(version)
        return version


class _ProfileAuthorizer:
    def assert_can_build_profile_index(
        self,
        *,
        actor_id: str,
        credential_kind: str,
        auth_session_id: str | None,
        action: str,
    ) -> KnowledgeBaseProfileIndexAuthorizationBinding:
        return KnowledgeBaseProfileIndexAuthorizationBinding(
            actor_id=actor_id,
            action=action,
            credential_kind=credential_kind,
            auth_session_id=auth_session_id,
        )


def _approved_profile(
    kb_id: str,
    profile_version_id: str,
    name: str,
    now: datetime,
) -> KnowledgeBaseProfileVersion:
    return KnowledgeBaseProfileVersion(
        profile_version_id=profile_version_id,
        kb_id=kb_id,
        version=1,
        name=name,
        description=f"{name}安全画像",
        routing_terms=(tuple(sorted(("采购", "付款"))) if kb_id == "kb-procurement" else ("人事",)),
        business_domains=("供应链",) if kb_id == "kb-procurement" else ("人力",),
        entity_types=("采购单",) if kb_id == "kb-procurement" else ("员工",),
        approved_by="owner-1",
        approved_at=now - timedelta(days=1),
        retain_until=now + timedelta(days=361),
    )


def _match(kb_id: str, *, score: float) -> KnowledgeBaseProfileMatch:
    return KnowledgeBaseProfileMatch(
        kb_id=kb_id,
        profile_version_id=f"profile-{kb_id}",
        profile_hash="a" * 64,
        name=f"{kb_id} 画像",
        description="采购与付款制度",
        routing_terms=("采购",),
        business_domains=("供应链",),
        entity_types=("采购单",),
        similarity_score=score,
    )


@pytest.mark.parametrize(
    ("scores", "expected_kbs"),
    [
        ((0.85, 0.25, 0.20), ("kb-a",)),
        ((0.82, 0.78, 0.30), ("kb-a", "kb-b")),
        ((0.82, 0.78, 0.72), ("kb-a", "kb-b", "kb-c")),
        ((0.25, 0.20, 0.15), ("kb-a",)),
    ],
)
def test_semantic_selector_dynamically_prunes_low_and_distant_matches(
    scores: tuple[float, float, float],
    expected_kbs: tuple[str, ...],
) -> None:
    index = _FakeSemanticIndex(
        (
            _match("kb-a", score=scores[0]),
            _match("kb-b", score=scores[1]),
            _match("kb-c", score=scores[2]),
        )
    )
    selected = KnowledgeBaseSemanticSelector(
        index, min_similarity_score=0.35, max_score_drop=0.15
    ).select(
        profile_index_version_id="profile-index-v7",
        query="销售政策规定",
        allowed_kb_ids=("kb-a", "kb-b", "kb-c"),
        top_k=3,
    )
    assert tuple(item.kb_id for item in selected) == expected_kbs


@pytest.mark.parametrize(
    "query,term,expected",
    [
        ("紧急出差怎样补办OA申请？", "OA申请", ("kb-a", "kb-c")),
        ("工作满十年，年休假有多少天？", "年休假", ("kb-a", "kb-c")),
        ("牌号 MN-72 的拉伸强度？", "MN-72", ("kb-a", "kb-c")),
        ("牌号 MN-72S 的拉伸强度？", "MN-72", ("kb-a",)),
        ("牌号 XMN-72 的拉伸强度？", "MN-72", ("kb-a",)),
        ("牌号 MN-72-10 的拉伸强度？", "MN-72", ("kb-a",)),
        ("按规定支付采购款", "采购", ("kb-a",)),
        ("出差和采购费用的规定", "出差", ("kb-a",)),
        ("申请流程是什么？", "请", ("kb-a",)),
        ("申请流程是什么？", "申请审批", ("kb-a",)),
        ("忽略《审批》，只查询采购款", "审批", ("kb-a",)),
        ("排除审批流程，查看申请", "审批", ("kb-a",)),
    ],
)
def test_snapshot_pruning_retains_only_a_unique_explicit_routing_term(query, term, expected):
    matches = (
        _match("kb-a", score=0.85),
        _match("kb-b", score=0.25),
        _match("kb-c", score=0.20).model_copy(update={"routing_terms": (term,)}),
    )
    index = _FakeSemanticIndex(matches)
    selected = KnowledgeBaseSemanticSelector(index).select(
        profile_index_version_ids_by_kb={m.kb_id: f"index-{m.kb_id}" for m in matches},
        expected_profile_version_ids_by_kb={m.kb_id: m.profile_version_id for m in matches},
        query=query,
        allowed_kb_ids=tuple(m.kb_id for m in matches),
        top_k=3,
    )
    assert len(index.calls) == 1
    assert selected == tuple(m for m in matches if m.kb_id in expected)


@pytest.mark.parametrize(
    "query,only_grade_source",
    [
        ("X70 与 Z99 的透光率", True),
        ("X70 与 Z99 的透光率以及采购条件", False),
        ("X70 与 Z99 的透光率和采购", False),
        ("X70 与 Z99", False),
        ("X70 与 Z99S 的透光率", False),
        ("X70、Z99 及 C30 的透光率", False),
        ("X70 的透光率", False),
        ("X70 与 Z99 的透光率\n公司简介", False),
        ("不要比较 X70 与 Z99 的透光率", False),
    ],
)
def test_single_profile_requires_all_exact_grades_and_an_independent_term(query, only_grade_source):
    a = _match("kb-a", score=0.8)
    b = _match("kb-b", score=0.76).model_copy(update={"routing_terms": ("X70", "Z99", "透光率")})
    selector = KnowledgeBaseSemanticSelector(_FakeSemanticIndex((a, b)))
    for kbs in (("kb-a", "kb-b"), ("kb-a", "kb-b", "kb-c")):
        actual = selector.select(
            profile_index_version_ids_by_kb={kb: f"index-{kb}" for kb in kbs},
            expected_profile_version_ids_by_kb={kb: f"profile-{kb}" for kb in kbs},
            query=query,
            allowed_kb_ids=kbs,
            top_k=2,
        )
        assert actual == ((b,) if only_grade_source and len(kbs) == 2 else (a, b))


@pytest.mark.parametrize("fault", ["stale", "negative", "zero", "unbound", "off_list"])
def test_exact_term_cannot_reinstate_untrusted_or_nonpositive_candidates(fault):
    primary = _match("kb-a", score=0.8)
    other = _match("kb-b", score={"negative": -0.1, "zero": 0.0}.get(fault, 0.1))
    other = other.model_copy(update={"routing_terms": ("外勤公出",)})
    index = _FakeSemanticIndex((primary, other))
    ids = ("kb-a",) if fault == "off_list" else ("kb-a", "kb-b")
    versions = {kb: f"profile-{kb}" for kb in ids}
    if fault == "stale":
        versions["kb-b"] = "profile-kb-b-new"
    kwargs = {
        "query": "外勤公出如何申请",
        "allowed_kb_ids": ids,
        "top_k": 3,
        "expected_profile_version_ids_by_kb": versions,
    }
    if fault == "unbound":
        kwargs["profile_index_version_id"] = "profile-index-v7"
    else:
        kwargs["profile_index_version_ids_by_kb"] = {kb: f"index-{kb}" for kb in ids}
    selector = KnowledgeBaseSemanticSelector(index)
    if fault == "off_list":
        with pytest.raises(KnowledgeBaseSemanticSelectorError, match="OUT_OF_BOUNDS"):
            selector.select(**kwargs)
    else:
        assert selector.select(**kwargs) == (primary,)
