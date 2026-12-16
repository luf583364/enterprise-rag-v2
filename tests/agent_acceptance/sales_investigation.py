"""Run the fixed synthetic C4/C5 acceptance example. No live inputs or runtime registration."""

from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from uuid import uuid4

from openpyxl import load_workbook
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.domain.analytics.order_reconciliation import (  # noqa: E402
    OrderRow,
    reconcile_orders,
    verify_reconciliation,
)
from app.domain.analytics.sales_investigation import (  # noqa: E402
    investigate_sales,
    require_brief_access,
)
from app.domain.ingestion.parsers.csv_parser import CsvParser  # noqa: E402
from app.domain.query_routing.hashing import canonical_sha256  # noqa: E402
from app.domain.reporting.render_model import ReportRenderModel  # noqa: E402
from app.domain.retrieval.vector_store_port import VectorRecord  # noqa: E402
from app.infrastructure.reporting.xlsx_renderer import (  # noqa: E402
    XlsxReportRenderer,
    XlsxRenderLimitExceeded,
)
from app.infrastructure.vector.memory_store import InMemoryVectorStore  # noqa: E402
from app.tests.test_order_reconciliation import reconciliation_case  # noqa: E402
from app.tests.test_sales_investigation import evidence_for  # noqa: E402

CSV = Path(__file__).parent / "fixtures/report_work_modes/reconciliation_sales.csv"
STATUS = {
    "matched": "一致",
    "amount_mismatch": "金额不同",
    "attachment_only": "仅附件",
    "system_only": "仅系统",
    "ambiguous": "重复键待核",
}


def verify_sources():
    scope, control, system = reconciliation_case()
    scope = scope.model_copy(
        update={"attachment_hash": sha256(CSV.read_bytes()).hexdigest()}
    )
    document = CsvParser().parse(
        str(CSV),
        file_id=scope.attachment_ref,
        file_name=CSV.name,
        content_type="text/csv",
    )
    header, *body = document.tables[0].raw_matrix
    assert header == ["order_id", "sale_date", "sales_amount_cny"]
    rows = tuple(
        OrderRow(
            order_id=key,
            sale_date=date.fromisoformat(day),
            amount_fen=int(amount) * 100,
            evidence_id=f"attachment-{i}",
        )
        for i, (key, day, amount) in enumerate(body)
    )
    assert rows == control.rows
    attachment = control.model_copy(update={"scope": scope, "rows": rows})
    system = system.model_copy(update={"scope": scope})
    comparison = reconcile_orders(attachment, system, current=scope)
    verify_reconciliation(comparison, attachment, system, current=scope)
    assert [line.status for line in comparison.lines] == [
        "matched",
        "amount_mismatch",
        "system_only",
        "attachment_only",
        "ambiguous",
    ]
    assert [line.delta_fen for line in comparison.lines] == [
        0,
        1_000_000,
        None,
        None,
        None,
    ]

    # Retrieve only the synthetic clause. No attachment or order values enter this query.
    sales, rule, approval = evidence_for(comparison)
    lineage = rule.lineage
    where = {
        "kb_id": lineage.kb_id,
        "enabled": True,
        "revision_id": lineage.document_revision_id,
    }
    records = [
        VectorRecord(
            id=lineage.chunk_id,
            text=rule.text,
            metadata={**where, "file_id": lineage.document_id},
        ),
        VectorRecord(
            id="old",
            text="月结前逐笔复核订单差异，旧条款。",
            metadata={**where, "file_id": "old", "enabled": False},
        ),
    ]

    def unique_clause(*extra):
        store = InMemoryVectorStore()
        store.upsert(lineage.kb_release_id, [*records, *extra])
        hits = store.query(
            lineage.kb_release_id, "月结前如何复核订单差异？", top_k=2, where=where
        )
        if len(hits) != 1:
            raise ValueError("CLAUSE_REVIEW_REQUIRED")
        record = hits[0].record
        assert record.id == lineage.chunk_id
        assert record.metadata["file_id"] == lineage.document_id
        assert canonical_sha256(record.text) == lineage.content_hash
        return rule.model_copy(update={"text": record.text})

    brief = investigate_sales(comparison, sales, unique_clause(), current=approval)
    with pytest.raises(ValueError, match="CLAUSE_REVIEW_REQUIRED"):
        unique_clause(
            VectorRecord(
                id="conflict",
                text="月结前无需复核订单差异。",
                metadata={**where, "file_id": "conflicting-policy"},
            )
        )
    assert (
        brief.current_cny,
        brief.previous_cny,
        brief.change_cny,
        brief.rate_percent,
    ) == (2100000, 2400000, -300000, Decimal("-12.5"))
    assert brief.gap_cny == 0 and brief.exception_keys == 4
    return comparison, brief, approval


