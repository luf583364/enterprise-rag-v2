"""Synthetic port tests only; these do not prove a real model or Agent loop."""

from contextlib import contextmanager, nullcontext
import json

import pytest

from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_loop import (
    ExecutionLoopBudgetSnapshotV1,
    ExecutionPlannerRequestV1,
    ExecutionStepProposalV1,
)
from app.domain.agent_run.planning import AgentExecutionBudget
from app.infrastructure.llm import model_runtime_scope
from app.infrastructure.llm.dynamic_analysis_step_planner import (
    DynamicAnalysisPlanningError,
    DynamicAnalysisStepPlannerV1,
)
from app.tests.test_execution_loop_contract_v1 import _candidate, _planner_request, _ref


class FakeBudget:
    def __init__(self, *, model_limit=3):
        self.elapsed = 0
        self.models = 0
        self.model_limit = model_limit
        self.execution = ExecutionBudgetController(
            AgentExecutionBudget(max_calls=3, max_elapsed_ms=1000),
            now_ms=lambda: self.elapsed,
        )

    def reserve_model_step(self):
        if self.models >= self.model_limit:
            raise BudgetExceededError("synthetic model budget exhausted")
        self.models += 1

    def remaining_elapsed_ms(self):
        return max(0, 1000 - self.elapsed)

    def snapshot(self):
        return ExecutionLoopBudgetSnapshotV1(
            execution=self.execution.snapshot(),
            model_steps_used=self.models,
            evidence_replans_used=0,
        )


class FakeModel:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete(self, request):
        self.calls.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(request) if callable(self.reply) else self.reply


def _request(budget, *, step=1):
    original = _planner_request()
    return ExecutionPlannerRequestV1.model_validate(
        original.model_dump()
        | {
            "step_index": step,
            "observations": () if step == 1 else original.observations,
            "budget": budget.snapshot(),
        }
    )


def _proposal(request, *, action="execute"):
    return ExecutionStepProposalV1(
        artifact_id="proposal:synthetic",
        step_index=request.step_index,
        action=action,
        observation_refs=tuple(item.to_ref() for item in request.observations),
        queries=(_candidate(),) if action == "execute" else (),
        missing_slots=("time_scope",) if action == "clarify" else (),
    )


def _planner(budget, **updates):
    return DynamicAnalysisStepPlannerV1(
        **(
            {
                "budget": budget,
                "prompt_builder": lambda _request: "trusted bounded synthetic prompt",
                "source_scope": lambda _request, _prompt: nullcontext(),
            }
            | updates
        )
    )


@contextmanager
def _published(model, seen=None):
    def resolve(purpose, evidence):
        if seen is not None:
            seen.append((purpose, evidence))
        return model

    with model_runtime_scope.published_model_scope(resolve):
        yield


@pytest.mark.parametrize("action", ["execute", "finish", "clarify"])
def test_one_model_call_returns_one_unexecuted_proposal_with_original_budget(action):
    budget = FakeBudget()
    request = _request(budget)
    expected = _proposal(request, action=action)
    model = FakeModel(expected.model_dump_json())
    resolver_calls = []
    source_calls = []

    @contextmanager
    def source_scope(actual_request, prompt):
        source_calls.append((actual_request, prompt, "enter"))
        try:
            yield
        finally:
            source_calls.append((actual_request, prompt, "exit"))

    planner = _planner(budget, source_scope=source_scope)
    with _published(model, resolver_calls):
        result = planner.propose_next(request, cancellation=ExecutionCancellation())

    assert result == expected
    assert budget.models == 1 and budget.execution.snapshot().total_calls == 0
    assert resolver_calls == [("analysis_planning", None)]
    assert len(model.calls) == 1
    call = model.calls[0]
    assert call.prompt == "trusted bounded synthetic prompt"
    assert call.timeout_ms == 1000 and call.max_output_tokens == 2048
    assert call.operation and len(source_calls) == 2
    assert source_calls[0][:2] == (request, call.prompt)


def test_model_resolution_happens_inside_supplied_source_scope():
    budget = FakeBudget()
    request = _request(budget)
    active = []

    @contextmanager
    def source_scope(_request, _prompt):
        active.append(True)
        try:
            yield
        finally:
            active.clear()

    def respond(_call):
        assert active == [True]
        assert budget.models == 1
        return _proposal(request).model_dump_json()

    model = FakeModel(respond)
    with _published(model):
        _planner(budget, source_scope=source_scope).propose_next(
            request, cancellation=ExecutionCancellation()
        )
    assert active == []


