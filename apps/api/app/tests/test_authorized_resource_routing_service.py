from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
    AuthorizedResourceRoutingService,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseRoutingMetadata,
    AuthorizedKnowledgeBaseSnapshotCapture,
)
from app.application.knowledge_base.knowledge_base_reranker import KnowledgeBaseRerankResult
from app.application.query_routing.knowledge_base_semantic_selector import (
    KnowledgeBaseSemanticSelectorError,
)
from app.domain.agent_run.resource_selection import (
    AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
)
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.knowledge_base.eligibility import EligibleKnowledgeBaseSet
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.route_plan import (
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.scope_registry_provider import ScopeRegistryVersionUnavailable

NOW = datetime(2026, 7, 30, 3, 0, tzinfo=UTC)


def test_auto_mode_selects_matching_authorized_resource() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    grant = _grant(("kb-hr", "kb-procurement"))
    decision = _service().select(
        envelope=envelope,
        route_planning=_routing(envelope, grant),
    )

    assert decision.selection_mode == "auto"
    assert decision.plan.strategy == "deterministic_ranked"
    assert decision.plan.selected_resource_ids == ("kb-procurement",)
    assert decision.selected_resource_names == ("采购制度",)


def test_scoped_mode_is_a_hard_authorized_subset() -> None:
    requested = RequestedResources(
        selection_mode="scoped",
        knowledge_base_ids=("kb-hr",),
    )
    envelope = _envelope(requested)
    grant = _grant(("kb-hr",))
    decision = _service().select(
        envelope=envelope,
        route_planning=_routing(envelope, grant),
    )

    assert decision.plan.hard_scope_applied is True
    assert decision.plan.selected_resource_ids == ("kb-hr",)
    assert decision.plan.eligible_resource_ids == ("kb-hr",)


def test_scoped_mode_uses_active_subset_when_one_selected_index_is_unready() -> None:
    requested = RequestedResources(
        selection_mode="scoped",
        knowledge_base_ids=("kb-hr", "kb-procurement"),
    )
    envelope = _envelope(requested)
    grant = _grant(("kb-hr", "kb-procurement"))

    decision = _service(
        index_version_for_kb=lambda kb_id: "hr-v1" if kb_id == "kb-hr" else "unavailable",
        require_active_index_versions=True,
    ).select(
        envelope=envelope,
        route_planning=_routing(envelope, grant),
    )

    assert decision.plan.hard_scope_applied is True
    assert decision.plan.eligible_resource_ids == ("kb-hr",)
    assert decision.plan.selected_resource_ids == ("kb-hr",)


def test_all_authorized_mode_uses_bounded_fanout() -> None:
    envelope = _envelope(RequestedResources(selection_mode="all_authorized"))
    grant = _grant(("kb-hr", "kb-procurement"))
    decision = _service().select(
        envelope=envelope,
        route_planning=_routing(envelope, grant),
    )

    assert decision.plan.strategy == "bounded_authorized_fanout"
    assert decision.plan.selected_resource_ids == ("kb-hr", "kb-procurement")
    assert decision.plan.max_selected == 10


def test_expired_grant_fails_before_catalog_selection() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    grant = _grant(
        ("kb-hr",),
        issued_at=NOW - timedelta(minutes=10),
        expires_at=NOW,
    )

    with pytest.raises(AuthorizedResourceRoutingError, match="GRANT_EXPIRED"):
        _service().select(
            envelope=envelope,
            route_planning=_routing(envelope, grant),
        )


def test_scope_grant_from_another_actor_fails_before_catalog_selection() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    foreign_envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(
                update={"actor_id": "actor-2", "auth_session_id": "session-auth-2"}
            )
        }
    )

    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_REQUEST_BINDING_MISMATCH",
    ):
        _service().select(
            envelope=foreign_envelope,
            route_planning=_routing(envelope, _grant(("kb-hr",))),
        )


def test_index_version_resolution_failure_is_projected_as_a_safe_routing_error() -> None:
    def unavailable(_kb_id: str) -> str:
        raise RuntimeError("provider details must not leak")

    envelope = _envelope(RequestedResources(selection_mode="auto"))
    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_INDEX_VERSION_UNAVAILABLE",
    ) as captured:
        _service(index_version_for_kb=unavailable).select(
            envelope=envelope,
            route_planning=_routing(envelope, _grant(("kb-hr",))),
        )

    assert "provider details" not in str(captured.value)


