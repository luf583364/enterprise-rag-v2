from datetime import UTC, date, datetime

from app.application.agent_tools import ToolResultEnvelope
from app.application.evidence_assembler import EvidenceAssembler
from app.application.plan_executor import PlanExecutionResult
from app.domain.agent_run.evidence import EvidenceAssemblyContext
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan


def _plan() -> ExecutionPlan:
    nodes = [
        ExecutionNode(
            node_id="analytics", tool_name="descriptive_analytics", requirement_ids=["fact"]
        ),
        ExecutionNode(
            node_id="knowledge", tool_name="knowledge_search", requirement_ids=["citation"]
        ),
    ]
    return ExecutionPlan(
        execution_id="execution-1",
        shape="composite",
        nodes=nodes,
        dependencies={node.node_id: [] for node in nodes},
        approved_capabilities=["descriptive_analytics", "knowledge_search"],
        source_binding_id="sales_smoke",
        required_evidence_ids=["fact", "citation"],
        max_calls=2,
        max_elapsed_ms=1_000,
    )


def _context() -> EvidenceAssemblyContext:
    return EvidenceAssemblyContext(
        plan_id="plan-1",
        permission_scope="analyst",
        entity_refs=["product-1"],
        period_start=date(2020, 1, 1),
        period_end=date(2020, 12, 31),
    )


def _envelope(
    *,
    node_id: str,
    tool_name: str,
    payload: dict,
    data_as_of: datetime | None = datetime(2020, 12, 31, tzinfo=UTC),
    permission_scope: str = "analyst",
    entity_refs: list[str] | None = None,
    period_start: date | None = date(2020, 1, 1),
    period_end: date | None = date(2020, 12, 31),
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        tool_call_id=f"call-{node_id}",
        agent_run_id="run-1",
        context_packet_id="packet-1",
        node_id=node_id,
        tool_name=tool_name,
        status="ok",
        source_versions={"source": "v1"},
        data_as_of=data_as_of,
        permission_scope=permission_scope,
        entity_refs=entity_refs or ["product-1"],
        period_start=period_start,
        period_end=period_end,
        payload=payload,
    )


def test_assembler_separates_data_facts_from_citations_and_covers_requirements() -> None:
    result = PlanExecutionResult(
        execution_id="execution-1",
        envelopes=[
            _envelope(
                node_id="analytics",
                tool_name="descriptive_analytics",
                payload={"result": {"kpis": [{"id": "sales", "value": 100}]}},
            ),
            _envelope(
                node_id="knowledge",
                tool_name="knowledge_search",
                payload={"citations": [{"file_id": "f1", "text": "手册摘录"}]},
            ),
        ],
    )

    bundle = EvidenceAssembler().assemble(_plan(), result, _context())

    assert {item.item_type for item in bundle.items} == {"fact_payload", "knowledge_excerpt"}
    assert bundle.requirement_coverage == {"fact": "covered", "citation": "covered"}
    assert all(item.content_hash for item in bundle.items)


def test_assembler_excludes_unknown_freshness_and_invalid_citation_or_scope() -> None:
    result = PlanExecutionResult(
        execution_id="execution-1",
        envelopes=[
            _envelope(
                node_id="analytics",
                tool_name="descriptive_analytics",
                payload={"result": {"kpis": []}},
                data_as_of=None,
            ),
            _envelope(
                node_id="knowledge",
                tool_name="knowledge_search",
                payload={"citations": [{"text": "缺少文件来源"}]},
            ),
            _envelope(
                node_id="knowledge",
                tool_name="knowledge_search",
                payload={"citations": [{"file_id": "f2", "text": "跨期间"}]},
                entity_refs=["product-2"],
            ),
        ],
    )

    bundle = EvidenceAssembler().assemble(_plan(), result, _context())

    assert bundle.items == []
    assert bundle.requirement_coverage == {"fact": "missing", "citation": "missing"}
