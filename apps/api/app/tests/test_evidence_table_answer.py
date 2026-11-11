import asyncio

import pytest

from app.application.orchestration.answer_service import AnswerResult
from app.application.conversation.chat_service import run_chat_stream
from app.domain.db.models import DbResultDTO
from app.domain.generation.evidence_table import render_evidence_table_answer
from app.domain.generation.structured_answers import render_structured_answer
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, ErrorEvent


def _row(
    row_id: str,
    item: str,
    risk: str,
    result: str,
    *,
    table_id: str = "agreement:t2",
    title: str = "二、签署前必须落地的十项事项",
    headers: str = "优先级 / 事项 / 现稿风险 / 必须取得的书面结果",
    priority: str = "P0",
    score: float = 0.9,
    file_name: str = "事业合伙人协议谈判与修改建议汇总.docx",
) -> EvidenceItem:
    return EvidenceItem(
        text=(
            f"table_title: {title}\n"
            f"headers: {headers}\n"
            f"row: 优先级={priority}; 事项={item}; 现稿风险={risk}; "
            f"必须取得的书面结果={result}"
        ),
        score=score,
        source_type="chunk",
        kb_id="default",
        file_id="agreement-docx",
        file_name=file_name,
        table_id=table_id,
        row_id=row_id,
    )


def _wide_sales_row(row_id: str, *, customer: str, quantity: str) -> EvidenceItem:
    headers = (
        "采购款申请",
        "销售",
        "工厂",
        "客户",
        "TERMS TT/LC",
        "成交方式",
        "备注",
        "合同号",
        "报关合同号",
        "发票号",
        "提单号",
        "装船日期",
        "牌号",
        "数量",
        "销售单价 USD",
        "销售总额 USD",
        "采购单价 USD",
        "采购总额 USD",
        "交期",
        "人民币",
        "9710",
    )
    values = (
        "26-7-22发李蝶申请",
        "秦",
        "宁波二期",
        customer,
        "LC AS",
        "FOB宁波",
        "已上传交单",
        f"HT-{row_id}",
        f"BC-{row_id}",
        f"INV-{row_id}",
        f"BL-{row_id}",
        "46223",
        "T03",
        quantity,
        "1275",
        "71400",
        "1273",
        "71288",
        "46173",
        "9800",
        "",
    )
    return EvidenceItem(
        text=(
            "table_title: T03 订单销售记录\n"
            f"headers: {' / '.join(headers)}\n"
            "row: "
            + "; ".join(
                f"{header}={value or '-'}" for header, value in zip(headers, values, strict=True)
            )
        ),
        score=0.9,
        source_type="chunk",
        kb_id="default",
        file_id="sales-orders",
        file_name="sales-orders.xlsx",
        table_id="sales:t03",
        row_id=row_id,
    )


def test_wide_sales_evidence_projects_requested_columns_as_markdown_table() -> None:
    rows = [
        _wide_sales_row("r1", customer="VINMAR", quantity="56"),
        _wide_sales_row("r2", customer="STAVIAN", quantity="140"),
    ]

    answer = render_evidence_table_answer(
        "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。",
        rows,
    )

    assert answer is not None
    assert (
        "| 成交方式 | 数量 | 销售单价 USD | 销售总额 USD | 采购单价 USD | 采购总额 USD | 交期 |"
        in answer
    )
    assert "| FOB宁波 | 56 | 1275 | 71400 | 1273 | 71288 | 2026-05-31 |" in answer
    assert "46173" not in answer
    assert "采购款申请" not in answer
    assert "headers:" not in answer
    assert "row:" not in answer