def test_primary_resource_routing_rejects_an_entirely_unversioned_catalog() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_CATALOG_INDEX_NOT_READY",
    ):
        _service(
            index_version_for_kb=lambda _kb_id: "unavailable",
            require_active_index_versions=True,
        ).select(
            envelope=envelope,
            route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
        )


def test_primary_auto_mode_does_not_blindly_fan_out_when_relevant_indexes_are_unready() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_INDEX_CATALOG_INCOMPLETE",
    ):
        _service(
            index_version_for_kb=lambda kb_id: "hr-v1" if kb_id == "kb-hr" else "unavailable",
            require_active_index_versions=True,
        ).select(
            envelope=envelope,
            route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
        )


def test_primary_auto_mode_can_use_a_matching_active_index_despite_unrelated_unready_kb() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    decision = _service(
        index_version_for_kb=lambda kb_id: (
            "procurement-v1" if kb_id == "kb-procurement" else "unavailable"
        ),
        require_active_index_versions=True,
    ).select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
    )

    assert decision.plan.selected_resource_ids == ("kb-procurement",)


def test_all_authorized_mode_never_exceeds_ten_resources() -> None:
    kb_ids = tuple(f"kb-{index:02d}" for index in range(12))
    registry = AgentRunRegistry.model_validate(
        {
            "roles": {
                "viewer": {
                    "capabilities": ["knowledge_search"],
                    "data_policy": {},
                }
            },
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": list(kb_ids),
                }
            ],
            "entities": [],
        }
    )
    service = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        knowledge_bases=lambda: [
            KnowledgeBase(
                kb_id=kb_id,
                name=f"制度 {index:02d}",
                collection_name=f"physical-{index:02d}",
            )
            for index, kb_id in enumerate(kb_ids)
        ],
        release_id="release-1",
        index_version_for_kb=lambda kb_id: f"{kb_id}-v1",
        clock=lambda: NOW,
    )
    envelope = _envelope(RequestedResources(selection_mode="all_authorized"))

    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(kb_ids)),
    )

    assert decision.plan.max_selected == 10
    assert len(decision.plan.selected_resource_ids) == 10
    assert set(decision.plan.selected_resource_ids) <= set(kb_ids)


def test_bound_answer_service_executes_exact_selected_resource_subset() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    service = _service()
    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
    )
    calls: list[dict[str, object]] = []

    class FakeAnswerService:
        def answer(self, query: str, kb_id: str, **kwargs: object) -> SimpleNamespace:
            calls.append({"query": query, "kb_id": kb_id, **kwargs})
            return SimpleNamespace(resource_routing_decision=None)

    result = service.bind_answer_service(FakeAnswerService(), decision).answer(
        "采购制度有哪些要求",
        "kb-procurement",
    )

    assert calls == [
        {
            "query": "采购制度有哪些要求",
            "kb_id": "kb-procurement",
            "resource_ids": ("kb-procurement",),
        }
    ]
    assert result.resource_routing_decision == decision


@pytest.mark.parametrize("selection_mode", ["auto", "all_authorized"])
def test_semantic_routing_uses_one_exact_profile_index_and_caps_all_modes_at_three(
    selection_mode: str,
) -> None:
    semantic = _FakeSemanticSelector((_profile_match("kb-procurement", score=0.9),))
    reranker = _FakeReranker(())
    envelope = _envelope(RequestedResources(selection_mode=selection_mode))

    decision = _semantic_service(semantic=semantic, reranker=reranker).select(
        envelope=envelope,
        route_planning=_routing(
            envelope,
            _grant(("kb-hr", "kb-procurement")),
        ),
    )

    assert semantic.calls == [
        {
            "profile_index_version_ids_by_kb": {
                "kb-hr": "profile-index-shared",
                "kb-procurement": "profile-index-shared",
            },
            "query": "采购制度有哪些要求",
            "allowed_kb_ids": ("kb-hr", "kb-procurement"),
            "top_k": 3,
            "expected_profile_version_ids_by_kb": {
                "kb-hr": "profile-kb-hr",
                "kb-procurement": "profile-kb-procurement",
            },
        }
    ]
    assert reranker.calls == []
    assert decision.plan.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert decision.plan.max_selected == 3
    assert decision.plan.selected_resource_ids == ("kb-procurement",)


