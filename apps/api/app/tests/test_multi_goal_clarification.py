from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.application.query_routing.route_clarification_service import RouteClarificationService
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.agent_run.understanding import UnmappedRequirementV1
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import (
    PendingGoalStateV1,
    PendingRouteStateConflict,
    PendingRouteStateUnavailable,
    PendingRouteStateV2,
    hash_resume_token,
)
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
from app.domain.query_routing.route_plan import ScopeIntent
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.tests.test_multi_goal_scope_issuance import (
    _CountingProvider,
    _GOAL_REGISTRY,
    _query_context,
    _registry,
    _registry_with_two_authorized_entities,
    _resolved,
)

NOW = datetime(2026, 9, 24, tzinfo=UTC)
TOKEN = "resume-token-value-with-at-least-24-chars"


def _envelope(*, actor: str = "actor-1", session: str = "session-1") -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="request-1", trace_id="request-1", root_span_id="root-1", received_at=NOW
        ),
        actor_context=ActorContext(
            actor_id=actor, role="analyst", auth_session_id="auth-1", identity_version="id-v1"
        ),
        conversation_context=ConversationContext(
            conversation_session_id=session, message_store_revision=0
        ),
        query_input=QueryInput(raw_query="查询两项任务", locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="business",
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-v1",
            capability_registry_version="cap-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard", restricted_snapshot_enabled=False
        ),
    )


def _state(*, pending_id: str = "pending-1") -> PendingRouteStateV2:
    envelope = _envelope()
    return PendingRouteStateV2(
        pending_state_id=pending_id,
        actor_id=envelope.actor_context.actor_id,
        conversation_session_id=envelope.conversation_context.conversation_session_id,
        original_request_id="request-1",
        original_trace_id="request-1",
        route_plan_id="plan-1",
        route_plan_revision=1,
        current_request_id="request-1",
        current_trace_id="request-1",
        missing_requirements=("time_scope",),
        scope_intent=ScopeIntent(
            requested_resource_refs=RequestedResources(), derivation="llm_candidate"
        ),
        attempt=1,
        max_attempts=3,
        resume_token_hash=hash_resume_token(TOKEN),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=2),
        query_envelope_hash=canonical_sha256(envelope),
        auth_session_id="auth-1",
        identity_version="id-v1",
        actor_role="analyst",
        release_id="release-1",
        configuration_version="config-v1",
        goal_registry_version="registry-v1",
        capability_registry_version="cap-v1",
        standard_business_model_version="business-v1",
        source_binding_version="binding-v1",
        data_profile_version="profile-v1",
        authorization_revision=0,
        goal_states=(
            PendingGoalStateV1(
                goal_id="goal-1",
                requirement_id="req-1",
                candidate_id="g1",
                ordinal=1,
                requirement_text_sha256="1" * 64,
                goal_type="business.descriptive_analysis",
                status="needs_clarification",
                missing_requirements=("time_scope",),
            ),
            PendingGoalStateV1(
                goal_id="goal-2",
                requirement_id="req-2",
                candidate_id="g2",
                ordinal=2,
                requirement_text_sha256="2" * 64,
                goal_type="knowledge.qa",
                status="blocked",
                depends_on_goal_ids=("goal-1",),
            ),
        ),
    )


def _store(tmp_path) -> SqlitePendingRouteStore:
    engine = make_engine(f"sqlite:///{(tmp_path / 'multi-goal-pending.db').as_posix()}")
    init_db(engine)
    return SqlitePendingRouteStore(make_session_factory(engine))


def test_v2_roundtrip_preserves_goal_identity_and_actor_session_boundary(tmp_path) -> None:
    store = _store(tmp_path)
    original = _state()
    store.create(original)

    loaded = store.get_for_resume(
        pending_state_id="pending-1", actor_id="actor-1", session_id="session-1", now=NOW
    )
    assert isinstance(loaded, PendingRouteStateV2)
    assert loaded.state_hash == original.state_hash
    assert [goal.goal_id for goal in loaded.goal_states] == ["goal-1", "goal-2"]
    assert TOKEN not in loaded.model_dump_json()
    assert loaded.token_matches(TOKEN)
    assert not loaded.token_matches("wrong-resume-token-value-with-24-chars")
    with pytest.raises(PendingRouteStateUnavailable):
        store.get_for_resume(
            pending_state_id="pending-1", actor_id="another", session_id="session-1", now=NOW
        )
    with pytest.raises(PendingRouteStateUnavailable):
        store.get_for_resume(
            pending_state_id="pending-1", actor_id="actor-1", session_id="another", now=NOW
        )


