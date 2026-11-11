import asyncio

from app.application.orchestration.answer_service import AnswerResult
from app.application.conversation.chat_service import run_chat_stream
from app.domain.generation.performance_table import render_performance_indicator_answer
from app.domain.generation.structured_answers import render_structured_answer
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent


_PAGE_TEXT = """GB/T26752—2020
5.3 理化性能
5.3.1 上浆剂含量应符合4.1.7上浆剂含量分类对应的上浆剂含量范围。
5.3.2 灰分应小于或等于0.5%。
5.3.3 线密度、拉伸强度、拉伸弹性模量、断裂伸长率、密度和含碳量应符合表2的规定。
5.3.4 拉伸强度卷内离散系数应不超过6%,拉伸弹性模量卷内离散系数应不超过3%。
表2 性能指标
力学性能分类丝束规格
线密度
g/km
拉伸强度
MPa
拉伸弹性模量
GPa
断裂伸长率
%
密度
g/cm3
含碳量
%
GQ3522
3500~<4500220~<260
≥1.5
1.78±0.02
≥91
1K
66±3
3K
198±6
6K
400±12
12K
800±20
24K
1600±30
48K
3200±50
GQ4522
4500~<5500220~<260
≥1.7
1.80±0.02
≥91
3K
198±6
"""


def _item(text: str = _PAGE_TEXT) -> EvidenceItem:
    return EvidenceItem(
        text=text,
        score=0.99,
        source_type="chunk",
        kb_id="pdf",
        file_id="f-pdf",
        file_name="standard.pdf",
        page=6,
        source_span="page:6",
    )


_STRUCTURED_HEADERS = (
    "力学性能分类 / 丝束规格 / 线密度 g/km / 拉伸强度 MPa / "
    "拉伸弹性模量 GPa / 断裂伸长率 % / 密度 g/cm3 / 含碳量 %"
)


def _structured_row(
    model: str,
    spec: str,
    linear_density: str,
    strength: str,
    modulus: str,
    elongation: str,
    density: str,
    carbon: str,
    *,
    row_id: str,
) -> EvidenceItem:
    text = (
        f"headers: {_STRUCTURED_HEADERS}\n"
        "row: "
        f"力学性能分类={model}; 丝束规格={spec}; 线密度 g/km={linear_density}; "
        f"拉伸强度 MPa={strength}; 拉伸弹性模量 GPa={modulus}; "
        f"断裂伸长率 %={elongation}; 密度 g/cm3={density}; 含碳量 %={carbon}"
    )
    return EvidenceItem(
        text=text,
        score=0.99,
        source_type="chunk",
        kb_id="pdf",
        file_id="f-pdf",
        file_name="standard.pdf",
        page=7,
        table_id="p7-t0",
        row_id=row_id,
        source_span=f"p7:{row_id}",
    )


def test_performance_table_keeps_every_column_and_row_in_the_model_block():
    answer = render_performance_indicator_answer(
        "聚丙烯腈基碳纤维GQ3522的性能指标",
        [_item()],
    )

    assert answer is not None
    assert (
        "| 丝束规格 | 线密度 (g/km) | 拉伸强度 (MPa) | 拉伸弹性模量 (GPa) | "
        "断裂伸长率 (%) | 密度 (g/cm³) | 含碳量 (%) |"
    ) in answer
    assert "| 1K | 66±3 | 3500~<4500 | 220~<260 | ≥1.5 | 1.78±0.02 | ≥91 |" in answer
    assert "| 24K | 1600±30 | 3500~<4500 | 220~<260 | ≥1.5 | 1.78±0.02 | ≥91 |" in answer
    assert "| 48K | 3200±50 | 3500~<4500 | 220~<260 | ≥1.5 | 1.78±0.02 | ≥91 |" in answer
    assert answer.count("| 3500~<4500 | 220~<260 |") == 6
    assert "GQ4522" not in answer


def test_continuation_table_uses_structured_rows_without_same_page_title():
    items = [
        _structured_row(
            "QM4040",
            spec,
            linear,
            "4000~<5500",
            "400~<450",
            "≥0.8",
            "1.83±0.02",
            "≥98",
            row_id=f"r{index}",
        )
        for index, (spec, linear) in enumerate(
            (("3K", "113±4"), ("6K", "223±8"), ("12K", "445±16")),
            start=1,
        )
    ]

    answer = render_performance_indicator_answer("QM4040的性能指标", items)

    assert answer is not None
    assert "结构化性能表" in answer
    assert "| 3K | 113±4 | 4000~<5500 | 400~<450 | ≥0.8 | 1.83±0.02 | ≥98 |" in answer
    assert "| 12K | 445±16 | 4000~<5500 | 400~<450 | ≥0.8 | 1.83±0.02 | ≥98 |" in answer
    assert "未提供" not in answer


