"""One-command acceptance for Stage 2 product-scoped RAG evidence.

The script is deliberately isolated: it creates temporary SQLite databases and
an in-memory vector collection, and never opens LF_CESHI or a production source.
"""

# ruff: noqa: E402 -- direct execution adds apps/api to sys.path before imports.

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.reporting.report_service import ReportService
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.analytics.product_identity import ProductIdentity
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


class TrackingRetrieval:
    def __init__(self, delegate: RetrievalService) -> None:
        self.delegate = delegate
        self.calls: list[dict[str, object]] = []

    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        top_k: int | None = None,
        metadata_filter: dict[str, object] | None = None,
    ):
        self.calls.append(
            {
                "query": query,
                "kb_id": kb_id,
                "top_k": top_k,
                "metadata_filter": metadata_filter,
            }
        )
        return self.delegate.retrieve(
            query,
            kb_id,
            top_k=top_k,
            metadata_filter=metadata_filter,
        )


def _analyze(service: BusinessService, message: str):
    return asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message=message),
            role="admin",
        )
    )


def _assert_t0_equal(baseline, enriched) -> None:
    if baseline.result is None or enriched.result is None:
        raise AssertionError("deterministic analysis result missing")
    if baseline.result.kpis != enriched.result.kpis:
        raise AssertionError("T1 changed deterministic KPIs")
    if baseline.result.charts != enriched.result.charts:
        raise AssertionError("T1 changed deterministic charts")
    if baseline.result.tables != enriched.result.tables:
        raise AssertionError("T1 changed deterministic tables")
    baseline_facts = {
        key: value for key, value in baseline.result.narrative_facts.items() if key != "data_as_of"
    }
    enriched_facts = {
        key: value for key, value in enriched.result.narrative_facts.items() if key != "data_as_of"
    }
    if baseline_facts != enriched_facts:
        raise AssertionError("T1 changed deterministic narrative facts")


def main() -> int:
    checks: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="stage2-acceptance-") as raw_dir:
        work_dir = Path(raw_dir)
        analytics_db = work_dir / "sales_smoke.db"
        seed_sales_smoke_db(analytics_db)

        identity = ProductIdentity(
            product_master_id="product-resin-a",
            source_product_ids=["P300"],
            canonical_name="Resin A",
            aliases=["树脂A"],
            product_series="resin",
            kb_id="kb-products",
            status="enabled",
            version="owner-demo-v1",
        )
        registry = ProductKnowledgeRegistry(products=[identity])
        vector = InMemoryVectorStore()
        vector.upsert(
            "kb-products",
            [
                VectorRecord(
                    id="resin-a-active",
                    text="Resin A 产品资料：储存与质量注意事项。",
                    metadata={
                        "kb_id": "kb-products",
                        "enabled": True,
                        "file_id": "resin-a-active",
                        "file_name": "Resin A产品资料.md",
                        "product_master_id": "product-resin-a",
                        "document_validity_status": "active",
                    },
                ),
                VectorRecord(
                    id="resin-b-active",
                    text="Resin A 相似关键词但属于其他产品，不能返回。",
                    metadata={
                        "kb_id": "kb-products",
                        "enabled": True,
                        "file_id": "resin-b-active",
                        "file_name": "Resin B产品资料.md",
                        "product_master_id": "product-resin-b",
                        "document_validity_status": "active",
                    },
                ),
            ],
        )
        retrieval = TrackingRetrieval(
            RetrievalService(
                RetrievalPlanner(
                    InMemoryTableFactRepository(),
                    vector,
                    collection="kb-products",
                )
            )
        )
        baseline_service = BusinessService(
            database_path=analytics_db,
            product_registry=registry,
        )
        enriched_service = BusinessService(
            database_path=analytics_db,
            retrieval_service=retrieval,
            enrichment_config={
                "enabled": True,
                "max_citations": 3,
                "trigger_dimensions": ["product"],
            },
            product_registry=registry,
        )
        question = "2025年12月Resin A销售情况"
        baseline = _analyze(baseline_service, question)
        enriched = _analyze(enriched_service, question)
        _assert_t0_equal(baseline, enriched)
        if baseline.result is None or baseline.result.knowledge_enrichment is not None:
            raise AssertionError("feature-off baseline is not byte-shape compatible")
        checks.append({"check": "feature_off_t0_baseline", "status": "PASS"})

        if enriched.result is None or enriched.result.knowledge_enrichment is None:
            raise AssertionError("product-scoped enrichment missing")
        evidence = enriched.result.knowledge_enrichment
        if evidence.status != "available" or len(evidence.citations) != 1:
            raise AssertionError("unexpected product evidence result")
        if evidence.citations[0].file_id != "resin-a-active":
            raise AssertionError("cross-product evidence leaked into result")
        if len(retrieval.calls) != 1:
            raise AssertionError("a product analysis must retrieve exactly once")
        expected_filter = {
            "product_master_id": "product-resin-a",
            "document_validity_status": "active",
        }
        if retrieval.calls[0]["metadata_filter"] != expected_filter:
            raise AssertionError("product metadata filter was not enforced")
        if enriched.result.analysis_trace is None:
            raise AssertionError("public analysis trace missing")
        if enriched.result.analysis_trace.trust_level != "T1":
            raise AssertionError("available evidence must be marked T1")
        checks.append(
            {
                "check": "product_scoped_single_retrieval",
                "status": "PASS",
                "citation": evidence.citations[0].file_name,
                "filter": expected_filter,
            }
        )

        unbound = _analyze(enriched_service, "2025年12月未知型号X销售情况")
        if len(retrieval.calls) != 1:
            raise AssertionError("unbound product triggered an extra retrieval")
        if unbound.result and unbound.result.knowledge_enrichment:
            if unbound.result.knowledge_enrichment.status not in {"unbound", "no_evidence"}:
                raise AssertionError("unbound product did not degrade safely")
        checks.append({"check": "unbound_product_no_retrieval", "status": "PASS"})

        if enriched.detail is None:
            raise AssertionError("analysis detail handle missing")
        frozen = enriched_service.get_frozen_analysis(enriched.detail.detail_id, role="admin")
        engine = make_engine(f"sqlite:///{(work_dir / 'reports.db').as_posix()}")
        init_db(engine)
        reports = ReportService(SqliteReportStore(make_session_factory(engine)))
        snapshot = reports.freeze_analysis(frozen, created_by="stage2-acceptance")
        content_hash = snapshot.content_hash
        vector.clear("kb-products")
        persisted = reports.get_report(snapshot.report_id)
        markdown = ExportRenderer().render(persisted, ExportFormat.markdown)
        xlsx = ExportRenderer().render(persisted, ExportFormat.xlsx)
        if persisted.content_hash != content_hash:
            raise AssertionError("immutable report content hash changed")
        if "Resin A产品资料.md" not in markdown.content.decode("utf-8"):
            raise AssertionError("frozen Markdown export lost the evidence citation")
        if not xlsx.content:
            raise AssertionError("frozen XLSX export is empty")
        checks.append(
            {
                "check": "snapshot_survives_vector_deletion",
                "status": "PASS",
                "content_hash": content_hash,
                "markdown_bytes": len(markdown.content),
                "xlsx_bytes": len(xlsx.content),
            }
        )
        engine.dispose()

    print(json.dumps({"stage": 2, "status": "PASS", "checks": checks}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