def test_semantic_scoped_mode_never_expands_the_hard_scope() -> None:
    semantic = _FakeSemanticSelector((_profile_match("kb-hr", score=0.4),))
    requested = RequestedResources(
        selection_mode="scoped",
        knowledge_base_ids=("kb-hr",),
    )
    envelope = _envelope(requested)

    decision = _semantic_service(semantic=semantic, reranker=_FakeReranker(())).select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
    )

    assert semantic.calls[0]["allowed_kb_ids"] == ("kb-hr",)
    assert decision.plan.hard_scope_applied is True
    assert decision.plan.eligible_resource_ids == ("kb-hr",)
    assert decision.plan.selected_resource_ids == ("kb-hr",)


def test_semantic_scoped_mode_rejects_a_match_outside_the_explicit_kb_scope() -> None:
    semantic = _FakeSemanticSelector((_profile_match("kb-procurement", score=0.99),))
    requested = RequestedResources(
        selection_mode="scoped",
        knowledge_base_ids=("kb-hr",),
    )
    envelope = _envelope(requested)

    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_SEMANTIC_OUT_OF_BOUNDS",
    ):
        _semantic_service(semantic=semantic, reranker=_FakeReranker(())).select(
            envelope=envelope,
            route_planning=_routing(
                envelope,
                _grant(("kb-hr", "kb-procurement")),
            ),
        )

    assert semantic.calls[0]["allowed_kb_ids"] == ("kb-hr",)


def test_semantic_multi_candidate_keeps_frozen_profile_index_order() -> None:
    candidates = (
        _profile_match("kb-hr", score=0.8),
        _profile_match("kb-procurement", score=0.7),
    )
    reranker = _FakeReranker(())
    envelope = _envelope(RequestedResources(selection_mode="auto"))

    decision = _semantic_service(
        semantic=_FakeSemanticSelector(candidates),
        reranker=reranker,
    ).select(
        envelope=envelope,
        route_planning=_routing(
            envelope,
            _grant(("kb-hr", "kb-procurement")),
        ),
    )

    assert reranker.calls == []
    assert decision.plan.selected_resource_ids == ("kb-hr", "kb-procurement")
    assert decision.plan.candidates[0].score == 900_000


def test_semantic_routing_uses_exact_per_kb_profile_index_versions() -> None:
    semantic = _FakeSemanticSelector((_profile_match("kb-hr", score=1.0),))
    envelope = _envelope(RequestedResources(selection_mode="auto"))

    decision = _semantic_service(
        semantic=semantic,
        reranker=_FakeReranker(()),
        profile_index_version_by_kb={
            "kb-hr": "profile-index-a",
            "kb-procurement": "profile-index-b",
        },
    ).select(
        envelope=envelope,
        route_planning=_routing(
            envelope,
            _grant(("kb-hr", "kb-procurement")),
        ),
    )

    assert decision.plan.selected_resource_ids == ("kb-hr",)
    assert semantic.calls[0]["profile_index_version_ids_by_kb"] == {
        "kb-hr": "profile-index-a",
        "kb-procurement": "profile-index-b",
    }


def test_semantic_zero_candidate_returns_typed_plan_without_lexical_fanout() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    decision = _semantic_service(
        semantic=_FakeSemanticSelector(()),
        reranker=_FakeReranker(()),
    ).select(
        envelope=envelope,
        route_planning=_routing(
            envelope,
            _grant(("kb-hr", "kb-procurement")),
        ),
    )

    assert decision.plan.outcome == "no_candidate"
    assert decision.plan.selected_resource_ids == ()
    assert decision.plan.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION


def test_semantic_routing_missing_reader_uses_bounded_authorized_fanout() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    routing = _routing(
        envelope,
        _grant(("kb-hr", "kb-procurement")),
    )

    decision = _semantic_service(semantic=None, reranker=_FakeReranker(())).select(
        envelope=envelope,
        route_planning=routing,
    )

    assert decision.plan.selector_version != AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert decision.plan.max_selected == 3
    assert set(decision.plan.selected_resource_ids) == {"kb-hr", "kb-procurement"}
    assert "RESOURCE_SELECTION_SEMANTIC_DEGRADED" in decision.plan.reason_codes


