import inspect
from typing import get_type_hints

import pytest
from pydantic import ValidationError

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.agent_tools import ToolExecutionContext, ToolExecutionContextV2
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntime,
    OrchestrationRuntimeV2,
)
from app.application.execution.plan_executor import PlanExecutor
from app.tests._execution_control_fixtures import NOW


def test_current_runtime_implements_framework_neutral_protocol() -> None:
    runtime = CurrentOrchestrationRuntime(PlanExecutor([], clock=lambda: NOW), clock=lambda: NOW)

    assert isinstance(runtime, OrchestrationRuntime)
    assert isinstance(runtime, OrchestrationRuntimeV2)
    assert runtime.runtime_id == "current-service-runtime.v1"
    assert "langgraph" not in inspect.getsource(type(runtime)).lower()


def test_v1_runtime_protocol_does_not_require_native_v2_method() -> None:
    class LegacyRuntime:
        runtime_id = "legacy"

        async def execute(self, plan, context, options, *, cancellation=None):
            raise NotImplementedError

        def release(self, agent_run_id: str) -> None:
            pass

    runtime = LegacyRuntime()

    assert isinstance(runtime, OrchestrationRuntime)
    assert not isinstance(runtime, OrchestrationRuntimeV2)


def test_runtime_protocols_keep_v1_and_v2_context_schemas_separate() -> None:
    v1_hints = get_type_hints(OrchestrationRuntime.execute)
    v2_hints = get_type_hints(OrchestrationRuntimeV2.execute_v2)

    assert v1_hints["context"] is ToolExecutionContext
    assert v2_hints["context"] is ToolExecutionContextV2


def test_run_options_are_strict_immutable_control_data() -> None:
    options = ExecutionRunOptions(
        idempotency_key="req-1:exec-1:round-1",
        expected_plan_revision=1,
    )

    with pytest.raises(ValidationError):
        ExecutionRunOptions(
            idempotency_key="req-1:exec-1:round-1",
            expected_plan_revision=1,
            provider_state={"node": "hidden"},
        )
    with pytest.raises(ValidationError):
        options.execution_round = 2
