from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import yaml

from app.application import chat_service
from app.application.chat_service import _QueryLogState, _observe_context_budget_shadow
from app.application.context_budget_shadow import compile_context_budget_shadow
from app.core.config import FeatureFlags
from app.domain.context.budget import compile_context_budget_plan
from app.domain.observability.span import SpanRecord


class _SpanSink:
    def __init__(self) -> None:
        self.spans: list[SpanRecord] = []

    def record_span(self, record: SpanRecord) -> None:
        self.spans.append(record)


def _app_config() -> SimpleNamespace:
    return SimpleNamespace(
        query_policy={
            "summary": {
                "max_context_tokens": 5000,
                "max_output_tokens": 1000,
            }
        },
        generation={
            "default_max_tokens": 4096,
            "hard_max_tokens": 2000,
        },
        context={
            "model_context_limit": 10000,
            "safety_margin_tokens": 500,
            "max_context_tokens": 6000,
        },
        working_memory={"max_memory_tokens": 1200},
    )


def test_context_budget_feature_flag_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_CONTEXT_BUDGET_COMPILER", raising=False)

    assert FeatureFlags(_env_file=None).context_budget_compiler is False


def test_context_budget_feature_flag_accepts_explicit_local_on(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_CONTEXT_BUDGET_COMPILER", "true")

    assert FeatureFlags(_env_file=None).context_budget_compiler is True


def test_context_budget_safe_configuration_mirrors_are_synchronized() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    env_lines = (repo_root / ".env.example").read_text(encoding="utf-8").splitlines()
    flag_index = env_lines.index("FF_V2_CONTEXT_BUDGET_COMPILER=false")
    example_yaml = yaml.safe_load(
        (repo_root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert env_lines[flag_index - 1].startswith("#")
    assert "上下文预算" in env_lines[flag_index - 1]
    assert example_yaml["feature_flags"]["context_budget_compiler"] is False


def test_context_budget_shadow_adapter_is_inert_when_disabled() -> None:
    config = _app_config()

    plan = compile_context_budget_shadow(
        enabled=False,
        request_id="request-disabled",
        workspace_trace_id="workspace-disabled",
        query_type="summary",
        query="summarize the selected knowledge base",
        memory_tokens=300,
        total_memory_turns=4,
        selected_memory_turns=2,
        query_policy=config.query_policy,
        generation=config.generation,
        context=config.context,
        working_memory=config.working_memory,
    )

    assert plan is None


def test_context_budget_plan_is_deterministic_and_excludes_raw_text() -> None:
    config = _app_config()
    kwargs = {
        "request_id": "request-deterministic",
        "workspace_trace_id": "workspace-deterministic",
        "query_type": "summary",
        "query": "private raw query that must not be stored",
        "memory_tokens": 300,
        "total_memory_turns": 4,
        "selected_memory_turns": 2,
        "query_policy": config.query_policy,
        "generation": config.generation,
        "context": config.context,
        "working_memory": config.working_memory,
    }

    first = compile_context_budget_plan(**kwargs)
    second = compile_context_budget_plan(**kwargs)
    dumped = first.model_dump(mode="json")

    assert first == second
    assert first.schema_version == "context_budget_plan.v1"
    assert first.shadow is True
    assert first.model_context_limit_tokens == 10000
    assert first.output_reserve_tokens == 1000
    assert first.safety_margin_tokens == 500
    assert first.available_input_tokens == 8500
    assert first.memory_budget_tokens == 1200
    assert first.dropped_memory_turns == 2
    assert first.evidence_budget_tokens <= 5000
    assert first.estimated_input_tokens == first.query_tokens + 300
    assert "MEMORY_SELECTION_DROPPED" in first.reason_codes
    assert "query" not in dumped
    assert "private raw query" not in str(dumped)


def test_context_budget_plan_reports_overflow_without_rewriting_selection() -> None:
    plan = compile_context_budget_plan(
        request_id="request-overflow",
        workspace_trace_id=None,
        query_type="summary",
        query="a deliberately long query " * 100,
        memory_tokens=500,
        total_memory_turns=6,
        selected_memory_turns=1,
        query_policy={"summary": {"max_context_tokens": 5000}},
        generation={"default_max_tokens": 600, "hard_max_tokens": 600},
        context={
            "model_context_limit": 1000,
            "safety_margin_tokens": 300,
        },
        working_memory={"max_memory_tokens": 400},
    )

    assert plan.available_input_tokens == 100
    assert plan.selected_memory_turns == 1
    assert plan.dropped_memory_turns == 5
    assert plan.evidence_budget_tokens == 0
    assert plan.overflow is True
    assert "INPUT_BUDGET_EXCEEDED" in plan.reason_codes
    assert "EVIDENCE_BUDGET_CLAMPED" in plan.reason_codes


def test_runtime_shadow_guard_records_safe_query_log_and_span(monkeypatch) -> None:
    config = _app_config()
    sink = _SpanSink()
    state = _QueryLogState(workspace_trace_id="workspace-on")
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(context_budget_compiler=True)),
    )
    monkeypatch.setattr(chat_service, "get_app_config", lambda: config)

    _observe_context_budget_shadow(
        sink,
        query_log=state,
        request_id="request-on",
        query="sensitive query text",
        query_type="summary",
        memory_tokens=300,
        total_memory_turns=4,
        selected_memory_turns=2,
        release_id="release-on",
    )

    assert state.context_budget_schema == "context_budget_plan.v1"
    assert state.context_budget_shadow is True
    assert state.context_available_input_tokens == 8500
    assert len(sink.spans) == 1
    assert sink.spans[0].name == "context.budget.shadow"
    assert sink.spans[0].status == "ok"
    assert "sensitive query text" not in str(sink.spans[0].model_dump())


def test_runtime_shadow_guard_is_inert_when_disabled(monkeypatch) -> None:
    sink = _SpanSink()
    state = _QueryLogState(workspace_trace_id="workspace-off")
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(context_budget_compiler=False)),
    )

    _observe_context_budget_shadow(
        sink,
        query_log=state,
        request_id="request-off",
        query="query",
        query_type="summary",
        memory_tokens=300,
        total_memory_turns=4,
        selected_memory_turns=2,
        release_id=None,
    )

    assert state.context_budget_shadow is False
    assert sink.spans == []


def test_runtime_shadow_failure_cannot_interrupt_chat_path(monkeypatch) -> None:
    sink = _SpanSink()
    state = _QueryLogState(workspace_trace_id="workspace-error")
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(context_budget_compiler=True)),
    )

    def _raise_config_error() -> None:
        raise RuntimeError("configuration unavailable")

    monkeypatch.setattr(chat_service, "get_app_config", _raise_config_error)

    _observe_context_budget_shadow(
        sink,
        query_log=state,
        request_id="request-error",
        query="query",
        query_type="summary",
        memory_tokens=300,
        total_memory_turns=4,
        selected_memory_turns=2,
        release_id=None,
    )

    assert state.context_budget_shadow is False
    assert len(sink.spans) == 1
    assert sink.spans[0].status == "error"
    assert sink.spans[0].attributes["error_type"] == "RuntimeError"
