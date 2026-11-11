"""Read-only preparation nodes registered in the existing Office five-layer runtime."""

from datetime import timedelta

from pydantic import ValidationError

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.orchestration.office_skill_primary import OfficeRunPacketV1, OfficeSkillError
from app.application.orchestration.office_skill_runtime import (
    _OfficeStage,
    _access,
    _resolve,
    _patch,
)
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import SafeRunErrorV2
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
from app.domain.skill_runtime.workbook_preparation import (
    OfficeWorkbookStructurePayloadV1,
    OfficeWorkbookPreparationAnalysisV1,
    OfficeWorkbookProposalV1,
)


def resolve_workbook_goal(invocation, structures):
    """Exact binding only; natural-language hints never grant a source or field."""
    goal = invocation.goal
    missing, questions = [], list(goal.clarifications)
    by_id = {item.source_id: item for item in structures}

    def source_id(label):
        matches = [
            ref
            for ref, name in invocation.file_names.items()
            if label and label in {name, name.rsplit(".", 1)[0]} and ref in by_id
        ]
        return matches[0] if len(matches) == 1 else None

    if goal.operation is None:
        return (
            None,
            ("operation",),
            ("你希望把同类表上下接在一起，还是按编号补充资料，或找出差异？",),
        )
    if questions:
        return None, ("clarification",), tuple(questions)
    baseline = source_id(goal.baseline_name)
    if goal.operation != "concat" and baseline is None:
        missing.append("baseline")
        questions.append("请明确哪份文件作为基准；同名文件请在文件列表中区分。")
    keys, columns = [], []
    for key in goal.keys:
        ref = source_id(key.source_name)
        if (
            ref is None
            or ref == baseline
            or key.source_column not in by_id[ref].columns
            or baseline is None
            or key.baseline_column not in by_id[baseline].columns
        ):
            missing.append("key")
            continue
        keys.append(
            dict(
                source_id=ref, baseline_column=key.baseline_column, source_column=key.source_column
            )
        )
    for column in goal.columns:
        ref = source_id(column.source_name)
        if ref is None or column.source_column not in by_id[ref].columns:
            missing.append("columns")
            continue
        columns.append(
            dict(
                source_id=ref,
                source_column=column.source_column,
                output_column=column.output_column,
                baseline_column=column.baseline_column,
            )
        )
    if goal.operation != "concat" and not keys:
        missing.append("key")
        questions.append("请明确双方用于精确匹配的列名，例如订单号。")
    if goal.operation != "concat" and not columns:
        missing.append("columns")
        questions.append("请明确从哪份文件补充或比较哪些字段。")
    if goal.operation == "enrich" and goal.write_mode is None:
        missing.append("write_mode")
        questions.append("已有列应只填空白、覆盖指定字段，还是另加结果列？")
    if missing:
        return None, tuple(dict.fromkeys(missing)), tuple(dict.fromkeys(questions))
    try:
        plan = OfficeWorkbookPlanV1.model_validate(
            dict(
                operation=goal.operation,
                output_mode=goal.output_mode or "new_values",
                write_mode=goal.write_mode if goal.operation == "enrich" else "append",
                inputs=[
                    item.selection.model_copy(
                        update={
                            "role": "baseline"
                            if item.source_id == baseline and goal.operation != "concat"
                            else "source"
                        }
                    ).model_dump()
                    for item in structures
                ],
                keys=keys,
                columns=columns,
            )
        )
        if plan.write_mode in {"fill_empty", "overwrite"}:
            if any(column.output_column not in by_id[baseline].columns for column in plan.columns):
                return (
                    None,
                    ("columns",),
                    ("填空或覆盖需要基准表已有的目标列；请确认列名或选择新增结果列。",),
                )
        return plan, (), tuple(questions)
    except ValidationError:
        return (
            None,
            ("mapping",),
            ("当前字段关系不能形成无歧义计划，请核对每份来源的匹配键、输出列及对账字段。",),
        )


