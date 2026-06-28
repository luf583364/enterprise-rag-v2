from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.main import app

client = TestClient(app)
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _enable(container: Container) -> None:
    app.dependency_overrides[require_flag("table_facts")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container


def test_mapping_routes_disabled_by_default_return_503():
    app.dependency_overrides.clear()
    response = client.get("/api/mappings/review-queue")
    assert response.status_code == 503


def test_confirm_reviewed_mapping_is_reused_for_same_table_shape(tmp_path: Path):
    container = Container()
    _enable(container)
    try:
        pending_path = _model_only_xlsx(tmp_path, "pending.xlsx", "XC-12")
        pending_result = container.ingestion_service.ingest(
            IngestionJob(
                job_id="j1",
                kb_id="kb1",
                file_id="f1",
                file_name="pending.xlsx",
                content_type=XLSX_TYPE,
            ),
            str(pending_path),
        )

        assert pending_result.job.status is IngestionStatus.ready
        assert pending_result.fact_count == 0
        assert pending_result.review_count == 1

        queue_response = client.get("/api/mappings/review-queue")
        assert queue_response.status_code == 200
        queue = queue_response.json()
        assert len(queue) == 1
        signature_hash = queue[0]["signature_hash"]
        assert queue[0]["sample_headers"] == ["型号", "规格"]
        assert queue[0]["result"]["decision"] == "needs_review"

        confirm_response = client.post(
            f"/api/mappings/review-queue/{signature_hash}/confirm",
            params={"reviewer": "owner"},
            json={
                "company_source": "document_context",
                "company_value": "新创碳谷",
                "product_model_column": "型号",
                "specification_columns": ["规格"],
                "overall_confidence": 1.0,
            },
        )
        assert confirm_response.status_code == 200
        assert confirm_response.json()["signature_hash"] == signature_hash

        approved_response = client.get("/api/mappings")
        assert approved_response.status_code == 200
        assert len(approved_response.json()) == 1
        assert client.get("/api/mappings/review-queue").json() == []

        approved_path = _model_only_xlsx(tmp_path, "approved.xlsx", "XC-24")
        approved_result = container.ingestion_service.ingest(
            IngestionJob(
                job_id="j2",
                kb_id="kb1",
                file_id="f2",
                file_name="approved.xlsx",
                content_type=XLSX_TYPE,
            ),
            str(approved_path),
        )

        assert approved_result.job.status is IngestionStatus.ready
        assert approved_result.review_count == 0
        assert approved_result.fact_count == 1
        facts = container.table_fact_repo.query_by_company("kb1", "新创碳谷")
        assert {fact.product_model for fact in facts} == {"XC-24"}
    finally:
        app.dependency_overrides.clear()


def test_confirm_unknown_review_item_returns_404():
    container = Container()
    _enable(container)
    try:
        response = client.post(
            "/api/mappings/review-queue/missing/confirm",
            json={"company_source": "unknown"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def _model_only_xlsx(tmp_path: Path, file_name: str, model: str) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "待审表"
    sheet.append(["型号", "规格"])
    sheet.append([model, "12K"])
    path = tmp_path / file_name
    workbook.save(path)
    return path
