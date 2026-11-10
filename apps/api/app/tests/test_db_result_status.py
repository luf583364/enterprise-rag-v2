"""Cross-adapter DB outcome parity, including nonfatal and unknown warnings."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import BusinessLookupTool
from app.application.conversation.legacy_capability_projector import LegacyCapabilityProjector
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.db.models import DbResultDTO
from app.domain.db.result_status import classify_db_result
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context


@pytest.mark.parametrize(
    "warnings,rows,tool_status,projection_status,code",
    [
        (["no_rows"], [], "empty", "completed", None),
        (["result_truncated"], [["RD1"]], "ok", "completed", None),
        (["access_denied"], [], "denied", "denied", "ACCESS_DENIED"),
        (["no_db_slots"], [], "denied", "denied", "NO_DB_SLOTS"),
        (["query_not_registered"], [], "failed", "failed", "QUERY_NOT_REGISTERED"),
        (["db_slot_not_configured"], [], "failed", "failed", "DB_SLOT_NOT_CONFIGURED"),
        (["oracle_network_unreachable"], [], "failed", "failed", "ORACLE_NETWORK_UNREACHABLE"),
        (["mysql_execution_failed"], [], "failed", "failed", "MYSQL_EXECUTION_FAILED"),
        (["private provider connection details"], [], "failed", "failed", "DB_QUERY_FAILED"),
        (["no_rows"], [["RD1"]], "failed", "failed", "DB_RESULT_STATUS_CONFLICT"),
    ],
)
def test_tool_and_legacy_projection_share_outcome(
    warnings, rows, tool_status, projection_status, code
):
    dto = DbResultDTO(
        columns=["ORDERNUM"],
        rows=rows,
        warnings=warnings,
        query_meta={"query_id": "catalog-1"},
    )
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["data"],
        source_ids=("sales_db",),
    )
    plan = bound_plan([node], source_ids=("sales_db",))
    tool = BusinessLookupTool(SimpleNamespace(query=lambda *args, **kwargs: dto))
    envelope = asyncio.run(tool.execute(node, tool_context(plan, source_ids=("sales_db",))))
    projected = LegacyCapabilityProjector().project_v1("business_lookup", dto)
    assert envelope.status == tool_status
    assert envelope.error_code == code
    assert projected.result_status == projection_status
    if tool_status in {"failed", "denied"}:
        assert envelope.typed_payload is None
        assert envelope.payload is None
    assert "private provider connection details" not in envelope.model_dump_json()
    assert "private provider connection details" not in str(projected.warning_codes)


def test_truncation_remains_an_evidence_limitation_after_canonical_conversion():
    dto = DbResultDTO(
        columns=["ORDERNUM"],
        rows=[["RD1"]],
        warnings=["result_truncated"],
        query_meta={"query_id": "catalog-1"},
    )
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["data"],
        source_ids=("sales_db",),
    )
    plan = bound_plan([node], source_ids=("sales_db",))
    executor = PlanExecutor(
        [BusinessLookupTool(SimpleNamespace(query=lambda *args, **kwargs: dto))], clock=lambda: NOW
    )
    batch = asyncio.run(executor.execute(plan, tool_context(plan, source_ids=("sales_db",))))
    result = batch.results[0]
    assert result.status == "ok"
    assert result.payload.records[0].values == {"ORDERNUM": "RD1"}
    assert "RESULT_TRUNCATED" in result.limitation_codes
    assert result.error is None
    projected = LegacyCapabilityProjector().project_v1("business_lookup", dto)
    assert "RESULT_TRUNCATED" in projected.limitation_codes


def test_unknown_warning_takes_precedence_over_denial_and_never_leaks_provider_text():
    result = classify_db_result(DbResultDTO(warnings=["access_denied", "private error"]))
    assert result.status == "failed"
    assert result.error_code == "DB_QUERY_FAILED"