def test_old_clarification_entry_refuses_v2_without_closing_it(tmp_path) -> None:
    store = _store(tmp_path)
    original = _state()
    store.create(original)
    legacy = RouteClarificationService(store)

    with pytest.raises(PendingRouteStateUnavailable, match="v2 continuation"):
        legacy.resume_with_token(
            pending_state_id="pending-1", resume_token=TOKEN, envelope=_envelope(), now=NOW
        )
    packet = ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            request_id="request-1",
            raw_query="查询两项任务",
            session_id=None,
            workspace_mode="business",
            release_id="release-1",
        ),
        effective_query="查询两项任务",
        query_plan=QueryPlan(
            raw_query="查询两项任务",
            action="pass_through",
            relation_type="standalone",
            effective_query="查询两项任务",
            history_scope="none",
        ),
    )
    with pytest.raises(PendingRouteStateUnavailable, match="v2 continuation"):
        legacy.pending_for_packet(envelope=_envelope(), packet=packet, continuation=None, now=NOW)
    assert store.find_open(actor_id="actor-1", session_id="session-1", now=NOW) == original


def test_v2_expiry_and_compare_and_swap_remain_enforced(tmp_path) -> None:
    store = _store(tmp_path)
    original = _state()
    store.create(original)
    successor = _state(pending_id="pending-2").model_copy(
        update={"previous_pending_state_id": "pending-1", "route_plan_revision": 2, "attempt": 2}
    )
    successor = PendingRouteStateV2.model_validate(successor.model_dump(mode="json"))
    with pytest.raises(PendingRouteStateConflict):
        store.supersede(original, successor, expected_state_hash="0" * 64)
    store.supersede(original, successor, expected_state_hash=original.state_hash)
    with pytest.raises(PendingRouteStateUnavailable):
        store.get_for_resume(
            pending_state_id="pending-1", actor_id="actor-1", session_id="session-1", now=NOW
        )
    with pytest.raises(PendingRouteStateUnavailable):
        store.get_for_resume(
            pending_state_id="pending-2",
            actor_id="actor-1",
            session_id="session-1",
            now=NOW + timedelta(minutes=3),
        )


def test_v2_requires_instance_level_missing_union_and_ordered_dependencies() -> None:
    payload = _state().model_dump(mode="json")
    payload["missing_requirements"] = ["entity"]
    with pytest.raises(ValueError, match="per-goal union"):
        PendingRouteStateV2.model_validate(payload)

    payload = _state().model_dump(mode="json")
    payload["goal_states"][0]["depends_on_goal_ids"] = ["goal-2"]
    with pytest.raises(ValueError, match="dependencies must precede"):
        PendingRouteStateV2.model_validate(payload)

    payload = _state().model_dump(mode="json")
    payload["goal_states"][1]["status"] = "ready"
    with pytest.raises(ValueError, match="dependency readiness"):
        PendingRouteStateV2.model_validate(payload)


def _service_and_inputs(tmp_path, *, dependent: bool = False):
    store = _store(tmp_path)
    ids = iter(("pending-1", "pending-2"))
    tokens = iter((TOKEN, TOKEN + "-next"))
    service = RouteClarificationService(
        store, token_factory=lambda: next(tokens), state_id_factory=lambda: next(ids)
    )
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽销售额", "business.descriptive_analysis"),
            ("分析其他公司销售额", "business.descriptive_analysis"),
        )
    )
    if dependent:
        second = candidate.goal_candidates[1].model_copy(
            update={"depends_on_candidate_ids": ("g1",)}
        )
        candidate = candidate.model_copy(
            update={"goal_candidates": (candidate.goal_candidates[0], second)}
        )
    resolved = _resolved(candidate, ("company-toray", "company-other"))
    first = resolved.goal_resolutions[0].model_copy(
        update={"missing_requirements": ("time_scope",)}
    )
    resolved = ResolvedGoalsV1(
        candidate=candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    authorization = AuthorizedScopeService(provider.registry, registry_provider=provider)
    scope = ScopeIntent(
        requested_resource_refs=envelope.requested_resources, derivation="llm_candidate"
    )
    opened = service.open_goals(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        requirement_ids={"g1": "req-1", "g2": "req-2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        route_plan_id="plan-1",
        scope_intent=scope,
        grant_id="grant-1",
        now=NOW,
    )
    assert opened.pending is not None
    return service, store, provider, authorization, envelope, packet, resolved, opened


def _followup(envelope, packet, *, request_id: str = "request-2"):
    request = envelope.request_context.model_copy(
        update={"request_id": request_id, "trace_id": request_id}
    )
    envelope = envelope.model_copy(
        update={
            "request_context": request,
            "query_input": envelope.query_input.model_copy(update={"raw_query": "2020年"}),
        }
    )
    packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={"request_id": request_id, "raw_query": "2020年"}
            ),
        }
    )
    return envelope, packet


