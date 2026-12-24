from app.domain.context.attachment_query_strategy import select_attachment_query_strategy
import pytest


@pytest.mark.parametrize(
    "query", ["哪些客户贡献了变化？", "比较两个季度，合计多少？", "核验下降的前提，再说明原因"]
)
def test_collection_comparisons_require_full_source(query):
    assert select_attachment_query_strategy(query).strategy == "full_text"


def test_explicit_clause_locator_routes_to_targeted_retrieval() -> None:
    decision = select_attachment_query_strategy("请问第八条的违约责任怎么规定？")

    assert decision.strategy == "targeted"
    assert "ATTACHMENT_TARGETED_EXPLICIT_LOCATOR" in decision.reason_codes


def test_named_bounded_topic_routes_to_targeted_retrieval() -> None:
    decision = select_attachment_query_strategy("违约责任怎么规定？")

    assert decision.strategy == "targeted"
    assert "ATTACHMENT_TARGETED_BOUNDED_TOPIC" in decision.reason_codes


def test_explicit_heading_routes_to_targeted_retrieval() -> None:
    decision = select_attachment_query_strategy("标题：违约责任")

    assert decision.strategy == "targeted"
    assert decision.reason_codes == ("ATTACHMENT_TARGETED_EXPLICIT_HEADING",)


def test_full_document_request_outranks_clause_locator() -> None:
    decision = select_attachment_query_strategy("总结全文并重点分析第八条")

    assert decision.strategy == "full_text"
    assert "ATTACHMENT_FULL_TEXT_COMPOSITE_REQUEST" in decision.reason_codes


def test_ambiguous_attachment_request_stays_on_full_text() -> None:
    decision = select_attachment_query_strategy("帮我看看这个文件")

    assert decision.strategy == "full_text"
    assert decision.reason_codes == ("ATTACHMENT_FULL_TEXT_AMBIGUOUS_REQUEST",)


def test_chinese_and_arabic_article_numbers_are_normalized() -> None:
    chinese = select_attachment_query_strategy("第八条是什么")
    arabic = select_attachment_query_strategy("第8条是什么")

    assert chinese.strategy == arabic.strategy == "targeted"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("我传的表里，‘运费’和‘到站日期’两列各空了几格？就看这张表。", ("运费", "到站日期")),
        ("请统计附件中“工号”、“班组”和“负责人”分别有多少个空值？", ("工号", "班组", "负责人")),
        ("这张表的库存列有几个空白单元格？", ("库存",)),
        ("请统计工作表中「银行和网点」的空白数。", ("银行和网点",)),
        ('仅按附件，"Part No" 和 "Shelf" 的空值数', ("Part No", "Shelf")),
    ],
)
def test_named_column_blank_counts_consume_full_attachment(query, expected):
    from app.domain.context.attachment_query_strategy import (
        attachment_blank_columns,
        requires_attachment_only,
    )

    assert attachment_blank_columns(query) == expected
    assert requires_attachment_only(query)
    assert select_attachment_query_strategy(query).strategy == "full_text"


@pytest.mark.parametrize(
    "query",
    [
        "附件中‘日期’和‘工号’两列各有多少空值？另外查询库存。",
        "附件中‘姓名’和‘姓名’分别有多少空值？",
        "附件中‘姓名’和‘部门’三列分别有多少空值？",
        "不要统计附件中‘部门’有多少空值。",
        "统计附件中‘部门’有多少空值，只看上个月。",
        "附件中第3行‘部门’有多少空值？",
        "附件中‘部门’有多少非空值？",
        "附件中‘部门’和‘姓名’共有多少空值？",
        "‘部门’有多少空值？",
    ],
)
def test_ambiguous_or_scoped_requests_do_not_become_whole_table_counts(query):
    from app.domain.context.attachment_query_strategy import attachment_blank_columns

    assert not attachment_blank_columns(query)
