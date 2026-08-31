"""Contract closure tests for OperationReview v1."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain.observability.operation_review import ExecutionComparisonV1, OperationReviewV1


def test_review_rejects_reordered_layers_and_unknown_payloads() -> None:
    rows = [
        {
            "layer": layer,
            "actual_status": "not_recorded",
            "actual_authority": "none",
            "assessment": "missing",
            "metric_count": 0,
            "artifact_count": 0,
        }
        for layer in ("query_routing", "execution", "evidence", "analysis", "delivery")
    ]

    with pytest.raises(ValidationError, match="fixed five-layer order"):
        ExecutionComparisonV1(verdict="partial", rows=tuple(reversed(rows)))

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OperationReviewV1.model_validate(
            {
                "request_id": "req-1",
                "generated_at": datetime.now(UTC),
                "query": {
                    "route": "hybrid",
                    "query_type": "business_lookup",
                    "latency_ms": 1,
                    "disposition": "proceed",
                    "terminal_stage": "delivery",
                    "refused": False,
                    "execution_invoked": True,
                    "retrieval_invoked": True,
                    "sql": "select secret",
                },
                "comparison": {"verdict": "partial", "rows": rows},
                "quality": {
                    "verdict": "not_assessable",
                    "checks": [],
                    "evidence_count": 0,
                    "citation_count": 0,
                },
            }
        )
