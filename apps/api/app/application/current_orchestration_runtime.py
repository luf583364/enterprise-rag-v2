"""Current service-based implementation of the neutral orchestration protocol."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from weakref import WeakValueDictionary

import anyio

from app.application.agent_tools import ToolExecutionContext, ToolExecutionContextV2
from app.application.execution_result_validator import (
    ExecutionResultValidationError,
    ExecutionResultValidator,
)
from app.application.orchestration_runtime import ExecutionRunOptions, GoalExecutionOutcomeV1
from app.application.multi_goal_route_handoff import (
    MultiGoalRouteHandoffV1,
    MultiGoalRouteHandoffV2,
)
from app.application.multi_goal_execution_context import (
    GoalToolExecutionContext,
    RequestBoundGoalTool,
)
from app.application.multi_goal_execution_plan_compiler import MultiGoalExecutionPlanCompiler
from app.application.multi_goal_route_plan_validator import MultiGoalRoutePlanValidator
from app.application.goal_execution_resolver import GoalExecutionResolver
from app.application.goal_continuation_service import capture_completed_goals
from app.application.goal_document_admission_context import (
    GoalBusinessDateReader,
    GoalTopicReviewReader,
    build_goal_document_admission_context,
)
from app.application.execution_control_context import ExecutionScopeViolation
from app.domain.agent_run.goal_continuation import GoalContinuationStore, GoalExecutionBatchV2
from app.application.plan_executor import PlanExecutor, _require_node_contexts
from app.domain.agent_run.budget import BudgetExceededError, ExecutionCancellation
from app.domain.agent_run.execution_loop import ExecutionLoopBudgetPortV1
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1


@dataclass(frozen=True)
class _CachedBatch:
    batch: ExecutionResultBatch
    expires_at: datetime


@dataclass(frozen=True)
class _CachedBatchV2:
    batch: ExecutionResultBatchV2
    closure_hash: str
    expires_at: datetime


class CurrentOrchestrationRuntime:
    """Run the current DAG scheduler with bounded, request-scoped idempotent replay."""

    runtime_id = "current-service-runtime.v1"

    def __init__(
        self,
        executor: PlanExecutor,
        *,
        validator: ExecutionResultValidator | None = None,
        clock: Callable[[], datetime] | None = None,
        replay_ttl_seconds: int = 300,
        replay_max_entries: int = 128,
        goal_resolver: GoalExecutionResolver | None = None,
        goal_validator: MultiGoalRoutePlanValidator | None = None,
        goal_continuations: GoalContinuationStore | None = None,
        business_date_reader: GoalBusinessDateReader | None = None,
        topic_review_reader: GoalTopicReviewReader | None = None,
        knowledge_undated_content_v1: bool = False,
        record_range_lookup_v1: bool = False,
        knowledge_content_topic_match_v1: bool = False,
        subject_clarification_v1: bool = False,
    ) -> None:
        if replay_ttl_seconds <= 0 or replay_max_entries <= 0:
            raise ValueError("replay TTL and capacity must be positive")
        self._executor = executor
        self._validator = validator or ExecutionResultValidator()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._replay_ttl_seconds = replay_ttl_seconds
        self._replay_max_entries = replay_max_entries
        self._replay: dict[str, _CachedBatch] = {}
        self._replay_v2: dict[str, _CachedBatchV2] = {}
        # Active callers keep a strong reference. Inactive keys cannot turn the
        # idempotency guard into an unbounded second persistence store.
        self._locks: WeakValueDictionary[str, anyio.Lock] = WeakValueDictionary()
        self._locks_v2: WeakValueDictionary[str, anyio.Lock] = WeakValueDictionary()
        self._goal_compiler = (
            MultiGoalExecutionPlanCompiler(
                resolver=goal_resolver,
                validator=goal_validator,
                goal_tools=executor.published_goal_tools,
                feedback_enabled=executor.goal_feedback_enabled,
                result_binding_enabled=executor.goal_result_binding_enabled,
            )
            if goal_resolver is not None and goal_validator is not None
            else None
        )
        self._goal_continuations = goal_continuations
        self._business_date_reader = business_date_reader
        self._topic_review_reader = topic_review_reader
        self._knowledge_undated_content_v1 = knowledge_undated_content_v1
        self._record_range_lookup_v1 = record_range_lookup_v1
        self._knowledge_content_topic_match_v1 = knowledge_content_topic_match_v1
        self._subject_clarification_v1 = subject_clarification_v1
        self._goal_replay: dict[str, tuple[str, datetime, GoalExecutionOutcomeV1]] = {}

    async def execute_goal_handoff(
        self,
        handoff: MultiGoalRouteHandoffV1,
        *,
        max_calls: int,
        max_elapsed_ms: int,
        cancellation: ExecutionCancellation | None = None,
    ) -> GoalExecutionOutcomeV1:
        token = cancellation or ExecutionCancellation()
        try:
            with anyio.fail_after(max_elapsed_ms / 1000):
                return await self._execute_goal_handoff(
                    handoff,
                    max_calls=max_calls,
                    max_elapsed_ms=max_elapsed_ms,
                    cancellation=token,
                )
        except BaseException:
            self._goal_replay.pop(handoff.grant.request_id, None)
            token.cancel("GOAL_EXECUTION_ABORTED")
            raise

    async def _execute_goal_handoff(
        self,
        handoff: MultiGoalRouteHandoffV1,
        *,
        max_calls: int,
        max_elapsed_ms: int,
        cancellation: ExecutionCancellation,
    ) -> GoalExecutionOutcomeV1:
        """P4 proof -> compiler -> the same scheduler; no Evidence/Analysis shortcut."""
        self._executor.require_goal_execution_enabled()
        if self._goal_compiler is None:
            raise ExecutionScopeViolation("GOAL_COMPILER_UNAVAILABLE")
        # Validate before any source/checkpoint read, including idempotent retries.
        compilation = self._goal_compiler.compile(
            route=handoff.route,
            grant=handoff.grant,
            envelope=handoff.envelope,
            packet=handoff.packet,
            resolved=handoff.resolved,
            goal_ids=handoff.goal_ids,
            pending_state=handoff.pending_state,
            previous_pending_state=handoff.previous_pending_state,
            transition=handoff.transition,
            document_decision=handoff.document_decision,
            original_context=handoff.original_context,
            final_authorization=(
                handoff.final_authorization
                if isinstance(handoff, MultiGoalRouteHandoffV2)
                else None
            ),
            max_calls=max_calls,
            max_elapsed_ms=max_elapsed_ms,
        )
        now = _aware(self._clock())
        for key, (_, expiry, _) in tuple(self._goal_replay.items()):
            if now >= expiry:
                self._goal_replay.pop(key, None)
        request_id = handoff.grant.request_id
        closure_hash = canonical_sha256(
            {"compilation": compilation.content_hash, "checkpoint_ref": handoff.checkpoint_ref}
        )
        lock = self._locks.setdefault(f"goal:{request_id}", anyio.Lock())
        async with lock:
            cached = self._goal_replay.get(request_id)
            if cached is not None and cached[0] != closure_hash:
                raise ExecutionScopeViolation("GOAL_IDEMPOTENCY_CONFLICT")
            token = cancellation or ExecutionCancellation()
            if token.is_cancelled:
                raise ExecutionScopeViolation("GOAL_EXECUTION_CANCELLED")
            if compilation.plan is None:
                if handoff.checkpoint_ref is not None:
                    raise ExecutionScopeViolation("GOAL_CONTINUATION_PLAN_MISSING")
                return GoalExecutionOutcomeV1(compilation, None)
            context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
            chain = handoff.pending_state or handoff.previous_pending_state
            store = self._goal_continuations
            if chain is not None and store is None:
                raise ExecutionScopeViolation("GOAL_CONTINUATION_STORE_UNAVAILABLE")
            tools, versions, knowledge_scopes, admission_bindings = [], {}, [], []
            revision_bindings = []
            try:
                self._assert_goal_active(context, token)
                for tool in self._executor.published_goal_tools:
                    if isinstance(tool, RequestBoundGoalTool):
                        binding = await tool.bind_request(context, handoff)
                        tools.append(binding.tool)
                        if set(versions) & set(binding.source_versions):
                            raise ExecutionScopeViolation("GOAL_SOURCE_VERSION_DUPLICATE")
                        versions.update(binding.source_versions)
                        knowledge_scopes.extend(binding.knowledge_scopes)
                        if binding.membership_receipt_for is not None:
                            admission_bindings.append(binding)
                        if binding.revision_receipt_for is not None:
                            revision_bindings.append(binding)
                    else:
                        tools.append(tool)
                self._assert_goal_active(context, token)
                # Re-read source identity on a retry before releasing cached payloads.
                if cached is not None:
                    if any(
                        result.source_versions != versions.get(result.goal_id, {})
                        for result in cached[2].batch.results
                        if result.status in {"ok", "empty"}
                    ):
                        raise ExecutionScopeViolation("GOAL_REPLAY_SOURCE_CHANGED")
                    return replace(cached[2], knowledge_scopes=tuple(knowledge_scopes))
                checkpoint = None
                if handoff.checkpoint_ref is not None:
                    if chain is None:
                        raise ExecutionScopeViolation("GOAL_CONTINUATION_CHAIN_MISSING")
                    checkpoint = await anyio.to_thread.run_sync(
                        lambda: store.read_for_execution(
                            handoff.checkpoint_ref,
                            grant=handoff.grant,
                            original_request_id=chain.original_request_id,
                            route_plan_id=chain.route_plan_id,
                            conversation_session_id=chain.conversation_session_id,
                            now=_aware(self._clock()),
                        )
                    )
                batch = await self._executor.execute_goals(
                    context,
                    cancellation=token,
                    continuation=checkpoint,
                    bound_tools=tuple(tools),
                    current_source_versions=versions,
                    original_request_id=chain.original_request_id if chain else "",
                    conversation_session_id=chain.conversation_session_id if chain else "",
                )
                self._assert_goal_active(context, token)
                admission_context = None
                receipts = {}
                revision_receipts = []
                current_fulltext = tuple(
                    item
                    for item in batch.results
                    if item.capability_id == "knowledge_document_full_text"
                    and item.status == "ok"
                    and item.request_id == request_id
                )
                if current_fulltext:
                    if len(revision_bindings) != 1:
                        raise ExecutionScopeViolation(
                            "KNOWLEDGE_FULLTEXT_RECEIPT_PRODUCER_AMBIGUOUS"
                        )
                    revision_receipts = [
                        revision_bindings[0].revision_receipt_for(item) for item in current_fulltext
                    ]
                knowledge_goals = {
                    item.goal_id
                    for item in batch.results
                    if item.capability_id == "knowledge_search"
                }
                formal_requirements = {
                    goal.goal_id
                    for goal in handoff.route.goals
                    if any(
                        req.evidence_kind == "governed_document"
                        for req in goal.evidence_requirements
                    )
                }
                if knowledge_goals and admission_bindings:
                    if len(admission_bindings) != 1:
                        raise ExecutionScopeViolation("GOAL_ADMISSION_PRODUCER_AMBIGUOUS")
                    binding = admission_bindings[0]
                    continued_goals = (
                        {ref.goal_id for ref in batch.continuation_refs}
                        if isinstance(batch, GoalExecutionBatchV2)
                        else set()
                    )
                    receipts = {
                        item.node_id: binding.membership_receipt_for(item)
                        for item in batch.results
                        if item.capability_id == "knowledge_search"
                        and item.status == "ok"
                        and item.goal_id not in continued_goals
                    }
                if (
                    type(batch) in {GoalExecutionBatchV1, GoalExecutionBatchV2}
                    and knowledge_goals
                    and knowledge_goals <= formal_requirements
                    and admission_bindings
                ):
                    admission_context = build_goal_document_admission_context(
                        handoff=handoff,
                        compilation=compilation,
                        batch=batch,
                        scopes=tuple(knowledge_scopes),
                        receipts=receipts,
                        assessed_at=_aware(self._clock()),
                        classification=binding.document_classification or "",
                        connector_id=binding.document_connector_id or "",
                        connector_version=binding.document_connector_version or "",
                        business_date_reader=self._business_date_reader,
                        topic_review_reader=self._topic_review_reader,
                        knowledge_undated_content_v1=self._knowledge_undated_content_v1,
                        record_range_lookup_v1=self._record_range_lookup_v1,
                        knowledge_content_topic_match_v1=self._knowledge_content_topic_match_v1,
                        subject_clarification_v1=self._subject_clarification_v1,
                        **(
                            {"original_checkpoint": checkpoint}
                            if isinstance(batch, GoalExecutionBatchV2)
                            else {}
                        ),
                    )
                reference = None
                if handoff.pending_state is not None and not token.is_cancelled:
                    saved = capture_completed_goals(
                        context,
                        batch,
                        pending=handoff.pending_state,
                        previous=checkpoint,
                        now=_aware(self._clock()),
                        membership_receipts=receipts,
                    )
                    if saved is not None:
                        reference = await anyio.to_thread.run_sync(
                            lambda: store.save(
                                saved,
                                pending=handoff.pending_state,
                                now=_aware(self._clock()),
                            )
                        )
                self._assert_goal_active(context, token)
                from app.domain.agent_run.subject_name_proposals import propose_subject_names

                result = GoalExecutionOutcomeV1(
                    compilation,
                    batch,
                    reference,
                    tuple(knowledge_scopes),
                    checkpoint,
                    admission_context,
                    tuple(revision_receipts),
                    propose_subject_names(batch) if self._subject_clarification_v1 else (),
                )
                if len(self._goal_replay) >= self._replay_max_entries:
                    self._goal_replay.pop(
                        min(self._goal_replay, key=lambda key: self._goal_replay[key][1])
                    )
                self._goal_replay[request_id] = (
                    closure_hash,
                    min(
                        handoff.grant.expires_at, now + timedelta(seconds=self._replay_ttl_seconds)
                    ),
                    result,
                )
                return result
            except BaseException:
                token.cancel("GOAL_EXECUTION_ABORTED")
                raise
            finally:
                if chain is not None and (handoff.pending_state is None or token.is_cancelled):
                    with anyio.CancelScope(shield=True):
                        await anyio.to_thread.run_sync(
                            lambda: store.delete_chain(chain, now=_aware(self._clock()))
                        )

    def _assert_goal_active(
        self, context: GoalToolExecutionContext, token: ExecutionCancellation
    ) -> None:
        if token.is_cancelled:
            raise ExecutionScopeViolation("GOAL_EXECUTION_CANCELLED")
        now = _aware(self._clock())
        for node in context.compilation.plan.nodes:
            context.assert_node_authorized(node, at=now)

    async def execute(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContext,
        options: ExecutionRunOptions,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatch:
        if options.expected_plan_revision != plan.revision:
            raise ExecutionResultValidationError("STALE_PLAN_REVISION")
        lock = self._locks.setdefault(options.idempotency_key, anyio.Lock())
        async with lock:
            now = _aware(self._clock())
            self._purge(now)
            cached = self._replay.get(options.idempotency_key)
            if cached is not None:
                return self._validator.validate_replay(
                    cached.batch,
                    control=context.control,
                    options=options,
                )
            batch = await self._executor.execute(
                plan,
                context,
                idempotency_key=options.idempotency_key,
                execution_round=options.execution_round,
                superstep=options.superstep,
                cancellation=cancellation,
            )
            validated = self._validator.validate(
                batch,
                control=context.control,
                options=options,
            )
            self._store(validated, now=now)
            return validated

    async def execute_v2(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContextV2,
        options: ExecutionRunOptions,
        node_inputs: Mapping[str, ContractModel],
        runtime_lineage_ref: RuntimeLineageRefV1,
        *,
        cancellation: ExecutionCancellation | None = None,
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        node_contexts: Mapping[str, ToolExecutionContextV2] | None = None,
    ) -> ExecutionResultBatchV2:
        """Run native V2 tools with a schema/hash-isolated replay namespace."""

        if not isinstance(context, ToolExecutionContextV2):
            raise TypeError("execute_v2 requires ToolExecutionContextV2")
        if options.expected_plan_revision != plan.revision:
            raise ExecutionResultValidationError("STALE_PLAN_REVISION")
        contexts = _require_node_contexts(
            plan, node_contexts, context=context, node_inputs=node_inputs,
            runtime_lineage_ref=runtime_lineage_ref, at=_aware(self._clock()),
        )
        closure_hash = _v2_closure_hash(
            plan,
            context,
            options,
            node_inputs,
            runtime_lineage_ref,
            node_contexts=contexts,
        )
        replay_key = options.idempotency_key
        lock = self._locks_v2.setdefault(replay_key, anyio.Lock())
        async with lock:
            now = _aware(self._clock())
            self._purge(now)
            cached = self._replay_v2.get(replay_key)
            if cached is not None:
                if cached.closure_hash != closure_hash:
                    raise ExecutionResultValidationError("IDEMPOTENCY_CONFLICT")
                _require_node_contexts(
                    plan, contexts, context=context, node_inputs=node_inputs,
                    runtime_lineage_ref=runtime_lineage_ref, at=now,
                )
                if loop_budget is not None:
                    for node in plan.nodes:
                        context.assert_node_authorized(node, at=now)
                    if loop_budget.remaining_elapsed_ms() <= 0:
                        raise BudgetExceededError(
                            loop_budget.snapshot().execution.reason_code
                            or "ELAPSED_BUDGET_EXHAUSTED",
                        )
                return _validate_v2_batch(
                    cached.batch,
                    context=context,
                    options=options,
                    runtime_lineage_ref=runtime_lineage_ref,
                )
            batch = await self._executor.execute_v2(
                plan,
                context,
                node_inputs,
                runtime_lineage_ref,
                idempotency_key=options.idempotency_key,
                execution_round=options.execution_round,
                superstep=options.superstep,
                cancellation=cancellation,
                **({"loop_budget": loop_budget} if loop_budget is not None else {}),
                **({"node_contexts": contexts} if contexts is not None else {}),
            )
            validated = _validate_v2_batch(
                batch,
                context=context,
                options=options,
                runtime_lineage_ref=runtime_lineage_ref,
            )
            self._store_v2(
                replay_key,
                closure_hash,
                validated,
                now=now,
            )
            return validated

    def release(self, agent_run_id: str) -> None:
        self._goal_replay.pop(agent_run_id, None)
        keys = [
            key
            for key, cached in self._replay.items()
            if cached.batch.request_ref.agent_run_id == agent_run_id
        ]
        for key in keys:
            self._replay.pop(key, None)
            self._locks.pop(key, None)
        v2_keys = [
            key
            for key, cached in self._replay_v2.items()
            if cached.batch.request_ref.agent_run_id == agent_run_id
        ]
        for key in v2_keys:
            self._replay_v2.pop(key, None)
            self._locks_v2.pop(key, None)

    def _store(self, batch: ExecutionResultBatch, *, now: datetime) -> None:
        if len(self._replay) >= self._replay_max_entries:
            oldest_key = min(
                self._replay,
                key=lambda key: self._replay[key].expires_at,
            )
            self._replay.pop(oldest_key, None)
        expires_at = min(
            now + timedelta(seconds=self._replay_ttl_seconds),
            batch.scope_grant_ref.expires_at,
        )
        self._replay[batch.idempotency_key] = _CachedBatch(
            batch=batch,
            expires_at=expires_at,
        )

    def _store_v2(
        self,
        replay_key: str,
        closure_hash: str,
        batch: ExecutionResultBatchV2,
        *,
        now: datetime,
    ) -> None:
        if len(self._replay_v2) >= self._replay_max_entries:
            oldest_key = min(
                self._replay_v2,
                key=lambda key: self._replay_v2[key].expires_at,
            )
            self._replay_v2.pop(oldest_key, None)
        expires_at = min(
            now + timedelta(seconds=self._replay_ttl_seconds),
            batch.scope_grant_ref.expires_at,
        )
        self._replay_v2[replay_key] = _CachedBatchV2(
            batch=batch,
            closure_hash=closure_hash,
            expires_at=expires_at,
        )

    def _purge(self, now: datetime) -> None:
        expired = [key for key, value in self._replay.items() if value.expires_at <= now]
        for key in expired:
            self._replay.pop(key, None)
        expired_v2 = [key for key, value in self._replay_v2.items() if value.expires_at <= now]
        for key in expired_v2:
            self._replay_v2.pop(key, None)


def _v2_closure_hash(
    plan: ExecutionPlan,
    context: ToolExecutionContextV2,
    options: ExecutionRunOptions,
    node_inputs: Mapping[str, ContractModel],
    runtime_lineage_ref: RuntimeLineageRefV1,
    *,
    node_contexts: Mapping[str, ToolExecutionContextV2] | None = None,
) -> str:
    input_closure = {}
    for node_id, value in sorted(node_inputs.items()):
        if not isinstance(value, ContractModel):
            raise ValueError(f"node input {node_id!r} must be a frozen ContractModel")
        input_closure[node_id] = {
            "contract_type": f"{type(value).__module__}.{type(value).__qualname__}",
            "schema_hash": canonical_sha256(type(value).model_json_schema()),
            "value_hash": canonical_sha256(value),
        }
    return canonical_sha256(
        {
            "schema_version": EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
            "request_ref": context.control.binding.request_ref.model_dump(mode="json"),
            "plan_ref": context.control.binding.plan_ref.model_dump(mode="json"),
            "scope_grant_ref": context.control.binding.scope_grant_ref.model_dump(mode="json"),
            "runtime_lineage_ref": runtime_lineage_ref.model_dump(mode="json"),
            "execution_round": options.execution_round,
            "superstep": options.superstep,
            "plan_hash": canonical_sha256(plan),
            "context_hash": canonical_sha256(context),
            "node_inputs": input_closure,
            **({"node_contexts": {
                node_id: canonical_sha256(value) for node_id, value in sorted(node_contexts.items())
            }} if node_contexts is not None else {}),
        }
    )


def _validate_v2_batch(
    batch: ExecutionResultBatchV2,
    *,
    context: ToolExecutionContextV2,
    options: ExecutionRunOptions,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> ExecutionResultBatchV2:
    try:
        accepted = ExecutionResultBatchV2.model_validate(batch.model_dump())
    except Exception as exc:
        raise ExecutionResultValidationError("INVALID_V2_RESULT_BATCH") from exc
    exact = (
        accepted.idempotency_key == options.idempotency_key
        and accepted.request_ref == context.control.binding.request_ref
        and accepted.plan_ref == context.control.binding.plan_ref
        and accepted.scope_grant_ref == context.control.binding.scope_grant_ref
        and accepted.runtime_lineage_ref == runtime_lineage_ref
        and accepted.execution_round == options.execution_round
        and accepted.superstep == options.superstep
    )
    if not exact:
        raise ExecutionResultValidationError("INVALID_V2_RESULT_BATCH")
    return accepted


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("orchestration clock must return a timezone-aware datetime")
    return value
