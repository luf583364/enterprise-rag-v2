from __future__ import annotations

import asyncio
import math
import time
from pathlib import Path

from app.application.business_service import BusinessAnalyticsRequest, BusinessService


def test_lf_snapshot_analysis_and_detail_first_page_p95_under_local_target() -> None:
    database_path = Path(__file__).resolve().parents[2] / "data" / "lf_ceshi_analytics.db"
    service = BusinessService(
        database_path=database_path,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
    )
    analysis_times: list[float] = []
    detail_times: list[float] = []

    for index in range(10):
        started = time.perf_counter()
        response = asyncio.run(
            service.analyze(
                BusinessAnalyticsRequest(
                    message="按月分析2019年销售额趋势",
                    session_id=f"performance-{index}",
                ),
                role="admin",
            )
        )
        analysis_times.append(time.perf_counter() - started)
        assert response.detail is not None

        started = time.perf_counter()
        page = service.get_details(response.detail.detail_id, role="admin", limit=50)
        detail_times.append(time.perf_counter() - started)
        assert len(page.rows) == 50

    assert _p95(analysis_times) < 2.0
    assert _p95(detail_times) < 2.0


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]