def test_runtime_excel_rows_without_title_or_row_id_still_render_requested_table() -> None:
    rows = []
    for row_id, customer, quantity in (
        ("r1", "VINMAR", "56"),
        ("r2", "STAVIAN", "140"),
    ):
        idealized = _wide_sales_row(row_id, customer=customer, quantity=quantity)
        runtime_text = "\n".join(idealized.text.splitlines()[1:]).replace("9710=-", "9710=")
        rows.append(idealized.model_copy(update={"text": runtime_text, "row_id": None}))

    answer = render_evidence_table_answer(
        "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。",
        rows,
    )

    assert answer is not None
    assert "根据知识库“sales-orders”" in answer
    assert (
        "| 成交方式 | 数量 | 销售单价 USD | 销售总额 USD | 采购单价 USD | 采购总额 USD | 交期 |"
        in answer
    )
    assert "headers:" not in answer
    assert "row:" not in answer


def test_runtime_excel_rows_fall_back_to_source_span_for_natural_order() -> None:
    rows = []
    for row_id, quantity in (("r10", "10"), ("r2", "2"), ("r1", "1")):
        item = _wide_sales_row(row_id, customer="STAVIAN", quantity=quantity)
        rows.append(
            item.model_copy(
                update={
                    "row_id": None,
                    "source_span": f"Sheet1:{row_id}",
                }
            )
        )

    answer = render_evidence_table_answer(
        "查询牌号 Y40 的订单记录，输出成交方式、数量、交期。",
        rows,
    )

    assert answer is not None
    assert answer.index("| FOB宁波 | 1 | 2026-05-31 |") < answer.index(
        "| FOB宁波 | 2 | 2026-05-31 |"
    )
    assert answer.index("| FOB宁波 | 2 | 2026-05-31 |") < answer.index(
        "| FOB宁波 | 10 | 2026-05-31 |"
    )


def test_complete_docx_table_is_rendered_with_every_source_column_in_natural_row_order():
    rows = [
        _row("r10", "争议解决", "管辖约定不匹配", "区分劳动仲裁与民商事管辖", priority="P1"),
        _row("r2", "固定薪酬", "只写按劳动合同发放", "写明月薪、构成和生效日期"),
        _row("r1", "签约主体", "公司主体不一致", "统一三方签约或承担连带责任"),
    ]

    answer = render_evidence_table_answer("签署前必须落地的事项分别是哪些？", rows)

    assert answer is not None
    assert "| 优先级 | 事项 | 现稿风险 | 必须取得的书面结果 |" in answer
    assert "| P0 | 签约主体 | 公司主体不一致 | 统一三方签约或承担连带责任 |" in answer
    assert answer.index("| P0 | 签约主体") < answer.index("| P0 | 固定薪酬")
    assert answer.index("| P0 | 固定薪酬") < answer.index("| P1 | 争议解决")


def test_cell_semicolons_do_not_break_column_correspondence():
    rows = [
        _row("r1", "签约主体", "主体不一致; 付款主体不明", "三方签约; 公司承担连带责任"),
        _row("r2", "固定薪酬", "金额不明", "写明工资; 绩效; 社保基数"),
    ]

    answer = render_evidence_table_answer("十项事项有哪些？", rows)

    assert answer is not None
    assert "主体不一致; 付款主体不明" in answer
    assert "写明工资; 绩效; 社保基数" in answer


@pytest.mark.parametrize("file_name", ["source.docx", "source.pdf", "source.xlsx"])
def test_canonical_table_text_contract_is_source_format_independent(file_name: str):
    rows = [
        _row("r1", "签约主体", "主体不一致", "统一签约", file_name=file_name),
        _row("r2", "固定薪酬", "金额不明", "写明金额", file_name=file_name),
    ]

    answer = render_evidence_table_answer("签署前事项有哪些？", rows)

    assert answer is not None
    assert "| P0 | 签约主体 | 主体不一致 | 统一签约 |" in answer


