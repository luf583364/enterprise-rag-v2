"""Focused continuation checks: no repeated calls, exact identity, encrypted retention."""

import base64
import secrets
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.conversation.goal_continuation_service import (
    capture_completed_goals,
    goal_semantics_hash,
    verify_continuation_receipts,
)
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.execution.plan_executor import PlanExecutor
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.execution.multi_goal_execution_context import GoalToolBinding
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV1,
    GoalContinuationCheckpointV1,
    GoalExecutionBatchV2,
    continuation_authority_hash,
)
from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_goal_continuation_store import (
    GoalContinuationUnavailable,
    SqliteGoalContinuationStore,
)
from app.infrastructure.persistence.sqlite_pending_route_store import SqlitePendingRouteStore
from app.infrastructure.persistence.tables import (
    GoalContinuationAuditRow,
    GoalContinuationCheckpointRow,
)
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.tests.test_multi_goal_clarification import (
    NOW as CLARIFICATION_NOW,
    _followup,
    _service_and_inputs,
    _state,
)
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service
from app.tests.test_multi_goal_route_plan_v3 import _GOAL_REGISTRY
from app.tests.test_multi_goal_result_binding import (
    NOW,
    _FakeAnalyticsTool,
    _compiler,
    _independent_context,
    _ten_goal_context,
)


async def _checkpoint(context, tool, *, count=1):
    batch = await PlanExecutor(
        tools=(), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context)
    records = []
    for result in batch.results[:count]:
        old_scope = GoalNodeScopeBindingV1.build(
            **{
                **context.scope_for(result.node_id).model_dump(exclude={"content_hash"}),
                "goal_grant": context.scope_for(result.node_id).goal_grant,
                "request_id": "previous-request",
                "parent_grant_hash": "a" * 64,
            }
        )
        old_result = GoalToolResultV1.build(
            **{
                **result.model_dump(exclude={"content_hash"}),
                "request_id": "previous-request",
                "parent_grant_hash": "a" * 64,
                "node_scope_hash": old_scope.content_hash,
            }
        )
        records.append(
            CompletedGoalRecordV1(
                scope=old_scope,
                result=old_result,
                goal_semantics_hash=goal_semantics_hash(context, result.goal_id),
            )
        )
    tool.calls.clear()
    return GoalContinuationCheckpointV1.build(
        checkpoint_id=f"checkpoint:{secrets.token_hex(16)}",
        original_request_id="previous-request",
        route_plan_id=context.route.route_plan_id,
        actor_id=context.grant.actor_id,
        conversation_session_id="session-1",
        authority_hash=continuation_authority_hash(context.grant),
        records=tuple(records),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=1),
    )


async def _resume(context, tool, checkpoint, **overrides):
    kwargs = dict(
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions={
            r.scope.goal_id: r.result.source_versions for r in checkpoint.records
        },
    )
    kwargs.update(overrides)
    return await PlanExecutor(
        tools=(), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: NOW
    ).execute_goals(context, **kwargs)


@pytest.mark.anyio
async def test_completed_goal_not_called_again_and_original_identity_retained():
    context, tool = _independent_context()
    checkpoint = await _checkpoint(context, tool)
    original = checkpoint.model_dump_json()
    batch = await _resume(context, tool, checkpoint)
    assert batch.schema_version == "goal-execution-batch.v2"
    assert batch.used_calls == 1 and tool.calls == [("goal:2", ())]
    assert batch.continuation_refs[0].original_request_id == "previous-request"
    assert (
        batch.continuation_refs[0].original_result_hash == checkpoint.records[0].result.content_hash
    )
    assert batch.results[0].request_id == context.request_id
    assert checkpoint.model_dump_json() == original
    assert GoalExecutionBatchV2.model_validate_json(batch.model_dump_json()) == batch


@pytest.mark.anyio
@pytest.mark.parametrize("count", [8, 10])
async def test_many_goals_continuation_proof_verifies_without_additional_execution(count):
    context, tool = _ten_goal_context(count)
    checkpoint = await _checkpoint(context, tool, count=count - 1)
    batch = await _resume(context, tool, checkpoint)
    calls = list(tool.calls)
    verify_continuation_receipts(
        batch,
        checkpoint,
        context,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions={
            r.scope.goal_id: r.result.source_versions for r in checkpoint.records
        },
        now=NOW,
    )
    assert batch.used_calls == 1 and tool.calls == calls
    assert len(batch.continuation_refs) == count - 1


