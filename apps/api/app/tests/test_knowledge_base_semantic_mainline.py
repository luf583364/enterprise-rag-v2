from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import threading
import time
from typing import Any

from app.api.citations import citation_items_from_evidence
from app.application.answer_service import AnswerService
from app.application.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseRoutingMetadata,
    AuthorizedKnowledgeBaseSnapshotCapture,
)
from app.application.authorized_resource_routing_service import (
    AuthorizedResourceRoutingService,
)
from app.application.chat_service import _retrieval_event_from_answer
from app.application.knowledge_base_profile_index_artifact_store import (
    FileSystemProfileIndexArtifactStore,
)
from app.application.knowledge_base_profile_index_builder import (
    KnowledgeBaseProfileIndexBuilder,
    ProfileIndexBuildRequest,
)
from app.application.knowledge_base_profile_semantic_index import (
    FileSystemKnowledgeBaseProfileSemanticIndex,
)
from app.application.knowledge_base_reranker import StructuredKnowledgeBaseReranker
from app.application.knowledge_base_semantic_selector import KnowledgeBaseSemanticSelector
from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider
from app.application.route_plan_service import RoutePlanningResult
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resource_selection import (
    AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
)
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexAuthorizationBinding,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
)
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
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
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack


NOW = datetime(2026, 8, 18, 10, tzinfo=UTC)
RETAIN_UNTIL = NOW + timedelta(days=361)
PROFILE_INDEX_ID = "profile-index-batch6"
AUTHORIZED_KBS = ("kb-policy", "kb-procurement")
UNAUTHORIZED_KB = "kb-secret"
PRIVATE_SENTINELS = (
    "private://vector-secret",
    "sqlite:///customer-secret.db",
    "token-customer-xyz",
    "REAL_CUSTOMER_BODY_DO_NOT_EXPOSE",
)
PROFILE_INDEX_AUTHORIZATION = KnowledgeBaseProfileIndexAuthorizationBinding(
    actor_id="admin-batch6",
    action="build_profile_index",
    credential_kind="auth_session",
    auth_session_id="session-admin-batch6",
)


