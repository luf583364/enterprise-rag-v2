"""One bounded model proposal; Execution retains every dispatch authority."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
import json

from app.domain.agent_run.budget import BudgetExceededError, ExecutionCancellation
from app.domain.agent_run.execution_loop import (
    ExecutionLoopBudgetPortV1,
    ExecutionPlannerRequestV1,
    ExecutionPlanningErrorV1 as DynamicAnalysisPlanningError,
    ExecutionStepProposalV1,
    PLANNING_MODEL_PURPOSE,
    require_planner_response,
)
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy


@dataclass(frozen=True)
class _StepCompletionRequest:
    operation: str
    prompt: str
    timeout_ms: int
    max_output_tokens: int


class DynamicAnalysisStepPlannerV1:
    def __init__(
        self,
        *,
        budget: ExecutionLoopBudgetPortV1,
        prompt_builder: Callable[[ExecutionPlannerRequestV1], str],
        source_scope: Callable[[ExecutionPlannerRequestV1, str], AbstractContextManager],
        max_output_tokens: int = 2048,
    ) -> None:
        if type(max_output_tokens) is not int or max_output_tokens < 1:
            raise ValueError("planner output token limit must be a positive integer")
        self._budget = budget
        self._prompt_builder = prompt_builder
        self._source_scope = source_scope
        self._max_output_tokens = max_output_tokens
        self._model = PurposeModelProxy(PLANNING_MODEL_PURPOSE, legacy=None)

    def propose_next(
        self,
        request: ExecutionPlannerRequestV1,
        *,
        cancellation: ExecutionCancellation,
    ) -> ExecutionStepProposalV1:
        try:
            request = ExecutionPlannerRequestV1.model_validate(request.model_dump())
        except Exception:
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_INPUT_INVALID") from None
        self._remaining(cancellation)
        self._require_published_scope()
        try:
            prompt = self._prompt_builder(request)
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("empty bounded prompt")
        except Exception:
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_INPUT_INVALID") from None

        attempted = False
        try:
            with self._source_scope(request, prompt):
                self._remaining(cancellation)
                self._require_published_scope()
                self._budget.reserve_model_step()
                completion = _StepCompletionRequest(
                    operation="dynamic_analysis_step_propose",
                    prompt=prompt,
                    timeout_ms=self._remaining(cancellation),
                    max_output_tokens=self._max_output_tokens,
                )
                attempted = True
                raw = self._model.complete(completion)
        except DynamicAnalysisPlanningError:
            raise
        except BudgetExceededError:
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_BUDGET_EXHAUSTED") from None
        except Exception:
            self._remaining(cancellation)
            raise DynamicAnalysisPlanningError(
                "DYNAMIC_PLANNER_MODEL_FAILED" if attempted else "DYNAMIC_PLANNER_UNAVAILABLE"
            ) from None
        self._remaining(cancellation)
        try:
            if not isinstance(raw, str):
                raise ValueError("model completion must be JSON text")
            payload = json.loads(
                raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant
            )
            if not isinstance(payload, dict) or any(
                key in payload and type(payload[key]) is not int
                for key in ("revision", "step_index")
            ):
                raise ValueError("proposal requires an object with integer counters")
            proposal = ExecutionStepProposalV1.model_validate(payload)
            require_planner_response(request, proposal)
        except Exception:
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_RESPONSE_INVALID") from None
        self._remaining(cancellation)
        return proposal

    def _remaining(self, cancellation: ExecutionCancellation) -> int:
        if cancellation.is_cancelled:
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_CANCELLED")
        remaining = self._budget.remaining_elapsed_ms()
        if remaining <= 0 or self._budget.snapshot().execution.state != "active":
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_BUDGET_EXHAUSTED")
        return remaining

    def _require_published_scope(self) -> None:
        # Never enter the proxy's legacy compatibility resolver for this purpose.
        if self._model.provider_id != "published-model-access":
            raise DynamicAnalysisPlanningError("DYNAMIC_PLANNER_UNAVAILABLE")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON number")