def test_missing_published_scope_never_enters_legacy_resolver(monkeypatch):
    budget = FakeBudget()
    touched = []

    def legacy():
        touched.append("legacy")
        raise AssertionError("legacy resolver must not run")

    monkeypatch.setattr(model_runtime_scope, "require_legacy_model_access", legacy)
    with pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget).propose_next(_request(budget), cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_UNAVAILABLE"
    assert touched == [] and budget.models == 0


@pytest.mark.parametrize("change", [{"step_index": 2}, {"model_purpose": "answer"}])
def test_invalid_request_is_revalidated_before_prompt_or_model(change):
    budget = FakeBudget()
    request = _request(budget).model_copy(update=change)
    touched = []
    model = FakeModel("must not be called")
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget, prompt_builder=lambda _request: touched.append(True)).propose_next(
            request, cancellation=ExecutionCancellation()
        )
    assert caught.value.code == "DYNAMIC_PLANNER_INPUT_INVALID"
    assert touched == [] and model.calls == [] and budget.models == 0


@pytest.mark.parametrize("condition", ["cancelled", "expired", "terminal"])
def test_cancelled_or_exhausted_run_cannot_start_a_model_call(condition):
    budget = FakeBudget()
    request = _request(budget)
    cancellation = ExecutionCancellation()
    if condition == "cancelled":
        cancellation.cancel()
    elif condition == "expired":
        budget.elapsed = 1000
    else:
        budget.execution.cancel("SYNTHETIC_TERMINAL")
    model = FakeModel("must not be called")
    with _published(model), pytest.raises(DynamicAnalysisPlanningError):
        _planner(budget).propose_next(request, cancellation=cancellation)
    assert model.calls == [] and budget.models == 0


def test_cancellation_during_prompt_building_is_checked_before_reservation():
    budget = FakeBudget()
    request = _request(budget)
    cancellation = ExecutionCancellation()

    def prompt(_request):
        cancellation.cancel()
        return "synthetic cancelled prompt"

    model = FakeModel("must not be called")
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget, prompt_builder=prompt).propose_next(request, cancellation=cancellation)
    assert caught.value.code == "DYNAMIC_PLANNER_CANCELLED"
    assert model.calls == [] and budget.models == 0


@pytest.mark.parametrize("condition", ["cancelled", "expired"])
def test_late_result_is_rejected_but_model_attempt_stays_charged(condition):
    budget = FakeBudget()
    request = _request(budget)
    cancellation = ExecutionCancellation()

    def respond(_call):
        if condition == "cancelled":
            cancellation.cancel()
        else:
            budget.elapsed = 1001
        return _proposal(request).model_dump_json()

    model = FakeModel(respond)
    with _published(model), pytest.raises(DynamicAnalysisPlanningError):
        _planner(budget).propose_next(request, cancellation=cancellation)
    assert len(model.calls) == 1 and budget.models == 1