def test_semantic_routing_does_not_require_profile_chat_reranker() -> None:
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    routing = _routing(envelope, _grant(("kb-hr", "kb-procurement")))
    decision = _semantic_service(
        semantic=_FakeSemanticSelector(
            (
                _profile_match("kb-hr", score=0.8),
                _profile_match("kb-procurement", score=0.7),
            )
        ),
        reranker=None,
    ).select(envelope=envelope, route_planning=routing)

    assert decision.plan.selected_resource_ids == ("kb-hr", "kb-procurement")
    assert decision.plan.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert "RESOURCE_SELECTION_SEMANTIC_DEGRADED" not in decision.plan.reason_codes


def test_semantic_index_failure_falls_back_to_authorized_fanout() -> None:
    class UnavailableSemanticSelector:
        def select(self, **_values: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
            raise KnowledgeBaseSemanticSelectorError(
                "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE"
            )

    envelope = _envelope(RequestedResources(selection_mode="auto"))
    decision = _semantic_service(
        semantic=UnavailableSemanticSelector(),
        reranker=_FakeReranker(()),
    ).select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(("kb-hr", "kb-procurement"))),
    )

    assert set(decision.plan.selected_resource_ids) == {"kb-hr", "kb-procurement"}
    assert "RESOURCE_SELECTION_SEMANTIC_DEGRADED" in decision.plan.reason_codes


def test_semantic_fallback_stays_inside_knowledge_skill_scope_limit() -> None:
    class UnavailableSemanticSelector:
        def select(self, **_values: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
            raise KnowledgeBaseSemanticSelectorError(
                "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE"
            )

    kb_ids = tuple(f"kb-{index}" for index in range(5))
    service, _resolver, _snapshot = _mainline_service(
        kb_ids,
        kb_ids,
        profile_index_version_by_kb={kb_id: f"profile-index-{kb_id}" for kb_id in kb_ids},
        semantic=UnavailableSemanticSelector(),
    )
    envelope = _envelope(RequestedResources(selection_mode="auto"))
    routing = _routing(envelope, _grant(kb_ids))

    decision = service.select(envelope=envelope, route_planning=routing)
    scope = decision.to_knowledge_scope(grant=routing.grant, envelope=envelope)

    assert decision.plan.max_selected == 3
    assert len(decision.plan.selected_resource_ids) == 3
    assert tuple(source.kb_id for source in scope.sources) == decision.plan.selected_resource_ids
    assert "RESOURCE_SELECTION_SEMANTIC_DEGRADED" in decision.plan.reason_codes


def test_mainline_semantic_routing_narrows_the_candidate_snapshot() -> None:
    granted = ("kb-a", "kb-b", "kb-c", "kb-d", "kb-e")
    eligible = ("kb-b", "kb-d")
    semantic = _FakeSemanticSelector((_profile_match("kb-d", score=1.0),))
    service, resolver, snapshot = _mainline_service(
        granted,
        eligible,
        profile_index_version_by_kb={"kb-b": "profile-index-b", "kb-d": "profile-index-d"},
        semantic=semantic,
    )
    requested = RequestedResources(selection_mode="scoped", knowledge_base_ids=("kb-a",))
    envelope = _envelope(requested)

    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(granted)),
    )

    assert resolver.calls == [granted]
    assert snapshot.calls == [eligible]
    assert semantic.calls[0]["profile_index_version_ids_by_kb"] == {
        "kb-b": "profile-index-b",
        "kb-d": "profile-index-d",
    }
    assert decision.selection_mode == "all_authorized"
    assert decision.plan.hard_scope_applied is False
    assert decision.plan.eligible_resource_ids == eligible
    assert decision.plan.selected_resource_ids == ("kb-d",)
    assert (
        tuple(item.kb_id for item in decision.knowledge_base_snapshot.knowledge_bases) == eligible
    )


def test_mainline_disabled_semantic_routing_keeps_all_eligible_targets() -> None:
    granted = ("kb-a", "kb-b", "kb-c")
    eligible = ("kb-a", "kb-c")
    service, resolver, snapshot = _mainline_service(
        granted,
        eligible,
        profile_index_version_by_kb={
            "kb-a": "profile-index-a",
            "kb-c": "profile-index-c",
        },
        semantic=None,
    )
    envelope = _envelope(RequestedResources(selection_mode="auto"))

    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(granted)),
    )

    assert resolver.calls == [granted]
    assert snapshot.calls == [eligible]
    assert decision.plan.selected_resource_ids == eligible


