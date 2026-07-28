from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.application.analysis_shadow_evaluation_service import (
    AnalysisShadowEvaluationService,
)
from app.domain.observability.analysis_shadow_evaluation import (
    AnalysisShadowReviewInput,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_analysis_shadow_review_store import (
    SqliteAnalysisShadowReviewStore,
)
from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
    SqliteAnalysisShadowComparisonStore,
)
from app.tests.test_analysis_shadow_evaluation_v1 import _record

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.smoke.analysis_shadow_pilot_gate import (  # noqa: E402
    LOCAL_REQUIRED_FLAGS,
    REQUIRED_ARTIFACTS,
    REVIEW_FLAG,
    evaluate_gate,
)


def test_gate_is_incomplete_without_owner_thresholds(tmp_path: Path) -> None:
    database = _database_with_review(tmp_path)
    repo_root = _configured_repo_root(tmp_path)

    report = evaluate_gate(
        repo_root,
        database,
        minimum_comparison_records=None,
        minimum_reviewed_records=None,
        maximum_blocked_rate=None,
        maximum_worse_rate=None,
    )

    assert report["status"] == "INCOMPLETE"


def test_gate_passes_only_with_declared_satisfied_thresholds(tmp_path: Path) -> None:
    database = _database_with_review(tmp_path)
    repo_root = _configured_repo_root(tmp_path)

    report = evaluate_gate(
        repo_root,
        database,
        minimum_comparison_records=1,
        minimum_reviewed_records=1,
        maximum_blocked_rate=1,
        maximum_worse_rate=0,
        required_analysis_kinds=("comparison",),
    )

    assert report["status"] == "PASS", report
    assert report["metrics"]["comparison_records"] == 1
    assert report["metrics"]["reviewed_records"] == 1


def _configured_repo_root(tmp_path: Path) -> Path:
    root = tmp_path / "configured-repo"
    root.mkdir()
    (root / ".env").write_text(
        "\n".join(f"{name}=true" for name in sorted(LOCAL_REQUIRED_FLAGS)),
        encoding="utf-8",
    )
    (root / ".env.example").write_text(f"{REVIEW_FLAG}=false\n", encoding="utf-8")
    for relative_path in REQUIRED_ARTIFACTS:
        artifact = root / relative_path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text("test artifact\n", encoding="utf-8")
    return root


def _database_with_review(tmp_path: Path) -> Path:
    database = tmp_path / "analysis-shadow-gate.db"
    now = datetime.now(UTC)
    engine = make_engine(f"sqlite:///{database.as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    comparisons = SqliteAnalysisShadowComparisonStore(sessions, clock=lambda: now)
    record = _record().model_copy(
        update={
            "created_at": now - timedelta(minutes=1),
            "expires_at": now + timedelta(days=30),
        }
    )
    comparisons.append(record)
    service = AnalysisShadowEvaluationService(
        comparisons,
        SqliteAnalysisShadowReviewStore(sessions),
        clock=lambda: now,
    )
    service.save_review(
        record.comparison_id,
        AnalysisShadowReviewInput(judgement="equivalent"),
        reviewer_actor_id="gate-reviewer",
    )
    return database
