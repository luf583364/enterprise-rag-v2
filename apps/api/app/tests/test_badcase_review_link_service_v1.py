from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.badcase_review_link_service import BadCaseReviewLinkService
from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonEngine,
)
from app.domain.observability.badcase import BadCaseReviewConflict, BadCaseStore
from app.domain.observability.badcase_review_link import BadCaseReviewInputV1
from app.tests._execution_evidence_comparison_fixtures import comparison_input


class _OperationReader:
    def __init__(self, *, request_id: str = "request-1", error: Exception | None = None) -> None:
        self._request_id = request_id
        self._error = error

    def detail(self, request_id: str):
        if self._error is not None:
            raise self._error
        return SimpleNamespace(request_id=self._request_id, secret_payload="never-project")


class _PageReader:
    def __init__(
        self,
        items: tuple[object, ...] = (),
        *,
        error: Exception | None = None,
        returned_page: int | None = None,
    ) -> None:
        self._items = items
        self._error = error
        self._returned_page = returned_page

    def list_page(self, *, page: int, page_size: int, **_: object):
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            items=self._items if page == 1 else (),
            page=self._returned_page or page,
            page_size=page_size,
            pages=1,
        )


def _comparison(request_id: str = "request-1") -> object:
    return SimpleNamespace(
        comparison_id="comparison-1",
        request_ref=SimpleNamespace(request_id=request_id),
        record_hash="a" * 64,
        raw_payload={"customer_row": "never-project"},
    )


def _evaluation(request_id: str = "request-1") -> object:
    return SimpleNamespace(
        evaluation=SimpleNamespace(
            evaluation_id="evaluation-1",
            request_id=request_id,
            evaluation_hash="b" * 64,
            metrics={"secret_score": 0.42},
        ),
        review=SimpleNamespace(judgement="worse"),
    )


def _service(
    store: BadCaseStore,
    *,
    clock=lambda: datetime(2026, 8, 10, 8, 0, tzinfo=UTC),
    operation_reader=None,
    comparison_reader=None,
    evaluation_reader=None,
) -> BadCaseReviewLinkService:
    return BadCaseReviewLinkService(
        badcase_store=store,
        operation_snapshot_reader=operation_reader,
        execution_comparison_reader=comparison_reader,
        analysis_evaluation_reader=evaluation_reader,
        clock=clock,
    )


def test_legacy_projection_is_allowlisted_and_does_not_leak_metadata() -> None:
    store = BadCaseStore()
    captured = store.capture_pending(
        "为什么没有召回？",
        label="legacy-review",
        metadata={
            "source_request_id": "request-1",
            "target_module": "retrieval",
            "expected_answer": "应有结果",
            "review_note": "等待复核",
            "sql": "select * from customer_secret",
            "prompt": "hidden prompt",
            "arbitrary": {"nested": "secret"},
        },
    )

    projected = _service(store).get_case(captured.case_id)
    wire = projected.model_dump(mode="json")

    assert projected.review_authority == "legacy"
    assert projected.label == "legacy-review"
    assert projected.target_module == "retrieval"
    assert projected.expected_answer == "应有结果"
    assert projected.note == "等待复核"
    assert projected.review_link is None
    assert "metadata" not in wire
    assert "sql" not in str(wire)
    assert "hidden prompt" not in str(wire)
    assert [item.status for item in projected.associations] == [
        "disabled",
        "disabled",
        "disabled",
    ]


def test_save_review_binds_actor_timestamps_and_exact_revision() -> None:
    store = BadCaseStore()
    captured = store.capture_pending(
        "复核问题",
        metadata={"source_request_id": "request-1"},
    )
    first_time = datetime(2026, 8, 10, 8, 0, tzinfo=UTC)
    second_time = first_time + timedelta(minutes=5)

    first = _service(store, clock=lambda: first_time).save_review(
        captured.case_id,
        BadCaseReviewInputV1(
            label="首次复核",
            target_module="routing",
            expected_answer="应进入知识检索",
            note="管理员确认",
        ),
        reviewer_actor_id="admin-1",
    )
    second = _service(store, clock=lambda: second_time).save_review(
        captured.case_id,
        BadCaseReviewInputV1(
            label="二次复核",
            target_module="retrieval",
            expected_answer="应返回证据",
            note="根因修订",
            expected_revision=1,
        ),
        reviewer_actor_id="admin-2",
    )

    assert first.review_authority == "governed"
    assert first.review_link.revision == 1
    assert first.review_link.reviewer_actor_id == "admin-1"
    assert first.review_link.created_at == first_time
    assert second.review_link.revision == 2
    assert second.review_link.reviewer_actor_id == "admin-2"
    assert second.review_link.created_at == first_time
    assert second.review_link.updated_at == second_time

    with pytest.raises(BadCaseReviewConflict):
        _service(store).save_review(
            captured.case_id,
            BadCaseReviewInputV1(
                label="过期表单",
                target_module="analysis",
                expected_revision=1,
            ),
            reviewer_actor_id="admin-stale",
        )
    assert _service(store).get_case(captured.case_id).review_link.revision == 2


