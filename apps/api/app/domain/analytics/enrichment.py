"""Optional, bounded Knowledge Workspace background for analytics results."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.analytics.dimension_registry import dimension_by_id
from app.domain.analytics.planner import matched_enrichment_dimensions
from app.domain.analytics.product_identity import ProductIdentity
from app.schemas.events import CitationItem

if TYPE_CHECKING:
    from app.domain.analytics.planner import AnalyticsQueryPlan
    from app.domain.analytics.statistical import StructuredAnalysisResult

KNOWLEDGE_ENRICHMENT_DISCLAIMER = (
    "以下为与产品/时期相关的知识背景，用于形成待验证假设，不构成因果证明。"
)


class EnrichmentConfig(BaseModel):
    enabled: bool = False
    max_citations: int = 3
    trigger_dimensions: list[str] = Field(default_factory=list)

    @field_validator("max_citations")
    @classmethod
    def _bound_citation_count(cls, value: int) -> int:
        if isinstance(value, bool) or not 1 <= value <= 10:
            raise ValueError("max_citations must be between 1 and 10")
        return value

    @field_validator("trigger_dimensions")
    @classmethod
    def _unique_dimensions(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("trigger_dimensions must be unique")
        for dimension_id in value:
            dimension_by_id(dimension_id)
        return value


class KnowledgeEnrichment(BaseModel):
    status: Literal["available", "unbound", "no_evidence", "degraded"]
    product_master_id: str | None = None
    kb_id: str | None = None
    citations: list[CitationItem] = Field(default_factory=list)
    disclaimer: str = KNOWLEDGE_ENRICHMENT_DISCLAIMER
    message: str


CitationRetriever = Callable[[str, ProductIdentity, int], list[CitationItem]]


class KnowledgeEnricher:
    """Attach citations once without changing analytics facts or narrative."""

    def __init__(
        self,
        config: EnrichmentConfig | None = None,
        *,
        retrieve_citations: CitationRetriever | None = None,
    ) -> None:
        self.config = config or EnrichmentConfig()
        self._retrieve_citations = retrieve_citations

    def enrich(
        self,
        result: StructuredAnalysisResult,
        plan: AnalyticsQueryPlan,
        *,
        product_binding: ProductIdentity | None = None,
    ) -> StructuredAnalysisResult:
        if self.config.enabled is not True or self._retrieve_citations is None:
            return result
        dimensions = matched_enrichment_dimensions(plan, self.config.trigger_dimensions)
        if "product" not in dimensions:
            return result
        if product_binding is None or plan.product_master_id is None:
            return result.model_copy(
                update={
                    "knowledge_enrichment": KnowledgeEnrichment(
                        status="unbound",
                        message="产品知识未绑定，已保留纯数据分析结果。",
                    )
                }
            )
        query = (
            f"产品：{product_binding.canonical_name}；"
            f"统计期间：{plan.time_range.start.isoformat()} 至 {plan.time_range.end.isoformat()}"
        )
        try:
            citations = self._retrieve_citations(
                query,
                product_binding,
                self.config.max_citations,
            )
        except Exception:
            return result.model_copy(
                update={
                    "knowledge_enrichment": KnowledgeEnrichment(
                        status="degraded",
                        product_master_id=product_binding.product_master_id,
                        kb_id=product_binding.kb_id,
                        message="产品知识检索暂不可用，描述性结果不受影响。",
                    )
                }
            )
        citations = citations[: self.config.max_citations]
        if not citations:
            return result.model_copy(
                update={
                    "knowledge_enrichment": KnowledgeEnrichment(
                        status="no_evidence",
                        product_master_id=product_binding.product_master_id,
                        kb_id=product_binding.kb_id,
                        message="该产品暂无符合元数据约束的有效知识证据。",
                    )
                }
            )
        return result.model_copy(
            update={
                "knowledge_enrichment": KnowledgeEnrichment(
                    status="available",
                    product_master_id=product_binding.product_master_id,
                    kb_id=product_binding.kb_id,
                    citations=citations,
                    message=f"已找到 {len(citations)} 条与该产品相关的内部知识证据。",
                )
            }
        )