def test_mainline_zero_eligible_returns_no_candidate_without_snapshot_or_model() -> None:
    semantic = _FakeSemanticSelector((_profile_match("kb-a", score=1.0),))
    service, _resolver, snapshot = _mainline_service(
        ("kb-a", "kb-b"),
        (),
        profile_index_version_by_kb={},
        semantic=semantic,
    )
    envelope = _envelope(RequestedResources(selection_mode="auto"))

    decision = service.select(
        envelope=envelope,
        route_planning=_routing(envelope, _grant(("kb-a", "kb-b"))),
    )

    assert decision.plan.outcome == "no_candidate"
    assert decision.plan.selected_resource_ids == ()
    assert decision.knowledge_base_snapshot is None
    assert snapshot.calls == []
    assert semantic.calls == []


@pytest.mark.parametrize("count", [10, 11])
def test_mainline_retrieval_target_limit_is_explicit_without_truncation(count: int) -> None:
    kb_ids = tuple(f"kb-{index:02d}" for index in range(count))
    service, _resolver, snapshot = _mainline_service(
        kb_ids,
        kb_ids,
        profile_index_version_by_kb={kb_id: f"profile-index-{kb_id}" for kb_id in kb_ids},
    )
    envelope = _envelope(RequestedResources(selection_mode="all_authorized"))
    routing = _routing(envelope, _grant(kb_ids))

    if count == 11:
        with pytest.raises(
            AuthorizedResourceRoutingError,
            match="KNOWLEDGE_BASE_RETRIEVAL_TARGET_LIMIT_EXCEEDED",
        ):
            service.select(envelope=envelope, route_planning=routing)
        assert snapshot.calls == []
    else:
        decision = service.select(envelope=envelope, route_planning=routing)
        assert decision.plan.selected_resource_ids == kb_ids
        assert snapshot.calls == [kb_ids]


def test_mainline_revalidates_current_grants_before_eligibility_and_snapshot() -> None:
    kb_ids = ("kb-a",)
    registry = _registry_for(kb_ids)
    resolver = _FakeEligibilityResolver(kb_ids)
    snapshot = _FakeSnapshotService({"kb-a": "profile-index-a"})
    service = AuthorizedResourceRoutingService(
        registry_provider=_ChangedVersionProvider(registry),
        release_id="release-1",
        snapshot_service=snapshot,
        snapshot_pinning_enabled=True,
        eligible_knowledge_base_resolver=resolver,
        clock=lambda: NOW,
    )
    envelope = _envelope(RequestedResources(selection_mode="all_authorized"))

    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_AUTHORIZATION_CHANGED",
    ):
        service.select(
            envelope=envelope,
            route_planning=_routing(envelope, _grant(kb_ids)),
        )

    assert resolver.calls == []
    assert snapshot.calls == []


def test_mainline_revoked_session_fails_closed_before_eligibility_and_snapshot() -> None:
    kb_ids = ("kb-a",)
    resolver = _FakeEligibilityResolver(kb_ids)
    snapshot = _FakeSnapshotService({"kb-a": "profile-index-a"})
    service = AuthorizedResourceRoutingService(
        registry_provider=_UnavailableCurrentProvider(_registry_for(kb_ids)),
        release_id="release-1",
        snapshot_service=snapshot,
        snapshot_pinning_enabled=True,
        eligible_knowledge_base_resolver=resolver,
        clock=lambda: NOW,
    )
    envelope = _envelope(RequestedResources(selection_mode="all_authorized"))

    with pytest.raises(
        AuthorizedResourceRoutingError,
        match="RESOURCE_ROUTING_AUTHORIZATION_UNAVAILABLE",
    ):
        service.select(
            envelope=envelope,
            route_planning=_routing(envelope, _grant(kb_ids)),
        )

    assert resolver.calls == []
    assert snapshot.calls == []


def _service(
    *,
    index_version_for_kb=None,
    require_active_index_versions: bool = False,
) -> AuthorizedResourceRoutingService:
    registry = AgentRunRegistry.model_validate(
        {
            "roles": {
                "viewer": {
                    "capabilities": ["knowledge_search"],
                    "data_policy": {},
                }
            },
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-hr", "kb-procurement"],
                }
            ],
            "entities": [],
        }
    )
    knowledge_bases = [
        KnowledgeBase(
            kb_id="kb-hr",
            name="人事制度",
            collection_name="physical-hr",
        ),
        KnowledgeBase(
            kb_id="kb-procurement",
            name="采购制度",
            collection_name="physical-procurement",
        ),
    ]
    return AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        knowledge_bases=lambda: knowledge_bases,
        release_id="release-1",
        index_version_for_kb=index_version_for_kb or (lambda kb_id: f"{kb_id}-v1"),
        require_active_index_versions=require_active_index_versions,
        clock=lambda: NOW,
    )


