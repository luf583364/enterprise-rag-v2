from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain.observability.badcase import (
    BadCaseReviewConflict,
    BadCaseStore,
    IsolationBlocked,
)
from app.domain.observability.badcase_review_link import (
    BADCASE_REVIEW_METADATA_KEY,
    BadCaseReviewLinkV1,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_badcase import SqliteBadCaseStore


def _sqlite_store(db_path: Path) -> SqliteBadCaseStore:
    engine = make_engine(f"sqlite:///{db_path}")
    init_db(engine)
    return SqliteBadCaseStore(make_session_factory(engine))


@pytest.fixture(params=("memory", "sqlite"))
def store(request: pytest.FixtureRequest, tmp_path: Path):
    if request.param == "memory":
        return BadCaseStore()
    return _sqlite_store(tmp_path / "badcase-review.db")


def _review(
    *,
    case_id: str,
    revision: int,
    reviewer: str = "admin-1",
    created_at: datetime | None = None,
) -> BadCaseReviewLinkV1:
    created_at = created_at or datetime(2026, 8, 10, 8, 0, tzinfo=UTC)
    return BadCaseReviewLinkV1(
        case_id=case_id,
        request_id="request-1",
        revision=revision,
        label=f"review-{revision}",
        target_module="retrieval",
        expected_answer="应返回已授权知识库中的依据",
        note=f"revision {revision}",
        reviewer_actor_id=reviewer,
        created_at=created_at,
        updated_at=created_at + timedelta(minutes=revision - 1),
    )


def test_governed_review_requires_first_revision_then_exact_plus_one(store) -> None:
    captured = store.capture_pending(
        "为什么没有召回？",
        metadata={"source_request_id": "request-1", "unrelated_secret": "never-project"},
    )

    first = store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=1),
        expected_revision=None,
    )
    second = store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=2),
        expected_revision=1,
    )

    assert first.metadata[BADCASE_REVIEW_METADATA_KEY]["revision"] == 1
    assert second.metadata[BADCASE_REVIEW_METADATA_KEY]["revision"] == 2
    assert second.label == "review-2"
    assert second.metadata["target_module"] == "retrieval"
    assert second.metadata["expected_answer"] == "应返回已授权知识库中的依据"
    assert second.metadata["review_note"] == "revision 2"
    assert second.metadata["unrelated_secret"] == "never-project"

    with pytest.raises(BadCaseReviewConflict):
        store.save_governed_review(
            captured.case_id,
            review=_review(case_id=captured.case_id, revision=4),
            expected_revision=2,
        )
    assert store.get(captured.case_id).metadata[BADCASE_REVIEW_METADATA_KEY]["revision"] == 2


def test_governed_review_rejects_stale_revision_without_partial_write(store) -> None:
    captured = store.capture_pending(
        "需要人工复核",
        label="legacy-label",
        metadata={"source_request_id": "request-1", "keep": "original"},
    )
    store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=1),
        expected_revision=None,
    )
    store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=2, reviewer="admin-2"),
        expected_revision=1,
    )

    with pytest.raises(BadCaseReviewConflict) as conflict:
        store.save_governed_review(
            captured.case_id,
            review=_review(case_id=captured.case_id, revision=2, reviewer="stale-admin"),
            expected_revision=1,
        )

    current = store.get(captured.case_id)
    assert conflict.value.current_revision == 2
    assert current.metadata[BADCASE_REVIEW_METADATA_KEY]["reviewer_actor_id"] == "admin-2"
    assert current.metadata["keep"] == "original"