def workbook_model(brief, *, comparison=None):
    """Project the frozen fixture facts into the repository's existing workbook layout."""
    detail = comparison is not None
    digest = comparison.result_hash if detail else canonical_sha256(brief)
    month = brief.month
    period = f"{month.year} 年 {month.month} 月"
    prior = f"{brief.previous_month.year} 年 {brief.previous_month.month} 月"
    difference = f"附件减模拟系统为 {brief.gap_cny:,.2f} 元，共有 {brief.exception_keys} 个订单号待核。"
    if detail:
        title = "逐笔对账核对表"
        label = "核对人员"
        summary = (
            f"附件 {comparison.attachment_count} 行，模拟系统 {comparison.system_count} 行。"
            f"{difference}\n"
            "每条原始记录单列一行。差额只在唯一配对的附件行列示，按附件减系统计算。"
        )
        columns = [
            "订单号",
            "分类",
            "来源",
            "销售日期",
            "金额（元）",
            "差额金额（元）",
            "依据",
        ]
        rows = []
        for line in comparison.lines:
            for name, side in (("附件", line.attachment), ("模拟系统", line.system)):
                for item in side:
                    delta = line.delta_fen if name == "附件" else None
                    rows.append(
                        [
                            line.order_id,
                            STATUS[line.status],
                            name,
                            item.sale_date,
                            Decimal(item.amount_fen).scaleb(-2),
                            Decimal(delta).scaleb(-2) if delta is not None else None,
                            item.evidence_id,
                        ]
                    )
        limitations = ["重复订单号不自动配对。单边记录、未配对差额均不作零元处理。"]
        kpis = [
            ("附件合计（元）", brief.attachment_cny),
            ("系统合计（元）", brief.current_cny),
        ]
    else:
        title = "总经理简报 · 销售变化与订单差异"
        label = "总经理"
        rate = (
            f"环比 {brief.rate_percent:+.1f}%"
            if brief.rate_percent is not None
            else "基期非正，未计算变化率"
        )
        lineage = brief.clause.lineage
        summary = (
            f"{period}销售额较上月变动 {brief.change_cny:+,.2f} 元，{rate}。\n"
            f"{difference}\n"
            f"模拟制度{brief.clause.locator}要求{brief.clause.text}"
        )
        columns = ["项目", "期间", "金额（元）", "核对依据"]
        rows = [
            ["销售额", prior, brief.previous_cny, brief.receipt_id],
            ["销售额", period, brief.current_cny, brief.receipt_id],
            ["订单明细汇总", period, brief.current_cny, brief.system_coverage_id],
            ["附件汇总", period, brief.attachment_cny, brief.attachment_coverage_id],
            [
                "附件减系统",
                period,
                brief.gap_cny,
                f"{brief.attachment_coverage_id} / {brief.system_coverage_id}",
            ],
            [
                "模拟月结制度",
                brief.clause.locator,
                None,
                f"{lineage.kb_release_id} / {lineage.document_revision_id} / {brief.clause.evidence_id}",
            ],
        ]
        kpis = [
            ("本期销售额（元）", brief.current_cny),
            ("上期销售额（元）", brief.previous_cny),
            ("增减额（元）", brief.change_cny),
        ]
        limitations = [
            "订单差异尚未核清，不能据此解释销售变化或认定客户流失。",
            "建议先核对差异订单，再结合客户采购和跟进记录核实原因。",
        ]
    return ReportRenderModel(
        schema_version=1,
        template_id="isolated-review",
        template_version="1",
        renderer_version="xlsx",
        render_input_hash=digest,
        report=dict(
            report_id=digest[:16],
            report_type="isolated-review",
            title=f"{title}（合成演示）",
            subtitle=label,
            period_label=period,
            period_start=month,
            period_end=month.replace(day=monthrange(month.year, month.month)[1]),
            data_as_of=brief.data_as_of,
            source_name="合成附件和模拟系统"
            if detail
            else "模拟月报、对账结果与示例制度",
            source_version=digest[:12],
            snapshot_content_hash=digest,
            report_created_at=datetime.now().astimezone(),
            report_created_by="隔离验证",
            report_created_by_role="验收人员",
        ),
        executive_summary=dict(narrative=summary, limitations=limitations),
        kpis=[
            dict(
                metric_id=f"amount-{i}",
                label=name,
                raw_decimal_string=str(value),
                display_value=str(value),
                unit="元",
            )
            for i, (name, value) in enumerate(kpis)
        ],
        tables=[]
        if detail
        else [
            dict(
                table_id="controls",
                title="金额及制度依据",
                columns=columns,
                rows=rows,
                total_rows=len(rows),
            )
        ],
        detail=dict(
            available=detail,
            columns=columns if detail else [],
            rows=rows if detail else [],
            frozen_row_count=len(rows) if detail else 0,
        ),
        lineage=dict(source_template_id="isolated-review", source_template_version="1"),
    )


