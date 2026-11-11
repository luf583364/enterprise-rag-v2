"""Read-only Stage 1 acceptance probe for the LF_CESHI validation snapshot."""

from __future__ import annotations

import asyncio
import json
import math
import time
from pathlib import Path

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService

DATABASE = Path(__file__).resolve().parents[1] / "data" / "lf_ceshi_analytics.db"
QUESTIONS = (
    "2018年销售额和订单数是多少？",
    "2019年销售额、订单数和平均订单金额",
    "2020年销售额和订单数是多少？",
    "按月分析2019年销售额趋势",
    "按季度分析2019年订单数趋势",
    "对比2018年和2019年销售额",
    "2020年第一季度订单数是多少？",
    "2020年2月销售额环比",
)


def main() -> None:
    service = BusinessService(
        database_path=DATABASE,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
    )
    records = []
    elapsed_values = []
    for index, question in enumerate(QUESTIONS):
        started = time.perf_counter()
        response = asyncio.run(
            service.analyze(
                BusinessAnalyticsRequest(
                    message=question,
                    session_id=f"stage1-acceptance-{index}",
                ),
                role="admin",
            )
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        elapsed_values.append(elapsed_ms)
        records.append(
            {
                "question": question,
                "plan": response.decision.plan.model_dump(mode="json")
                if response.decision.plan
                else None,
                "kpis": response.result.model_dump(mode="json")["kpis"]
                if response.result
                else None,
                "row_count": response.result.row_count if response.result else None,
                "primary_chart": (
                    response.result.presentation.primary_chart
                    if response.result and response.result.presentation
                    else None
                ),
                "trace_id": response.trace_id,
                "elapsed_ms": elapsed_ms,
            }
        )
    ordered = sorted(elapsed_values)
    p95 = ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]
    print(
        json.dumps(
            {
                "database": str(DATABASE),
                "question_count": len(records),
                "analysis_p95_ms": p95,
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
