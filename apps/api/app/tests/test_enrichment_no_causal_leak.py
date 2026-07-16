from __future__ import annotations

from app.domain.analytics.enrichment import EnrichmentConfig, KnowledgeEnricher
from app.tests._enrichment_fixtures import citation, product_identity, product_plan, product_result


def test_knowledge_background_stays_outside_numeric_facts_and_core_narrative():
    result = product_result()
    facts_before = result.narrative_facts.copy()
    narrative = "【核心指标】销售额为 2100.00。\n【限制说明】仅展示描述性结果。"

    enriched = KnowledgeEnricher(
        EnrichmentConfig(enabled=True, trigger_dimensions=["product"]),
        retrieve_citations=lambda _query, _binding, _limit: [citation()],
    ).enrich(result, product_plan(), product_binding=product_identity())

    assert enriched.narrative_facts == facts_before
    assert "knowledge_enrichment" not in enriched.narrative_facts
    assert "产品适用的知识库制度背景" not in narrative
    assert enriched.knowledge_enrichment is not None
    assert "产品适用的知识库制度背景" in (
        enriched.knowledge_enrichment.citations[0].preview_text or ""
    )
    assert all(term not in narrative for term in ("导致", "原因是", "建议立即", "预测"))
