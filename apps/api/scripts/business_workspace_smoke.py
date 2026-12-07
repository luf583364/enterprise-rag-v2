"""One-command Business Workspace release smoke over the isolated sales fixture."""

# ruff: noqa: E402 -- direct script execution must add apps/api before app imports.

from __future__ import annotations

import asyncio
import gc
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
from app.application.reporting.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.domain.analytics.product_identity import ProductIdentity
from app.domain.analytics.product_knowledge_binding import ProductKnowledgeRegistry
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.domain.reporting.snapshot import ReportRequest
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from scripts.seed_sales_smoke_db import seed_sales_smoke_db

FIXTURE_PATH = API_ROOT / "tests" / "fixtures" / "sales_smoke" / "golden_questions.json"


class SmokeRetriever:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int | None, dict[str, object] | None]] = []

    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        top_k: int | None = None,
        metadata_filter: dict[str, object] | None = None,
    ) -> EvidencePack:
        self.calls.append((query, kb_id, top_k, metadata_filter))
        return EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="Resin A 产品相关知识库制度背景。",
                    score=0.93,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="smoke-product-policy",
                    file_name="产品管理制度.md",
                    page=1,
                )
            ],
        )


def main() -> int:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    expected = {item["id"]: item["expected"] for item in fixture["golden_questions"]}
    with tempfile.TemporaryDirectory(prefix="business-workspace-smoke-") as raw_dir:
        work_dir = Path(raw_dir)
        sales_db = work_dir / "sales_smoke.db"
        seed_sales_smoke_db(sales_db)
        print(f"SMOKE_WORK_DIR={work_dir}")
        print("STEP 1/5 seed sales smoke dataset: PASS")

        service = BusinessService(database_path=sales_db)
        responses = {
            "current_month_sales_amount": _analyze(service, "本月销售额"),
            "current_month_order_count": _analyze(service, "本月订单数"),
            "last_12_month_sales_trend": _analyze(service, "最近12个月销售额趋势"),
            "current_month_yoy_percent": _analyze(service, "本月销售额同比"),
            "current_month_mom_percent": _analyze(service, "本月销售额环比"),
            "top_10_customers": _analyze(service, "Top 10 客户销售额"),
            "current_month_regional_sales_share": _analyze(service, "本月各区域销售额占比"),
            "largest_month_over_month_product_decline": _analyze(service, "本月环比下降最多的产品"),
            "unknown_region_sales_share": _analyze(service, "全部未知区域销售额占比"),
            "sales_quantity_grouped_by_unit": _analyze(service, "全部销售数量按单位分布"),
        }
        actual = {
            "current_month_sales_amount": [[_kpi(responses["current_month_sales_amount"])]],
            "current_month_order_count": [[_kpi(responses["current_month_order_count"])]],
            "last_12_month_sales_trend": _rows(responses["last_12_month_sales_trend"]),
            "current_month_yoy_percent": [
                [_kpi(responses["current_month_yoy_percent"], "delta_pct")]
            ],
            "current_month_mom_percent": [
                [_kpi(responses["current_month_mom_percent"], "delta_pct")]
            ],
            "top_10_customers": _rows(responses["top_10_customers"]),
            "current_month_regional_sales_share": _rows(
                responses["current_month_regional_sales_share"]
            ),
            "largest_month_over_month_product_decline": _rows(
                responses["largest_month_over_month_product_decline"]
            ),
            "unknown_region_sales_share": [
                row
                for row in _rows(responses["unknown_region_sales_share"])
                if row[0] == "未知区域"
            ],
            "sales_quantity_grouped_by_unit": _rows(responses["sales_quantity_grouped_by_unit"]),
            "quantity_rows_excluded_for_missing_unit": [
                [
                    str(
                        responses["sales_quantity_grouped_by_unit"].result.narrative_facts[
                            "quantity_missing_unit_rows"
                        ]
                    )
                ]
            ],
        }
        for question_id, expected_rows in expected.items():
            if actual[question_id] != expected_rows:
                raise AssertionError(
                    f"golden mismatch {question_id}: {actual[question_id]} != {expected_rows}"
                )
            print(f"GOLDEN {question_id}: PASS {actual[question_id]}")
        rejected = _analyze(service, "全部销售数量")
        if rejected.result is not None or rejected.warnings != ["analytics_execution_failed"]:
            raise AssertionError("cross-unit quantity negative case was not rejected")
        print("GOLDEN cross_unit_quantity_without_conversion: PASS rejected")
        print("STEP 2/5 golden descriptive analytics: PASS")

        state_db = work_dir / "report_state.db"
        engine = make_engine(f"sqlite:///{state_db.as_posix()}")
        init_db(engine)
        report_service = ReportService(
            SqliteReportStore(make_session_factory(engine)),
            analytics=SmokeAnalyticsPlanExecutor(sales_db),
            release_id="business-smoke-release",
        )
        snapshot = report_service.generate(
            ReportRequest(
                report_type="sales_summary",
                period_type="month",
                anchor_date="2025-12-31",
                requested_by="smoke",
                requested_by_role="admin",
            )
        )
        if report_service.get_report(snapshot.report_id).content_hash != snapshot.content_hash:
            raise AssertionError("persisted report snapshot hash mismatch")
        print(
            "STEP 3/5 report snapshot: PASS "
            f"report_id={snapshot.report_id} hash={snapshot.content_hash}"
        )

        renderer = ExportRenderer()
        for export_format in (
            ExportFormat.markdown,
            ExportFormat.html,
            ExportFormat.csv,
            ExportFormat.xlsx,
        ):
            rendered = renderer.render(snapshot, export_format)
            if not rendered.content or rendered.row_count <= 0:
                raise AssertionError(f"empty {export_format.value} export")
            print(
                f"EXPORT {export_format.value}: PASS "
                f"bytes={len(rendered.content)} rows={rendered.row_count}"
            )
        print("STEP 4/5 report exports: PASS")

        retriever = SmokeRetriever()
        product_registry = ProductKnowledgeRegistry(
            products=[
                ProductIdentity(
                    product_master_id="product-resin-a",
                    source_product_ids=["P300"],
                    canonical_name="Resin A",
                    aliases=["树脂A"],
                    kb_id="kb-products",
                    status="enabled",
                    version="smoke-v1",
                )
            ]
        )
        enriched_service = BusinessService(
            database_path=sales_db,
            retrieval_service=retriever,
            enrichment_config={
                "enabled": True,
                "max_citations": 2,
                "trigger_dimensions": ["product"],
            },
            product_registry=product_registry,
        )
        enriched = _analyze(enriched_service, "2025年12月Resin A销售情况")
        if enriched.result is None or enriched.result.knowledge_enrichment is None:
            raise AssertionError("enabled enrichment missing")
        if len(retriever.calls) != 1:
            raise AssertionError(f"enrichment retrieval calls={len(retriever.calls)}, expected 1")
        if "知识库制度背景" in enriched.narrative:
            raise AssertionError("knowledge background leaked into core narrative")
        print(
            "STEP 5/5 optional enrichment: PASS "
            f"calls={len(retriever.calls)} citations="
            f"{len(enriched.result.knowledge_enrichment.citations)}"
        )
        engine.dispose()
        del report_service, service, enriched_service, responses, rejected
        gc.collect()
        print("BUSINESS_WORKSPACE_SMOKE=PASS")
    return 0


def _analyze(service: BusinessService, question: str):
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message=question), role="admin")
    )
    return response


def _kpi(response, field: str = "value") -> str:
    if response.result is None:
        raise AssertionError(f"analytics result missing: {response.warnings}")
    return str(response.result.kpis[0][field])


def _rows(response) -> list[list[str]]:
    if response.result is None:
        raise AssertionError(f"analytics result missing: {response.warnings}")
    return response.result.model_dump(mode="json")["tables"][0]["rows"]


if __name__ == "__main__":
    raise SystemExit(main())