def test_governed_review_rejects_timestamp_regression(store) -> None:
    captured = store.capture_pending(
        "时间戳必须单调",
        metadata={"source_request_id": "request-1"},
    )
    started_at = datetime(2026, 8, 10, 8, 0, tzinfo=UTC)
    first = _review(case_id=captured.case_id, revision=1, created_at=started_at)
    second = _review(case_id=captured.case_id, revision=2, created_at=started_at).model_copy(
        update={"updated_at": started_at + timedelta(minutes=10)}
    )
    regressing = _review(case_id=captured.case_id, revision=3, created_at=started_at).model_copy(
        update={"updated_at": started_at + timedelta(minutes=5)}
    )
    store.save_governed_review(
        captured.case_id,
        review=first,
        expected_revision=None,
    )
    store.save_governed_review(
        captured.case_id,
        review=second,
        expected_revision=1,
    )

    with pytest.raises(BadCaseReviewConflict) as conflict:
        store.save_governed_review(
            captured.case_id,
            review=regressing,
            expected_revision=2,
        )

    assert conflict.value.reason == "updated_at_regression"
    assert store.get(captured.case_id).metadata[BADCASE_REVIEW_METADATA_KEY]["revision"] == 2


def test_terminal_actions_require_current_review_revision_and_keep_isolation_gate(store) -> None:
    captured = store.capture_pending(
        "冻结评测中完全相同的问题",
        metadata={"source_request_id": "request-1"},
    )
    store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=1),
        expected_revision=None,
    )

    with pytest.raises(BadCaseReviewConflict):
        store.promote_governed(
            captured.case_id,
            expected_review_revision=2,
            frozen_eval_texts=[],
        )
    with pytest.raises(IsolationBlocked):
        store.promote_governed(
            captured.case_id,
            expected_review_revision=1,
            frozen_eval_texts=["冻结评测中完全相同的问题"],
        )
    assert store.get(captured.case_id).status == "pending"

    promoted = store.promote_governed(
        captured.case_id,
        expected_review_revision=1,
        frozen_eval_texts=["另一个完全不同的问题"],
    )
    assert promoted.status == "promoted"
    assert promoted.promoted_at is not None


def test_reject_governed_requires_current_review_revision(store) -> None:
    captured = store.capture_pending(
        "拒绝这个样本",
        metadata={"source_request_id": "request-1"},
    )
    store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=1),
        expected_revision=None,
    )

    with pytest.raises(BadCaseReviewConflict):
        store.reject_governed(captured.case_id, expected_review_revision=3)
    assert store.get(captured.case_id).status == "pending"

    rejected = store.reject_governed(captured.case_id, expected_review_revision=1)
    assert rejected.status == "rejected"


@pytest.mark.parametrize("binding", ("case", "request"))
def test_terminal_actions_reject_misbound_persisted_review(store, binding: str) -> None:
    captured = store.capture_pending(
        "损坏绑定不能进入终态",
        metadata={"source_request_id": "request-1"},
    )
    review = _review(case_id=captured.case_id, revision=1)
    payload = review.model_dump(mode="json")
    if binding == "case":
        payload["case_id"] = "case-other"
    else:
        payload["request_id"] = "request-other"
    store.update_review(
        captured.case_id,
        metadata={BADCASE_REVIEW_METADATA_KEY: payload},
    )

    with pytest.raises(BadCaseReviewConflict) as conflict:
        store.reject_governed(captured.case_id, expected_review_revision=1)

    assert conflict.value.reason == f"{binding}_binding_mismatch"
    assert store.get(captured.case_id).status == "pending"


def test_sqlite_governed_review_survives_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "restart.db"
    first_store = _sqlite_store(db_path)
    captured = first_store.capture_pending(
        "持久化复核",
        metadata={"source_request_id": "request-1"},
    )
    first_store.save_governed_review(
        captured.case_id,
        review=_review(case_id=captured.case_id, revision=1),
        expected_revision=None,
    )

    restarted = _sqlite_store(db_path)
    loaded = restarted.get(captured.case_id)

    assert loaded is not None
    assert loaded.metadata[BADCASE_REVIEW_METADATA_KEY]["revision"] == 1
    assert loaded.metadata[BADCASE_REVIEW_METADATA_KEY]["reviewer_actor_id"] == "admin-1"