class PreparationTool:
    tool_name = "office.workbook.inspect_structure.v1"

    def __init__(self, executor, packet, cancellation, require_access, enabled, clock):
        self.executor, self.packet, self.cancellation = executor, packet, cancellation
        self.require_access, self.enabled, self.clock = require_access, enabled, clock

    async def execute(self, node, context: ToolExecutionContext):
        packet = self.packet
        if not self.enabled() or self.cancellation.is_cancelled:
            raise OfficeSkillError("OFFICE_EXECUTION_ABORTED")
        context.control.assert_can_invoke(
            node, source_ids=node.source_ids, attachment_refs=node.attachment_refs, at=self.clock()
        )
        if context.control.plan != packet.plan or node.inputs != {
            "invocation_hash": packet.invocation.content_hash
        }:
            raise OfficeSkillError("OFFICE_EXECUTION_BINDING_MISMATCH")
        self.require_access(packet.invocation, packet.binding, packet.grant)
        structures = await self.executor.inspect(packet.invocation, cancellation=self.cancellation)
        self.require_access(packet.invocation, packet.binding, packet.grant)
        plan, missing, questions = resolve_workbook_goal(packet.invocation, structures)
        payload = OfficeWorkbookStructurePayloadV1(
            invocation_hash=packet.invocation.content_hash,
            structures=structures,
            proposed_plan=plan,
            missing_slots=missing,
            clarifications=questions,
        )
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=self.tool_name,
            status="ok",
            permission_scope=context.role,
            source_versions={
                source.source_id: source.source_version for source in packet.invocation.sources
            },
            typed_payload=payload,
        )


