from __future__ import annotations

from types import SimpleNamespace

from app.application.document_table_data_view_projector_v1 import (
    DocumentTableDataViewProjectorV1,
)


def _evidence_item(
    evidence_id: str,
    *,
    row_id: str,
    method: str,
    quantity: str,
):
    content = SimpleNamespace(
        text=(
            "table_title: 销售记录\n"
            "headers: 成交方式 / 数量\n"
            f"row: 成交方式={method}; 数量={quantity}"
        ),
        file_id="file-sales",
        table_id="sheet-sales",
        row_id=row_id,
        retrieval_score=0.9,
    )
    return SimpleNamespace(
        evidence_id=evidence_id,
        candidate=SimpleNamespace(content=content),
    )


def test_projects_admitted_canonical_rows_into_a_verified_data_view() -> None:
    evidence = SimpleNamespace(
        items=(
            _evidence_item(
                "evidence-row-1",
                row_id="r1",
                method="FOB宁波",
                quantity="56",
            ),
            _evidence_item(
                "evidence-row-2",
                row_id="r2",
                method="FOB宁波",
                quantity="140",
            ),
        )
    )
    directive = SimpleNamespace(
        requested_output_shapes=("answer", "table"),
        resolved_query="列出销售记录",
    )
    snapshot = SimpleNamespace(
        evidence_refs=(
            SimpleNamespace(evidence_id="evidence-row-1"),
            SimpleNamespace(evidence_id="evidence-row-2"),
        )
    )

    views = DocumentTableDataViewProjectorV1().project(
        directive,
        evidence,
        snapshot,
    )

    assert len(views) == 1
    view = views[0]
    assert view.title_key == "销售记录"
    assert [column.label_key for column in view.columns] == ["成交方式", "数量"]
    assert [[cell.value for cell in row.cells] for row in view.rows] == [
        ["FOB宁波", "56"],
        ["FOB宁波", "140"],
    ]
    assert view.rows[0].cells[0].evidence_ids == ("evidence-row-1",)
    assert view.rows[1].cells[0].evidence_ids == ("evidence-row-2",)


def test_internal_row_ids_preserve_natural_source_order_when_sorted_downstream() -> None:
    evidence = SimpleNamespace(
        items=(
            _evidence_item("evidence-row-10", row_id="r10", method="FOB宁波", quantity="10"),
            _evidence_item("evidence-row-2", row_id="r2", method="FOB宁波", quantity="2"),
            _evidence_item("evidence-row-1", row_id="r1", method="FOB宁波", quantity="1"),
        )
    )
    directive = SimpleNamespace(
        requested_output_shapes=("answer", "table"),
        resolved_query="查询牌号 Y40 的记录，输出成交方式、数量。",
    )
    snapshot = SimpleNamespace(
        evidence_refs=tuple(
            SimpleNamespace(evidence_id=evidence_id)
            for evidence_id in ("evidence-row-10", "evidence-row-2", "evidence-row-1")
        )
    )

    view = DocumentTableDataViewProjectorV1().project(directive, evidence, snapshot)[0]
    downstream_sorted = sorted(view.rows, key=lambda row: row.row_id)

    assert [row.row_id.split("-")[3] for row in view.rows] == ["0001", "0002", "0003"]
    assert [row.cells[1].value for row in downstream_sorted] == ["1", "2", "10"]


def test_projects_runtime_wide_excel_rows_with_requested_columns() -> None:
    headers = (
        "采购款申请 / 销售 / 工厂 / 客户 / TERMS TT/LC / 成交方式 / 备注 / "
        "合同号 / 报关合同号 / 发票号 / 提单号 / 装船日期 / 牌号 / 数量 / "
        "销售单价 USD / 销售总额 USD / 采购单价 USD / 采购总额 USD / "
        "交期 / 人民币 / 9710"
    )

    def runtime_item(evidence_id: str, quantity: str):
        content = SimpleNamespace(
            text=(
                f"headers: {headers}\n"
                "row: 采购款申请=26-7-22发李蝶申请; 销售=秦; 工厂=宁波二期; "
                "客户=STAVIAN; TERMS TT/LC=LC AS; 成交方式=FOB宁波; 备注=已上传; "
                "合同号=HT-1; 报关合同号=BC-1; 发票号=INV-1; 提单号=BL-1; "
                f"装船日期=46223; 牌号=T03; 数量={quantity}; 销售单价 USD=1275; "
                "销售总额 USD=71400; 采购单价 USD=1273; 采购总额 USD=71288; "
                "交期=46173; 人民币=9800; 9710="
            ),
            file_id="sales-orders",
            file_name="7.22采购款.xlsx",
            table_id="sales-orders:Sheet1",
            row_id=None,
            retrieval_score=0.9,
        )
        return SimpleNamespace(
            evidence_id=evidence_id,
            candidate=SimpleNamespace(content=content),
        )

    evidence = SimpleNamespace(
        items=(
            runtime_item("evidence-row-1", "56"),
            runtime_item("evidence-row-2", "140"),
        )
    )
    directive = SimpleNamespace(
        requested_output_shapes=("answer", "table"),
        resolved_query=(
            "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、"
            "采购单价、采购总额、交期。"
        ),
    )
    snapshot = SimpleNamespace(
        evidence_refs=(
            SimpleNamespace(evidence_id="evidence-row-1"),
            SimpleNamespace(evidence_id="evidence-row-2"),
        )
    )

    views = DocumentTableDataViewProjectorV1().project(directive, evidence, snapshot)

    assert len(views) == 1
    assert views[0].title_key == "7.22采购款"
    assert [column.label_key for column in views[0].columns] == [
        "成交方式",
        "数量",
        "销售单价 USD",
        "销售总额 USD",
        "采购单价 USD",
        "采购总额 USD",
        "交期",
    ]
    assert [cell.value for cell in views[0].rows[0].cells] == [
        "FOB宁波",
        "56",
        "1275",
        "71400",
        "1273",
        "71288",
        "2026-05-31",
    ]


