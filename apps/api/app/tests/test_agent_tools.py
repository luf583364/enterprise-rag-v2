import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from app.application.agent_tools import (
    BusinessLookupTool,
    DescriptiveAnalyticsTool,
    KnowledgeSearchTool,
    ReportGenerateTool,
    ToolExecutionContext,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.tests._execution_control_fixtures import bound_plan, tool_context


def _context() -> ToolExecutionContext:
    nodes = [
        ExecutionNode(
            node_id="analytics", tool_name="descriptive_analytics", requirement_ids=["data"]
        ),
        ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["data"]),
        ExecutionNode(
            node_id="knowledge", tool_name="knowledge_search", requirement_ids=["docs"]
        ),
        ExecutionNode(
            node_id="report", tool_name="report_generate", requirement_ids=["snapshot"]
        ),
    ]
    return tool_context(bound_plan(nodes), knowledge_base_id="kb_default")


def test_descriptive_analytics_returns_only_governed_result_metadata() -> None:
    result = StructuredAnalysisResult(
        plan_id="analytics-plan-1",
        generated_at=datetime(2020, 12, 31, tzinfo=UTC),
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
        kpis=[{"metric_id": "sales_amount_total", "value": Decimal("1.00")}],
        charts=[],
        tables=[],
        row_count=1,
        source_query_ids=["query-safe-1"],
        narrative_facts={},
    )
    response = SimpleNamespace(
        result=result,
        source=SimpleNamespace(model_dump=lambda mode="json": {"source_name": "sales"}),
        warnings=[],
        detail=SimpleNamespace(source_version="sales:v1"),
    )
    service = SimpleNamespace(analyze=lambda *args, **kwargs: response)
    node = ExecutionNode(
        node_id="analytics", tool_name="descriptive_analytics", requirement_ids=["data"]
    )

    envelope = asyncio.run(DescriptiveAnalyticsTool(service).execute(node, _context()))

    assert envelope.status == "ok"
    assert envelope.source_versions == {"analytics": "sales:v1"}
    assert envelope.data_as_of == result.data_as_of
    assert "sql" not in str(envelope.payload).lower()


def test_lookup_and_knowledge_adapters_preserve_governed_rows_and_citations() -> None:
    db_service = SimpleNamespace(
        query=lambda *args, **kwargs: DbResultDTO(
            columns=["ORDERNUM"], rows=[["RD123"]], query_meta={"query_id": "order_lookup"}
        )
    )
    knowledge_service = SimpleNamespace(
        retrieve=lambda *args, **kwargs: EvidencePack(
            query="q",
            items=[
                EvidenceItem(
                    text="产品手册摘要",
                    source_type="chunk",
                    kb_id="kb_default",
                    file_id="file-1",
                )
            ],
            embedding_fingerprint="embed-v1",
        )
    )
    lookup = asyncio.run(
        BusinessLookupTool(db_service).execute(
            ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["data"]),
            _context(),
        )
    )
    knowledge = asyncio.run(
        KnowledgeSearchTool(knowledge_service).execute(
            ExecutionNode(
                node_id="knowledge", tool_name="knowledge_search", requirement_ids=["docs"]
            ),
            _context(),
        )
    )

    assert lookup.status == "ok"
    assert lookup.payload == {"columns": ["ORDERNUM"], "rows": [["RD123"]], "missing_fields": []}
    assert knowledge.status == "ok"
    assert knowledge.data_as_of is None
    assert knowledge.payload["citations"][0]["file_id"] == "file-1"


def test_report_generation_is_denied_until_a_verified_snapshot_exists() -> None:
    envelope = asyncio.run(
        ReportGenerateTool().execute(
            ExecutionNode(
                node_id="report", tool_name="report_generate", requirement_ids=["snapshot"]
            ),
            _context(),
        )
    )

    assert envelope.status == "denied"
    assert envelope.error_code == "REPORT_REQUIRES_VERIFIED_SNAPSHOT"