class PreparationStage(_OfficeStage):
    async def run(self, state, artifacts):
        # Retain the existing runtime's lifecycle and cancellation handling.
        if self.cancellation.is_cancelled or state.lifecycle in {
            "route_ready",
            "execution_ready",
            "evidence_ready",
            "analysis_ready",
        }:
            return await super().run(state, artifacts)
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
                batch = await self.runtime.execute(
                    packet.plan,
                    ToolExecutionContext(
                        control=build_execution_control_context(
                            packet.plan, validated_at=self.clock()
                        ),
                        effective_query=packet.route_plan.query_resolution.effective_query,
                        session_id=packet.session_id,
                        attachment_refs=packet.grant.attachment_refs,
                    ),
                    ExecutionRunOptions(
                        idempotency_key=f"office-prepare:{state.agent_run_id}",
                        expected_plan_revision=packet.plan.revision,
                    ),
                    cancellation=self.cancellation,
                )
                if (
                    batch.status != "completed"
                    or len(batch.results) != 1
                    or batch.results[0].status != "ok"
                ):
                    raise OfficeSkillError("OFFICE_STRUCTURE_INSPECTION_FAILED")
                ref = artifacts.put("office-execution", batch, access=_access(state, self.node_id))
                return _patch(
                    state,
                    self.node_id,
                    "execution_ready",
                    "process_evidence",
                    "OFFICE_STRUCTURE_READY",
                    self.clock,
                    append_execution_batch_refs=(ref,),
                    budget_state=ExecutionBudgetState(
                        max_calls=state.budget_state.max_calls,
                        used_calls=state.budget_state.used_calls + batch.budget_usage.used_calls,
                        max_elapsed_ms=state.budget_state.max_elapsed_ms,
                        elapsed_ms=max(
                            state.budget_state.elapsed_ms,
                            int((self.clock() - state.created_at).total_seconds() * 1000),
                        ),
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
                    or batch.plan_ref.execution_plan_hash != state.execution_plan_ref.artifact_hash
                ):
                    raise OfficeSkillError("OFFICE_EXECUTION_BATCH_MISMATCH")
                payload = batch.results[0].payload
                if (
                    not isinstance(payload, OfficeWorkbookStructurePayloadV1)
                    or payload.invocation_hash != packet.invocation.content_hash
                ):
                    raise OfficeSkillError("OFFICE_STRUCTURE_BINDING_MISMATCH")
                sources = {
                    source.source_id: source
                    for source in packet.invocation.sources
                    if source.attachment_ref
                }
                selections = {item.source_id: item for item in packet.invocation.selections}
                if set(sources) != {item.source_id for item in payload.structures} or len(
                    payload.structures
                ) != len(sources):
                    raise OfficeSkillError("OFFICE_STRUCTURE_BINDING_MISMATCH")
                for item in payload.structures:
                    source = sources[item.source_id]
                    if (item.content_sha256, item.source_version) != (
                        source.content_sha256,
                        source.source_version,
                    ) or item.selection != selections[item.source_id]:
                        raise OfficeSkillError("OFFICE_STRUCTURE_BINDING_MISMATCH")
                ref = artifacts.put("office-evidence", payload, access=_access(state, self.node_id))
                return _patch(
                    state,
                    self.node_id,
                    "evidence_ready",
                    "run_analysis",
                    "OFFICE_STRUCTURE_EVIDENCE_BOUND",
                    self.clock,
                    evidence_bundle_ref=ref,
                    analysis_input_ref=ref,
                )
            if self.node_id == "analysis":
                payload = _resolve(
                    artifacts,
                    state,
                    self.node_id,
                    "office-evidence",
                    OfficeWorkbookStructurePayloadV1,
                    state.evidence_bundle_ref,
                )
                plan, missing, questions = resolve_workbook_goal(
                    packet.invocation, payload.structures
                )
                if (plan, missing, questions) != (
                    payload.proposed_plan,
                    payload.missing_slots,
                    payload.clarifications,
                ):
                    raise OfficeSkillError("OFFICE_PLAN_PROPOSAL_UNVERIFIED")
                analysis = OfficeWorkbookPreparationAnalysisV1(payload=payload)
                ref = artifacts.put(
                    "office-analysis", analysis, access=_access(state, self.node_id)
                )
                return _patch(
                    state,
                    self.node_id,
                    "analysis_ready",
                    "plan_delivery",
                    "OFFICE_PLAN_SCOPE_VERIFIED",
                    self.clock,
                    analysis_output_ref=ref,
                )
            analysis = _resolve(
                artifacts,
                state,
                self.node_id,
                "office-analysis",
                OfficeWorkbookPreparationAnalysisV1,
                state.analysis_output_ref,
            )
            payload, invocation = analysis.payload, packet.invocation
            proposal = OfficeWorkbookProposalV1(
                proposal_id="0" * 64,
                request_id=state.request_ref.request_id,
                trace_id=state.request_ref.trace_id,
                actor_id=state.request_ref.actor_id,
                workspace_id=packet.workspace_id,
                session_id=packet.session_id,
                release_id=state.runtime_ref.release_id,
                runtime_data_profile_id=state.runtime_ref.runtime_data_profile_id,
                skill_pin=invocation.pin,
                instruction_sha256=invocation.instruction_sha256,
                structures=payload.structures,
                plan=payload.proposed_plan,
                missing_slots=payload.missing_slots,
                clarifications=payload.clarifications,
                elapsed_ms=invocation.elapsed_ms
                + max(0, int((self.clock() - state.created_at).total_seconds() * 1000)),
                model_calls_used=invocation.model_calls_used,
                expires_at=self.clock() + timedelta(minutes=15),
            )
            proposal = proposal.model_copy(update={"proposal_id": proposal.content_hash})
            ref = artifacts.put("office-delivery", proposal, access=_access(state, self.node_id))
            return _patch(
                state,
                self.node_id,
                "delivery_ready",
                "persist_delivery",
                "OFFICE_PLAN_PROPOSAL_READY",
                self.clock,
                delivery_plan_ref=ref,
                answer_view_ref=ref,
            )
        except Exception as exc:
            code = getattr(exc, "code", "OFFICE_PREPARATION_FAILED")
            return _patch(
                state,
                self.node_id,
                "refused",
                "refuse",
                code,
                self.clock,
                append_safe_errors=(
                    SafeRunErrorV2(
                        error_id=f"office-prepare-{state.revision}",
                        code=code,
                        source_node=self.node_id,
                        retryable=False,
                    ),
                ),
            )