class _FakeSnapshotService:
    def __init__(self, profile_index_version_by_kb: dict[str, str]) -> None:
        self._profile_index_version_by_kb = profile_index_version_by_kb
        self.calls: list[tuple[str, ...]] = []

    def capture(
        self,
        *,
        request_id: str,
        trace_id: str,
        grant: AuthorizedScopeGrant,
        retrieval_target_ids: tuple[str, ...],
    ):
        self.calls.append(retrieval_target_ids)
        refs = tuple(
            KnowledgeBaseSnapshotRef(
                kb_id=kb_id,
                release_id=f"release-{kb_id}",
                release_number=1,
                content_version_id=f"content-{kb_id}",
                document_index_version_id=f"document-index-{kb_id}",
                table_fact_index_version_id=f"table-index-{kb_id}",
                profile_version_id=f"profile-{kb_id}",
                profile_index_version_id=self._profile_index_version_by_kb[kb_id],
                release_manifest_hash="b" * 64,
                captured_row_version=1,
            )
            for kb_id in retrieval_target_ids
        )
        return AuthorizedKnowledgeBaseSnapshotCapture(
            snapshot=AuthorizedKnowledgeBaseCatalogSnapshot(
                snapshot_id="snapshot-1",
                request_id=request_id,
                trace_id=trace_id,
                scope_grant_id=grant.grant_id,
                scope_grant_hash=grant.grant_hash,
                knowledge_bases=refs,
                captured_at=NOW,
                expires_at=grant.expires_at,
            ),
            routing_metadata=tuple(
                AuthorizedKnowledgeBaseRoutingMetadata(
                    kb_id=kb_id,
                    name="采购制度" if kb_id == "kb-procurement" else "人事制度",
                    routing_terms=(("采购",) if kb_id == "kb-procurement" else ("人事",)),
                    business_domains=(),
                    entity_types=(),
                )
                for kb_id in retrieval_target_ids
            ),
        )


class _FakeSemanticSelector:
    def __init__(self, matches: tuple[KnowledgeBaseProfileMatch, ...]) -> None:
        self.matches = matches
        self.calls: list[dict[str, object]] = []

    def select(self, **kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
        self.calls.append(dict(kwargs))
        return self.matches


class _FakeReranker:
    def __init__(self, results: tuple[KnowledgeBaseRerankResult, ...]) -> None:
        self.results = results
        self.calls: list[dict[str, object]] = []

    def rerank(self, **kwargs: object) -> tuple[KnowledgeBaseRerankResult, ...]:
        self.calls.append(dict(kwargs))
        return self.results


class _FakeEligibilityResolver:
    def __init__(self, eligible_ids: tuple[str, ...]) -> None:
        self._eligible_ids = eligible_ids
        self.calls: list[tuple[str, ...]] = []

    def resolve(self, *, grant: AuthorizedScopeGrant) -> EligibleKnowledgeBaseSet:
        self.calls.append(grant.knowledge_base_ids)
        return EligibleKnowledgeBaseSet(
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_base_ids=self._eligible_ids,
        )


class _ChangedVersionProvider:
    def __init__(self, registry: AgentRunRegistry) -> None:
        self._registry = registry

    def snapshot(self, context=None) -> AgentRunRegistry:
        del context
        return self._registry

    def snapshot_for_source_binding_version(self, source_binding_version: str, context=None):
        raise AssertionError((source_binding_version, context))

    def source_binding_version(self, registry: AgentRunRegistry) -> str:
        del registry
        return "binding-changed"


class _UnavailableCurrentProvider(_ChangedVersionProvider):
    def snapshot(self, context=None) -> AgentRunRegistry:
        del context
        raise ScopeRegistryVersionUnavailable("session revoked")


def _mainline_service(
    granted_ids: tuple[str, ...],
    eligible_ids: tuple[str, ...],
    *,
    profile_index_version_by_kb: dict[str, str],
    semantic: _FakeSemanticSelector | None = None,
) -> tuple[AuthorizedResourceRoutingService, _FakeEligibilityResolver, _FakeSnapshotService]:
    registry = _registry_for(granted_ids)
    resolver = _FakeEligibilityResolver(eligible_ids)
    snapshot = _FakeSnapshotService(profile_index_version_by_kb)
    service = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        release_id="release-1",
        snapshot_service=snapshot,
        snapshot_pinning_enabled=True,
        semantic_routing_enabled=semantic is not None,
        semantic_selector=semantic,
        eligible_knowledge_base_resolver=resolver,
        clock=lambda: NOW,
    )
    return service, resolver, snapshot


