from __future__ import annotations

import asyncio
from datetime import date

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.domain.analytics.enrichment import (
    KNOWLEDGE_ENRICHMENT_DISCLAIMER,
    EnrichmentConfig,
    KnowledgeEnricher,
)
from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.analytics.time_model import TimeRange
from app.tests._enrichment_fixtures import (
    citation,
    product_identity,
    product_plan,
    product_result,
)
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def test_trigger_hit_retrieves_exactly_once_and_bounds_citations():
    calls: list[tuple[str, str, int]] = []

    def retrieve(query, binding, limit):
        calls.append((query, binding.product_master_id, limit))
        return [citation(1), citation(2), citation(3)]

    enriched = KnowledgeEnricher(
        EnrichmentConfig(enabled=True, max_citations=2, trigger_dimensions=["product"]),
        retrieve_citations=retrieve,
    ).enrich(product_result(), product_plan(), product_binding=product_identity())

    assert len(calls) == 1
    assert calls[0][1:] == ("product-polymer-a", 2)
    assert "Polymer A" in calls[0][0]
    assert enriched.knowledge_enrichment is not None
    assert len(enriched.knowledge_enrichment.citations) == 2
    assert enriched.knowledge_enrichment.disclaimer == KNOWLEDGE_ENRICHMENT_DISCLAIMER


def test_trigger_miss_makes_no_retrieval_call():
    calls: list[str] = []
    region_plan = AnalyticsQueryPlan(
        plan_id="region-distribution",
        analysis_type="distribution",
        metric_ids=["sales_amount_total"],
        dimension_ids=["region"],
        time_range=TimeRange(
            period_type="month",
            start=date(2025, 12, 1),
            end=date(2025, 12, 31),
        ),
        requested_by_role="admin",
    )
    result = product_result().model_copy(update={"plan_id": region_plan.plan_id})

    actual = KnowledgeEnricher(
        EnrichmentConfig(enabled=True, trigger_dimensions=["product"]),
        retrieve_citations=lambda query, _binding, _limit: calls.append(query) or [citation()],
    ).enrich(result, region_plan)

    assert actual is result
    assert actual.knowledge_enrichment is None
    assert calls == []


def test_business_analysis_enrichment_preserves_data_and_narrative(tmp_path):
    class Retriever:
        def __init__(self):
            self.calls: list[tuple[str, str, int | None, dict | None]] = []

        def retrieve(self, query, kb_id, *, top_k=None, metadata_filter=None):
            self.calls.append((query, kb_id, top_k, metadata_filter))
            return EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="Resin A 产品适用的知识库制度背景。",
                        score=0.91,
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id="product-policy",
                        file_name="产品管理制度.md",
                        page=2,
                    )
                ],
            )

    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    request = BusinessAnalyticsRequest(message="2025年12月Resin A销售额是多少")
    registry = ProductKnowledgeRegistry(
        products=[
            product_identity(
                product_master_id="product-resin-a",
                source_product_ids=["P300"],
                canonical_name="Resin A",
            )
        ]
    )
    baseline = asyncio.run(
        BusinessService(database_path=database_path, product_registry=registry).analyze(
            request, role="admin"
        )
    )
    retriever = Retriever()
    enriched = asyncio.run(
        BusinessService(
            database_path=database_path,
            retrieval_service=retriever,
            enrichment_config={
                "enabled": True,
                "max_citations": 2,
                "trigger_dimensions": ["product"],
            },
            product_registry=registry,
        ).analyze(request, role="admin")
    )

    assert baseline.result is not None
    assert enriched.result is not None
    assert len(retriever.calls) == 1
    assert retriever.calls[0][1:3] == ("kb-products", 2)
    assert retriever.calls[0][3] == {
        "product_master_id": "product-resin-a",
        "document_validity_status": "active",
    }
    assert enriched.result.kpis == baseline.result.kpis
    assert enriched.result.charts == baseline.result.charts
    assert enriched.result.tables == baseline.result.tables
    baseline_facts = {k: v for k, v in baseline.result.narrative_facts.items() if k != "data_as_of"}
    enriched_facts = {k: v for k, v in enriched.result.narrative_facts.items() if k != "data_as_of"}
    assert enriched_facts == baseline_facts
    assert "知识库制度背景" not in enriched.narrative
    assert enriched.result.knowledge_enrichment is not None
    assert enriched.result.knowledge_enrichment.status == "available"
    assert enriched.result.knowledge_enrichment.citations[0].file_name == "产品管理制度.md"
