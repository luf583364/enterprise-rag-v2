"""Eight labelled sections implementing the frozen seven-part narrative policy."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.tokens.estimator import estimate_tokens

NarrativeMode = Literal["template", "template_llm", "pure_llm"]
LlmNarrativeCallable = Callable[[str], str]

CAUSAL_BOUNDARY_MESSAGE = (
    "当前版本提供描述性分析，仅展示已发生的数据变化，不对变化原因作因果判断。"
    "如需进一步判断，请结合已核实的业务事件和外部证据。"
)
BANNED_TERMS = ("导致", "原因是", "必须", "建议立即", "预测", "风险很高")
SECTION_LABELS = (
    "数据范围",
    "核心指标",
    "趋势",
    "排名和分布",
    "数据变化描述",
    "数据截止时间",
    "数据来源",
    "限制说明",
)
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?%?")


class NarrativePolicyError(ValueError):
    pass


class NarrativeOutcome(BaseModel):
    text: str
    mode: NarrativeMode
    fallback_used: bool = False
    prompt_tokens: int = 0
    latency_ms: int = 0


class NarrativeGenerator:
    def __init__(self, llm: LlmNarrativeCallable | None = None) -> None:
        self._llm = llm

    def generate(
        self,
        result: StructuredAnalysisResult,
        plan: AnalyticsQueryPlan,
        *,
        mode: NarrativeMode = "template",
        source_name: str = "Sales Smoke Dataset",
    ) -> NarrativeOutcome:
        template = render_template(result, plan, source_name=source_name)
        if mode == "template" or self._llm is None:
            return NarrativeOutcome(
                text=template,
                mode=mode,
                fallback_used=mode != "template",
            )

        prompt = _prompt_for(mode, template, result)
        started = time.perf_counter()
        try:
            candidate = str(self._llm(prompt))
            validate_narrative(candidate, reference_template=template)
        except Exception:
            return NarrativeOutcome(
                text=template,
                mode=mode,
                fallback_used=True,
                prompt_tokens=estimate_tokens(prompt),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        return NarrativeOutcome(
            text=candidate,
            mode=mode,
            fallback_used=False,
            prompt_tokens=estimate_tokens(prompt),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


def render_template(
    result: StructuredAnalysisResult,
    plan: AnalyticsQueryPlan,
    *,
    source_name: str = "Sales Smoke Dataset",
) -> str:
    facts = result.narrative_facts
    data_range = facts["data_range"]
    kpi_text = (
        "；".join(f"{item['metric_id']}={_text(item['value'])}" for item in result.kpis)
        or "本次结果无汇总 KPI。"
    )
    trend_text = _trend_text(result)
    ranking_text = _table_preview(result)
    change_text = _change_text(result)
    limitations = (
        f"{source_name}；未知客户 {facts['unknown_customer_rows']} 行，"
        f"未知产品 {facts['unknown_product_rows']} 行，未知区域 {facts['unknown_region_rows']} 行，"
        f"数量有值但单位缺失 {facts['quantity_missing_unit_rows']} 行。"
    )
    return "\n".join(
        (
            f"【数据范围】{data_range['start']} 至 {data_range['end']}，时区 {data_range['timezone']}。",
            f"【核心指标】{kpi_text}",
            f"【趋势】{trend_text}",
            f"【排名和分布】{ranking_text}",
            f"【数据变化描述】{change_text}",
            f"【数据截止时间】{result.data_as_of.isoformat()}",
            f"【数据来源】{', '.join(result.source_query_ids)}；仅使用受治理的 {source_name} 查询结果。",
            f"【限制说明】{limitations}",
        )
    )


def validate_narrative(text: str, *, reference_template: str) -> None:
    positions = [text.find(f"【{label}】") for label in SECTION_LABELS]
    if any(position < 0 for position in positions) or positions != sorted(positions):
        raise NarrativePolicyError("narrative section structure is incomplete or out of order")
    if Counter(_NUMBER_RE.findall(text)) != Counter(_NUMBER_RE.findall(reference_template)):
        raise NarrativePolicyError("narrative numbers differ from structured facts")
    if any(term in text for term in BANNED_TERMS) and "证据来源：" not in text:
        raise NarrativePolicyError("narrative contains unsupported causal/advisory language")


def _prompt_for(
    mode: NarrativeMode,
    template: str,
    result: StructuredAnalysisResult,
) -> str:
    if mode == "template_llm":
        return (
            "仅润色下列描述；保留全部段落标题和每一个数字，不新增事实、因果、预判或经营动作。\n"
            + template
        )
    payload = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    return (
        "根据结构化事实生成固定段落描述；不得修改或新增数字，不作因果、预判或经营动作。\n"
        f"结构化事实：{payload}"
    )


def _trend_text(result: StructuredAnalysisResult) -> str:
    for table in result.tables:
        columns = table.get("columns", [])
        rows = table.get("rows", [])
        if columns and columns[0] == "period" and rows:
            return f"{rows[0][0]}={_text(rows[0][1])}；{rows[-1][0]}={_text(rows[-1][1])}。"
    return "本次结果未请求单独趋势序列。"


def _table_preview(result: StructuredAnalysisResult) -> str:
    if not result.tables or not result.tables[0].get("rows"):
        return "本次结果无排名或分布行。"
    table = result.tables[0]
    rows = table["rows"][:3]
    return "；".join("/".join(_text(value) for value in row) for row in rows) + "。"


def _change_text(result: StructuredAnalysisResult) -> str:
    changes = []
    for item in result.kpis:
        if "delta" in item:
            percent = item.get("delta_pct")
            changes.append(
                f"{item['metric_id']} 变化量 {_text(item['delta'])}，变化率 {_text(percent)}%"
                if percent is not None
                else f"{item['metric_id']} 变化量 {_text(item['delta'])}，基期为 0"
            )
    return "；".join(changes) + "。" if changes else "本次结果未请求对比。"


def _text(value) -> str:
    return "-" if value is None else str(value)