def test_projects_canonical_table_when_query_did_not_request_a_table() -> None:
    evidence = SimpleNamespace(
        items=(
            _evidence_item(
                "evidence-row-1",
                row_id="r1",
                method="FOB宁波",
                quantity="56",
            ),
        )
    )
    directive = SimpleNamespace(
        requested_output_shapes=("answer",),
        resolved_query="Y40呢",
    )

    views = DocumentTableDataViewProjectorV1().project(
        directive,
        evidence,
        SimpleNamespace(evidence_refs=(SimpleNamespace(evidence_id="evidence-row-1"),)),
    )

    assert len(views) == 1
    assert [column.label_key for column in views[0].columns] == ["成交方式", "数量"]
    assert [[cell.value for cell in row.cells] for row in views[0].rows] == [["FOB宁波", "56"]]


def test_does_not_project_noncanonical_prose_as_a_table() -> None:
    directive = SimpleNamespace(
        requested_output_shapes=("answer",),
        resolved_query="Y40呢",
    )
    evidence = SimpleNamespace(
        items=(
            SimpleNamespace(
                evidence_id="evidence-prose-1",
                candidate=SimpleNamespace(
                    content=SimpleNamespace(
                        text="Y40 的采购情况需要结合合同与交期进一步分析。",
                        file_id="file-sales",
                        table_id=None,
                        row_id=None,
                        retrieval_score=0.9,
                    )
                ),
            ),
        )
    )

    views = DocumentTableDataViewProjectorV1().project(
        directive,
        evidence,
        SimpleNamespace(evidence_refs=(SimpleNamespace(evidence_id="evidence-prose-1"),)),
    )

    assert views == ()


def test_unadmitted_table_rows_cannot_select_the_projected_table() -> None:
    admitted = _evidence_item(
        "evidence-row-1",
        row_id="r1",
        method="FOB宁波",
        quantity="56",
    )
    competing = _evidence_item(
        "evidence-row-2",
        row_id="r2",
        method="CIF上海",
        quantity="999",
    )
    competing.candidate.content.text = (
        "table_title: Y40销售记录\n"
        "headers: 成交方式 / 数量\n"
        "row: 成交方式=CIF上海; 数量=999"
    )
    competing.candidate.content.table_id = "sheet-y40"
    directive = SimpleNamespace(
        requested_output_shapes=("answer",),
        resolved_query="Y40呢",
    )

    views = DocumentTableDataViewProjectorV1().project(
        directive,
        SimpleNamespace(items=(competing, admitted)),
        SimpleNamespace(evidence_refs=(SimpleNamespace(evidence_id="evidence-row-1"),)),
    )

    assert len(views) == 1
    assert views[0].title_key == "销售记录"
    assert [[cell.value for cell in row.cells] for row in views[0].rows] == [["FOB宁波", "56"]]


def test_projects_a_single_verified_row_when_table_shape_was_requested() -> None:
    evidence = SimpleNamespace(
        items=(
            _evidence_item(
                "evidence-row-1",
                row_id="r1",
                method="FOB宁波",
                quantity="56",
            ),
        )
    )
    directive = SimpleNamespace(
        requested_output_shapes=("answer", "table"),
        resolved_query="查询该牌号的销售记录",
    )
    snapshot = SimpleNamespace(evidence_refs=(SimpleNamespace(evidence_id="evidence-row-1"),))

    views = DocumentTableDataViewProjectorV1().project(
        directive,
        evidence,
        snapshot,
    )

    assert len(views) == 1
    assert len(views[0].rows) == 1
