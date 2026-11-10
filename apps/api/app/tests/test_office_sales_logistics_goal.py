from datetime import datetime
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.domain.skill_runtime.workbook import (
    OfficeWorkbookPlanV1,
    OfficeWorkbookColumnV1,
    OfficeWorkbookKeyV1,
)
from app.infrastructure.office_workbook_execution import (
    inspect_workbook_candidate,
    workbook_projections,
    bind_workbook,
)
from app.application.analysis.office_workbook_verification import (
    verify_workbook,
    WorkbookVerificationError,
)
from app.tests.test_office_workbook_execution import xlsx, selection, sources_for, run


def sales_logistics_case():
    sales = xlsx(
        ["订单号", "客户", "产品", "承运商", "发货日期"],
        [
            ("SO1001", "华东测试客户", "PP-A", None, None),
            ("SO1002", "华南测试客户", "PP-B", None, None),
            ("SO1003", "华北测试客户", "PP-A", None, None),
            ("SO1004", "西南测试客户", "PP-C", None, None),
        ],
    )
    logistics = xlsx(
        ["订单号", "承运商", "发货日期"],
        [
            ("SO1003", "德邦物流", datetime(2025, 6, 18)),
            ("SO1001", "顺丰物流", datetime(2025, 6, 16)),
            ("SO1002", "京东物流", datetime(2025, 6, 17)),
        ],
        {(i, 3): "yyyy-mm-dd" for i in range(2, 5)},
    )
    plan = OfficeWorkbookPlanV1(
        operation="enrich",
        write_mode="fill_empty",
        inputs=(selection("sales", 5, 4, "baseline"), selection("logistics", 3, 3)),
        keys=(
            OfficeWorkbookKeyV1(
                baseline_column="订单号", source_id="logistics", source_column="订单号"
            ),
        ),
        columns=tuple(
            OfficeWorkbookColumnV1(source_id="logistics", source_column=name, output_column=name)
            for name in ("承运商", "发货日期")
        ),
    )
    return plan, (sales, logistics), sources_for(plan.inputs, (sales, logistics))


def test_sales_goal_is_four_rows_three_matches_one_unmatched_and_six_cells():
    plan, raw, sources = sales_logistics_case()
    original_hashes = [sha256(data).hexdigest() for data in raw]
    verified, inspection, output, invocation = run(plan, sources)
    assert (
        verified.output_rows,
        verified.matched_count,
        verified.changed_count,
        verified.unresolved_count,
    ) == (4, 3, 6, 1)
    book = load_workbook(BytesIO(output))
    rows = list(book.worksheets[0].values)
    assert rows[1:] == [
        ("SO1001", "华东测试客户", "PP-A", "顺丰物流", datetime(2025, 6, 16)),
        ("SO1002", "华南测试客户", "PP-B", "京东物流", datetime(2025, 6, 17)),
        ("SO1003", "华北测试客户", "PP-A", "德邦物流", datetime(2025, 6, 18)),
        ("SO1004", "西南测试客户", "PP-C", None, None),
    ]
    assert book.worksheets[1].max_row > 1
    book.close()
    assert [sha256(data).hexdigest() for data in raw] == original_hashes
    # A readable, structurally valid file with the wrong carrier must still fail.
    tampered = load_workbook(BytesIO(output))
    tampered.worksheets[0]["D2"] = "错误物流"
    buffer = BytesIO()
    tampered.save(buffer)
    tampered.close()
    wrong = buffer.getvalue()
    with pytest.raises(WorkbookVerificationError):
        verify_workbook(
            plan,
            bind_workbook(plan, sources),
            workbook_projections(plan, sources),
            inspect_workbook_candidate(wrong, invocation),
            output_sha256=sha256(wrong).hexdigest(),
        )


def test_concat_can_be_technically_correct_but_does_not_meet_the_enrichment_goal():
    plan, raw, _ = sales_logistics_case()
    concat = OfficeWorkbookPlanV1(
        operation="concat", inputs=(selection("sales", 5, 4), selection("logistics", 3, 3))
    )
    verified, _, _, _ = run(concat, sources_for(concat.inputs, raw))
    assert (verified.output_rows, verified.matched_count, verified.changed_count) == (7, 0, 0)
    assert verified.output_rows != plan.inputs[0].last_row - plan.inputs[0].first_row + 1