def test_associations_expose_only_safe_refs_for_matching_request() -> None:
    store = BadCaseStore()
    captured = store.capture_pending(
        "关联诊断",
        metadata={"source_request_id": "request-1", "token": "never-project"},
    )
    service = _service(
        store,
        operation_reader=_OperationReader(),
        comparison_reader=_PageReader((_comparison(),)),
        evaluation_reader=_PageReader((_evaluation(),)),
    )

    projected = service.get_case(captured.case_id)

    assert [item.status for item in projected.associations] == [
        "available",
        "available",
        "available",
    ]
    assert [item.artifacts[0].artifact_id for item in projected.associations] == [
        "request-1",
        "comparison-1",
        "evaluation-1",
    ]
    assert projected.associations[1].artifacts[0].artifact_hash == "a" * 64
    assert projected.associations[2].artifacts[0].artifact_hash == "b" * 64
    assert "customer_row" not in str(projected.model_dump(mode="json"))
    assert "secret_score" not in str(projected.model_dump(mode="json"))


def test_execution_association_accepts_real_comparison_contract() -> None:
    record = ExecutionEvidenceComparisonEngine().compare(comparison_input())
    store = BadCaseStore()
    captured = store.capture_pending(
        "真实 comparison 合同",
        metadata={"source_request_id": record.request_ref.request_id},
    )

    projected = _service(
        store,
        comparison_reader=_PageReader((record,)),
    ).get_case(captured.case_id)
    association = projected.associations[1]

    assert association.status == "available"
    assert association.artifacts[0].artifact_id == record.comparison_id
    assert association.artifacts[0].artifact_hash == record.record_hash


def test_association_statuses_are_explicit_for_missing_disabled_unavailable_and_mismatch() -> None:
    no_source_store = BadCaseStore()
    no_source = no_source_store.capture_pending("没有 request id")
    assert [
        item.status for item in _service(no_source_store).get_case(no_source.case_id).associations
    ] == ["not_recorded", "not_recorded", "not_recorded"]

    disabled_store = BadCaseStore()
    disabled = disabled_store.capture_pending(
        "reader disabled",
        metadata={"source_request_id": "request-1"},
    )
    assert [
        item.status for item in _service(disabled_store).get_case(disabled.case_id).associations
    ] == [
        "disabled",
        "disabled",
        "disabled",
    ]

    unavailable = _service(
        disabled_store,
        operation_reader=_OperationReader(error=RuntimeError("offline")),
        comparison_reader=_PageReader(error=RuntimeError("offline")),
        evaluation_reader=_PageReader(error=RuntimeError("offline")),
    ).get_case(disabled.case_id)
    assert [item.status for item in unavailable.associations] == [
        "unavailable",
        "unavailable",
        "unavailable",
    ]

    mismatch = _service(
        disabled_store,
        operation_reader=_OperationReader(request_id="request-other"),
        comparison_reader=_PageReader((_comparison("request-other"),)),
        evaluation_reader=_PageReader((_evaluation("request-other"),)),
    ).get_case(disabled.case_id)
    assert [item.status for item in mismatch.associations] == [
        "mismatch",
        "not_recorded",
        "not_recorded",
    ]


def test_lookup_errors_and_malformed_pagination_have_distinct_statuses() -> None:
    store = BadCaseStore()
    captured = store.capture_pending(
        "关联错误语义",
        metadata={"source_request_id": "request-1"},
    )

    projected = _service(
        store,
        operation_reader=_OperationReader(error=LookupError("not found")),
        comparison_reader=_PageReader(returned_page=99),
        evaluation_reader=_PageReader(returned_page=99),
    ).get_case(captured.case_id)

    assert [item.status for item in projected.associations] == [
        "not_recorded",
        "unavailable",
        "unavailable",
    ]


def test_association_artifacts_are_deterministically_bounded_and_conflicts_fail_closed() -> None:
    store = BadCaseStore()
    captured = store.capture_pending(
        "关联数量边界",
        metadata={"source_request_id": "request-1"},
    )
    many = tuple(
        SimpleNamespace(
            comparison_id=f"comparison-{index:02d}",
            request_ref=SimpleNamespace(request_id="request-1"),
            record_hash=f"{index:064x}",
        )
        for index in range(40)
    )
    bounded = _service(store, comparison_reader=_PageReader(many)).get_case(captured.case_id)
    comparison = bounded.associations[1]

    assert comparison.status == "available"
    assert len(comparison.artifacts) == 32
    assert tuple(item.artifact_id for item in comparison.artifacts) == tuple(
        f"comparison-{index:02d}" for index in range(32)
    )
    assert "ASSOCIATION_RESULTS_TRUNCATED" in comparison.reason_codes

    conflicting = (
        SimpleNamespace(
            comparison_id="comparison-same",
            request_ref=SimpleNamespace(request_id="request-1"),
            record_hash="a" * 64,
        ),
        SimpleNamespace(
            comparison_id="comparison-same",
            request_ref=SimpleNamespace(request_id="request-1"),
            record_hash="b" * 64,
        ),
    )
    mismatch = _service(
        store,
        comparison_reader=_PageReader(conflicting),
    ).get_case(captured.case_id)
    assert mismatch.associations[1].status == "mismatch"
