from __future__ import annotations

from datetime import date, datetime, timezone

from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.product_identity import ProductIdentity
from app.domain.analytics.statistical import ChartPayload, StructuredAnalysisResult
from app.domain.analytics.time_model import TimeRange
from app.schemas.events import CitationItem


def product_plan() -> AnalyticsQueryPlan:
    return AnalyticsQueryPlan(
        plan_id="product-ranking",
        analysis_type="ranking",
        metric_ids=["sales_amount_total"],
        dimension_ids=["product"],
        product_master_id="product-polymer-a",
        source_product_ids=["P100"],
        time_range=TimeRange(
            period_type="month",
            start=date(2025, 12, 1),
            end=date(2025, 12, 31),
        ),
        top_n=2,
        requested_by_role="admin",
    )


def product_identity(
    *,
    product_master_id: str = "product-polymer-a",
    source_product_ids: list[str] | None = None,
    canonical_name: str = "Polymer A",
    kb_id: str = "kb-products",
) -> ProductIdentity:
    return ProductIdentity(
        product_master_id=product_master_id,
        source_product_ids=source_product_ids or ["P100"],
        canonical_name=canonical_name,
        aliases=[f"{canonical_name}别名"],
        product_series="Polymer",
        kb_id=kb_id,
        status="enabled",
        version="1.0",
    )


def product_result() -> StructuredAnalysisResult:
    timestamp = datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc)
    table = {
        "columns": ["product_id", "product_name", "sales_amount_total"],
        "rows": [["P100", "Polymer A", "1200.00"], ["P200", "Resin B", "900.00"]],
        "title": "产品排名",
    }
    facts = {
        "data_range": {"start": "2025-12-01", "end": "2025-12-31"},
        "kpis": [{"metric_id": "sales_amount_total", "value": "2100.00"}],
        "tables": [table],
    }
    return StructuredAnalysisResult(
        plan_id="product-ranking",
        generated_at=timestamp,
        data_as_of=timestamp,
        kpis=[{"metric_id": "sales_amount_total", "value": "2100.00"}],
        charts=[ChartPayload(chart_type="bar", series=[{"data": table["rows"]}])],
        tables=[table],
        row_count=2,
        source_query_ids=["analytics-product-ranking"],
        narrative_facts=facts,
    )


def citation(index: int = 1) -> CitationItem:
    return CitationItem(
        citation_id=f"c{index}",
        source_type="chunk",
        file_id=f"product-policy-{index}",
        file_name="产品管理制度.md",
        page=index,
        score=0.91,
        preview_text="Polymer A 产品适用的知识库制度背景。",
    )