def test_best_query_matching_table_is_selected_without_mixing_table_ids():
    target = [
        _row("r1", "签约主体", "主体不一致", "统一签约", score=0.8),
        _row("r2", "固定薪酬", "金额不明", "写明金额", score=0.8),
    ]
    other = [
        _row(
            "r1",
            "补充协议",
            "缺少核心权利义务",
            "与主协议同时签署",
            table_id="agreement:t11",
            title="七、建议形成的最终文件包",
            headers="优先级 / 事项 / 现稿风险 / 必须取得的书面结果",
            score=0.99,
        ),
        _row(
            "r2",
            "利润附件",
            "无",
            "盖章",
            table_id="agreement:t11",
            title="七、建议形成的最终文件包",
            headers="优先级 / 事项 / 现稿风险 / 必须取得的书面结果",
            score=0.99,
        ),
    ]

    answer = render_evidence_table_answer("签署前必须落地的十项事项有哪些？", other + target)

    assert answer is not None
    assert "签约主体" in answer
    assert "利润附件" not in answer


def test_explicit_table_request_can_render_a_title_with_low_query_overlap():
    rows = [
        _row("r1", "签约主体", "主体不一致", "统一签约"),
        _row("r2", "固定薪酬", "金额不明", "写明金额"),
    ]

    answer = render_evidence_table_answer("把检索结果用表格展示", rows)

    assert answer is not None
    assert "| 优先级 | 事项 |" in answer


def test_non_tabular_or_incomplete_evidence_falls_back():
    rows = [
        _row("r1", "签约主体", "主体不一致", "统一签约"),
        _row("r2", "固定薪酬", "金额不明", "写明金额"),
    ]
    inconsistent = _row(
        "r2",
        "固定薪酬",
        "金额不明",
        "写明金额",
        headers="优先级 / 事项 / 不同列 / 必须取得的书面结果",
    )

    assert render_evidence_table_answer("介绍一下签约主体", rows) is None
    assert render_evidence_table_answer("事项有哪些？", rows[:1]) is None
    assert render_evidence_table_answer("事项有哪些？", [rows[0], inconsistent]) is None


def test_structured_answer_registry_uses_generic_evidence_table_fallback():
    rows = [
        _row("r1", "签约主体", "主体不一致", "统一签约"),
        _row("r2", "固定薪酬", "金额不明", "写明金额"),
    ]

    result = render_structured_answer("签署事业合伙人协议前必须落地的十项事项分别是哪些？", rows)

    assert result is not None
    assert result.strategy_id == "structured_evidence_table"
    assert "| 优先级 | 事项 | 现稿风险 | 必须取得的书面结果 |" in result.text


def test_generic_strategy_does_not_bypass_specialized_performance_validation():
    rows = [
        _row("r1", "3K", "不完整性能列", "3500", title="表2 性能指标"),
        _row("r2", "6K", "不完整性能列", "3600", title="表2 性能指标"),
    ]

    result = render_structured_answer("GM3035性能指标有哪些？", rows)

    assert result is None


class _GeneratedListAnswerService:
    def __init__(self, items: list[EvidenceItem]) -> None:
        self._items = items

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        return AnswerResult(
            answer="1. 签约主体\n2. 固定薪酬",
            evidence=EvidencePack(query=query, items=self._items, vector_hits=len(self._items)),
            refused=False,
        )


class _EmptyDbService:
    def query(self, query: str, *, role=None, request_id=None) -> DbResultDTO:
        return DbResultDTO(query_meta={"query_id": "evidence-table-answer"})


def test_chat_path_does_not_use_retired_legacy_evidence_table_renderer():
    rows = [
        _row("r1", "签约主体", "主体不一致", "统一签约"),
        _row("r2", "固定薪酬", "金额不明", "写明金额"),
    ]

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="签署事业合伙人协议前必须落地的事项分别是哪些？",
                    kb_id="default",
                    stream=True,
                ),
                answer_service=_GeneratedListAnswerService(rows),
                db_service=_EmptyDbService(),
            )
        ]

    events = asyncio.run(_run())
    answer_text = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))

    assert "| 优先级 | 事项 | 现稿风险 | 必须取得的书面结果 |" not in answer_text
    assert next(event for event in events if isinstance(event, ErrorEvent)).code == (
        "document_rag_primary_runtime_missing"
    )
