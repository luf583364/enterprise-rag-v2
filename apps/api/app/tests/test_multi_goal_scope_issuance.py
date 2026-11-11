"""Request ceiling and per-instance grants reuse one existing ACL snapshot."""

from __future__ import annotations

import json

import pytest

from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    MultiGoalAuthorizationUnavailable,
)
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import (
    EntityReference,
    ResolvedGoalV1,
    ResolvedGoalsV1,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import parse_understanding_candidate_v2
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests.test_authorized_scope_grant import NOW, _envelope, _registry


class _CountingProvider:
    def __init__(self, registry):
        self.registry = registry
        self.calls = 0

    def snapshot(self, context):
        self.calls += 1
        return self.registry


_GOAL_REGISTRY = GoalRegistry(
    registry_version="test-v1",
    goals=(
        GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
        GoalDefinition(goal_type="knowledge.question_answer", domain="knowledge"),
    ),
)


def _query_context(parts: tuple[tuple[str, str], ...]):
    query = "；".join(text for text, _ in parts)
    goals = []
    start = 0
    for ordinal, (text, goal_type) in enumerate(parts, start=1):
        goals.append(
            {
                "candidate_id": f"g{ordinal}",
                "ordinal": ordinal,
                "goal_type": goal_type,
                "objective": text,
                "standalone_query": text,
                "requirement_span": {"start": start, "end": start + len(text)},
                "output_intent": "answer",
                "confidence": 0.95,
            }
        )
        start += len(text) + 1
    candidate = parse_understanding_candidate_v2(
        json.dumps(
            {
                "schema_version": "understanding-candidate.v2",
                "workspace_candidate": "hybrid",
                "task_candidate": "multi_goal",
                "goal_candidates": goals,
                "unmapped_requirements": [],
                "deliverable_spec": {"response_mode": "answer_only"},
                "confidence": 0.95,
            }
        ),
        effective_query=query,
    )
    envelope = _envelope().model_copy(
        update={"query_input": _envelope().query_input.model_copy(update={"raw_query": query})}
    )
    packet = ContextPacket(
        context_packet_id="context:1",
        envelope=AgentRunEnvelope(
            request_id=envelope.request_context.request_id,
            raw_query=query,
            session_id=None,
            workspace_mode="business",
            release_id=envelope.runtime_snapshot.release_id,
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )
    return candidate, envelope, packet


def _resolved(candidate, entities: tuple[str | None, ...]) -> ResolvedGoalsV1:
    results = []
    for goal, entity_id in zip(candidate.goal_candidates, entities):
        results.append(
            ResolvedGoalV1(
                candidate_id=goal.candidate_id,
                entity_refs=(
                    EntityReference(
                        entity_id=entity_id, display_name=entity_id, entity_type="company"
                    ),
                )
                if entity_id
                else (),
                source_binding=(
                    SourceBindingReference(binding_id="sales_smoke", status="enabled")
                    if goal.goal_type == "business.descriptive_analysis"
                    else None
                ),
            )
        )
    return ResolvedGoalsV1(candidate=candidate, goal_resolutions=tuple(results))


def _registry_with_two_authorized_entities():
    payload = _registry().model_dump(mode="json")
    payload["entities"][1]["source_ids"] = {"sales_smoke": "other"}
    payload["entities"][1]["status"] = "enabled"
    return AgentRunRegistry.model_validate(payload)


def test_same_type_instances_share_one_acl_snapshot_but_not_entity_grant() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("分析其他公司2020年销售额", "business.descriptive_analysis"),
        )
    )
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    service = AuthorizedScopeService(provider.registry, registry_provider=provider)
    grant = service.authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, ("company-toray", "company-other")),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
    )
    assert provider.calls == 1
    assert grant.scope_outcome == "full"
    assert grant.authorized_entity_ids == ("company-other", "company-toray")
    assert grant.goal_grants[0].authorized_entity_ids == ("company-toray",)
    assert grant.goal_grants[1].authorized_entity_ids == ("company-other",)
    assert grant.release_id == envelope.runtime_snapshot.release_id


def test_issuer_rejects_uncovered_effective_query_before_reading_acl() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("分析其他公司2020年销售额", "business.descriptive_analysis"),
        )
    )
    packet = packet.model_copy(update={"effective_query": packet.effective_query + "；额外任务"})
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="REQUIREMENT_COVERAGE_INCOMPLETE"):
        AuthorizedScopeService(
            provider.registry, registry_provider=provider
        ).authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, ("company-toray", "company-other")),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )
    assert provider.calls == 0


