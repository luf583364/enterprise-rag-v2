"""Fail-closed validation for canonical ExecutionResultBatch v1."""

from __future__ import annotations

from app.application.execution.execution_control_context import ExecutionControlContext
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.domain.agent_run.execution_result import (
    EXECUTION_RESULT_BATCH_SCHEMA_VERSION,
    TOOL_RESULT_SCHEMA_VERSION,
    ExecutionResultBatch,
    derive_batch_status,
    summarize_content,
    summarize_failures,
)
from pydantic import ValidationError


class ExecutionResultValidationError(ValueError):
    """Safe validation failure; ``code`` is suitable for audit and refusal paths."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ExecutionResultValidator:
    def validate(
        self,
        batch: ExecutionResultBatch,
        *,
        control: ExecutionControlContext,
        options: ExecutionRunOptions,
    ) -> ExecutionResultBatch:
        # ``model_copy(update=...)`` intentionally skips Pydantic validation.
        # Re-validate at the trust boundary so a tampered in-process object is
        # treated exactly like malformed wire input.
        try:
            ExecutionResultBatch.model_validate(batch.model_dump())
        except ValidationError:
            self._fail("MALFORMED_EXECUTION_BATCH")
        if batch.schema_version != EXECUTION_RESULT_BATCH_SCHEMA_VERSION:
            self._fail("UNSUPPORTED_EXECUTION_BATCH_VERSION")
        if options.expected_plan_revision != control.plan.revision:
            self._fail("STALE_PLAN_REVISION")
        if batch.idempotency_key != options.idempotency_key:
            self._fail("BATCH_IDEMPOTENCY_KEY_MISMATCH")
        if batch.execution_round != options.execution_round:
            self._fail("EXECUTION_ROUND_MISMATCH")
        if batch.superstep != options.superstep:
            self._fail("SUPERSTEP_MISMATCH")
        if batch.request_ref != control.binding.request_ref:
            self._fail("BATCH_REQUEST_REF_MISMATCH")
        if batch.plan_ref != control.plan_ref:
            self._fail("BATCH_PLAN_REF_MISMATCH")
        if batch.scope_grant_ref != control.binding.scope_grant_ref:
            self._fail("BATCH_SCOPE_GRANT_MISMATCH")
        if batch.runtime_ref != control.binding.runtime_ref:
            self._fail("BATCH_RUNTIME_REF_MISMATCH")
        if batch.started_at >= control.binding.scope_grant_ref.expires_at:
            self._fail("SCOPE_GRANT_EXPIRED")

        nodes = {node.node_id: node for node in control.plan.nodes}
        result_ids = [result.node_ref.node_id for result in batch.results]
        if len(result_ids) != len(set(result_ids)):
            self._fail("DUPLICATE_NODE_RESULT")
        if set(result_ids) != set(nodes):
            self._fail("EXECUTION_NODE_RESULT_SET_MISMATCH")

        for result in batch.results:
            if result.schema_version != TOOL_RESULT_SCHEMA_VERSION:
                self._fail("UNSUPPORTED_TOOL_RESULT_VERSION")
            node = nodes[result.node_ref.node_id]
            capability_id = node.capability_id or (
                "report_generation" if node.tool_name == "report_generate" else node.tool_name
            )
            if result.capability_ref.capability_id != capability_id:
                self._fail("RESULT_CAPABILITY_MISMATCH")
            if result.node_ref.execution_round != options.execution_round:
                self._fail("RESULT_EXECUTION_ROUND_MISMATCH")
            if result.node_ref.superstep != options.superstep:
                self._fail("RESULT_SUPERSTEP_MISMATCH")
            requirement_ids = {item.requirement_id for item in result.requirement_bindings}
            if not requirement_ids.issubset(node.requirement_ids):
                self._fail("RESULT_REQUIREMENT_BINDING_MISMATCH")
            if result.idempotency_key != (
                f"{options.idempotency_key}:{node.node_id}:attempt-{result.node_ref.attempt}"
            ):
                self._fail("TOOL_IDEMPOTENCY_KEY_MISMATCH")
        if batch.status != derive_batch_status(batch.results):
            self._fail("BATCH_STATUS_MISMATCH")
        if batch.failure_summary != summarize_failures(batch.results):
            self._fail("BATCH_FAILURE_SUMMARY_MISMATCH")
        if batch.content_summary != summarize_content(batch.results):
            self._fail("BATCH_CONTENT_SUMMARY_MISMATCH")
        return batch

    def validate_replay(
        self,
        batch: ExecutionResultBatch,
        *,
        control: ExecutionControlContext,
        options: ExecutionRunOptions,
    ) -> ExecutionResultBatch:
        """A replay is valid only for the exact same request/plan/grant/runtime tuple."""

        return self.validate(batch, control=control, options=options)

    @staticmethod
    def _fail(code: str) -> None:
        raise ExecutionResultValidationError(code)