@pytest.mark.anyio
@pytest.mark.parametrize("stale", [False, True])
async def test_resumed_predecessor_supplies_typed_dependency_or_blocks_without_rerun(stale):
    context, tool = _ten_goal_context()
    checkpoint = await _checkpoint(context, tool, count=9)
    versions = {r.scope.goal_id: r.result.source_versions for r in checkpoint.records}
    if stale:
        versions["goal:9"] = {"fake": "new-release"}
    batch = await _resume(context, tool, checkpoint, current_source_versions=versions)
    assert batch.used_calls == (0 if stale else 1)
    assert batch.results[-1].status == ("blocked" if stale else "ok")
    assert [c[0] for c in tool.calls] == ([] if stale else ["goal:10"])
    if not stale:
        assert tool.calls[0][1] == ("goal_result:goal:9",)


@pytest.mark.anyio
async def test_wrong_session_fails_before_any_tool_call():
    context, tool = _independent_context()
    checkpoint = await _checkpoint(context, tool)
    with pytest.raises(ExecutionScopeViolation, match="AUTHORITY_CHANGED"):
        await _resume(context, tool, checkpoint, conversation_session_id="other-session")
    assert not tool.calls


@pytest.mark.anyio
async def test_expired_checkpoint_never_reruns_and_cancel_never_returns_saved_payload():
    context, tool = _independent_context()
    original = await _checkpoint(context, tool)
    checkpoint = GoalContinuationCheckpointV1.build(
        **{
            **original.model_dump(exclude={"content_hash"}),
            "records": original.records,
            "expires_at": NOW + timedelta(microseconds=1),
        }
    )
    batch = await PlanExecutor(
        tools=(),
        goal_tools=(tool,),
        goal_execution_enabled=True,
        clock=lambda: NOW + timedelta(seconds=1),
    ).execute_goals(
        context,
        continuation=checkpoint,
        original_request_id="previous-request",
        conversation_session_id="session-1",
        current_source_versions={"goal:1": {"fake": "release-1"}},
    )
    assert batch.results[0].status == "failed" and tool.calls == [("goal:2", ())]
    tool.calls.clear()
    cancellation = ExecutionCancellation()
    cancellation.cancel("USER_CANCELLED")
    with pytest.raises(ValueError, match="GOAL_CONTINUATION_CANCELLED"):
        await _resume(context, tool, original, cancellation=cancellation)
    assert not tool.calls


class _Key:
    def __init__(self):
        self.value = base64.b64encode(secrets.token_bytes(32)).decode()

    def get(self, name):
        assert name == "ROUTE_CONTINUATION_ENCRYPTION_KEY"
        return self.value