def render_brief(brief, *, current, reader, verified_hash, renderer):
    require_brief_access(
        brief, current=current, reader=reader, verified_hash=verified_hash
    )
    return renderer.render(workbook_model(brief), include_technical_lineage=False)


def main():
    if not __debug__:
        raise RuntimeError("Verification requires enabled assertions")
    result, brief, approval = verify_sources()
    digest = canonical_sha256(brief)
    renderer = XlsxReportRenderer()
    detail = renderer.render(
        workbook_model(brief, comparison=result), include_technical_lineage=False
    )
    with pytest.raises(XlsxRenderLimitExceeded):
        render_brief(
            brief,
            current=approval,
            reader="manager",
            verified_hash=digest,
            renderer=XlsxReportRenderer(max_rows=1),
        )
    with pytest.raises(PermissionError):
        render_brief(
            brief,
            current=approval.model_copy(update={"permitted": False}),
            reader="manager",
            verified_hash=digest,
            renderer=renderer,
        )
    summary = render_brief(
        brief,
        current=approval,
        reader="manager",
        verified_hash=digest,
        renderer=renderer,
    )
    for payload in (detail, summary):
        book = load_workbook(BytesIO(payload))
        assert not any(
            c.data_type == "f" for sheet in book for row in sheet for c in row
        )
        if payload is detail:
            lines = list(book["订单明细"].values)[1:]
            assert len(lines) == 8 and {r[1] for r in lines} == set(STATUS.values())
            assert {r[-1] for r in lines} == set(result.evidence_ids[2:])
            assert [
                sum(r[4] for r in lines if r[2] == side)
                for side in ("附件", "模拟系统")
            ] == [2100000, 2100000]
            assert [r[5] for r in lines if r[5] is not None] == [0, 10000]
        else:
            assert "订单明细" not in book.sheetnames
            text = "\n".join(
                str(c.value) for sheet in book for row in sheet for c in row
            )
            assert all(line.order_id not in text for line in result.lines)
            assert all(
                value in text
                for value in (brief.clause.text, "12.5%", "4 个订单号", "不能据此解释")
            )
            assert [book["报告摘要"][cell].value for cell in ("A12", "C12", "E12")] == [
                2100000,
                2400000,
                -300000,
            ]
        book.close()
    output = ROOT / ".tmp/verification/si" / uuid4().hex[:8]
    output.mkdir(parents=True)
    for name, data in (("reconciliation.xlsx", detail), ("brief.xlsx", summary)):
        (output / name).write_bytes(data)
        print(name, sha256(data).hexdigest())
    print(output)


if __name__ == "__main__":
    main()