def _registry_for(kb_ids: tuple[str, ...]) -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {"viewer": {"capabilities": ["knowledge_search"], "data_policy": {}}},
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": list(kb_ids),
                }
            ],
            "entities": [],
        }
    )


def _semantic_service(
    *,
    semantic: _FakeSemanticSelector | None,
    reranker: _FakeReranker | None,
    profile_index_version_by_kb: dict[str, str] | None = None,
) -> AuthorizedResourceRoutingService:
    registry = AgentRunRegistry.model_validate(
        {
            "roles": {"viewer": {"capabilities": ["knowledge_search"], "data_policy": {}}},
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-hr", "kb-procurement"],
                }
            ],
            "entities": [],
        }
    )
    versions = profile_index_version_by_kb or {
        "kb-hr": "profile-index-shared",
        "kb-procurement": "profile-index-shared",
    }
    return AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        release_id="release-1",
        snapshot_service=_FakeSnapshotService(versions),
        snapshot_pinning_enabled=True,
        semantic_routing_enabled=True,
        semantic_selector=semantic,
        clock=lambda: NOW,
    )


def _profile_match(kb_id: str, *, score: float) -> KnowledgeBaseProfileMatch:
    return KnowledgeBaseProfileMatch(
        kb_id=kb_id,
        profile_version_id=f"profile-{kb_id}",
        profile_hash="c" * 64,
        name="采购制度" if kb_id == "kb-procurement" else "人事制度",
        description="受控画像",
        routing_terms=(("采购",) if kb_id == "kb-procurement" else ("人事",)),
        business_domains=(),
        entity_types=(),
        similarity_score=score,
    )


def _envelope(requested: RequestedResources) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="request-1",
            trace_id="request-1",
            root_span_id="root-1",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="actor-1",
            role="viewer",
            department="operations",
            auth_session_id="session-auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="conversation-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query="采购制度有哪些要求",
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="knowledge",
        requested_resources=requested,
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-1",
            capability_registry_version="capability-1",
            standard_business_model_version="business-1",
            data_profile_version="profile-1",
            source_binding_version="binding-1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )


def _grant(
    knowledge_base_ids: tuple[str, ...],
    *,
    issued_at: datetime = NOW - timedelta(minutes=1),
    expires_at: datetime = NOW + timedelta(minutes=4),
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="request-1",
        trace_id="request-1",
        actor_id="actor-1",
        role="viewer",
        workspace="knowledge",
        capability_registry_version="capability-1",
        data_profile_version="profile-1",
        source_binding_version="binding-1",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("knowledge-main",),
        knowledge_base_ids=knowledge_base_ids,
        scope_outcome="full",
        issued_at=issued_at,
        expires_at=expires_at,
    )


def _routing(
    envelope: QueryEnvelope,
    grant: AuthorizedScopeGrant,
) -> RoutePlanningResult:
    plan = RoutePlan(
        route_plan_id="route-1",
        revision=1,
        disposition="proceed",
        request_ref=RequestRef(
            request_id="request-1",
            trace_id="request-1",
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id="context-1",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query=envelope.query_input.raw_query,
            dialogue_act="question",
            conversation_action="new",
            relation_type="independent",
        ),
        goals=(
            GoalSpec(
                goal_id="goal-1",
                ordinal=1,
                domain="knowledge",
                goal_type="knowledge.question_answer",
                objective="回答企业制度问题",
                standalone_query=envelope.query_input.raw_query,
                confidence=1,
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation=(
                    "explicit_user_selection"
                    if envelope.requested_resources.selection_mode == "scoped"
                    else "deterministic_slot"
                ),
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome=grant.scope_outcome,
        ),
        delivery_intent=envelope.delivery_preference,
        policy_summary=PolicySummary(
            semantic_confidence=1,
            goal_registry_version="goal-v1",
            slot_schema_version="slot-v1",
            policy_snapshot_version="policy-v1",
        ),
    )
    return RoutePlanningResult(status="planned", plan=plan, grant=grant)