def test_one_inaccessible_goal_terminates_whole_request_without_partial_scope() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("分析其他公司2020年销售额", "business.descriptive_analysis"),
        )
    )
    provider = _CountingProvider(_registry())
    grant = AuthorizedScopeService(
        provider.registry, registry_provider=provider
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, ("company-toray", "company-other")),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
    )
    assert provider.calls == 1
    assert grant.scope_outcome == "denied"
    assert grant.authorized_source_ids == ()
    assert all(item.outcome == "denied" for item in grant.goal_grants)


@pytest.mark.parametrize(
    "sources", [("sales_smoke",), ("logistics_synthetic",), ("sales_smoke", "logistics_synthetic")]
)
def test_sales_only_snapshot_cannot_grant_logistics_from_a_sales_goal(sources):
    questions = {
        "sales_smoke": "查测试客户2025年6月的销售订单",
        "logistics_synthetic": "逐单查这些订单的运单",
    }
    parts = [(questions[source], "business.descriptive_analysis") for source in sources]
    candidate, envelope, packet = _query_context(tuple(parts))
    resolved = _resolved(candidate, (None,) * len(parts))
    resolved = resolved.model_copy(
        update={
            "goal_resolutions": tuple(
                goal.model_copy(
                    update={
                        "source_binding": SourceBindingReference(
                            binding_id=source, status="enabled"
                        )
                    }
                )
                for goal, source in zip(resolved.goal_resolutions, sources, strict=True)
            )
        }
    )
    provider = _CountingProvider(_registry())

    def authorize():
        return AuthorizedScopeService(
            provider.registry, registry_provider=provider
        ).authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids={f"g{i}": f"goal:{i}" for i in range(1, len(parts) + 1)},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:sales-only",
            issued_at=NOW,
        )

    if len(sources) > 1:
        with pytest.raises(
            MultiGoalAuthorizationUnavailable, match="COMPOSITE_BINDING_UNAVAILABLE"
        ):
            authorize()
        return
    grant = authorize()
    assert grant.scope_outcome == ("full" if sources == ("sales_smoke",) else "denied")
    assert grant.authorized_source_ids == (sources if grant.scope_outcome == "full" else ())
    assert all(
        "logistics_synthetic" not in goal.authorized_source_ids for goal in grant.goal_grants
    )


def test_mixed_knowledge_and_business_scopes_stay_separate() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("查差旅制度", "knowledge.question_answer"),
        )
    )
    provider = _CountingProvider(_registry())
    grant = AuthorizedScopeService(
        provider.registry, registry_provider=provider
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, ("company-toray", None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
    )
    assert grant.scope_outcome == "full"
    assert grant.goal_grants[0].authorized_source_ids == ("sales_smoke",)
    assert grant.goal_grants[0].knowledge_base_ids == ()
    assert grant.goal_grants[1].authorized_source_ids == ("kb_default",)
    assert grant.goal_grants[1].knowledge_base_ids == ("kb-default",)


@pytest.mark.parametrize(
    "field,values",
    [
        ("knowledge_base_ids", ("kb-a", "kb-b")),
        ("document_ids", ("doc-a", "doc-b")),
        ("attachment_refs", ("att-a", "att-b")),
    ],
)
def test_request_wide_files_cannot_be_copied_to_multiple_goal_instances(
    field: str, values: tuple[str, ...]
) -> None:
    candidate, envelope, packet = _query_context(
        (
            ("查第一份制度", "knowledge.question_answer"),
            ("查第二份制度", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(selection_mode="scoped", **{field: values})
        }
    )
    provider = _CountingProvider(_registry())
    with pytest.raises(
        MultiGoalAuthorizationUnavailable, match="PER_GOAL_RESOURCE_BINDING_UNAVAILABLE"
    ):
        AuthorizedScopeService(
            provider.registry, registry_provider=provider
        ).authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None, None)),
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )
    assert provider.calls == 0