def test_goals_resume_reauthorizes_and_preserves_unaffected_instance(tmp_path) -> None:
    service, store, provider, authorization, envelope, packet, resolved, opened = (
        _service_and_inputs(tmp_path)
    )
    old_state = opened.pending.state
    assert isinstance(old_state, PendingRouteStateV2)
    assert [item.status for item in old_state.goal_states] == ["needs_clarification", "ready"]
    assert provider.calls == 1
    envelope, packet = _followup(envelope, packet)
    first = resolved.goal_resolutions[0].model_copy(
        update={"missing_requirements": (), "resolved_slot_refs": ("slot:time_scope:2020",)}
    )
    resolved = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    transitioned = service.advance_goals(
        pending_state_id=old_state.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    assert provider.calls == 2
    assert transitioned.pending is None
    assert [item.status for item in transitioned.goal_states] == ["ready", "ready"]
    assert transitioned.goal_states[1] == old_state.goal_states[1]
    assert transitioned.grant.query_envelope_hash == canonical_sha256(envelope)
    assert (
        store.find_open(
            actor_id=old_state.actor_id,
            session_id=old_state.conversation_session_id,
            now=NOW,
        )
        is None
    )
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_goals_with_token(
            pending_state_id=old_state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            goal_registry=_GOAL_REGISTRY,
            now=NOW,
        )


def test_dependency_unblocks_only_after_predecessor_is_resolved(tmp_path) -> None:
    service, _, _, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path, dependent=True
    )
    assert [item.status for item in opened.goal_states] == ["needs_clarification", "blocked"]
    envelope, packet = _followup(envelope, packet)
    first = resolved.goal_resolutions[0].model_copy(update={"missing_requirements": ()})
    resolved = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    result = service.advance_goals(
        pending_state_id=opened.pending.state.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    assert [item.status for item in result.goal_states] == ["ready", "ready"]


def test_resume_rejects_changed_release_before_authorization(tmp_path) -> None:
    service, _, provider, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path
    )
    envelope, packet = _followup(envelope, packet)
    runtime = envelope.runtime_snapshot.model_copy(update={"release_id": "release-2"})
    envelope = envelope.model_copy(update={"runtime_snapshot": runtime})
    with pytest.raises(PendingRouteStateUnavailable, match="version or scope changed"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            affected_goal_ids=frozenset({"goal-1"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    assert provider.calls == 1


def test_reauthorization_denial_closes_whole_chain(tmp_path) -> None:
    service, store, provider, authorization, envelope, packet, resolved, opened = (
        _service_and_inputs(tmp_path)
    )
    provider.registry = _registry()
    envelope, packet = _followup(envelope, packet)
    with pytest.raises(PendingRouteStateUnavailable, match="authorization unavailable"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            affected_goal_ids=frozenset({"goal-1"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    assert provider.calls == 2
    assert (
        store.find_open(
            actor_id=opened.pending.state.actor_id,
            session_id=opened.pending.state.conversation_session_id,
            now=NOW,
        )
        is None
    )


def test_unaffected_goal_cannot_change_or_use_another_target(tmp_path) -> None:
    service, store, provider, authorization, envelope, packet, resolved, opened = (
        _service_and_inputs(tmp_path)
    )
    envelope, packet = _followup(envelope, packet)
    other = resolved.goal_resolutions[1].model_copy(
        update={"resolved_slot_refs": ("slot:business_identifier:changed",)}
    )
    changed = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(resolved.goal_resolutions[0], other),
    )
    with pytest.raises(PendingRouteStateUnavailable, match="unaffected goal changed"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=changed,
            affected_goal_ids=frozenset({"goal-1"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    with pytest.raises(PendingRouteStateUnavailable, match="clarification target unavailable"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            affected_goal_ids=frozenset({"goal-2"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    assert provider.calls == 1
    assert (
        store.find_open(
            actor_id=opened.pending.state.actor_id,
            session_id=opened.pending.state.conversation_session_id,
            now=NOW,
        )
        is not None
    )


@pytest.mark.parametrize(
    "changed",
    [
        "role",
        "authorization_revision",
        "capability_registry_version",
        "configuration_version",
        "standard_business_model_version",
    ],
)
def test_resume_rejects_identity_or_registry_change(tmp_path, changed: str) -> None:
    service, _, provider, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path
    )
    envelope, packet = _followup(envelope, packet)
    if changed in {
        "capability_registry_version",
        "configuration_version",
        "standard_business_model_version",
    }:
        runtime = envelope.runtime_snapshot.model_copy(update={changed: "changed-v2"})
        envelope = envelope.model_copy(update={"runtime_snapshot": runtime})
    else:
        actor = envelope.actor_context.model_copy(
            update={changed: ("admin" if changed == "role" else 1)}
        )
        envelope = envelope.model_copy(update={"actor_context": actor})
    with pytest.raises(PendingRouteStateUnavailable, match="version or scope changed"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            affected_goal_ids=frozenset({"goal-1"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    assert provider.calls == 1


def test_second_clarification_uses_new_token_and_cas_revision(tmp_path) -> None:
    service, store, provider, authorization, envelope, packet, resolved, opened = (
        _service_and_inputs(tmp_path)
    )
    envelope, packet = _followup(envelope, packet)
    first = resolved.goal_resolutions[0].model_copy(
        update={
            "missing_requirements": ("time_scope",),
            "resolved_slot_refs": ("slot:partial:1",),
        }
    )
    still_pending = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    second = service.advance_goals(
        pending_state_id=opened.pending.state.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=still_pending,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-2",
        now=NOW + timedelta(seconds=1),
    )
    assert second.pending is not None
    assert second.pending.resume_token != opened.pending.resume_token
    assert second.pending.state.route_plan_revision == 2
    assert second.pending.state.previous_pending_state_id == opened.pending.state.pending_state_id
    assert second.pending.state.goal_states[1] == opened.pending.state.goal_states[1]
    assert second.pending.state.expires_at == opened.pending.state.expires_at
    with pytest.raises(PendingRouteStateUnavailable):
        service.resume_goals_with_token(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            goal_registry=_GOAL_REGISTRY,
            now=NOW + timedelta(seconds=1),
        )
    envelope, packet = _followup(envelope, packet, request_id="request-3")
    resolved_first = first.model_copy(update={"missing_requirements": ()})
    resolved_final = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(resolved_first, resolved.goal_resolutions[1]),
    )
    finished = service.advance_goals(
        pending_state_id=second.pending.state.pending_state_id,
        resume_token=second.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved_final,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-3",
        now=NOW + timedelta(seconds=2),
    )
    assert finished.pending is None
    assert provider.calls == 3
    assert (
        store.find_open(
            actor_id=opened.pending.state.actor_id,
            session_id=opened.pending.state.conversation_session_id,
            now=NOW,
        )
        is None
    )


def test_ten_same_type_instances_keep_nine_unaffected_goals(tmp_path) -> None:
    store = _store(tmp_path)
    service = RouteClarificationService(
        store, token_factory=lambda: TOKEN, state_id_factory=lambda: "pending-10"
    )
    parts = tuple((f"分析客户{i}销售额", "business.descriptive_analysis") for i in range(10))
    candidate, envelope, packet = _query_context(parts)
    entities = tuple("company-toray" if i % 2 == 0 else "company-other" for i in range(10))
    resolved = _resolved(candidate, entities)
    first = resolved.goal_resolutions[0].model_copy(
        update={"missing_requirements": ("time_scope",)}
    )
    resolved = ResolvedGoalsV1(
        candidate=candidate,
        goal_resolutions=(first, *resolved.goal_resolutions[1:]),
    )
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    authorization = AuthorizedScopeService(provider.registry, registry_provider=provider)
    opened = service.open_goals(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={f"g{i}": f"goal-{i}" for i in range(1, 11)},
        requirement_ids={f"g{i}": f"req-{i}" for i in range(1, 11)},
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        route_plan_id="plan-10",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="llm_candidate",
        ),
        grant_id="grant-10",
        now=NOW,
    )
    assert opened.pending is not None
    assert len(opened.goal_states) == 10
    envelope, packet = _followup(envelope, packet)
    resolved = ResolvedGoalsV1(
        candidate=candidate,
        goal_resolutions=(
            first.model_copy(update={"missing_requirements": ()}),
            *resolved.goal_resolutions[1:],
        ),
    )
    finished = service.advance_goals(
        pending_state_id=opened.pending.state.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-11",
        now=NOW + timedelta(seconds=1),
    )
    assert finished.pending is None
    assert finished.goal_states[1:] == opened.goal_states[1:]
    assert len(finished.grant.goal_grants) == 10
    assert provider.calls == 2


def test_unmapped_predecessor_fails_closed_before_authorization(tmp_path) -> None:
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽销售额", "business.descriptive_analysis"),
            ("调用未注册能力", "business.descriptive_analysis"),
            ("根据前项生成总结", "business.descriptive_analysis"),
        )
    )
    third = candidate.goal_candidates[2].model_copy(update={"depends_on_candidate_ids": ("g2",)})
    unmapped = UnmappedRequirementV1(
        candidate_id="g2",
        ordinal=2,
        requirement_span=candidate.goal_candidates[1].requirement_span,
        safe_reason_code="CAPABILITY_NOT_AVAILABLE",
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": (candidate.goal_candidates[0], third),
            "unmapped_requirements": (unmapped,),
        }
    )
    resolved = _resolved(candidate, ("company-toray", "company-other"))
    resolved = resolved.model_copy(
        update={
            "goal_resolutions": (
                resolved.goal_resolutions[0].model_copy(
                    update={"missing_requirements": ("time_scope",)}
                ),
                resolved.goal_resolutions[1],
            )
        }
    )
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    service = RouteClarificationService(_store(tmp_path))
    with pytest.raises(PendingRouteStateUnavailable, match="unmapped dependency"):
        service.open_goals(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids={"g1": "goal-1", "g3": "goal-3"},
            requirement_ids={"g1": "req-1", "g3": "req-3"},
            goal_registry=_GOAL_REGISTRY,
            authorization=AuthorizedScopeService(provider.registry, registry_provider=provider),
            route_plan_id="plan-1",
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="llm_candidate",
            ),
            grant_id="grant-1",
            now=NOW,
        )
    assert provider.calls == 0


def test_unmapped_requirement_cannot_disappear_on_resume(tmp_path) -> None:
    store = _store(tmp_path)
    service = RouteClarificationService(
        store, token_factory=lambda: TOKEN, state_id_factory=lambda: "pending-unmapped"
    )
    candidate, envelope, packet = _query_context(
        (
            ("分析东丽销售额", "business.descriptive_analysis"),
            ("分析其他公司销售额", "business.descriptive_analysis"),
            ("导出未注册清单", "knowledge.question_answer"),
        )
    )
    third = candidate.goal_candidates[2]
    unmapped = UnmappedRequirementV1(
        candidate_id=third.candidate_id,
        ordinal=third.ordinal,
        requirement_span=third.requirement_span,
        safe_reason_code="CAPABILITY_NOT_AVAILABLE",
    )
    candidate = candidate.model_copy(
        update={
            "goal_candidates": candidate.goal_candidates[:2],
            "unmapped_requirements": (unmapped,),
        }
    )
    resolved = _resolved(candidate, ("company-toray", "company-other"))
    first = resolved.goal_resolutions[0].model_copy(
        update={"missing_requirements": ("time_scope",)}
    )
    resolved = ResolvedGoalsV1(
        candidate=candidate,
        goal_resolutions=(first, resolved.goal_resolutions[1]),
    )
    provider = _CountingProvider(_registry_with_two_authorized_entities())
    authorization = AuthorizedScopeService(provider.registry, registry_provider=provider)
    opened = service.open_goals(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal-1", "g2": "goal-2"},
        requirement_ids={"g1": "req-1", "g2": "req-2"},
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        route_plan_id="plan-1",
        scope_intent=ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="llm_candidate",
        ),
        grant_id="grant-1",
        now=NOW,
    )
    assert len(opened.pending.state.unmapped_requirements) == 1
    envelope, packet = _followup(envelope, packet)
    omitted = ResolvedGoalsV1(
        candidate=candidate.model_copy(update={"unmapped_requirements": ()}),
        goal_resolutions=resolved.goal_resolutions,
    )
    with pytest.raises(PendingRouteStateUnavailable, match="unmapped requirements changed"):
        service.advance_goals(
            pending_state_id=opened.pending.state.pending_state_id,
            resume_token=opened.pending.resume_token,
            envelope=envelope,
            packet=packet,
            resolved=omitted,
            affected_goal_ids=frozenset({"goal-1"}),
            goal_registry=_GOAL_REGISTRY,
            authorization=authorization,
            grant_id="grant-2",
            now=NOW + timedelta(seconds=1),
        )
    assert provider.calls == 1
