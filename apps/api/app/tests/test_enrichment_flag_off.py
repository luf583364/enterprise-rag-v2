from __future__ import annotations

import asyncio

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.core.app_config import load_app_config
from app.domain.analytics.enrichment import EnrichmentConfig, KnowledgeEnricher
from app.domain.retrieval.evidence import EvidencePack
from app.tests._enrichment_fixtures import product_plan, product_result
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def test_default_flag_is_false_in_contract_and_example_config():
    assert EnrichmentConfig().enabled is False
    assert load_app_config().analytics["enrichment"] == {
        "enabled": False,
        "max_citations": 3,
        "trigger_dimensions": ["product"],
    }


def test_flag_off_is_field_for_field_identical_and_never_retrieves():
    calls: list[str] = []
    result = product_result()
    baseline = result.model_dump(mode="json")
    enricher = KnowledgeEnricher(
        EnrichmentConfig(enabled=False, trigger_dimensions=["product"]),
        retrieve_citations=lambda query, _limit: calls.append(query) or [],
    )

    actual = enricher.enrich(result, product_plan())

    assert actual is result
    assert actual.model_dump(mode="json") == baseline
    assert actual.knowledge_enrichment is None
    assert calls == []


def test_default_off_business_analysis_never_calls_knowledge_retrieval(tmp_path):
    class Retriever:
        calls = 0

        def retrieve(self, query, kb_id, *, top_k=None):
            self.calls += 1
            return EvidencePack(query=query, items=[])

    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    retriever = Retriever()
    service = BusinessService(database_path=database_path, retrieval_service=retriever)

    response = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="本月环比下降最多的产品"),
            role="admin",
        )
    )

    assert response.result is not None
    assert response.result.knowledge_enrichment is None
    assert retriever.calls == 0