@pytest.mark.anyio
async def test_formal_runtime_keeps_checkpoint_until_final_execution_then_cleans(tmp_path):
    service, pending_store, _, authorization, envelope, packet, resolved, opened = (
        _service_and_inputs(tmp_path)
    )
    store = SqliteGoalContinuationStore(pending_store._sessions, _Key(), enabled=True)
    ids = {"g1": "goal-1", "g2": "goal-2"}
    now = [CLARIFICATION_NOW]

    class PublishedAnalytics(_FakeAnalyticsTool):
        async def bind_request(self, context, handoff):
            return GoalToolBinding(
                self,
                {item.goal_id: {"fake": "release-1"} for item in context.compilation.node_scopes},
            )

    tool = PublishedAnalytics()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor((), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: now[0]),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_GOAL_REGISTRY), clock=lambda: now[0]
        ),
        goal_validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
        goal_continuations=store,
        clock=lambda: now[0],
    )
    routing = _route_service()
    previous = opened.pending.state
    route = routing.compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=opened.grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        pending=opened.pending,
    )
    first = await runtime.execute_goal_handoff(
        MultiGoalRouteHandoffV1(
            route,
            opened.grant,
            envelope,
            packet,
            resolved,
            ids,
            pending_state=previous,
        ),
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    reference = store.reference_for_pending(previous, now=now[0])
    assert reference == first.checkpoint_ref and reference is not None
    assert tool.calls == [("goal-2", ())]
    envelope, packet = _followup(envelope, packet)
    resolved = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(
            resolved.goal_resolutions[0].model_copy(
                update={
                    "missing_requirements": (),
                    "resolved_slot_refs": ("slot:time_scope:2020",),
                }
            ),
            resolved.goal_resolutions[1],
        ),
    )
    now[0] += timedelta(seconds=1)
    transition = service.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-resume",
        now=now[0],
        defer_execution_cleanup=True,
    )
    with pending_store._sessions() as session:
        assert session.get(GoalContinuationCheckpointRow, reference) is not None
    route = routing.compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=transition.grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        previous_pending_state=previous,
        transition=transition,
    )
    second = await runtime.execute_goal_handoff(
        MultiGoalRouteHandoffV1(
            route,
            transition.grant,
            envelope,
            packet,
            resolved,
            ids,
            previous_pending_state=previous,
            transition=transition,
            checkpoint_ref=reference,
        ),
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    assert second.batch.used_calls == 1 and second.checkpoint_ref is None
    assert tool.calls == [("goal-2", ()), ("goal-1", ())]
    assert isinstance(second.batch, GoalExecutionBatchV2)
    assert second.continuation_checkpoint is not None
    assert second.continuation_checkpoint.checkpoint_id == reference
    assert (
        second.continuation_checkpoint.content_hash
        == second.batch.continuation_refs[0].checkpoint_hash
    )
    with pending_store._sessions() as session:
        assert session.get(GoalContinuationCheckpointRow, reference) is None
        assert "deleted" in [a.outcome for a in session.scalars(select(GoalContinuationAuditRow))]
    runtime.release(transition.grant.request_id)
    assert transition.grant.request_id not in runtime._goal_replay


@pytest.mark.anyio
async def test_clarification_reissues_grant_and_executes_only_newly_ready_goal(tmp_path):
    service, _, provider, authorization, envelope, packet, resolved, opened = _service_and_inputs(
        tmp_path
    )
    previous = opened.pending.state
    ids = {"g1": "goal-1", "g2": "goal-2"}
    tool = _FakeAnalyticsTool()
    route_service = _route_service()
    route = route_service.compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=opened.grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        pending=opened.pending,
    )
    compilation = _compiler(now=CLARIFICATION_NOW, tool=tool).compile(
        route=route,
        grant=opened.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        pending_state=previous,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, route, opened.grant)
    initial = await PlanExecutor(
        tools=(), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: CLARIFICATION_NOW
    ).execute_goals(context)
    assert tool.calls == [("goal-2", ())]
    checkpoint = capture_completed_goals(context, initial, pending=previous, now=CLARIFICATION_NOW)
    envelope, packet = _followup(envelope, packet)
    resolved = ResolvedGoalsV1(
        candidate=resolved.candidate,
        goal_resolutions=(
            resolved.goal_resolutions[0].model_copy(
                update={
                    "missing_requirements": (),
                    "resolved_slot_refs": ("slot:time_scope:2020",),
                }
            ),
            resolved.goal_resolutions[1],
        ),
    )
    now = CLARIFICATION_NOW + timedelta(seconds=1)
    transitioned = service.advance_goals(
        pending_state_id=previous.pending_state_id,
        resume_token=opened.pending.resume_token,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        affected_goal_ids=frozenset({"goal-1"}),
        goal_registry=_GOAL_REGISTRY,
        authorization=authorization,
        grant_id="grant-new",
        now=now,
    )
    route = route_service.compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=transitioned.grant,
        goal_ids=ids,
        goal_registry=_GOAL_REGISTRY,
        pending=transitioned.pending,
        previous_pending_state=previous,
        transition=transitioned,
    )
    compilation = _compiler(now=now, tool=tool).compile(
        route=route,
        grant=transitioned.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=ids,
        previous_pending_state=previous,
        transition=transitioned,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, route, transitioned.grant)
    tool.calls.clear()
    resumed = await PlanExecutor(
        tools=(), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: now
    ).execute_goals(
        context,
        continuation=checkpoint,
        original_request_id=previous.original_request_id,
        conversation_session_id=previous.conversation_session_id,
        current_source_versions={"goal-2": {"fake": "release-1"}},
    )
    assert provider.calls >= 2
    assert context.grant.grant_hash != opened.grant.grant_hash
    assert tool.calls == [("goal-1", ())] and resumed.used_calls == 1
    assert all(r.status == "ok" for r in resumed.results)
    assert checkpoint.records[0].result.request_id == opened.grant.request_id


