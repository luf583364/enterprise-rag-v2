"""Public, auditable analytics stages without exposing model chain-of-thought."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AnalysisTraceStep(BaseModel):
    step_id: str
    label: str
    status: Literal["completed", "skipped", "degraded"]
    summary: str
    evidence_count: int | None = None


class AnalysisTrace(BaseModel):
    trust_level: Literal["T0", "T1"] = "T0"
    steps: list[AnalysisTraceStep]
    limitations: list[str] = Field(default_factory=list)


def build_analysis_trace(
    plan: Any,
    result: Any,
    *,
    product_binding_status: str = "not_requested",
) -> AnalysisTrace:
    enrichment = getattr(result, "knowledge_enrichment", None)
    enrichment_status = getattr(enrichment, "status", "not_requested")
    citations = list(getattr(enrichment, "citations", []) or [])
    product_requested = "product" in getattr(plan, "dimension_ids", []) or bool(
        getattr(plan, "product_master_id", None)
    )
    trust_level: Literal["T0", "T1"] = "T1" if citations else "T0"
    limitations = ["知识背景不构成因果证明"] if product_requested else []
    return AnalysisTrace(
        trust_level=trust_level,
        steps=[
            AnalysisTraceStep(
                step_id="semantic_plan",
                label="问题解析与口径",
                status="completed",
                summary=(
                    f"已生成受治理计划：{plan.analysis_type.value}，{len(plan.metric_ids)} 个指标。"
                ),
            ),
            AnalysisTraceStep(
                step_id="data_query",
                label="确定性数据计算",
                status="completed",
                summary=f"已完成受治理查询，命中 {result.row_count} 条有效记录。",
            ),
            AnalysisTraceStep(
                step_id="product_binding",
                label="产品主数据绑定",
                status=(
                    "completed"
                    if product_binding_status == "resolved"
                    else "degraded"
                    if product_requested
                    else "skipped"
                ),
                summary=(
                    "已使用业主启用的 product_master_id。"
                    if product_binding_status == "resolved"
                    else "产品知识未绑定，保留纯数据事实。"
                    if product_requested
                    else "本次问题未请求产品知识。"
                ),
            ),
            AnalysisTraceStep(
                step_id="knowledge_retrieval",
                label="产品知识检索",
                status=(
                    "completed"
                    if enrichment_status == "available"
                    else "degraded"
                    if enrichment_status in {"degraded", "no_evidence"}
                    else "skipped"
                ),
                summary=(
                    f"已取得 {len(citations)} 条产品知识引用。"
                    if citations
                    else "未附加知识证据，描述性结果不受影响。"
                ),
                evidence_count=len(citations),
            ),
        ],
        limitations=limitations,
    )
