import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.application.execution.agent_tools import BusinessLookupTool, KnowledgeSearchTool
from app.application.execution.tool_payload_adapters import (
    analytics_result_to_aggregate_metrics,
    db_result_to_business_records,
    evidence_pack_to_document_excerpts,
)
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    DocumentExcerptsPayload,
)
from app.domain.db.models import DbResultDTO
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.tests._execution_control_fixtures import bound_plan, tool_context


def _analysis_result(**updates) -> StructuredAnalysisResult:
    values = {
        "plan_id": "analytics-plan-1",
        "generated_at": datetime(2020, 3, 11, tzinfo=UTC),
        "data_as_of": datetime(2020, 3, 10, 23, 59, tzinfo=UTC),
        "kpis": [
            {
                "metric_id": "sales_amount_total",
                "value": Decimal("100.00"),
                "previous_value": Decimal("80.00"),
                "delta": Decimal("20.00"),
                "delta_pct": Decimal("25.00"),
            }
        ],
        "charts": [],
        "tables": [{"columns": ["hidden"], "rows": [[Decimal("999999")]]}],
        "row_count": 4,
        "source_query_ids": ["query-safe-1"],
        "narrative_facts": {},
    }
    values.update(updates)
    return StructuredAnalysisResult.model_validate(values)


def test_db_adapter_preserves_governed_shape_and_never_requeries() -> None:
    result = DbResultDTO(
        columns=["order_no", "sale_date", "amount"],
        rows=[["SAFE-001", date(2020, 3, 5), Decimal("12.30")]],
        missing_fields=["driver_name"],
        query_meta={"sql": "must-not-cross-the-contract"},
    )

    payload = db_result_to_business_records(result)

    assert isinstance(payload, BusinessRecordsPayload)
    assert payload.records[0].values == {
        "order_no": "SAFE-001",
        "sale_date": "2020-03-05",
        "amount": "12.30",
    }
    assert payload.missing_fields == ("driver_name",)
    assert "sql" not in payload.model_dump_json().lower()


@pytest.mark.parametrize(
    "result, message",
    [
        (
            DbResultDTO(columns=["order_no", "amount"], rows=[["SAFE-001"]]),
            "row width",
        ),
        (
            DbResultDTO(
                columns=["order_no"],
                rows=[["SAFE-001"]],
                missing_fields=["order_no"],
            ),
            "reported as missing",
        ),
        (
            DbResultDTO(columns=[], rows=[[]]),
            "at least one governed column",
        ),
    ],
)
def test_db_adapter_fails_closed_on_ambiguous_governed_shape(
    result: DbResultDTO,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        db_result_to_business_records(result)


def test_analytics_adapter_copies_registered_kpis_without_recalculation() -> None:
    result = _analysis_result()

    payload = analytics_result_to_aggregate_metrics(result)

    assert isinstance(payload, AggregateMetricsPayload)
    assert payload.metrics[0].value == "100.00"
    assert payload.metrics[0].unit == "CNY"
    assert payload.source_query_refs == ("query-safe-1",)
    assert "999999" not in payload.model_dump_json()


def test_analytics_adapter_preserves_explicit_missing_reasons() -> None:
    result = _analysis_result(
        kpis=[
            {
                "metric_id": "avg_order_value",
                "value": None,
                "missing_reason": "no_matching_rows",
            }
        ],
        row_count=0,
    )

    metric = analytics_result_to_aggregate_metrics(result).metrics[0]

    assert metric.value is None
    assert metric.unit == "CNY"
    assert metric.missing_reason == "no_matching_rows"


def test_analytics_adapter_rejects_unregistered_or_lossy_results() -> None:
    with pytest.raises(ValueError, match="not registered"):
        analytics_result_to_aggregate_metrics(
            _analysis_result(kpis=[{"metric_id": "private_metric", "value": 1}])
        )
    with pytest.raises(ValueError, match="no aggregate metrics"):
        analytics_result_to_aggregate_metrics(_analysis_result(kpis=[], row_count=2))
    with pytest.raises(ValueError, match="unit conflicts"):
        analytics_result_to_aggregate_metrics(
            _analysis_result(
                kpis=[
                    {
                        "metric_id": "sales_amount_total",
                        "value": Decimal("1.00"),
                        "unit": "USD",
                    }
                ]
            )
        )


def test_rag_adapter_preserves_citation_lineage_without_raw_metadata() -> None:
    pack = EvidencePack(
        query="not copied",
        items=[
            EvidenceItem(
                text="安全摘录",
                score=0.91,
                source_type="chunk",
                kb_id="kb_default",
                file_id="file-1",
                file_name="manual.pdf",
                page=3,
                table_id="table-1",
                source_span="p3:c2",
            )
        ],
        embedding_fingerprint="embed-v1",
    )

    payload = evidence_pack_to_document_excerpts(
        pack,
        expected_knowledge_base_id="kb_default",
    )

    assert isinstance(payload, DocumentExcerptsPayload)
    assert payload.excerpts[0].source_type == "chunk"
    assert payload.excerpts[0].source_span == "p3:c2"
    serialized = payload.model_dump_json().lower()
    assert "not copied" not in serialized
    assert "raw_metadata" not in serialized


def test_rag_adapter_fails_closed_on_cross_kb_result() -> None:
    pack = EvidencePack(
        query="q",
        items=[
            EvidenceItem(
                text="越权摘录",
                source_type="chunk",
                kb_id="kb-other",
                file_id="file-1",
            )
        ],
    )

    with pytest.raises(ValueError, match="knowledge base scope"):
        evidence_pack_to_document_excerpts(
            pack,
            expected_knowledge_base_id="kb-default",
        )


def test_tool_adapters_execute_source_once_and_attach_typed_projection() -> None:
    class DbService:
        calls = 0

        def query(self, *args, **kwargs):
            self.calls += 1
            return DbResultDTO(columns=["order_no"], rows=[["SAFE-001"]])

    class RetrievalService:
        calls = 0

        def retrieve(self, *args, **kwargs):
            self.calls += 1
            return EvidencePack(
                query="q",
                items=[
                    EvidenceItem(
                        text="安全摘录",
                        source_type="chunk",
                        kb_id="kb_default",
                        file_id="file-1",
                    )
                ],
            )

    lookup_node = ExecutionNode(
        node_id="lookup", tool_name="business_lookup", requirement_ids=["record"]
    )
    knowledge_node = ExecutionNode(
        node_id="knowledge", tool_name="knowledge_search", requirement_ids=["docs"]
    )
    plan = bound_plan([lookup_node, knowledge_node])
    context = tool_context(plan, knowledge_base_id="kb_default")
    db_service = DbService()
    retrieval_service = RetrievalService()

    db_envelope = asyncio.run(BusinessLookupTool(db_service).execute(lookup_node, context))
    rag_envelope = asyncio.run(
        KnowledgeSearchTool(retrieval_service).execute(knowledge_node, context)
    )

    assert db_service.calls == 1
    assert retrieval_service.calls == 1
    assert db_envelope.typed_payload.payload_kind == "business_records.v1"
    assert rag_envelope.typed_payload.payload_kind == "document_excerpts.v1"


def test_adapter_rejects_opaque_provider_objects() -> None:
    with pytest.raises(TypeError, match="unsupported governed scalar"):
        db_result_to_business_records(DbResultDTO(columns=["value"], rows=[[object()]]))