def test_multi_model_performance_query_renders_a_real_comparison():
    gq_rows = [
        _structured_row(
            "GQ3522",
            spec,
            linear,
            "3500~<4500",
            "220~<260",
            "≥1.5",
            "1.78±0.02",
            "≥91",
            row_id=f"gq-{index}",
        )
        for index, (spec, linear) in enumerate(
            (("1K", "66±3"), ("3K", "198±6")),
            start=1,
        )
    ]
    gm_rows = [
        _structured_row(
            "GM3035",
            spec,
            linear,
            "3000~<3500",
            "350~<400",
            "≥0.8",
            "1.81±0.02",
            "≥98",
            row_id=f"gm-{index}",
        )
        for index, (spec, linear) in enumerate(
            (("1K", "61±3"), ("3K", "182±6")),
            start=1,
        )
    ]

    answer = render_performance_indicator_answer(
        "对比GQ3522和GM3035两个型号的性能指标",
        [*gq_rows, *gm_rows],
    )

    assert answer is not None
    assert "| 型号 | 丝束规格与线密度 (g/km) |" in answer
    assert "| GQ3522 | 1K: 66±3；3K: 198±6 | 3500~<4500 | 220~<260 |" in answer
    assert "| GM3035 | 1K: 61±3；3K: 182±6 | 3000~<3500 | 350~<400 |" in answer
    assert "主要差异" in answer
    assert "拉伸强度：GQ3522=3500~<4500；GM3035=3000~<3500" in answer


def test_multi_model_performance_query_never_returns_a_partial_first_target():
    answer = render_performance_indicator_answer(
        "对比GQ3522和GM3035两个型号的性能指标",
        [
            _structured_row(
                "GQ3522",
                "3K",
                "198±6",
                "3500~<4500",
                "220~<260",
                "≥1.5",
                "1.78±0.02",
                "≥91",
                row_id="gq-only",
            )
        ],
    )

    assert answer is None


def test_legacy_continuation_prose_renders_when_model_block_is_self_contained():
    page_text = (
        _PAGE_TEXT.replace("表2 性能指标", "表2(续)")
        .replace("GQ3522", "GM3035")
        .replace("GQ4522", "QM5535")
    )

    answer = render_performance_indicator_answer("GM3035的性能指标", [_item(page_text)])

    assert answer is not None
    assert "| 1K | 66±3 | 3500~<4500 | 220~<260 | ≥1.5 | 1.78±0.02 | ≥91 |" in answer
    assert "| 48K | 3200±50 | 3500~<4500 | 220~<260 | ≥1.5 | 1.78±0.02 | ≥91 |" in answer


def test_structured_performance_rows_support_lower_bound_constraints():
    item = _structured_row(
        "QM3555",
        "3K",
        "103±4",
        "≥3500",
        "550~<600",
        "≥0.6",
        "1.93±0.02",
        "≥98",
        row_id="r1",
    )

    answer = render_performance_indicator_answer("QM3555力学性能", [item])

    assert answer is not None
    assert "| 3K | 103±4 | ≥3500 | 550~<600 | ≥0.6 | 1.93±0.02 | ≥98 |" in answer


def test_performance_table_preserves_other_requirements_without_markdown_bold():
    answer = render_performance_indicator_answer("GQ3522理化性能", [_item()])

    assert answer is not None
    assert "上浆剂含量应符合" in answer
    assert "灰分应小于或等于0.5%" in answer
    assert "拉伸强度卷内离散系数应不超过6%" in answer
    assert "**" not in answer


def test_performance_table_uses_the_evidence_table_number_instead_of_a_fixed_one():
    table_11 = _PAGE_TEXT.replace("表2的规定", "表11的规定").replace(
        "表2 性能指标", "表11 性能指标"
    )

    answer = render_performance_indicator_answer("GQ3522性能指标", [_item(table_11)])

    assert answer is not None
    assert "根据知识库表11" in answer


def test_performance_table_fails_closed_when_schema_or_target_is_incomplete():
    missing_header = _PAGE_TEXT.replace("拉伸弹性模量\nGPa\n", "")
    missing_carbon = _PAGE_TEXT.replace("≥91\n1K", "1K", 1)

    assert render_performance_indicator_answer("GQ3522性能指标", [_item(missing_header)]) is None
    assert render_performance_indicator_answer("GQ3522性能指标", [_item(missing_carbon)]) is None
    assert render_performance_indicator_answer("GQ9999性能指标", [_item()]) is None
    assert render_performance_indicator_answer("介绍一下GQ3522", [_item()]) is None


class _ReplacementStrategy:
    strategy_id = "replacement.v1"

    def render(self, query: str, items) -> str | None:
        return "替换策略结果"


def test_structured_answer_registry_allows_strategy_replacement():
    result = render_structured_answer(
        "任意问题",
        [_item()],
        strategies=(_ReplacementStrategy(),),
    )

    assert result is not None
    assert result.strategy_id == "replacement.v1"
    assert result.text == "替换策略结果"


class _MalformedGeneratedTableService:
    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        return AnswerResult(
            answer="| 丝束规格 | 拉伸强度 |\n| --- | --- |\n| 3K | 错位数据 |",
            evidence=EvidencePack(query=query, items=[_item()], vector_hits=1),
            refused=False,
        )


class _EmptyDbService:
    def query(self, query: str, *, role=None, request_id=None) -> DbResultDTO:
        return DbResultDTO(query_meta={"query_id": "performance-table-test"})


def test_chat_analysis_uses_validated_table_instead_of_malformed_generation():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="聚丙烯腈基碳纤维GQ3522的性能指标",
                    kb_id="pdf",
                    stream=True,
                ),
                answer_service=_MalformedGeneratedTableService(),
                db_service=_EmptyDbService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))

    assert "错位数据" not in answer
    assert "| 48K | 3200±50 | 3500~<4500 | 220~<260 |" in answer
    assert "| 拉伸弹性模量 (GPa) |" in answer
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(citations.items) == 1
