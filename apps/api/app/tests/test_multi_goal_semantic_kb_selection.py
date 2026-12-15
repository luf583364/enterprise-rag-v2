"""Functional tests for dynamic KB semantic selection on multi-goal handoffs."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.query_routing.eligible_knowledge_base_resolver import (
    EligibleKnowledgeBaseResolver,
)
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.knowledge_base_semantic_selector import (
    KnowledgeBaseSemanticSelector,
    KnowledgeBaseSemanticSelectorError,
)
from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.knowledge_base.profile_routing import KnowledgeBaseProfileMatch
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.tests.test_authorized_knowledge_base_snapshot import NOW, FakeSnapshotSource, _record
from app.tests.test_authorized_scope_grant import _registry
from app.tests.test_multi_goal_route_entry_v1 import _Model, _Secrets
from app.tests.test_multi_goal_scope_issuance import _query_context


class _FourKbIndex:
    def __init__(self, matches: tuple[KnowledgeBaseProfileMatch, ...] | Exception) -> None:
        self._matches = matches
        self.calls: list[dict[str, object]] = []

    def search(self, **kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
        self.calls.append(dict(kwargs))
        if isinstance(self._matches, Exception):
            raise self._matches
        return self._matches

    def search_snapshot(self, **kwargs: object) -> tuple[KnowledgeBaseProfileMatch, ...]:
        self.calls.append(dict(kwargs))
        if isinstance(self._matches, Exception):
            raise self._matches
        return self._matches


def _four_kb_registry() -> AgentRunRegistry:
    payload = _registry().model_dump(mode="json")
    non_kb_sources = [s for s in payload["sources"] if s.get("source_type") != "knowledge"]
    payload["sources"] = [
        {
            "source_id": f"src_{kb}",
            "source_type": "knowledge",
            "status": "enabled",
            "knowledge_base_ids": [kb],
            "document_ids": [],
            "attachment_refs": [],
        }
        for kb in ("kb-a", "kb-b", "kb-c", "kb-d")
    ] + non_kb_sources
    return AgentRunRegistry.model_validate(payload)


def _match(kb_id: str, score: float) -> KnowledgeBaseProfileMatch:
    return KnowledgeBaseProfileMatch(
        kb_id=kb_id,
        profile_version_id=f"profile-{kb_id}-12",
        profile_hash="a" * 64,
        name=f"{kb_id} 画像",
        description="销售政策与制度",
        routing_terms=("销售政策",),
        business_domains=("销售",),
        entity_types=("政策",),
        similarity_score=score,
    )


def _build_service(
    tmp_path,
    *,
    matches: tuple[KnowledgeBaseProfileMatch, ...] | Exception,
    semantic_enabled: bool = True,
    selection_mode: str = "auto",
    requested_kbs: tuple[str, ...] = (),
):
    candidate, envelope, packet = _query_context(
        (
            ("2024年销售额是多少", "business.order.lookup"),
            ("另外知识库里关于销售政策怎么规定的", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode=selection_mode,
                knowledge_base_ids=requested_kbs,
            )
        }
    )
    goal_registry = GoalRegistry(
        registry_version="test-multi-kb-narrow.v1",
        goals=(
            GoalDefinition(
                goal_type="business.order.lookup",
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
            ),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                required_evidence_kinds=("governed_document",),
                allowed_evidence_kinds=("governed_document",),
            ),
        ),
    )
    agent_registry = _four_kb_registry()
    records = tuple(_record(kb, 1) for kb in ("kb-a", "kb-b", "kb-c", "kb-d"))
    snapshot_service = AuthorizedKnowledgeBaseSnapshotService(
        FakeSnapshotSource(records),
        clock=lambda: NOW + timedelta(seconds=1),
    )
    elig_resolver = SimpleNamespace(
        resolve=lambda *, grant: SimpleNamespace(
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_base_ids=grant.knowledge_base_ids,
            exclusions=(),
        )
    )
    index = _FourKbIndex(matches)
    selector = KnowledgeBaseSemanticSelector(index, min_similarity_score=0.35, max_score_drop=0.15)
    routing = GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=agent_registry,
        semantic_understanding=SemanticUnderstanding(
            _Model(candidate.model_dump(mode="json")), contract_version="v2"
        ),
        reference_date=NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        multi_goal_route_entry_enabled=True,
        eligible_knowledge_base_resolver=elig_resolver,
        knowledge_snapshot_service=snapshot_service,
        knowledge_base_semantic_selector=selector,
        knowledge_base_semantic_routing_enabled=semantic_enabled,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant:multi-kb-narrow",
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'route.db').as_posix()}")
    init_db(engine)
    store = SqlitePendingRouteStore(
        make_session_factory(engine),
        original_context_secrets=_Secrets(),
    )
    plans = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(goal_registry),
        clarification=RouteClarificationService(store),
        pending_enabled=True,
        clock=lambda: NOW + timedelta(seconds=1),
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
        knowledge_snapshot_service=snapshot_service,
        document_available=lambda _kb, _doc: True,
    )
    return plans, envelope, packet, index


def test_multi_goal_semantic_routing_narrows_four_kbs_using_knowledge_goal_query(tmp_path) -> None:
    plans, envelope, packet, index = _build_service(
        tmp_path,
        matches=(
            _match("kb-c", 0.88),
            _match("kb-a", 0.25),
            _match("kb-b", 0.20),
        ),
    )

    planned = plans.plan(envelope=envelope, packet=packet)

    assert planned.status == "planned", (planned.status, planned.reason_codes)
    assert planned.multi_goal_handoff is not None
    grant = planned.multi_goal_handoff.grant
    assert grant.knowledge_base_ids == ("kb-c",)
    assert "src_kb-c" in grant.authorized_source_ids
    assert not ({"src_kb-a", "src_kb-b", "src_kb-d"} & set(grant.authorized_source_ids))
    kb_goal = next(g for g in grant.goal_grants if g.goal_type == "knowledge.question_answer")
    assert kb_goal.knowledge_base_ids == ("kb-c",)
    assert index.calls[0]["query"] == "另外知识库里关于销售政策怎么规定的"
    assert index.calls[0]["top_k"] == 3


def test_multi_goal_semantic_routing_degrades_gracefully_when_index_unavailable(tmp_path) -> None:
    plans, envelope, packet, _index = _build_service(
        tmp_path,
        matches=RuntimeError("profile index unavailable"),
    )

    planned = plans.plan(envelope=envelope, packet=packet)

    assert planned.status == "planned", (planned.status, planned.reason_codes)
    assert planned.multi_goal_handoff is not None
    assert planned.multi_goal_handoff.grant.knowledge_base_ids == ("kb-a", "kb-b", "kb-c", "kb-d")


def test_multi_goal_semantic_routing_fails_closed_on_out_of_bounds_match(tmp_path) -> None:
    plans, envelope, packet, _index = _build_service(
        tmp_path,
        matches=(_match("kb-unauthorized", 0.99),),
    )

    planned = plans.plan(envelope=envelope, packet=packet)

    assert planned.status == "failed"
    assert planned.multi_goal_handoff is None
    assert "KNOWLEDGE_BASE_SEMANTIC_SELECTION_OUT_OF_BOUNDS" in planned.reason_codes


def test_multi_goal_semantic_routing_disabled_keeps_all_eligible_kbs(tmp_path) -> None:
    plans, envelope, packet, index = _build_service(
        tmp_path,
        matches=(_match("kb-c", 0.88),),
        semantic_enabled=False,
    )

    planned = plans.plan(envelope=envelope, packet=packet)

    assert planned.status == "planned", (planned.status, planned.reason_codes)
    assert planned.multi_goal_handoff is not None
    assert planned.multi_goal_handoff.grant.knowledge_base_ids == ("kb-a", "kb-b", "kb-c", "kb-d")
    assert index.calls == []
