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