def test_one_file_goal_and_one_business_goal_do_not_share_document_scope() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("查差旅制度", "knowledge.question_answer"),
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped", document_ids=("doc-public",)
            )
        }
    )
    provider = _CountingProvider(_registry())
    grant = AuthorizedScopeService(
        provider.registry, registry_provider=provider
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, "company-toray")),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
    )
    assert grant.scope_outcome == "full"
    assert grant.goal_grants[0].document_ids == ("doc-public",)
    assert grant.goal_grants[1].document_ids == ()


def test_one_explicit_kb_can_be_shared_by_two_knowledge_goals() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("查差旅制度", "knowledge.question_answer"),
            ("查产品资料", "knowledge.question_answer"),
        )
    )
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped", knowledge_base_ids=("kb-default",)
            )
        }
    )
    provider = _CountingProvider(_registry())
    grant = AuthorizedScopeService(
        provider.registry, registry_provider=provider
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, (None, None)),
        goal_ids={"g1": "goal:1", "g2": "goal:2"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:multi",
        issued_at=NOW,
    )
    assert grant.scope_outcome == "full"
    assert [item.knowledge_base_ids for item in grant.goal_grants] == [
        ("kb-default",),
        ("kb-default",),
    ]


def test_request_identity_and_goal_id_mapping_are_fail_closed() -> None:
    candidate, envelope, packet = _query_context(
        (("分析东丽2020年销售额", "business.descriptive_analysis"),)
    )
    service = AuthorizedScopeService(_registry())
    resolved = _resolved(candidate, ("company-toray",))
    with pytest.raises(ValueError, match="mapping must cover"):
        service.authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids={},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )
    other_packet = packet.model_copy(
        update={"envelope": packet.envelope.model_copy(update={"request_id": "other-request"})}
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="REQUEST_CONTEXT_MISMATCH"):
        service.authorize_goal_instances(
            envelope=envelope,
            packet=other_packet,
            resolved=resolved,
            goal_ids={"g1": "goal:1"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )
    wrong_release = packet.model_copy(
        update={"envelope": packet.envelope.model_copy(update={"release_id": "release-other"})}
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="REQUEST_CONTEXT_MISMATCH"):
        service.authorize_goal_instances(
            envelope=envelope,
            packet=wrong_release,
            resolved=resolved,
            goal_ids={"g1": "goal:1"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )


def test_conflicting_goal_source_bindings_do_not_form_a_union_grant() -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽2020年销售额", "business.descriptive_analysis"),
            ("分析其他公司2020年销售额", "business.descriptive_analysis"),
        )
    )
    resolved = _resolved(candidate, ("company-toray", "company-other"))
    second = resolved.goal_resolutions[1].model_copy(
        update={
            "source_binding": SourceBindingReference(binding_id="hidden_prod", status="enabled")
        }
    )
    resolved = ResolvedGoalsV1(
        candidate=candidate,
        goal_resolutions=(resolved.goal_resolutions[0], second),
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="COMPOSITE_BINDING_UNAVAILABLE"):
        AuthorizedScopeService(_registry()).authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids={"g1": "goal:1", "g2": "goal:2"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:multi",
            issued_at=NOW,
        )


@pytest.mark.parametrize("count", [8, 10])
def test_same_snapshot_issues_distinct_scopes_for_many_goal_instances(count: int) -> None:
    parts = tuple(
        (f"分析企业{index:02d}的2020年销售额", "business.descriptive_analysis")
        for index in range(count)
    )
    candidate, envelope, packet = _query_context(parts)
    payload = _registry().model_dump(mode="json")
    payload["entities"].extend(
        {
            "entity_id": f"company-{index:02d}",
            "entity_type": "company",
            "canonical_name": f"企业{index:02d}",
            "aliases": [],
            "source_ids": {"sales_smoke": f"company_{index:02d}"},
            "status": "enabled",
        }
        for index in range(count)
    )
    provider = _CountingProvider(AgentRunRegistry.model_validate(payload))
    identities = tuple(f"company-{index:02d}" for index in range(count))
    grant = AuthorizedScopeService(
        provider.registry, registry_provider=provider
    ).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=_resolved(candidate, identities),
        goal_ids={f"g{index + 1}": f"goal:{index + 1}" for index in range(count)},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:many",
        issued_at=NOW,
    )
    assert provider.calls == 1
    assert grant.scope_outcome == "full"
    assert len(grant.goal_grants) == count
    assert {item.authorized_entity_ids for item in grant.goal_grants} == {
        (entity_id,) for entity_id in identities
    }