def test_two_approved_kbs_follow_semantic_mainline_to_one_evidence_and_citation_projection(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    query = "Please compare procurement payments, compliance policy, and confidential mergers."
    envelope = _envelope(
        query=query,
        requested=RequestedResources(selection_mode="auto"),
    )
    grant = _grant(envelope, AUTHORIZED_KBS)

    result, decision, trace, citations = runtime.execute(envelope=envelope, grant=grant)

    assert decision.plan.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert decision.plan.eligible_resource_ids == AUTHORIZED_KBS
    assert decision.plan.selected_resource_ids == ("kb-procurement", "kb-policy")
    assert decision.plan.outcome == "selected"
    assert decision.knowledge_base_snapshot is not None
    assert tuple(ref.kb_id for ref in decision.knowledge_base_snapshot.knowledge_bases) == (
        "kb-policy",
        "kb-procurement",
    )
    assert {
        ref.profile_index_version_id for ref in decision.knowledge_base_snapshot.knowledge_bases
    } == {PROFILE_INDEX_ID}
    assert runtime.rerank_generator.calls == 1
    assert UNAUTHORIZED_KB not in runtime.rerank_generator.prompts[0]
    assert PRIVATE_SENTINELS[-1] not in runtime.rerank_generator.prompts[0]

    assert set(runtime.retrieval.calls) == set(decision.plan.selected_resource_ids)
    assert UNAUTHORIZED_KB not in runtime.retrieval.calls
    assert runtime.retrieval.max_active == 2
    assert {kb_id: ref.release_id for kb_id, ref in runtime.retrieval.snapshot_refs.items()} == {
        "kb-policy": "release-kb-policy",
        "kb-procurement": "release-kb-procurement",
    }
    assert [item.kb_id for item in result.evidence.items] == [
        "kb-procurement",
        "kb-policy",
    ]
    assert all(abs(item.score - (1 / 61)) < 1e-12 for item in result.evidence.items)
    assert all(item.retrieval_score == 999.0 for item in result.evidence.items)
    assert result.evidence.searched_resource_ids == ["kb-procurement", "kb-policy"]
    assert result.evidence.hit_resource_ids == ["kb-procurement", "kb-policy"]
    assert result.resource_routing_decision is decision

    assert trace is not None
    assert trace.selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
    assert [item.name for item in trace.selected_resources] == [
        "Procurement payments",
        "Corporate policies",
    ]
    assert trace.searched_resource_ids == ["kb-procurement", "kb-policy"]
    assert trace.hit_resource_ids == ["kb-procurement", "kb-policy"]
    assert len(citations) == 2

    public_payload = json.dumps(
        {
            "resource_selection": trace.model_dump(mode="json"),
            "citations": [item.model_dump(mode="json") for item in citations],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    assert UNAUTHORIZED_KB not in public_payload
    assert "knowledge_base_lineage" not in public_payload
    assert "profile_hash" not in public_payload
    assert "collection_name" not in public_payload
    assert "backend_ref" not in public_payload
    for sentinel in PRIVATE_SENTINELS:
        assert sentinel not in public_payload


def test_scoped_request_is_a_hard_subset_even_when_the_grant_contains_more_authorized_kbs(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    envelope = _envelope(
        query="Summarize policy and procurement payment controls.",
        requested=RequestedResources(
            selection_mode="scoped",
            knowledge_base_ids=("kb-policy",),
        ),
    )
    # The grant can represent the actor's broader current authorization. The
    # explicit request remains the non-expandable execution ceiling.
    grant = _grant(envelope, AUTHORIZED_KBS)

    result, decision, trace, citations = runtime.execute(envelope=envelope, grant=grant)

    assert decision.plan.hard_scope_applied is True
    assert decision.plan.eligible_resource_ids == ("kb-policy",)
    assert decision.plan.selected_resource_ids == ("kb-policy",)
    assert runtime.retrieval.calls == ["kb-policy"]
    assert {item.kb_id for item in result.evidence.items} == {"kb-policy"}
    assert result.evidence.searched_resource_ids == ["kb-policy"]
    assert trace is not None
    assert [item.name for item in trace.selected_resources] == ["Corporate policies"]
    assert trace.searched_resource_ids == ["kb-policy"]
    assert trace.hit_resource_ids == ["kb-policy"]
    assert len(citations) == 1


class _Runtime:
    def __init__(
        self,
        *,
        routing: AuthorizedResourceRoutingService,
        retrieval: _SyntheticPinnedRetrieval,
        rerank_generator: _RerankGenerator,
    ) -> None:
        self.routing = routing
        self.retrieval = retrieval
        self.rerank_generator = rerank_generator

    def execute(
        self,
        *,
        envelope: QueryEnvelope,
        grant: AuthorizedScopeGrant,
    ) -> tuple[Any, Any, Any, Any]:
        decision = self.routing.select(
            envelope=envelope,
            route_planning=_route_planning(envelope, grant),
        )
        result = self.routing.bind_answer_service(
            AnswerService(self.retrieval),
            decision,
        ).answer(envelope.query_input.raw_query, decision.plan.selected_resource_ids[0])
        trace = _retrieval_event_from_answer(result).resource_selection
        citations = citation_items_from_evidence(result.evidence.items)
        return result, decision, trace, citations


def _runtime(tmp_path: Path) -> _Runtime:
    profiles = _approved_profiles()
    embedding = _SyntheticEmbedding()
    artifact_store = FileSystemProfileIndexArtifactStore(tmp_path / "profile-artifacts")
    built = KnowledgeBaseProfileIndexBuilder(
        store=_ProfileStore(profiles),
        publisher=artifact_store,
        embedding_provider=embedding,
        now=lambda: NOW,
    ).build(
        ProfileIndexBuildRequest(
            profile_index_version_id=PROFILE_INDEX_ID,
            members=tuple(
                ProfileIndexMember(
                    kb_id=profile.kb_id,
                    profile_version_id=profile.profile_version_id,
                )
                for profile in profiles
            ),
            embedding_fingerprint=embedding.fingerprint,
            started_at=NOW - timedelta(minutes=1),
            retain_until=RETAIN_UNTIL,
        ),
        authorization=PROFILE_INDEX_AUTHORIZATION,
    )
    assert built.status == "ready"

    semantic_index = FileSystemKnowledgeBaseProfileSemanticIndex(
        artifact_store=artifact_store,
        embedding_provider=embedding,
    )
    rerank_generator = _RerankGenerator()
    releases = {kb_id: _release(kb_id) for kb_id in (*AUTHORIZED_KBS, UNAUTHORIZED_KB)}
    routing = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(_registry()),
        release_id="application-release-batch6",
        snapshot_service=_SnapshotService(releases),
        snapshot_pinning_enabled=True,
        semantic_routing_enabled=True,
        semantic_selector=KnowledgeBaseSemanticSelector(semantic_index),
        reranker=StructuredKnowledgeBaseReranker(rerank_generator),
        clock=lambda: NOW,
    )
    return _Runtime(
        routing=routing,
        retrieval=_SyntheticPinnedRetrieval(),
        rerank_generator=rerank_generator,
    )


class _SyntheticEmbedding:
    fingerprint = "batch6-fake-embedding-v1"

    @staticmethod
    def _vector(text: str) -> list[float]:
        value = text.casefold()
        return [
            float(sum(value.count(term) for term in ("procurement", "supplier", "payment"))),
            float(sum(value.count(term) for term in ("policy", "compliance", "governance"))),
            float(sum(value.count(term) for term in ("confidential", "merger", "secret"))),
        ]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class _ProfileStore:
    def __init__(self, profiles: tuple[KnowledgeBaseProfileVersion, ...]) -> None:
        self._profiles = {
            (profile.kb_id, profile.profile_version_id): profile for profile in profiles
        }
        self._versions: list[KnowledgeBaseProfileIndexVersion] = []

    def get_profile_version(self, kb_id: str, profile_version_id: str):
        return self._profiles.get((kb_id, profile_version_id))

    def get_profile_index_version(self, profile_index_version_id: str):
        return next(
            (
                version
                for version in self._versions
                if version.profile_index_version_id == profile_index_version_id
            ),
            None,
        )

    def add_profile_index_version(self, candidate: Any, *, authorization: Any):
        assert authorization == PROFILE_INDEX_AUTHORIZATION
        version = KnowledgeBaseProfileIndexVersion(
            profile_index_version_id=candidate.profile_index_version_id,
            version=len(self._versions) + 1,
            status=candidate.status,
            members=candidate.members,
            artifact_hash=candidate.artifact_hash,
            embedding_fingerprint=candidate.embedding_fingerprint,
            created_at=candidate.created_at,
            ready_at=candidate.ready_at,
            retain_until=candidate.retain_until,
            failure_code=candidate.failure_code,
        )
        self._versions.append(version)
        return version


class _RerankGenerator:
    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    def generate(self, prompt: str, _evidence: EvidencePack, **_kwargs: Any) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        return json.dumps(
            {
                "selections": [
                    {
                        "kb_id": "kb-procurement",
                        "confidence": 0.96,
                        "matched_needs": ["payments"],
                        "reason_codes": ["SEMANTIC_PRIMARY"],
                    },
                    {
                        "kb_id": "kb-policy",
                        "confidence": 0.91,
                        "matched_needs": ["compliance"],
                        "reason_codes": ["SEMANTIC_RELATED"],
                    },
                ]
            }
        )


class _SnapshotService:
    def __init__(self, releases: dict[str, KnowledgeBaseRelease]) -> None:
        self._releases = releases

    def capture(
        self,
        *,
        request_id: str,
        trace_id: str,
        grant: AuthorizedScopeGrant,
        retrieval_target_ids: tuple[str, ...],
    ) -> AuthorizedKnowledgeBaseSnapshotCapture:
        refs = tuple(_snapshot_ref(self._releases[kb_id]) for kb_id in retrieval_target_ids)
        snapshot = AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id=f"snapshot-{request_id}",
            request_id=request_id,
            trace_id=trace_id,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_bases=refs,
            captured_at=NOW,
            expires_at=grant.expires_at,
        )
        return AuthorizedKnowledgeBaseSnapshotCapture(
            snapshot=snapshot,
            routing_metadata=tuple(
                AuthorizedKnowledgeBaseRoutingMetadata(
                    kb_id=ref.kb_id,
                    name=_profile_name(ref.kb_id),
                    routing_terms=("procurement",)
                    if ref.kb_id == "kb-procurement"
                    else ("policy",),
                    business_domains=(),
                    entity_types=("document",),
                )
                for ref in refs
            ),
        )


class _SyntheticPinnedRetrieval:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0
        self.calls: list[str] = []
        self.snapshot_refs: dict[str, KnowledgeBaseSnapshotRef] = {}
        self.backend_ref = PRIVATE_SENTINELS[0]
        self.database_url = PRIVATE_SENTINELS[1]
        self.token = PRIVATE_SENTINELS[2]
        self.customer_body = PRIVATE_SENTINELS[3]

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        ref = kwargs["snapshot_ref"]
        with self._lock:
            self.calls.append(kb_id)
            self.snapshot_refs[kb_id] = ref
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            time.sleep(0.03)
            lineage = KnowledgeBaseEvidenceLineageV1(
                source_kind="chunk",
                kb_id=kb_id,
                kb_release_id=ref.release_id,
                content_version_id=ref.content_version_id,
                document_index_version_id=ref.document_index_version_id,
                document_id=f"doc-{kb_id}",
                document_revision_id=f"revision-{kb_id}",
                chunk_id=f"chunk-{kb_id}",
                content_hash="d" * 64,
            )
            return EvidencePack(
                query=query,
                index_version=ref.document_index_version_id,
                vector_hits=1,
                items=[
                    EvidenceItem(
                        text=f"Synthetic governed evidence for {kb_id}.",
                        score=999.0,
                        retrieval_score=999.0,
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id=f"doc-{kb_id}",
                        file_name=f"synthetic-{kb_id}.pdf",
                        page=1,
                        index_version=ref.document_index_version_id,
                        knowledge_base_lineage=lineage,
                    )
                ],
            )
        finally:
            with self._lock:
                self._active -= 1


def _approved_profiles() -> tuple[KnowledgeBaseProfileVersion, ...]:
    profiles = (
        _profile(
            "kb-policy",
            "Corporate policies",
            "Compliance policy and governance knowledge.",
            ("compliance", "policy"),
            ("governance",),
        ),
        _profile(
            "kb-procurement",
            "Procurement payments",
            "Supplier procurement and payment knowledge.",
            ("payment", "supplier"),
            ("procurement",),
        ),
        _profile(
            UNAUTHORIZED_KB,
            "Confidential mergers",
            PRIVATE_SENTINELS[-1],
            ("confidential", "secret"),
            ("merger",),
        ),
    )
    return tuple(sorted(profiles, key=lambda profile: profile.kb_id))


def _profile(
    kb_id: str,
    name: str,
    description: str,
    routing_terms: tuple[str, ...],
    business_domains: tuple[str, ...],
) -> KnowledgeBaseProfileVersion:
    return KnowledgeBaseProfileVersion(
        profile_version_id=f"profile-{kb_id}",
        kb_id=kb_id,
        version=1,
        name=name,
        description=description,
        routing_terms=routing_terms,
        business_domains=business_domains,
        entity_types=("document",),
        approved_by="owner-batch6",
        approved_at=NOW - timedelta(hours=1),
        retain_until=RETAIN_UNTIL,
    )


def _release(kb_id: str) -> KnowledgeBaseRelease:
    return KnowledgeBaseRelease(
        release_id=f"release-{kb_id}",
        kb_id=kb_id,
        release_number=1,
        status="ready",
        content_version_id=f"content-{kb_id}",
        document_index_version_id=f"document-index-{kb_id}",
        table_fact_index_version_id=f"table-index-{kb_id}",
        profile_version_id=f"profile-{kb_id}",
        profile_index_version_id=PROFILE_INDEX_ID,
        created_at=NOW - timedelta(hours=2),
        ready_at=NOW - timedelta(hours=1),
        retain_until=RETAIN_UNTIL,
    )


def _snapshot_ref(release: KnowledgeBaseRelease) -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id=release.kb_id,
        release_id=release.release_id,
        release_number=release.release_number,
        content_version_id=release.content_version_id,
        document_index_version_id=release.document_index_version_id,
        table_fact_index_version_id=release.table_fact_index_version_id,
        profile_version_id=release.profile_version_id,
        profile_index_version_id=release.profile_index_version_id,
        release_manifest_hash=release.manifest_hash,
        captured_row_version=1,
    )


def _profile_name(kb_id: str) -> str:
    return {
        "kb-policy": "Corporate policies",
        "kb-procurement": "Procurement payments",
        UNAUTHORIZED_KB: "Confidential mergers",
    }[kb_id]


def _registry() -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {"viewer": {"capabilities": ["knowledge_search"], "data_policy": {}}},
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": [*AUTHORIZED_KBS, UNAUTHORIZED_KB],
                }
            ],
            "entities": [],
        }
    )


