"""Reuse eligible immutable results; current lookups and full revisions run again."""

from collections.abc import Mapping
from datetime import datetime
from uuid import uuid4

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.agent_run.goal_continuation import (
    CompletedGoalRecordV1,
    CompletedGoalRecordV2,
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
    GoalContinuationRefV1,
    parse_goal_continuation_checkpoint,
    GoalExecutionBatchV2,
    continuation_authority_hash,
    goal_requires_current_execution,
    goal_semantics_hash_for_goal,
)
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.query_routing.pending_state import (
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
)


def goal_semantics_hash(context: GoalToolExecutionContext, goal_id: str) -> str:
    goal = next(g for g in context.route.goals if g.goal_id == goal_id)
    return goal_semantics_hash_for_goal(goal)


def capture_completed_goals(
    context: GoalToolExecutionContext,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
    *,
    pending: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
    now: datetime,
    previous: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2 | None = None,
    membership_receipts: Mapping[str, GoalMembershipReceiptV1] | None = None,
) -> GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2 | None:
    """Keep original completed records across rounds; never store a rewritten origin."""
    batch = type(batch).model_validate(batch.model_dump(mode="json"))
    if (
        batch.compilation_hash != context.compilation.content_hash
        or batch.request_id != context.request_id
        or batch.parent_grant_hash != context.grant.grant_hash
        or pending.current_request_id != context.request_id
        or pending.actor_id != context.grant.actor_id
        or pending.route_plan_id != context.route.route_plan_id
        or batch.disposition == "denied"
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_CAPTURE_MISMATCH")
    if previous is not None:
        previous = parse_goal_continuation_checkpoint(previous.model_dump(mode="json"))
        if (
            previous.original_request_id != pending.original_request_id
            or previous.route_plan_id != pending.route_plan_id
            or previous.actor_id != pending.actor_id
            or previous.conversation_session_id != pending.conversation_session_id
            or previous.authority_hash != continuation_authority_hash(context.grant)
            or previous.expires_at != pending.expires_at
        ):
            raise ExecutionScopeViolation("GOAL_CONTINUATION_CAPTURE_MISMATCH")
    records = (
        {
            r.scope.goal_id: r
            for r in previous.records
            if not goal_requires_current_execution(r.result.tool_name)
        }
        if previous
        else {}
    )
    reused = (
        {r.goal_id: r for r in batch.continuation_refs}
        if isinstance(batch, GoalExecutionBatchV2)
        else {}
    )
    if set(records) != set(reused) or any(
        ref.checkpoint_id != previous.checkpoint_id
        or ref.checkpoint_hash != previous.content_hash
        or ref.original_result_hash != records[goal_id].result.content_hash
        for goal_id, ref in reused.items()
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_ORIGIN_MISSING")
    membership_receipts = membership_receipts or {}
    expected_receipts = {
        result.node_id
        for result in batch.results
        if result.tool_name == "knowledge_search"
        and result.status == "ok"
        and result.goal_id not in reused
    }
    if not set(membership_receipts) <= expected_receipts:
        raise ExecutionScopeViolation("GOAL_CONTINUATION_UNEXPECTED_MEMBERSHIP_PROOF")
    version_two = bool(membership_receipts) or isinstance(previous, GoalContinuationCheckpointV2)
    if version_two and set(membership_receipts) != expected_receipts:
        raise ExecutionScopeViolation("GOAL_CONTINUATION_MEMBERSHIP_RECEIPT_INCOMPLETE")
    if version_two:
        converted = {}
        for goal_id, record in records.items():
            if isinstance(record, CompletedGoalRecordV2):
                converted[goal_id] = record
            elif record.result.tool_name == "knowledge_search" and record.result.status == "ok":
                raise ExecutionScopeViolation("GOAL_CONTINUATION_ORIGINAL_RECEIPT_MISSING")
            else:
                converted[goal_id] = CompletedGoalRecordV2(**record.model_dump())
        records = converted
    record_type = CompletedGoalRecordV2 if version_two else CompletedGoalRecordV1
    for result in batch.results:
        if (
            goal_requires_current_execution(result.tool_name)
            or result.goal_id in reused
            or result.status not in {"ok", "empty"}
        ):
            continue
        records[result.goal_id] = record_type(
            scope=context.scope_for(result.node_id),
            result=result,
            goal_semantics_hash=goal_semantics_hash(context, result.goal_id),
            **(
                {"membership_receipt": membership_receipts.get(result.node_id)}
                if version_two
                else {}
            ),
        )
    if not records:
        return None
    checkpoint_type = GoalContinuationCheckpointV2 if version_two else GoalContinuationCheckpointV1
    return checkpoint_type.build(
        checkpoint_id=f"checkpoint:{uuid4().hex}",
        original_request_id=pending.original_request_id,
        route_plan_id=pending.route_plan_id,
        actor_id=pending.actor_id,
        conversation_session_id=pending.conversation_session_id,
        authority_hash=continuation_authority_hash(context.grant),
        records=tuple(records.values()),
        created_at=now,
        expires_at=pending.expires_at,
    )


def restore_completed_goals(
    checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2,
    context: GoalToolExecutionContext,
    *,
    original_request_id: str,
    conversation_session_id: str,
    current_source_versions: Mapping[str, Mapping[str, str]],
    now: datetime,
) -> tuple[dict[str, GoalToolResultV1], tuple[GoalContinuationRefV1, ...]]:
    """Pure receipt construction after fresh routing authorization and source reads.

    Execution seeds its scheduler; Evidence reuses this predicate to verify receipts.

    `current_source_versions` comes from authorized source providers, not the checkpoint
    or the user. Exact scope equality is conservative: a changed filter cannot prove
    that every retained row is still allowed. Such results fail without a new tool call.
    """
    checkpoint = parse_goal_continuation_checkpoint(checkpoint.model_dump(mode="json"))
    if (
        checkpoint.actor_id != context.grant.actor_id
        or checkpoint.conversation_session_id != conversation_session_id
        or checkpoint.original_request_id != original_request_id
        or checkpoint.route_plan_id != context.route.route_plan_id
        or checkpoint.authority_hash != continuation_authority_hash(context.grant)
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_AUTHORITY_CHANGED")
    plan = context.compilation.plan
    if plan is None:
        raise ExecutionScopeViolation("GOAL_CONTINUATION_PLAN_MISSING")
    nodes = {context.scope_for(n.node_id).goal_id: n for n in plan.nodes}
    if any(r.scope.goal_id not in nodes for r in checkpoint.records):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_GOAL_MISSING")
    seeds: dict[str, GoalToolResultV1] = {}
    refs: list[GoalContinuationRefV1] = []
    for record in checkpoint.records:
        old = record.result
        node = nodes[old.goal_id]
        context.assert_node_authorized(node, at=now)
        scope = context.scope_for(node.node_id)
        # Older checkpoints may contain current-only tools; leave their nodes
        # unseeded so the original scheduler obtains new results and proofs.
        if goal_requires_current_execution(old.tool_name) or goal_requires_current_execution(
            node.tool_name
        ):
            continue
        if old.request_id == context.request_id:
            raise ExecutionScopeViolation("GOAL_CONTINUATION_REQUIRES_NEW_REQUEST")
        reusable = (
            checkpoint.created_at <= now < checkpoint.expires_at
            and record.scope.goal_grant == scope.goal_grant
            and record.scope.requirement_id == scope.requirement_id
            and record.scope.capability_id == scope.capability_id
            and record.scope.output_type == scope.output_type
            and old.tool_name == node.tool_name
            and old.release_id == scope.release_id
            and record.goal_semantics_hash == goal_semantics_hash(context, scope.goal_id)
            and bool(old.source_versions)
            and dict(current_source_versions.get(old.goal_id, {})) == old.source_versions
        )
        # This is a NEW receipt under the fresh Grant, not a rewritten old result.
        receipt = GoalToolResultV1.build(
            node_id=node.node_id,
            goal_id=scope.goal_id,
            requirement_id=scope.requirement_id,
            request_id=context.request_id,
            trace_id=context.grant.trace_id,
            actor_id=context.grant.actor_id,
            release_id=context.grant.release_id,
            parent_grant_hash=context.grant.grant_hash,
            node_scope_hash=scope.content_hash,
            capability_id=scope.capability_id,
            tool_name=node.tool_name,
            status=old.status if reusable else "failed",
            typed_payload=old.typed_payload if reusable else None,
            source_versions=old.source_versions if reusable else {},
            error_code=None if reusable else "GOAL_CONTINUATION_RESULT_UNAVAILABLE",
            limitation_codes=old.limitation_codes if reusable else (),
            started_at=now,
            completed_at=now,
            duration_ms=0,
        )
        seeds[node.node_id] = receipt
        refs.append(
            GoalContinuationRefV1(
                checkpoint_id=checkpoint.checkpoint_id,
                checkpoint_hash=checkpoint.content_hash,
                goal_id=scope.goal_id,
                original_request_id=old.request_id,
                original_result_hash=old.content_hash,
                original_grant_hash=old.parent_grant_hash,
                current_result_hash=receipt.content_hash,
                outcome="reused" if reusable else "unavailable",
            )
        )
    return seeds, tuple(refs)


def verify_continuation_receipts(
    batch: GoalExecutionBatchV2,
    checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2,
    context: GoalToolExecutionContext,
    *,
    original_request_id: str,
    conversation_session_id: str,
    current_source_versions: Mapping[str, Mapping[str, str]],
    now: datetime,
) -> None:
    """Pure proof check for downstream ingress; reuse restoration, without tool/store IO.

    Check the exact original receipt at its creation time, then recheck reuse at
    assessment time. A valid old receipt is not permission to release expired data.
    """
    if type(batch) is not GoalExecutionBatchV2:
        raise ExecutionScopeViolation("GOAL_CONTINUATION_BATCH_REQUIRED")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ExecutionScopeViolation("GOAL_CONTINUATION_RECEIPT_TIME_INVALID")
    batch = GoalExecutionBatchV2.model_validate(batch.model_dump(mode="json"))
    if (
        batch.compilation_hash != context.compilation.content_hash
        or batch.request_id != context.request_id
        or batch.trace_id != context.grant.trace_id
        or batch.actor_id != context.grant.actor_id
        or batch.release_id != context.grant.release_id
        or batch.parent_grant_hash != context.grant.grant_hash
        or batch.disposition == "denied"
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_RECEIPT_MISMATCH")
    by_goal = {r.goal_id: r for r in batch.results}
    receipts = [by_goal[ref.goal_id] for ref in batch.continuation_refs]
    created = {r.started_at for r in receipts}
    if len(created) != 1 or any(
        r.completed_at != r.started_at or r.completed_at > now for r in receipts
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_RECEIPT_TIME_INVALID")
    kwargs = dict(
        original_request_id=original_request_id,
        conversation_session_id=conversation_session_id,
        current_source_versions=current_source_versions,
    )
    original, refs = restore_completed_goals(
        checkpoint, context, now=receipts[0].started_at, **kwargs
    )
    if refs != batch.continuation_refs or any(
        by_goal[result.goal_id] != result for result in original.values()
    ):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_RECEIPT_MISMATCH")
    _, current_refs = restore_completed_goals(checkpoint, context, now=now, **kwargs)
    if any(old.outcome != current.outcome for old, current in zip(refs, current_refs, strict=True)):
        raise ExecutionScopeViolation("GOAL_CONTINUATION_PROOF_EXPIRED")
