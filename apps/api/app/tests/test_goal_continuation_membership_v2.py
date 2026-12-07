"""Original membership receipts survive the existing encrypted continuation store."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.conversation.goal_continuation_service import (
    capture_completed_goals,
    verify_continuation_receipts,
)
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV2,
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
    parse_goal_continuation_checkpoint,
)
from app.domain.agent_run.goal_execution_plan import (
    GoalExecutionPlanCompilationV1,
    GoalNodeScopeBindingV1,
)
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.evidence.goal_admission_context import (
    GoalMembershipReceiptV1 as OriginalReceiptImport,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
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
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_goal_continuation import _Key
from app.tests.test_multi_goal_clarification import _state
from app.tests import test_multi_goal_route_entry_v1 as route_fixture
from app.tests import test_multi_goal_runtime_handoff as runtime_fixture


async def _case(tmp_path, monkeypatch):
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, access, _ = runtime_fixture._handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    context = GoalToolExecutionContext(outcome.compilation, handoff.route, handoff.grant)
    receipts = {item.node_id: item.membership_receipt for item in outcome.admission_context.items}
    pending = SimpleNamespace(
        current_request_id=context.request_id,
        actor_id=context.grant.actor_id,
        route_plan_id=context.route.route_plan_id,
        original_request_id=context.request_id,
        conversation_session_id="session-1",
        expires_at=NOW + timedelta(minutes=1),
    )
    checkpoint = capture_completed_goals(
        context,
        outcome.batch,
        pending=pending,
        membership_receipts=receipts,
        now=NOW + timedelta(seconds=1),
    )
    return handoff, runtime, access, outcome, context, receipts, pending, checkpoint


def _current_context(context):
    # The adjacent Grant issuer is a fake here; retain every source/entity/policy
    # and rebuild all hashes under a fresh request and authorization lifetime.
    grant = type(context.grant).model_validate(
        context.grant.model_dump()
        | {
            "request_id": "current-request",
            "trace_id": "current-request",
            "grant_id": "grant:current",
            "issued_at": NOW + timedelta(seconds=2),
        }
    )
    route = type(context.route).model_validate(
        context.route.model_dump()
        | {
            "request_ref": context.route.request_ref.model_dump()
            | {"request_id": grant.request_id, "trace_id": grant.trace_id},
            "scope": context.route.scope.model_dump()
            | {"authorized_scope_grant_ref": grant.to_route_ref_v3()},
        }
    )
    old = context.compilation.resolution
    resolution = type(old).build(
        **old.model_dump(exclude={"content_hash", "bindings", "unmapped_requirements"})
        | {
            "bindings": old.bindings,
            "unmapped_requirements": old.unmapped_requirements,
            "request_id": grant.request_id,
            "trace_id": grant.trace_id,
            "grant_id": grant.grant_id,
            "grant_hash": grant.grant_hash,
            "route_plan_hash": canonical_sha256(route),
        }
    )
    scopes = tuple(
        GoalNodeScopeBindingV1.build(
            **scope.model_dump(exclude={"content_hash", "goal_grant"})
            | {
                "goal_grant": scope.goal_grant,
                "request_id": grant.request_id,
                "parent_grant_id": grant.grant_id,
                "parent_grant_hash": grant.grant_hash,
                "route_plan_hash": canonical_sha256(route),
                "resolution_hash": resolution.content_hash,
            }
        )
        for scope in context.compilation.node_scopes
    )
    compilation = GoalExecutionPlanCompilationV1.build(
        **context.compilation.model_dump(
            exclude={"content_hash", "resolution", "node_scopes", "plan", "decisions"}
        )
        | {
            "resolution": resolution,
            "node_scopes": scopes,
            "plan": context.compilation.plan,
            "decisions": context.compilation.decisions,
        }
    )
    return GoalToolExecutionContext(compilation, route, grant)


@pytest.mark.anyio
async def test_actual_producer_receipts_create_v2_and_reused_round_preserves_original_record(
    tmp_path, monkeypatch
):
    _, runtime, access, outcome, context, receipts, pending, checkpoint = await _case(
        tmp_path, monkeypatch
    )
    assert OriginalReceiptImport is GoalMembershipReceiptV1
    assert type(checkpoint) is GoalContinuationCheckpointV2
    assert all(type(record) is CompletedGoalRecordV2 for record in checkpoint.records)
    assert all(
        record.membership_receipt == receipts[record.result.node_id]
        for record in checkpoint.records
    )
    assert parse_goal_continuation_checkpoint(checkpoint.model_dump()) == checkpoint
    with pytest.raises(ValueError):
        GoalContinuationCheckpointV1.model_validate(checkpoint.model_dump())
    legacy = capture_completed_goals(
        context, outcome.batch, pending=pending, now=NOW + timedelta(seconds=1)
    )
    assert type(legacy) is GoalContinuationCheckpointV1
    assert (
        type(parse_goal_continuation_checkpoint(legacy.model_dump()))
        is GoalContinuationCheckpointV1
    )
    current = _current_context(context)
    runtime._executor._clock = lambda: NOW + timedelta(seconds=2)
    versions = {
        record.result.goal_id: record.result.source_versions for record in checkpoint.records
    }
    batch = await runtime._executor.execute_goals(
        current,
        continuation=checkpoint,
        original_request_id=context.request_id,
        conversation_session_id="session-1",
        current_source_versions=versions,
    )
    assert batch.used_calls == 0 and len(access.calls) == 2
    assert all(ref.outcome == "reused" for ref in batch.continuation_refs)
    verify_continuation_receipts(
        batch,
        checkpoint,
        current,
        original_request_id=context.request_id,
        conversation_session_id="session-1",
        current_source_versions=versions,
        now=NOW + timedelta(seconds=2),
    )
    continued_pending = SimpleNamespace(
        **vars(pending) | {"current_request_id": current.request_id}
    )
    saved = capture_completed_goals(
        current,
        batch,
        pending=continued_pending,
        previous=checkpoint,
        membership_receipts={},
        now=NOW + timedelta(seconds=2),
    )
    assert type(saved) is GoalContinuationCheckpointV2 and saved.records == checkpoint.records
    assert saved.records[0].result.request_id == context.request_id
    assert (
        saved.records[0].membership_receipt.verified_at
        == checkpoint.records[0].membership_receipt.verified_at
    )
    changed_versions = {goal: {"kb:changed": "new-release"} for goal in versions}
    stale = await runtime._executor.execute_goals(
        current,
        continuation=checkpoint,
        original_request_id=context.request_id,
        conversation_session_id="session-1",
        current_source_versions=changed_versions,
    )
    assert stale.used_calls == 0 and all(result.status == "failed" for result in stale.results)
    assert (
        checkpoint.records[0].membership_receipt == receipts[checkpoint.records[0].result.node_id]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "field,value",
    [
        ("node_id", "wrong-node"),
        ("result_hash", "f" * 64),
        ("lineages_hash", "f" * 64),
        ("verified_at", NOW + timedelta(minutes=1)),
    ],
)
async def test_v2_original_proof_rejects_mismatched_result_lineages_node_and_time(
    tmp_path, monkeypatch, field, value
):
    *_, checkpoint = await _case(tmp_path, monkeypatch)
    record = checkpoint.records[0]
    with pytest.raises(ValueError, match="ORIGINAL_MEMBERSHIP_PROOF_MISMATCH"):
        CompletedGoalRecordV2.model_validate(
            record.model_dump()
            | {"membership_receipt": record.membership_receipt.model_dump() | {field: value}}
        )
    with pytest.raises(ValueError, match="ORIGINAL_MEMBERSHIP_PROOF_MISMATCH"):
        CompletedGoalRecordV2.model_validate(record.model_dump() | {"membership_receipt": None})


@pytest.mark.anyio
async def test_v2_empty_knowledge_needs_no_receipt_and_capture_never_invents_missing_proof(
    tmp_path, monkeypatch
):
    _, _, _, outcome, context, receipts, pending, checkpoint = await _case(tmp_path, monkeypatch)
    record = checkpoint.records[0]
    empty = GoalToolResultV1.build(
        **record.result.model_dump(exclude={"content_hash", "schema_version"})
        | {"status": "empty", "typed_payload": None}
    )
    admitted = CompletedGoalRecordV2.model_validate(
        record.model_dump() | {"result": empty, "membership_receipt": None}
    )
    assert admitted.membership_receipt is None
    with pytest.raises(ExecutionScopeViolation, match="MEMBERSHIP_RECEIPT_INCOMPLETE"):
        capture_completed_goals(
            context,
            outcome.batch,
            pending=pending,
            now=NOW + timedelta(seconds=1),
            membership_receipts={next(iter(receipts)): next(iter(receipts.values()))},
        )
    with pytest.raises(ValueError, match="VERSION_UNSUPPORTED"):
        parse_goal_continuation_checkpoint(
            checkpoint.model_dump() | {"schema_version": "goal-continuation-checkpoint.v9"}
        )


@pytest.mark.anyio
async def test_encrypted_v2_store_keeps_v1_compatibility_audit_ttl_and_capacity(
    tmp_path, monkeypatch
):
    _, _, _, outcome, context, _, pending_fields, checkpoint = await _case(tmp_path, monkeypatch)
    engine = make_engine(f"sqlite:///{(tmp_path / 'membership-continuation.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    pending_store = SqlitePendingRouteStore(sessions)
    pending = _state().model_copy(
        update={
            "original_request_id": checkpoint.original_request_id,
            "current_request_id": context.request_id,
            "route_plan_id": checkpoint.route_plan_id,
            "actor_id": checkpoint.actor_id,
            "conversation_session_id": "session-1",
            "created_at": NOW,
            "expires_at": checkpoint.expires_at,
        }
    )
    pending_store.create(pending)
    store = SqliteGoalContinuationStore(sessions, _Key(), enabled=True)
    store.save(checkpoint, pending=pending, now=NOW + timedelta(seconds=1))
    kwargs = dict(
        grant=context.grant,
        original_request_id=checkpoint.original_request_id,
        route_plan_id=checkpoint.route_plan_id,
        conversation_session_id="session-1",
        now=NOW + timedelta(seconds=1),
    )
    loaded = store.read_for_execution(checkpoint.checkpoint_id, **kwargs)
    assert type(loaded) is GoalContinuationCheckpointV2 and loaded == checkpoint
    legacy = capture_completed_goals(
        context, outcome.batch, pending=pending_fields, now=NOW + timedelta(seconds=1)
    )
    store.save(legacy, pending=pending, now=NOW + timedelta(seconds=1))
    assert (
        type(store.read_for_execution(legacy.checkpoint_id, **kwargs))
        is GoalContinuationCheckpointV1
    )
    with patch(
        "app.infrastructure.persistence.sqlite_goal_continuation_store.MAX_CONTINUATION_PLAINTEXT_BYTES",
        1,
    ):
        with pytest.raises(GoalContinuationUnavailable, match="SIZE_EXCEEDED"):
            store.save(checkpoint, pending=pending, now=NOW + timedelta(seconds=1))
    with patch.object(Session, "commit", side_effect=RuntimeError("audit unavailable")):
        with pytest.raises(GoalContinuationUnavailable, match="AUDIT_FAILED"):
            store.read_for_execution(checkpoint.checkpoint_id, **kwargs)
    with sessions() as session:
        row = session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id)
        assert (
            b"goal-membership-receipt" not in row.ciphertext
            and b"governed excerpt" not in row.ciphertext
        )
        assert [entry.outcome for entry in session.scalars(select(GoalContinuationAuditRow))] == [
            "saved",
            "read",
            "saved",
            "read",
        ]
    with pytest.raises(GoalContinuationUnavailable, match="UNAVAILABLE"):
        store.read_for_execution(
            checkpoint.checkpoint_id, **kwargs | {"conversation_session_id": "other-session"}
        )
    with sessions() as session, session.begin():
        row = session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id)
        row.ciphertext = row.ciphertext[:-1] + bytes([row.ciphertext[-1] ^ 1])
    with pytest.raises(GoalContinuationUnavailable, match="UNAVAILABLE"):
        store.read_for_execution(checkpoint.checkpoint_id, **kwargs)
    store.purge_expired(now=checkpoint.expires_at)
    with sessions() as session:
        assert session.get(GoalContinuationCheckpointRow, checkpoint.checkpoint_id) is None
        assert session.get(GoalContinuationCheckpointRow, legacy.checkpoint_id) is None
    engine.dispose()
