"""Office adapter for the existing five-layer macro runtime and PlanExecutor.

The injected executor owns sandbox/process/model IO. Evidence and Analysis below
are pure functions over the sealed execution result and trusted source text.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import Field

from app.application.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.artifact_resolver import (
    ArtifactAccessContext,
    ModelArtifactCodec,
    RequestScopedArtifactResolver,
)
from app.application.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution_control_context import build_execution_control_context
from app.application.five_layer_runtime import FiveLayerRunOptions, is_owner_run_cancellation_reason
from app.application.office_skill_primary import (
    OfficeAccessRevalidator,
    OfficePrimaryResultV1,
    OfficeRunPacketV1,
    OfficeSkillError,
)
from app.application.orchestration_runtime import ExecutionRunOptions
from app.application.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.planning import AgentExecutionBudget
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import ArtifactRef, ExecutionResultBatch
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import (
    AgentRunNextActionV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
    SafeRunErrorV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.skill_runtime.office import (
    OFFICE_HEADINGS,
    OFFICE_MEDIA_TYPES,
    OFFICE_MAX_ELAPSED_MS,
    OFFICE_UNKNOWN_VALUES,
    OfficeCandidatePayloadV1,
    OfficeCandidateSourceRefV1,
    OfficeDeliveryV1,
    OfficeExecutionBindingV1,
    OfficeSkillInvocationV1,
    OfficeVerifiedArtifactV1,
    OfficePolicyDiffV1,
    OfficeSourceSupportV1,
)


class OfficeExecutionBudget(AgentExecutionBudget):
    max_calls: int = Field(default=1, ge=1, le=1)
    max_elapsed_ms: int = Field(default=OFFICE_MAX_ELAPSED_MS, ge=100, le=OFFICE_MAX_ELAPSED_MS)


class OfficeExecutor(Protocol):
    async def execute(
        self,
        invocation: OfficeSkillInvocationV1,
        *,
        binding: OfficeExecutionBindingV1,
        cancellation: ExecutionCancellation,
    ) -> OfficeCandidatePayloadV1:
        """Run in isolation; independently inspect stored file bytes before returning."""
        ...


class OfficeEvidenceV1(ContractModel):
    schema_version: Literal["office-evidence.v1"] = "office-evidence.v1"
    invocation_hash: str
    candidate: OfficeCandidatePayloadV1
    evidence_ids: tuple[str, ...]
    source_refs: tuple[OfficeCandidateSourceRefV1, ...]


class OfficeAnalysisV1(ContractModel):
    schema_version: Literal["office-analysis.v1"] = "office-analysis.v1"
    invocation_hash: str
    verified_artifacts: tuple[OfficeVerifiedArtifactV1, ...]
    evidence_ids: tuple[str, ...]
    verification: Literal["verified_extracts", "verified_text_diff"] = "verified_extracts"


def _text(value: str) -> str:
    # Layout whitespace is insignificant; punctuation, signs and digits are not.
    return re.sub(r"\s+", "", value)


def admit_office_candidate(
    invocation: OfficeSkillInvocationV1,
    candidate: OfficeCandidatePayloadV1,
) -> OfficeEvidenceV1:
    """Evidence owns exact source/version/locator admission, never executes a tool."""
    candidate = OfficeCandidatePayloadV1.model_validate(candidate.model_dump())
    expected_refs = tuple(
        OfficeCandidateSourceRefV1(
            **source.model_dump(
                include={
                    "source_id",
                    "source_kind",
                    "source_version",
                    "content_sha256",
                    "text_sha256",
                }
            )
        )
        for source in invocation.sources
    )
    if (
        candidate.invocation_hash != invocation.content_hash
        or candidate.pin != invocation.pin
        or candidate.publication_revision != invocation.publication_revision
        or candidate.source_refs != expected_refs
    ):
        raise OfficeSkillError("OFFICE_CANDIDATE_BINDING_MISMATCH")
    if any(artifact.format != invocation.output_format for artifact in candidate.artifacts):
        raise OfficeSkillError("OFFICE_OUTPUT_FORMAT_MISMATCH")
    sources = {source.source_id: source for source in invocation.sources}
    evidence_ids: list[str] = []
    for block in candidate.blocks:
        if block.kind == "fact" and not block.supports:
            raise OfficeSkillError("OFFICE_FACT_SOURCE_REQUIRED")
        supports = (
            block.policy_diff.before + block.policy_diff.after
            if block.policy_diff is not None
            else block.supports
        )
        for support in supports:
            source = sources.get(support.source_id)
            if source is None or support.source_text_sha256 != source.text_sha256:
                raise OfficeSkillError("OFFICE_SOURCE_VERSION_MISMATCH")
            lines = source.text.splitlines()
            prefix = f"{source.locator}#line="
            if not support.locator.startswith(prefix):
                raise OfficeSkillError("OFFICE_SOURCE_LOCATOR_INVALID")
            suffix = support.locator[len(prefix) :]
            if not suffix.isdecimal() or not 1 <= int(suffix) <= len(lines):
                raise OfficeSkillError("OFFICE_SOURCE_LOCATOR_INVALID")
            if _text(support.quote) != _text(lines[int(suffix) - 1]) or not _text(support.quote):
                raise OfficeSkillError("OFFICE_SOURCE_QUOTE_MISMATCH")
            evidence_ids.append(f"office-evidence-{canonical_sha256(support)[:32]}")
    if not evidence_ids:
        raise OfficeSkillError("OFFICE_SOURCE_EVIDENCE_EMPTY")
    return OfficeEvidenceV1(
        invocation_hash=invocation.content_hash,
        candidate=candidate,
        evidence_ids=tuple(sorted(set(evidence_ids))),
        source_refs=expected_refs,
    )


def expected_office_policy_diffs(
    invocation: OfficeSkillInvocationV1,
) -> tuple[OfficePolicyDiffV1, ...]:
    """Exact ordered line differences, with immutable source coordinates."""
    sources = {source.source_id: source for source in invocation.sources}
    before_id = invocation.parameters.get("before_source_id")
    after_id = invocation.parameters.get("after_source_id")
    if before_id is not None or after_id is not None:
        if before_id not in sources or after_id not in sources or before_id == after_id:
            raise OfficeSkillError("OFFICE_COMPARISON_SOURCE_SELECTION_INVALID")
        selected = (sources[before_id], sources[after_id])
    else:
        selected = (
            invocation.sources
            if len(invocation.sources) == 2
            else tuple(
                source for source in invocation.sources if source.source_kind == "owned_attachment"
            )
        )
        if len(selected) != 2:
            raise OfficeSkillError("OFFICE_COMPARISON_SOURCE_SELECTION_REQUIRED")

    def lines(source):
        return tuple(
            OfficeSourceSupportV1(
                source_id=source.source_id,
                source_text_sha256=source.text_sha256,
                locator=f"{source.locator}#line={number}",
                quote=line,
            )
            for number, line in enumerate(source.text.splitlines(), 1)
            if line.strip()
        )

    before, after = lines(selected[0]), lines(selected[1])
    matcher = SequenceMatcher(
        None,
        tuple(_text(item.quote) for item in before),
        tuple(_text(item.quote) for item in after),
        autojunk=False,
    )
    changes = tuple(
        OfficePolicyDiffV1(
            change_kind={"insert": "added", "delete": "deleted", "replace": "modified"}[tag],
            before=before[start:end],
            after=after[new_start:new_end],
        )
        for tag, start, end, new_start, new_end in matcher.get_opcodes()
        if tag != "equal"
    )
    return changes or (OfficePolicyDiffV1(change_kind="unchanged", before=before, after=after),)


def office_policy_diff_text(change: OfficePolicyDiffV1) -> str:
    """Single deterministic text projection used by verification and authoring."""
    before = "\n".join(item.quote for item in change.before)
    after = "\n".join(item.quote for item in change.after)
    if change.change_kind == "added":
        return f"新增：\n{after}"
    if change.change_kind == "deleted":
        return f"删除：\n{before}"
    if change.change_kind == "modified":
        return f"修改前：\n{before}\n修改后：\n{after}"
    return "未发现文本差异。"


def verify_office_evidence(
    invocation: OfficeSkillInvocationV1,
    evidence: OfficeEvidenceV1,
) -> OfficeAnalysisV1:
    """Conservative, executable verification over actual extracted file content.

    V1 supports faithful source extracts, not automatic truth claims about arbitrary
    paraphrases. Exact whole-line quotes preserve negation, dates and numeric context.
    """
    if evidence.invocation_hash != invocation.content_hash:
        raise OfficeSkillError("OFFICE_EVIDENCE_BINDING_MISMATCH")
    candidate = evidence.candidate
    changes = tuple(
        block.policy_diff for block in candidate.blocks if block.policy_diff is not None
    )
    if invocation.kind == "policy_comparison":
        if changes != expected_office_policy_diffs(invocation):
            raise OfficeSkillError("OFFICE_POLICY_DIFF_INCOMPLETE_OR_INCORRECT")
    elif changes:
        raise OfficeSkillError("OFFICE_POLICY_DIFF_NOT_REQUESTED")
    for block in candidate.blocks:
        if block.kind == "fact":
            if len(block.supports) != 1 or _text(block.text) != _text(block.supports[0].quote):
                raise OfficeSkillError("OFFICE_FACT_NOT_VERIFIABLE")
        elif block.kind == "policy_diff":
            if _text(block.text) != _text(office_policy_diff_text(block.policy_diff)):
                raise OfficeSkillError("OFFICE_POLICY_DIFF_TEXT_MISMATCH")
        elif block.kind == "heading":
            if block.supports or block.text not in OFFICE_HEADINGS:
                raise OfficeSkillError("OFFICE_UNVERIFIED_HEADING")
        elif block.supports or block.text not in OFFICE_UNKNOWN_VALUES:
            raise OfficeSkillError("OFFICE_UNVERIFIED_UNKNOWN_VALUE")
    # Do not trust the claims sidecar: every visible document character must be
    # covered, in order, by an admitted fact or explicitly nonfactual label.
    expected_text = _text("\n".join(block.text for block in candidate.blocks))
    verified = []
    for artifact in candidate.artifacts:
        if artifact.media_type != OFFICE_MEDIA_TYPES[artifact.format]:
            raise OfficeSkillError("OFFICE_ARTIFACT_MEDIA_TYPE_MISMATCH")
        if _text(artifact.extracted_text) != expected_text:
            raise OfficeSkillError("OFFICE_DOCUMENT_CONTENT_UNCOVERED")
        verified.append(
            OfficeVerifiedArtifactV1(
                **artifact.model_dump(
                    exclude={
                        "extracted_text",
                        "inspection_version",
                    }
                )
            )
        )
    return OfficeAnalysisV1(
        invocation_hash=invocation.content_hash,
        verified_artifacts=tuple(verified),
        evidence_ids=evidence.evidence_ids,
        verification="verified_text_diff"
        if invocation.kind == "policy_comparison"
        else "verified_extracts",
    )


class _OfficeTool:
    tool_name = "office_skill_execute"

    def __init__(self, executor, packet, cancellation, require_access, enabled, clock):
        self.executor, self.packet, self.cancellation = executor, packet, cancellation
        self.require_access, self.enabled, self.clock = require_access, enabled, clock

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        packet = self.packet
        if not self.enabled():
            raise OfficeSkillError("OFFICE_SKILL_DISABLED")
        context.control.assert_can_invoke(
            node,
            source_ids=node.source_ids,
            attachment_refs=node.attachment_refs,
            at=self.clock(),
        )
        if (
            context.control.plan != packet.plan
            or context.control.binding.scope_grant_ref != packet.grant.to_execution_ref()
            or node.inputs != {"invocation_hash": packet.invocation.content_hash}
        ):
            raise OfficeSkillError("OFFICE_EXECUTION_BINDING_MISMATCH")
        self.require_access(packet.invocation, packet.binding, packet.grant)
        candidate = await self.executor.execute(
            packet.invocation,
            binding=packet.binding,
            cancellation=self.cancellation,
        )
        self.require_access(packet.invocation, packet.binding, packet.grant)
        candidate = OfficeCandidatePayloadV1.model_validate(candidate.model_dump())
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=self.tool_name,
            status="ok",
            source_versions={
                source.source_id: source.source_version for source in packet.invocation.sources
            },
            permission_scope=context.role,
            typed_payload=candidate,
        )


def _access(state, stage):
    return ArtifactAccessContext(
        request_ref=state.request_ref,
        scope_grant_ref=state.scope_grant_ref,
        runtime_ref=state.runtime_ref,
        stage=stage,
    )


def _resolve(artifacts, state, stage, kind, model, ref):
    if ref is None:
        raise OfficeSkillError("OFFICE_REQUIRED_ARTIFACT_MISSING")
    return artifacts.resolve(
        ref, expected_kind=kind, expected_type=model, access=_access(state, stage)
    )


def _patch(state, stage, lifecycle, action, code, clock, **changes):
    return AgentRunStatePatchV2(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node=stage,
        idempotency_key=f"office:{state.agent_run_id}:{stage}:{state.revision}",
        lifecycle=lifecycle,
        next_action=AgentRunNextActionV2(action=action, reason_code=code),
        append_reason_codes=(code,),
        updated_at=clock(),
        **changes,
    )


class _OfficeStage:
    """A registered owning-layer node; CurrentFiveLayerRuntime owns all transitions."""

    def __init__(self, node_id, *, runtime, cancellation, require_access, enabled, clock):
        self.node_id, self.runtime, self.cancellation = node_id, runtime, cancellation
        self.require_access, self.enabled, self.clock = require_access, enabled, clock

    async def run(self, state, artifacts):
        if self.cancellation.is_cancelled:
            if not is_owner_run_cancellation_reason(self.cancellation.reason_code):
                code = (
                    "TOOL_TIMEOUT"
                    if self.cancellation.reason_code == "TOOL_TIMEOUT"
                    else "OFFICE_EXECUTION_ABORTED"
                )
                return _patch(
                    state,
                    self.node_id,
                    "failed",
                    "fail",
                    code,
                    self.clock,
                    append_safe_errors=(
                        SafeRunErrorV2(
                            error_id=f"office-error-{state.revision}",
                            code=code,
                            source_node=self.node_id,
                            retryable=False,
                        ),
                    ),
                )
            return _patch(
                state,
                self.node_id,
                "cancelled",
                "cancel",
                "OFFICE_CANCELLED",
                self.clock,
                control_state=state.control_state.model_copy(
                    update={
                        "cancellation_requested": True,
                        "cancellation_reason_code": "OWNER_CANCELLED",
                    }
                ),
            )
        starts = {
            "route_ready": ("executing", "execute_plan"),
            "execution_ready": ("evidence_processing", "process_evidence"),
            "evidence_ready": ("analyzing", "run_analysis"),
            "analysis_ready": ("delivery_planning", "plan_delivery"),
        }
        if state.lifecycle in starts:
            lifecycle, action = starts[state.lifecycle]
            return _patch(
                state,
                self.node_id,
                lifecycle,
                action,
                f"OFFICE_{self.node_id.upper()}_STARTED",
                self.clock,
            )
        try:
            if not self.enabled():
                raise OfficeSkillError("OFFICE_SKILL_DISABLED")
            packet = _resolve(
                artifacts,
                state,
                self.node_id,
                "office-context",
                OfficeRunPacketV1,
                state.context_packet_ref,
            )
            self.require_access(packet.invocation, packet.binding, packet.grant)
            if self.node_id == "execution":
                control = build_execution_control_context(packet.plan, validated_at=self.clock())
                batch = await self.runtime.execute(
                    packet.plan,
                    ToolExecutionContext(
                        control=control,
                        effective_query=packet.route_plan.query_resolution.effective_query,
                        session_id=packet.session_id,
                        attachment_refs=packet.grant.attachment_refs,
                    ),
                    ExecutionRunOptions(
                        idempotency_key=f"office:{state.agent_run_id}",
                        expected_plan_revision=packet.plan.revision,
                    ),
                    cancellation=self.cancellation,
                )
                if self.cancellation.is_cancelled:
                    return await self.run(state, artifacts)
                if (
                    batch.status != "completed"
                    or len(batch.results) != 1
                    or batch.results[0].status != "ok"
                ):
                    code = (
                        batch.results[0].error.code
                        if batch.results and batch.results[0].error
                        else "OFFICE_EXECUTION_FAILED"
                    )
                    raise OfficeSkillError(code)
                ref = artifacts.put("office-execution", batch, access=_access(state, self.node_id))
                return _patch(
                    state,
                    self.node_id,
                    "execution_ready",
                    "process_evidence",
                    "OFFICE_EXECUTION_READY",
                    self.clock,
                    append_execution_batch_refs=(ref,),
                    budget_state=ExecutionBudgetState(
                        max_calls=state.budget_state.max_calls,
                        used_calls=batch.budget_usage.used_calls,
                        max_elapsed_ms=state.budget_state.max_elapsed_ms,
                        elapsed_ms=batch.budget_usage.elapsed_ms,
                    ),
                )
            if self.node_id == "evidence":
                batch = _resolve(
                    artifacts,
                    state,
                    self.node_id,
                    "office-execution",
                    ExecutionResultBatch,
                    state.execution_batch_refs[-1],
                )
                if (
                    batch.request_ref != state.request_ref
                    or batch.scope_grant_ref != state.scope_grant_ref
                    or batch.plan_ref.execution_plan_hash != packet.binding.execution_plan_hash
                ):
                    raise OfficeSkillError("OFFICE_EXECUTION_BATCH_MISMATCH")
                candidate = batch.results[0].payload
                if not isinstance(candidate, OfficeCandidatePayloadV1):
                    raise OfficeSkillError("OFFICE_CANDIDATE_REQUIRED")
                evidence = admit_office_candidate(packet.invocation, candidate)
                ref = artifacts.put(
                    "office-evidence", evidence, access=_access(state, self.node_id)
                )
                return _patch(
                    state,
                    self.node_id,
                    "evidence_ready",
                    "run_analysis",
                    "OFFICE_EVIDENCE_READY",
                    self.clock,
                    evidence_bundle_ref=ref,
                    analysis_input_ref=ref,
                )
            if self.node_id == "analysis":
                evidence = _resolve(
                    artifacts,
                    state,
                    self.node_id,
                    "office-evidence",
                    OfficeEvidenceV1,
                    state.evidence_bundle_ref,
                )
                analysis = verify_office_evidence(packet.invocation, evidence)
                ref = artifacts.put(
                    "office-analysis", analysis, access=_access(state, self.node_id)
                )
                return _patch(
                    state,
                    self.node_id,
                    "analysis_ready",
                    "plan_delivery",
                    "OFFICE_ANALYSIS_VERIFIED",
                    self.clock,
                    analysis_output_ref=ref,
                )
            analysis = _resolve(
                artifacts,
                state,
                self.node_id,
                "office-analysis",
                OfficeAnalysisV1,
                state.analysis_output_ref,
            )
            if analysis.invocation_hash != packet.invocation.content_hash:
                raise OfficeSkillError("OFFICE_ANALYSIS_BINDING_MISMATCH")
            delivery = OfficeDeliveryV1(
                request_id=state.request_ref.request_id,
                run_id=state.agent_run_id,
                title=packet.invocation.title,
                pin=packet.invocation.pin,
                publication_revision=packet.invocation.publication_revision,
                artifacts=analysis.verified_artifacts,
                source_ids=tuple(source.source_id for source in packet.invocation.sources),
                verification=analysis.verification,
                limitation_codes=("OFFICE_TEXT_DIFF_ONLY",)
                if analysis.verification == "verified_text_diff"
                else ("OFFICE_EXTRACTIVE_VERIFICATION_ONLY",),
            )
            ref = artifacts.put("office-delivery", delivery, access=_access(state, self.node_id))
            return _patch(
                state,
                self.node_id,
                "delivery_ready",
                "persist_delivery",
                "OFFICE_DELIVERY_READY",
                self.clock,
                delivery_plan_ref=ref,
                answer_view_ref=ref,
            )
        except Exception as exc:
            code = exc.code if isinstance(exc, OfficeSkillError) else "OFFICE_STAGE_FAILED"
            return _patch(
                state,
                self.node_id,
                "refused",
                "refuse",
                code,
                self.clock,
                append_safe_errors=(
                    SafeRunErrorV2(
                        error_id=f"office-error-{state.revision}",
                        code=code,
                        source_node=self.node_id,
                        retryable=False,
                    ),
                ),
            )


def _codec(kind, model, producer, consumers, ref_builder=None):
    return ModelArtifactCodec(
        kind,
        model,
        ref_builder
        or (
            lambda value: ArtifactRef(
                artifact_id=f"{kind}-{canonical_sha256(value)[:32]}",
                revision=1,
                artifact_hash=canonical_sha256(value),
            )
        ),
        frozenset({producer}),
        frozenset(consumers),
    )


class OfficeSkillRuntime:
    def __init__(
        self,
        executor: OfficeExecutor,
        *,
        require_access: OfficeAccessRevalidator,
        enabled: Callable[[], bool],
        clock: Callable[[], datetime] | None = None,
    ):
        self.executor, self.require_access, self.enabled = executor, require_access, enabled
        self.clock = clock or (lambda: datetime.now(UTC))

    async def run(self, packet: OfficeRunPacketV1, *, cancellation: ExecutionCancellation):
        codecs = (
            _codec(
                "office-context",
                OfficeRunPacketV1,
                "query_routing",
                ("execution", "evidence", "analysis", "delivery"),
                lambda value: ArtifactRef(
                    artifact_id=value.request_ref.context_packet_id,
                    revision=value.request_ref.context_packet_revision,
                    artifact_hash=canonical_sha256(value),
                ),
            ),
            _codec("office-route", RoutePlan, "query_routing", ("execution",)),
            _codec("office-plan", ExecutionPlan, "execution", ("execution",)),
            _codec("office-execution", ExecutionResultBatch, "execution", ("evidence",)),
            _codec("office-evidence", OfficeEvidenceV1, "evidence", ("analysis",)),
            _codec("office-analysis", OfficeAnalysisV1, "analysis", ("delivery",)),
            _codec("office-delivery", OfficeDeliveryV1, "delivery", ("delivery",)),
        )
        artifacts = RequestScopedArtifactResolver(codecs, clock=self.clock)
        tool = _OfficeTool(
            self.executor, packet, cancellation, self.require_access, self.enabled, self.clock
        )
        orchestration = CurrentOrchestrationRuntime(
            PlanExecutor([tool], clock=self.clock, budget_type=OfficeExecutionBudget)
        )
        macro = CurrentFiveLayerRuntime(
            nodes=tuple(
                _OfficeStage(
                    stage,
                    runtime=orchestration,
                    cancellation=cancellation,
                    require_access=self.require_access,
                    enabled=self.enabled,
                    clock=self.clock,
                )
                for stage in ("execution", "evidence", "analysis", "delivery")
            ),
            artifacts=artifacts,
            clock=self.clock,
        )
        access = ArtifactAccessContext(
            request_ref=packet.request_ref,
            scope_grant_ref=packet.grant.to_execution_ref(),
            runtime_ref=packet.runtime_ref,
            stage="query_routing",
        )
        context_ref = artifacts.put("office-context", packet, access=access)
        route_ref = artifacts.put("office-route", packet.route_plan, access=access)
        plan_ref = artifacts.put(
            "office-plan", packet.plan, access=access.model_copy(update={"stage": "execution"})
        )
        now = self.clock()
        state = AgentRunStateV2(
            state_id=f"office-state-{packet.binding.run_id}",
            agent_run_id=packet.binding.run_id,
            revision=1,
            lifecycle="route_ready",
            request_ref=packet.request_ref,
            query_envelope_ref=packet.query_envelope_ref,
            context_packet_ref=context_ref,
            route_plan_ref=route_ref,
            execution_plan_ref=plan_ref,
            scope_grant_ref=packet.grant.to_execution_ref(),
            runtime_ref=packet.runtime_ref,
            budget_state=ExecutionBudgetState(
                max_calls=1, used_calls=0, max_elapsed_ms=packet.max_elapsed_ms, elapsed_ms=0
            ),
            next_action=AgentRunNextActionV2(
                action="execute_plan", reason_code="OFFICE_ROUTE_READY"
            ),
            reason_codes=("OFFICE_ROUTE_READY",),
            created_at=now,
            updated_at=now,
        )
        try:
            result = await macro.run(
                state,
                FiveLayerRunOptions(
                    thread_id=state.agent_run_id,
                    max_transitions=12,
                    stop_before_action="persist_delivery",
                ),
            )
            delivery = None
            if result.lifecycle == "delivery_ready":
                if cancellation.is_cancelled:
                    raise OfficeSkillError("OFFICE_CANCELLED")
                self.require_access(packet.invocation, packet.binding, packet.grant)
                delivery = _resolve(
                    artifacts,
                    result,
                    "delivery",
                    "office-delivery",
                    OfficeDeliveryV1,
                    result.answer_view_ref,
                )
            return OfficePrimaryResultV1(state=result, delivery=delivery)
        finally:
            orchestration.release(state.agent_run_id)
            macro.release(state.agent_run_id, runtime_ref=state.runtime_ref)