def _envelope(*, query: str, requested: RequestedResources) -> QueryEnvelope:
    request_id = "request-batch6"
    return QueryEnvelope(
        request_context=RequestContext(
            request_id=request_id,
            trace_id=request_id,
            root_span_id="root-batch6",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="actor-batch6",
            role="viewer",
            department="operations",
            auth_session_id="session-batch6",
            identity_version="identity-batch6",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="conversation-batch6",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query=query,
            locale="en-US",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="knowledge",
        requested_resources=requested,
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="application-release-batch6",
            configuration_version="config-batch6",
            capability_registry_version="capability-batch6",
            standard_business_model_version="business-batch6",
            data_profile_version="profile-batch6",
            source_binding_version="binding-batch6",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )


def _grant(
    envelope: QueryEnvelope,
    knowledge_base_ids: tuple[str, ...],
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-batch6",
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        actor_id=envelope.actor_context.actor_id,
        role="viewer",
        workspace="knowledge",
        capability_registry_version="capability-batch6",
        data_profile_version="profile-batch6",
        source_binding_version="binding-batch6",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=("knowledge-main",),
        knowledge_base_ids=knowledge_base_ids,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=4),
    )


def _route_planning(
    envelope: QueryEnvelope,
    grant: AuthorizedScopeGrant,
) -> RoutePlanningResult:
    plan = RoutePlan(
        route_plan_id="route-batch6",
        revision=1,
        disposition="proceed",
        request_ref=RequestRef(
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id="context-batch6",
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
                goal_id="goal-batch6",
                ordinal=1,
                domain="knowledge",
                goal_type="knowledge.question_answer",
                objective="Answer a synthetic governed knowledge question.",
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
            goal_registry_version="goal-batch6",
            slot_schema_version="slot-batch6",
            policy_snapshot_version="policy-batch6",
        ),
    )
    return RoutePlanningResult(status="planned", plan=plan, grant=grant)
