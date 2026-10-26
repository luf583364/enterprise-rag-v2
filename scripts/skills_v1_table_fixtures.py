"""Small synthetic business oracles shared by deterministic and real Agent probes."""
from io import BytesIO
from datetime import datetime
from openpyxl import Workbook


def tables(case):
    if case == "sales_logistics":
        return [[("订单号", "客户", "产品", "承运商", "发货日期"),
                 ("SO1001", "华东测试客户", "PP-A", None, None), ("SO1002", "华南测试客户", "PP-B", None, None),
                 ("SO1003", "华北测试客户", "PP-A", None, None), ("SO1004", "西南测试客户", "PP-C", None, None)],
                [("订单号", "承运商", "发货日期"), ("SO1003", "德邦物流", datetime(2025, 6, 18)),
                 ("SO1001", "顺丰物流", datetime(2025, 6, 16)), ("SO1002", "京东物流", datetime(2025, 6, 17))]]
    base = [("Order", "Line", "Amount"), ("001", "a", 0), ("001", "a", 0),
            ("002", "b", 20), (None, "a", 30), ("009", "a", 40), ("3", "c", 50)]
    source = [("Code", "Item", "Value"), ("001", "a", 0), ("002", "b", 21),
              ("002", "b", 22), ("008", "a", 80), (None, "a", 90), (3, "c", 50)]
    if case == "concat":
        return [base, source, [("Code", "Item", "Extra"), ("010", "x", False)]]
    if case == "multi_enrich":
        return [base, source, [("Code", "Item", "Name"), ("001", "a", "Alpha"), ("3", "c", "Gamma")]]
    if case == "reconcile":
        return [base, source]
    if case == "reconcile_mixed":
        return [base + [("004", "d", 0), ("005", "e", 50)],
                source + [("004", "d", 0), ("005", "e", 51)]]
    raise ValueError("unknown synthetic case")


def workbook(case, index):
    book = Workbook()
    sheet = book.active
    sheet.title = "Data"
    for row in tables(case)[index]:
        sheet.append((*row, "UNSELECTED_SENTINEL"))
    if case == "sales_logistics" and index == 1:
        for row in range(2, 5):
            sheet.cell(row, 3).number_format = "yyyy-mm-dd"
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def plan(case, refs):
    from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
    if case == "sales_logistics":
        return OfficeWorkbookPlanV1.model_validate({
            "operation": "enrich", "write_mode": "fill_empty", "inputs": [
                {"source_id": ref, "role": "baseline" if i == 0 else "source", "sheet": "Data",
                 "header_row": 1, "first_row": 2, "last_row": len(rows), "first_column": 1, "last_column": len(rows[0])}
                for i, (ref, rows) in enumerate(zip(refs, tables(case), strict=True))],
            "keys": [{"source_id": refs[1], "baseline_column": "订单号", "source_column": "订单号"}],
            "columns": [{"source_id": refs[1], "source_column": name, "output_column": name} for name in ("承运商", "发货日期")],
        })
    operation = "reconcile" if case == "reconcile_mixed" else "enrich" if case == "multi_enrich" else case
    result = {"operation": operation,
              "inputs": [{"source_id": ref, "role": "baseline" if i == 0 else "source",
                          "sheet": "Data", "header_row": 1, "first_row": 2,
                          "last_row": len(rows), "first_column": 1, "last_column": 3}
                         for i, (ref, rows) in enumerate(zip(refs, tables(case), strict=True))]}
    if case == "concat":
        result["columns"] = [{"source_id": ref, "source_column": column, "output_column": {"Code": "Order", "Item": "Line", "Value": "Amount"}.get(column, column)}
                             for ref, rows in zip(refs, tables(case), strict=True) for column in rows[0]]
    else:
        result["keys"] = [{"source_id": ref, "baseline_column": a, "source_column": b}
                          for ref in refs[1:] for a, b in (("Order", "Code"), ("Line", "Item"))]
        result["columns"] = [{"source_id": refs[1], "source_column": "Value", "output_column": "SourceAmount",
                              **({"baseline_column": "Amount"} if operation == "reconcile" else {})}]
        if case == "multi_enrich":
            result["columns"].append({"source_id": refs[2], "source_column": "Name", "output_column": "Name"})
    return OfficeWorkbookPlanV1.model_validate(result)


def assert_primary(case, table):
    base = tables(case)[0]
    if case == "sales_logistics":
        by_order = {row[0]: row[1:] for row in tables(case)[1][1:]}
        wanted = [(*row[:3], *by_order.get(row[0], (None, None))) for row in base[1:]]
    elif case == "concat":
        wanted = [(*row, None) for row in base[1:]] + [(*row, None) for row in tables(case)[1][1:]] + [("010", "x", None, False)]
    elif case == "multi_enrich":
        wanted = [(*row, 0 if row[0] == "001" else None,
                   "Alpha" if row[0] == "001" else "Gamma" if row[0] == "3" else None) for row in base[1:]]
    else:
        wanted = base[1:]
    actual = [tuple(cell.python_value() for cell in row.cells) for row in table.rows]
    assert actual == wanted, (actual, wanted)
    assert all(type(a) is type(b) for x, y in zip(actual, wanted, strict=True) for a, b in zip(x, y, strict=True))


def deterministic_check(case, refs=None):
    from app.tests.test_office_workbook_execution import sources_for, run
    refs = refs or [f"fixture-{i}" for i in range(len(tables(case)))]
    selected = plan(case, refs)
    raw = [workbook(case, i) for i in range(len(refs))]
    verified, inspection, _, _ = run(selected, sources_for(selected.inputs, raw))
    assert_primary(case, inspection.tables[0])
    codes = {i.code for i in inspection.issues}
    if case == "sales_logistics":
        assert (verified.output_rows, verified.matched_count, verified.changed_count, verified.unresolved_count) == (4, 3, 6, 1)
    elif case != "concat":
        assert {"duplicate_key", "empty_key"} <= codes
        if case in {"reconcile", "reconcile_mixed"}:
            assert "key_type_mismatch" in codes
        if case == "reconcile_mixed":
            assert "value_difference" in codes and verified.matched_count == 2
            differences = [i for i in inspection.issues if i.code == "value_difference"]
            assert len(differences) == 1 and len(differences[0].rows) == 2
    return {"summary": {"input_rows": inspection.input_rows, "output_rows": inspection.output_rows,
                        "matched_count": verified.matched_count, "changed_count": verified.changed_count,
                        "unresolved_count": verified.unresolved_count},
            "issue_codes": sorted(codes), "tables": inspection.tables,
            "independent_primary_oracle": True}
