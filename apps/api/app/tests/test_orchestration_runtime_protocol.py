import inspect

import pytest
from pydantic import ValidationError

from app.application.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntime,
)
from app.application.plan_executor import PlanExecutor
from app.tests._execution_control_fixtures import NOW


def test_current_runtime_implements_framework_neutral_protocol() -> None:
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([], clock=lambda: NOW), clock=lambda: NOW
    )

    assert isinstance(runtime, OrchestrationRuntime)
    assert runtime.runtime_id == "current-service-runtime.v1"
    assert "langgraph" not in inspect.getsource(type(runtime)).lower()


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
