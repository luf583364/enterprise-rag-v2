"""Keep tool failures diagnosable without exposing request or evidence payloads."""

import json
import logging

import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.orchestration.fixed_e0_primary_runtime import FixedE0PrimaryRuntimeError
from app.core.logging import JsonFormatter
from app.tests.test_knowledge_skill_selected_scope import (
    _Retrieval,
    _deliver,
    _runtime,
    _selected_packet,
)


LOGGER_NAME = "app.application.orchestration.fixed_e0_primary_runtime"
PRIVATE_DETAIL = "private question / evidence body / credential=private-value"


class _FailingRetrieval(_Retrieval):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def retrieve(self, query, kb, **kwargs):
        if kb == "kb-default":
            raise self.error
        return super().retrieve(query, kb, **kwargs)


def _failure_records(caplog):
    return [record for record in caplog.records if record.name == LOGGER_NAME]


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (TimeoutError(PRIVATE_DETAIL), "timeout", "TOOL_TIMEOUT"),
        (RuntimeError(PRIVATE_DETAIL), "failed", "TOOL_EXECUTION_FAILED"),
        (
            ExecutionScopeViolation("KNOWLEDGE_BASE_QUERY_DENIED"),
            "denied",
            "KNOWLEDGE_BASE_QUERY_DENIED",
        ),
    ],
)
def test_underlying_failure_is_logged_without_changing_public_refusal(caplog, error, status, code):
    packet = _selected_packet(("kb-default",))
    primary, _ = _runtime(_FailingRetrieval(error))

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        with pytest.raises(FixedE0PrimaryRuntimeError) as raised:
            _deliver(primary, packet)

    assert raised.value.code == "KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"
    records = _failure_records(caplog)
    assert len(records) == 1
    record = records[0]
    formatted = JsonFormatter().format(record)
    payload = json.loads(formatted)
    assert payload["request_id"] == packet.request_ref.request_id
    assert payload["message"] == (
        "knowledge skill retrieval unavailable "
        f"request_id={packet.request_ref.request_id} "
        f"trace_id={packet.request_ref.trace_id} "
        f"tool_id=knowledge_search status={status} error_code={code}"
    )
    assert "exception" not in payload
    for private in (
        PRIVATE_DETAIL,
        packet.route_plan.query_resolution.effective_query,
        packet.request_ref.actor_id,
        packet.compile_request.scope_grant.grant_id,
        "kb-default",
        "private-value",
    ):
        assert private not in formatted


def test_partial_batch_logs_only_the_failed_tool_result(caplog):
    packet = _selected_packet()
    primary, _ = _runtime(_FailingRetrieval(RuntimeError(PRIVATE_DETAIL)))
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        with pytest.raises(FixedE0PrimaryRuntimeError):
            _deliver(primary, packet)
    records = _failure_records(caplog)
    assert len(records) == 1
    assert "status=failed error_code=TOOL_EXECUTION_FAILED" in records[0].getMessage()


@pytest.mark.parametrize("empty", [False, True])
def test_success_and_no_hits_do_not_emit_retrieval_failure(caplog, empty):
    primary, _ = _runtime(_Retrieval(empty=empty))
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        try:
            _deliver(primary, _selected_packet())
        except FixedE0PrimaryRuntimeError as exc:
            assert empty
            assert exc.code != "KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"
    assert _failure_records(caplog) == []
