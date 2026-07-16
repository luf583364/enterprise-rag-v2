from __future__ import annotations

import asyncio

from app.application.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.report_service import ReportService
from app.application.retrieval_service import RetrievalService
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests._enrichment_fixtures import product_identity
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def test_product_evidence_and_trace_are_frozen_and_exported_without_retrieval(tmp_path):
    analytics_db = tmp_path / "sales-smoke.db"
    seed_sales_smoke_db(analytics_db)
    vector = InMemoryVectorStore()
    vector.upsert(
        "kb-products",
        [
            VectorRecord(
                id="resin-a-policy",
                text="Resin A 产品在低温干燥环境储存，资料版本为 1.0。",
                metadata={
                    "kb_id": "kb-products",
                    "enabled": True,
                    "file_id": "resin-a-policy",
                    "file_name": "Resin A产品资料.md",
                    "product_master_id": "product-resin-a",
                    "document_validity_status": "active",
                },
            )
        ],
    )
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb-products",
        )
    )
    registry = ProductKnowledgeRegistry(
        products=[
            product_identity(
                product_master_id="product-resin-a",
                source_product_ids=["P300"],
                canonical_name="Resin A",
            )
        ]
    )
    business = BusinessService(
        database_path=analytics_db,
        retrieval_service=retrieval,
        enrichment_config={
            "enabled": True,
            "max_citations": 3,
            "trigger_dimensions": ["product"],
        },
        product_registry=registry,
    )

    response = asyncio.run(
        business.analyze(
            BusinessAnalyticsRequest(message="2025年12月Resin A销售情况"),
            role="admin",
        )
    )
    assert response.result is not None
    assert response.result.knowledge_enrichment is not None
    assert response.result.knowledge_enrichment.status == "available"
    assert response.result.analysis_trace is not None
    assert response.result.analysis_trace.trust_level == "T1"
    assert response.detail is not None

    frozen = business.get_frozen_analysis(response.detail.detail_id, role="admin")
    engine = make_engine(f"sqlite:///{(tmp_path / 'reports.db').as_posix()}")
    init_db(engine)
    reports = ReportService(SqliteReportStore(make_session_factory(engine)))
    snapshot = reports.freeze_analysis(frozen, created_by="owner")
    original_hash = snapshot.content_hash

    vector.clear("kb-products")
    persisted = reports.get_report(snapshot.report_id)
    markdown = ExportRenderer().render(persisted, ExportFormat.markdown).content.decode("utf-8")

    assert persisted.content_hash == original_hash
    assert persisted.source_snapshot["knowledge_enrichment"]["citations"][0]["file_id"] == (
        "resin-a-policy"
    )
    assert persisted.source_snapshot["analysis_trace"]["trust_level"] == "T1"
    assert "Resin A产品资料.md" in markdown
    assert "不构成因果证明" in markdown