@pytest.mark.anyio
@pytest.mark.parametrize("cleanup", ["terminal", "expiry"])
async def test_encryption_audit_identity_tamper_and_cleanup(tmp_path, cleanup):
    context, tool = _independent_context()
    checkpoint = await _checkpoint(context, tool)
    engine = make_engine(f"sqlite:///{(tmp_path / 'continuation.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    pending_store = SqlitePendingRouteStore(sessions)
    pending = _state().model_copy(
        update={
            "original_request_id": checkpoint.original_request_id,
            "route_plan_id": checkpoint.route_plan_id,
            "actor_id": checkpoint.actor_id,
            "created_at": NOW,
            "expires_at": checkpoint.expires_at,
        }
    )
    pending_store.create(pending)
    key = _Key()
    store = SqliteGoalContinuationStore(sessions, key, enabled=True)
    store.save(checkpoint, pending=pending, now=NOW)
    with patch(
        "app.infrastructure.persistence.sqlite_goal_continuation_store.MAX_CONTINUATION_PLAINTEXT_BYTES",
        len(checkpoint.model_dump_json().encode("utf-8")) + 16,
    ):
        with pytest.raises(GoalContinuationUnavailable, match="SIZE_EXCEEDED"):
            store.save(checkpoint, pending=pending, now=NOW)
    kwargs = dict(
        grant=context.grant,
        original_request_id=checkpoint.original_request_id,
        route_plan_id=checkpoint.route_plan_id,
        conversation_session_id="session-1",
        now=NOW,
    )
    assert store.read_for_execution(checkpoint.checkpoint_id, **kwargs) == checkpoint
    with patch.object(Session, "commit", side_effect=RuntimeError("audit unavailable")):
        with pytest.raises(GoalContinuationUnavailable, match="AUDIT_FAILED"):
            store.read_for_execution(checkpoint.checkpoint_id, **kwargs)
    with sessions() as session:
        row = session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id)
        assert b"document_excerpts" not in row.ciphertext
        assert b"previous-request" not in row.ciphertext
        assert [a.outcome for a in session.scalars(select(GoalContinuationAuditRow))] == [
            "saved",
            "read",
        ]
    with pytest.raises(GoalContinuationUnavailable, match="UNAVAILABLE"):
        store.read_for_execution(
            checkpoint.checkpoint_id, **{**kwargs, "conversation_session_id": "other"}
        )
    with sessions() as session, session.begin():
        row = session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id)
        row.ciphertext = row.ciphertext[:-1] + bytes([row.ciphertext[-1] ^ 1])
    with pytest.raises(GoalContinuationUnavailable, match="UNAVAILABLE"):
        store.read_for_execution(checkpoint.checkpoint_id, **kwargs)
    with pytest.raises(GoalContinuationUnavailable, match="DISABLED"):
        SqliteGoalContinuationStore(sessions, key).read_for_execution(
            checkpoint.checkpoint_id, **kwargs
        )
    key.value = ""  # Physical cleanup does not require the decryption key.
    if cleanup == "terminal":
        pending_store.mark_terminal(
            pending, status="closed", expected_state_hash=pending.state_hash, closed_at=NOW
        )
    else:
        pending_store.purge_expired_original_contexts(now=checkpoint.expires_at)
    with sessions() as session:
        assert session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id) is None
        assert len(list(session.scalars(select(GoalContinuationAuditRow)))) == 4
    engine.dispose()
