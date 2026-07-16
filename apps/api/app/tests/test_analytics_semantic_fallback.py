from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.analytics.semantic_fallback import (
    SemanticPlanCandidate,
    candidate_to_plan_payload,
)


def test_semantic_candidate_forbids_sql_tables_and_free_text_conclusions():
    base = {
        "analysis_type": "total",
        "metric_ids": ["sales_amount_total"],
        "time_expression": "2020年第一季度",
    }

    for forbidden in ("sql", "table", "column", "conclusion", "answer"):
        with pytest.raises(ValidationError, match="extra_forbidden"):
            SemanticPlanCandidate.model_validate({**base, forbidden: "SELECT *"})


def test_semantic_candidate_resolves_time_only_through_deterministic_parser():
    candidate = SemanticPlanCandidate(
        analysis_type="trend",
        metric_ids=["sales_amount_total"],
        dimension_ids=["time"],
        time_expression="2020年各季度",
    )

    payload = candidate_to_plan_payload(
        candidate,
        reference_date=date(2020, 4, 2),
        requested_by_role="admin",
        plan_id="candidate-1",
    )

    assert payload["time_range"].start == date(2020, 1, 1)
    assert payload["time_range"].end == date(2020, 12, 31)
    assert payload["granularity"].value == "quarter"
    assert "sql" not in payload


def test_semantic_candidate_with_ambiguous_time_is_rejected_before_plan_validation():
    candidate = SemanticPlanCandidate(
        analysis_type="total",
        metric_ids=["sales_amount_total"],
        time_expression="第三季度",
    )

    with pytest.raises(ValueError, match="unresolved time: year"):
        candidate_to_plan_payload(
            candidate,
            reference_date=date(2020, 4, 2),
            requested_by_role="admin",
            plan_id="candidate-ambiguous",
        )
