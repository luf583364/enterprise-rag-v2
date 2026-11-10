"""Canonical KB table rows must reach Delivery through the fixed-E0 path."""

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.document_rag_primary_runtime import document_compatibility_text
from app.application.execution.fixed_e0_skill_plan_compiler import FixedE0SkillPlanCompiler
from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.fixed_e0_compile import KnowledgeSkillCompileRequestV2
from app.domain.skill_runtime.fixed_e0_primary import FixedE0PrimaryContextPacketV1
from app.tests.test_knowledge_skill_selected_scope import (
    NOW,
    _Retrieval,
    _Sources,
    _deliver,
    _runtime,
    _selected_packet,
)


HEADERS = (
    "成交方式",
    "数量",
    "销售单价 USD",
    "销售总额 USD",
    "采购单价 USD",
    "采购总额 USD",
    "交期",
)
QUERY = "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。"


def _table_packet():
    base = _selected_packet(("kb-default",))
    route = base.route_plan.model_copy(
        update={
            "query_resolution": base.route_plan.query_resolution.model_copy(
                update={"effective_query": QUERY}
            ),
            "goals": tuple(
                goal.model_copy(update={"standalone_query": QUERY})
                for goal in base.route_plan.goals
            ),
        }
    )
    routing = AnalysisDirectiveService().build(route)
    request = KnowledgeSkillCompileRequestV2.build(
        **{
            **base.compile_request.model_dump(exclude={"schema_version", "content_hash"}),
            "route_plan_hash": canonical_sha256(route),
        }
    )
    compilation = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(), _Sources(), True, clock=lambda: NOW
    ).compile(request)
    return FixedE0PrimaryContextPacketV1.build(
        **{
            **base.model_dump(exclude={"schema_version", "content_hash"}),
            "route_plan": route,
            "analysis_directive": routing.directive,
            "analysis_directive_decision": routing.decision,
            "compile_request": request,
            "compilation": compilation,
        }
    )


class _TableRetrieval(_Retrieval):
    def retrieve(self, query, kb, **kwargs):
        pack = super().retrieve(query, kb, **kwargs)
        template = pack.items[0]
        rows = []
        for number in range(1, 20):
            values = (
                "FOB宁波",
                str(number),
                "100",
                str(100 * number),
                "90",
                str(90 * number),
                "2026-09-10",
            )
            text = "table_title: 销售记录\nheaders: 牌号 / " + " / ".join(HEADERS)
            text += "\nrow: 牌号=T03; " + "; ".join(
                f"{header}={value}" for header, value in zip(HEADERS, values, strict=True)
            )
            rows.append(
                template.model_copy(
                    update={
                        "text": text,
                        "file_name": "销售记录.xlsx",
                        "table_id": "sales:Sheet1",
                        "row_id": f"r{number}",
                        "source_span": f"Sheet1:r{number}",
                        "knowledge_base_lineage": template.knowledge_base_lineage.model_copy(
                            update={
                                "chunk_id": f"sales-row-{number}",
                                "content_hash": canonical_sha256(text),
                            }
                        ),
                    }
                )
            )
        return pack.model_copy(update={"items": rows})


def test_fixed_e0_preserves_all_verified_table_cells_and_row_citations():
    runtime, membership = _runtime(_TableRetrieval())
    result = _deliver(runtime, _table_packet())
    view = result.delivery_artifact.answer_view
    tables = [block for block in view.blocks if block.kind == "data_table"]
    assert len(tables) == 1
    table = tables[0]
    assert tuple(column.label for column in table.columns) == HEADERS
    assert len(table.rows) == 19
    assert sum(len(row.cells) for row in table.rows) == 133
    citations = {item.citation_id: item for item in view.citations}
    assert len(citations) == len(membership.seen) == 19
    for number, row in enumerate(table.rows, start=1):
        assert tuple(cell.value for cell in row.cells) == (
            "FOB宁波",
            str(number),
            "100",
            str(100 * number),
            "90",
            str(90 * number),
            "2026-09-10",
        )
        row_citations = {citation for cell in row.cells for citation in cell.citation_ids}
        assert len(row_citations) == 1
        assert citations[next(iter(row_citations))].source_span == f"Sheet1:r{number}"
    assert "| FOB宁波 | 19 | 100 | 1900 | 90 | 1710 | 2026-09-10 |" in document_compatibility_text(
        view
    )


def test_fixed_e0_prose_stays_a_verified_text_answer():
    runtime, _ = _runtime(_Retrieval())
    result = _deliver(runtime, _selected_packet(("kb-default",)))
    view = result.delivery_artifact.answer_view
    assert not any(block.kind == "data_table" for block in view.blocks)
    assert (
        "Employees in kb-default are entitled to paid annual leave."
        in document_compatibility_text(view)
    )
    assert len(view.citations) == 1


def test_caption_only_headers_keep_evidence_without_presenting_false_column_mapping():
    class CaptionRetrieval(_Retrieval):
        def retrieve(self, query, kb, **kwargs):
            pack = super().retrieve(query, kb, **kwargs)
            template = pack.items[0]
            text = "table_title: Expense policy\nheaders: Expense policy / Expense policy#1\nrow: Expense policy=Beijing; Expense policy#1=500"
            item = template.model_copy(
                update={
                    "text": text,
                    "table_id": "policy-table",
                    "row_id": "r2",
                    "source_span": "p1:r2",
                    "knowledge_base_lineage": template.knowledge_base_lineage.model_copy(
                        update={
                            "chunk_id": "policy-row-2",
                            "content_hash": canonical_sha256(text),
                        }
                    ),
                }
            )
            return pack.model_copy(update={"items": [item]})

    runtime, _ = _runtime(CaptionRetrieval())
    result = _deliver(runtime, _selected_packet(("kb-default",)))
    view = result.delivery_artifact.answer_view
    assert not any(block.kind == "data_table" for block in view.blocks)
    assert len(view.citations) == 1
    assert "Beijing" in document_compatibility_text(view)
