import pytest

from app.application.chat_service import _wants_model_grade_enumeration as chat_predicate
from app.domain.context.decomposer import looks_multi_question
from app.domain.query.classifier import (
    _wants_model_grade_enumeration,
    classify_query,
)


@pytest.mark.parametrize(
    ("expected", "queries"),
    [
        (
            "table_aggregation",
            [
                "永成新材生产哪些型号的碳纤维产品，分别有哪些牌号",
                "上海石化生产多少种型号的产品，分别有哪些规格",
            ],
        ),
        ("comparison", ["日本东丽和东邦谁的产能更高", "SCF35与YC8S相比有什么差异"]),
        ("list", ["列出全部订单", "完整列出所有供应商"]),
        ("summary", ["总结一下这份报告", "概括项目整体情况"]),
        ("source", ["这个数据来源是哪里", "结论的引用依据是什么"]),
        ("method", ["怎么申请新增供应商", "请说明文档上传操作流程"]),
        ("reason_risk", ["为什么会截断", "这个方案有什么风险隐患"]),
        ("introduction", ["介绍一下东华能源", "简单说说这家公司背景"]),
        ("parameter", ["YC8S 拉伸强度是多少", "SCF35 的性能指标是什么"]),
        ("single_fact", ["东华能源成立时间", "RD1731801090025状态"]),
        ("unknown", ["？", "..."]),
    ],
)
def test_classify_query_covers_all_semantic_types(expected: str, queries: list[str]) -> None:
    for query in queries:
        assert classify_query(query).query_type == expected


def test_required_classifier_flags() -> None:
    table = classify_query("永成新材生产哪些型号的碳纤维产品，分别有哪些牌号")
    comparison = classify_query("日本东丽和东邦谁的产能更高")
    parameter = classify_query("YC8S 拉伸强度是多少")

    assert table.is_table_aggregation is True
    assert table.signals
    assert comparison.is_multi_entity is True
    assert comparison.entity_count >= 2
    assert parameter.query_type in {"parameter", "single_fact"}


@pytest.mark.parametrize(
    "query",
    [
        "永成新材生产哪些型号的碳纤维产品，分别有哪些牌号",
        "上海石化生产多少种型号的产品，分别有哪些规格",
        "YC8S 拉伸强度是多少",
        "介绍一下东华能源",
    ],
)
def test_table_aggregation_reuses_chat_predicate(query: str) -> None:
    expected = _wants_model_grade_enumeration(query)

    assert chat_predicate(query) is expected
    assert classify_query(query).is_table_aggregation is expected


@pytest.mark.parametrize(
    "query",
    [
        "永成新材生产哪些型号的碳纤维产品，分别有哪些牌号",
        "如何申请供应商，以及需要哪些材料",
        "介绍一下东华能源",
    ],
)
def test_compound_flag_reuses_decomposer_predicate(query: str) -> None:
    assert classify_query(query).is_compound is looks_multi_question(query)


@pytest.mark.parametrize(
    "query",
    [
        "介绍一下东华能源和永成新材",   # 和 is a connector here, not a comparison
        "东华能源和永成新材的公司简介",
    ],
)
def test_bare_conjunction_is_not_comparison(query: str) -> None:
    # Multi-entity via 和 must NOT force comparison without a comparison predicate.
    result = classify_query(query)
    assert result.is_multi_entity is True
    assert result.query_type != "comparison"


def test_explicit_comparison_still_detected() -> None:
    for query in ("日本东丽和东邦谁的产能更高", "东华能源和永成新材有什么区别"):
        assert classify_query(query).query_type == "comparison"