def test_failures_share_budget_without_reset_or_silent_retry():
    budget = FakeBudget(model_limit=2)
    planner = _planner(budget)
    model = FakeModel(RuntimeError("SECRET fixture payload must stay private"))
    with _published(model):
        for _ in range(2):
            with pytest.raises(DynamicAnalysisPlanningError) as caught:
                planner.propose_next(_request(budget), cancellation=ExecutionCancellation())
            assert str(caught.value) == "DYNAMIC_PLANNER_MODEL_FAILED"
            assert "SECRET" not in str(caught.value) and caught.value.__suppress_context__
        with pytest.raises(DynamicAnalysisPlanningError) as caught:
            planner.propose_next(_request(budget), cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_BUDGET_EXHAUSTED"
    assert len(model.calls) == 2 and budget.models == 2


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "```json\n{}\n```",
        "{} {}",
        "[]",
        "null",
        '{"artifact_id":"p","step_index":NaN,"action":"finish"}',
        '{"artifact_id":"p","step_index":Infinity,"action":"finish"}',
        '{"artifact_id":"p","step_index":1,"step_index":1,"action":"finish"}',
        '{"artifact_id":"p","step_index":1,"action":"finish","steps":[]}',
        '{"artifact_id":"p","step_index":1,"action":"finish","future_steps":[]}',
        '{"artifact_id":"p","step_index":true,"action":"finish"}',
        '{"artifact_id":"p","step_index":1.0,"action":"finish"}',
    ],
)
def test_invalid_json_and_full_dags_are_rejected_once_without_repair(raw):
    budget = FakeBudget()
    model = FakeModel(raw)
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget).propose_next(_request(budget), cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_RESPONSE_INVALID"
    assert budget.models == 1 and len(model.calls) == 1


@pytest.mark.parametrize("change", ["missing_refs", "wrong_ref", "wrong_hash", "wrong_step"])
def test_model_response_must_bind_exact_actual_observations_and_step(change):
    budget = FakeBudget()
    request = _request(budget, step=2)
    payload = _proposal(request).model_dump(mode="json")
    if change == "missing_refs":
        payload["observation_refs"] = []
    elif change == "wrong_ref":
        payload["observation_refs"] = [
            _ref("not-observed", "safe-tool-observation.v1").model_dump(mode="json")
        ]
    elif change == "wrong_hash":
        payload["observation_refs"][0]["artifact_hash"] = "f" * 64
    else:
        payload["step_index"] = 3
    model = FakeModel(json.dumps(payload))
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget).propose_next(request, cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_RESPONSE_INVALID"
    assert budget.models == 1 and len(model.calls) == 1


def test_legacy_context_cannot_supply_planning_authority():
    budget = FakeBudget()
    authorizations = []
    with model_runtime_scope.legacy_model_scope(lambda: authorizations.append(True)):
        with pytest.raises(DynamicAnalysisPlanningError) as caught:
            _planner(budget).propose_next(_request(budget), cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_UNAVAILABLE"
    assert authorizations == [] and budget.models == 0


def test_valid_next_step_preserves_actual_observation_refs():
    budget = FakeBudget()
    request = _request(budget, step=2)
    expected = _proposal(request)
    model = FakeModel(expected.model_dump_json())
    with _published(model):
        actual = _planner(budget).propose_next(request, cancellation=ExecutionCancellation())
    assert actual.observation_refs == tuple(item.to_ref() for item in request.observations)


def test_nested_duplicate_keys_are_rejected_before_pydantic_can_discard_them():
    budget = FakeBudget()
    request = _request(budget)
    raw = (
        _proposal(request)
        .model_dump_json()
        .replace(
            '"metric_id":"sales_amount_total"',
            '"metric_id":"sales_amount_total","metric_id":"sales_amount_total"',
        )
    )
    assert raw != _proposal(request).model_dump_json()
    model = FakeModel(raw)
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget).propose_next(request, cancellation=ExecutionCancellation())
    assert caught.value.code == "DYNAMIC_PLANNER_RESPONSE_INVALID"
    assert budget.models == 1 and len(model.calls) == 1


@pytest.mark.parametrize("bad_prompt", [None, "", "   ", {}])
def test_prompt_builder_must_return_bounded_text_and_does_not_fallback(bad_prompt):
    budget = FakeBudget()
    model = FakeModel("must not run")
    with _published(model), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget, prompt_builder=lambda _request: bad_prompt).propose_next(
            _request(budget), cancellation=ExecutionCancellation()
        )
    assert caught.value.code == "DYNAMIC_PLANNER_INPUT_INVALID"
    assert budget.models == 0 and model.calls == []


def test_source_context_denial_prevents_resolver_and_preserves_payload_privacy():
    budget = FakeBudget()
    model = FakeModel("must not run")
    resolver_calls = []

    @contextmanager
    def denied_scope(_request, _prompt):
        raise RuntimeError("SECRET source context denied")
        yield

    with _published(model, resolver_calls), pytest.raises(DynamicAnalysisPlanningError) as caught:
        _planner(budget, source_scope=denied_scope).propose_next(
            _request(budget), cancellation=ExecutionCancellation()
        )
    assert str(caught.value) == "DYNAMIC_PLANNER_UNAVAILABLE"
    assert caught.value.__suppress_context__
    assert budget.models == 0 and model.calls == [] and resolver_calls == []


def test_output_tokens_and_timeout_use_caller_limits_without_resetting_elapsed_time():
    budget = FakeBudget()
    budget.elapsed = 400
    request = _request(budget)
    model = FakeModel(_proposal(request).model_dump_json())
    with _published(model):
        _planner(budget, max_output_tokens=77).propose_next(
            request, cancellation=ExecutionCancellation()
        )
    assert model.calls[0].timeout_ms == 600
    assert model.calls[0].max_output_tokens == 77
    assert budget.execution.snapshot().elapsed_ms == 400


@pytest.mark.parametrize("maximum", [0, -1, True, 1.5])
def test_output_token_budget_requires_positive_integer(maximum):
    with pytest.raises(ValueError):
        _planner(FakeBudget(), max_output_tokens=maximum)
