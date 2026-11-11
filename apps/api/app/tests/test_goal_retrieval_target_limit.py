"""Goal retrieval and its traces share the existing ten-target ceiling."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3, GoalScopeGrantV1
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1, KnowledgeSkillSourceV1
from app.tests.test_fixed_e0_primary_contract import NOW, _grant
from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval
from app.tests.test_knowledge_skill_selected_scope import _Membership, _SpanSink, _snapshot_ref


@pytest.mark.anyio
@pytest.mark.parametrize("count", [5, 10])
@pytest.mark.parametrize("strategy", ["global", "per_resource"])
async def test_goal_retrieval_keeps_exact_authorized_targets_with_full_trace(count, strategy):
    ids = tuple(f"kb-{i:02d}" for i in range(count))
    goal = GoalScopeGrantV1(
        goal_id="goal-1",
        goal_type="knowledge.question_answer",
        outcome="authorized",
        authorized_capability_ids=("knowledge_text_search",),
        authorized_source_ids=ids,
        knowledge_base_ids=ids,
    )
    base = _grant(
        requested_goal_types=(goal.goal_type,),
        authorized_goal_types=(goal.goal_type,),
        authorized_capability_ids=goal.authorized_capability_ids,
        authorized_source_ids=ids,
        knowledge_base_ids=ids,
    )
    grant = AuthorizedScopeGrantV3(
        **base.model_dump(exclude={"schema_version", "grant_version"}),
        query_envelope_hash="a" * 64,
        release_id="release-1",
        goal_registry_version="goals-1",
        goal_grants=(goal,),
    )
    node = GoalNodeScopeBindingV1.build(
        node_id="node-1",
        goal_id=goal.goal_id,
        requirement_id="requirement-1",
        capability_id="knowledge_text_search",
        output_type="document_excerpts.v1",
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_plan_hash="a" * 64,
        resolution_hash="b" * 64,
        parent_grant_id=grant.grant_id,
        parent_grant_hash=grant.grant_hash,
        goal_grant=goal,
        goal_grant_hash=canonical_sha256(goal),
        expires_at=grant.expires_at,
    )
    scope = GoalKnowledgeScopeV1(
        grant=grant,
        node_scope=node,
        auth_session_id="session-1",
        identity_version="identity-1",
        snapshot=AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id="snapshot-1",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_bases=tuple(_snapshot_ref(kb) for kb in ids),
            captured_at=NOW - timedelta(seconds=1),
            expires_at=grant.expires_at,
        ),
        sources=tuple(KnowledgeSkillSourceV1(source_id=kb, kb_id=kb) for kb in ids),
    )
    retrieval, sink = _MultiRetrieval(strategy=strategy), _SpanSink()
    tool = KnowledgeSearchTool(
        retrieval,
        membership_verifier=_Membership(),
        clock=lambda: NOW,
        observability_sink=sink,
    )
    pack = await tool.retrieve_scoped(
        scope=scope,
        query="governed knowledge question",
        period_start=None,
        period_end=None,
        trace_id=grant.trace_id,
        release_id=grant.release_id,
    )
    assert retrieval.prepare_calls == 1
    assert {kb for kb, _ in retrieval.calls} == set(ids)
    assert pack.searched_resource_ids == list(ids)
    assert all(check["scope_grant"] is grant for check in retrieval.checks)
    assert sorted(
        span.attributes["resource_ordinal"]
        for span in sink.spans
        if span.name == "retrieval.resource"
    ) == list(range(count))
    assert all(span.attributes["selected_kb_count"] == count for span in sink.spans)
    with pytest.raises(ValidationError, match="outside snapshot/grant"):
        GoalKnowledgeScopeV1.model_validate(
            {
                **scope.model_dump(),
                "sources": (
                    *scope.sources[:-1],
                    KnowledgeSkillSourceV1(source_id=ids[-1], kb_id="outside"),
                ),
            }
        )
