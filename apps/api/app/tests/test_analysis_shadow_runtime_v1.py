from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.application.analysis_passive_shadow import AnalysisPassiveShadow
from app.application.analysis_shadow_comparison_service import (
    AnalysisShadowComparisonService,
)
from app.application.analysis_shadow_runner import AnalysisShadowRunner
from app.application.evidence_assembler import EvidenceAssembler
from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonService,
)
from app.application.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.application.legacy_capability_projector import LegacyCapabilityProjection
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
    SqliteAnalysisShadowComparisonStore,
)
from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
    SqliteExecutionEvidenceComparisonStore,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_shadow import _env, _packet
from app.tests._analysis_v2_fixtures import (
    comparison_input,
    metric_envelope,
    requirement,
)
from app.tests.test_answer_view_model_contract_v1 import _view


class _BrokenDirectiveResolver:
    def resolve(self, route_plan: object, evidence: object) -> None:
        del route_plan, evidence
        raise RuntimeError("provider detail must not enter the admin record")


def test_passive_analysis_shadow_consumes_one_governed_bundle_and_is_visible(
    tmp_path,
) -> None:
    now = datetime.now(UTC)
    planned = _planned_proceed()
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb_default",),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'analysis-shadow.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    execution_store = SqliteExecutionEvidenceComparisonStore(sessions)
    analysis_store = SqliteAnalysisShadowComparisonStore(sessions)
    analysis_service = AnalysisShadowComparisonService(analysis_store)
    execution_shadow = ExecutionEvidenceShadow(
        comparison_service=ExecutionEvidenceComparisonService(execution_store),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="validation_snapshot",
    )
    shadow = AnalysisPassiveShadow(
        execution_evidence_shadow=execution_shadow,
        runner=AnalysisShadowRunner(),
        comparison_service=analysis_service,
    )
    source = EvidencePack(
        query="governed query",
        index_version="kb-default-v1",
        items=[
            EvidenceItem(
                text="The governed document supports this factual statement.",
                score=0.91,
                source_type="chunk",
                kb_id="kb_default",
                file_id="file-1",
                source_span="page:1",
            )
        ],
    )

    execution_record = shadow.observe_best_effort(
        capture_capability_result(
            "knowledge_search",
            source,
            duration_ms=8,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("governed query", "request-1"),
    )

    assert execution_record is not None
    page = analysis_service.list_page(page=1, page_size=20)
    assert page.total == 1
    detail = analysis_service.detail(page.items[0].comparison_id)
    assert detail.analysis_kind == "grounded_answer"
    assert detail.legacy.data_access_count == 1
    assert detail.verdict == "shadow_verified_with_limitations"
    assert detail.evidence.sufficiency_outcome == "stop_with_limitations"
    assert detail.evidence.evidence_item_count == 1
    assert detail.shadow.verified_claim_count == 1
    assert detail.shadow.snapshot is not None
    assert [stage.stage for stage in detail.stages] == [
        "directive",
        "handoff",
        "candidate",
        "verification",
        "snapshot",
    ]


def test_analysis_shadow_runner_builds_a_verified_snapshot_from_typed_evidence() -> None:
    subjects = ("subject-a", "subject-b")
    requirements = (requirement("requirement-metric", subjects),)
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="a",
                subjects=("subject-a",),
                requirement_id="requirement-metric",
                metric_id="strength",
                value=10,
                unit="MPa",
            ),
            metric_envelope(
                suffix="b",
                subjects=("subject-b",),
                requirement_id="requirement-metric",
                metric_id="strength",
                value=12,
                unit="MPa",
            ),
        ),
        requirements=requirements,
        subjects=subjects,
        dimensions=("strength",),
    )
    planned = _planned_proceed()
    comparison_goal = planned.plan.goals[0].model_copy(update={"goal_type": "business.comparison"})
    route_plan = planned.plan.model_copy(update={"goals": (comparison_goal,)})
    runner = AnalysisShadowRunner()

    record = runner.run(
        route_plan=route_plan,
        evidence=analysis_input.evidence,
        sufficiency=analysis_input.sufficiency_decision,
        legacy=LegacyCapabilityProjection(
            capability_id="descriptive_analytics",
            result_status="completed",
            dimensions=(),
            item_count=2,
            data_access_count=1,
        ),
        execution_evidence_comparison_id=None,
        observed_at=analysis_input.handoff_at,
    )

    assert record.analysis_kind == "comparison"
    assert record.verdict == "shadow_verified"
    assert record.shadow.snapshot is not None
    matrix = record.shadow.snapshot.comparison_matrices[0]
    assert {(cell.subject_ref, cell.dimension_id) for cell in matrix.cells} == {
        ("subject-a", "strength"),
        ("subject-b", "strength"),
    }

    failed = AnalysisShadowRunner(resolver=_BrokenDirectiveResolver()).run(
        route_plan=route_plan,
        evidence=analysis_input.evidence,
        sufficiency=analysis_input.sufficiency_decision,
        legacy=LegacyCapabilityProjection(
            capability_id="descriptive_analytics",
            result_status="completed",
            dimensions=(),
            item_count=2,
            data_access_count=1,
        ),
        execution_evidence_comparison_id=None,
        observed_at=analysis_input.handoff_at,
    )
    assert failed.verdict == "shadow_error"
    assert failed.shadow.outcome == "failed"
    assert failed.shadow.reason_codes == ("ANALYSIS_SHADOW_UNEXPECTED_FAILURE",)
    assert failed.stages[-1].status == "failed"


def test_analysis_shadow_store_filters_without_reading_a_data_source(tmp_path) -> None:
    now = datetime.now(UTC)
    engine = make_engine(f"sqlite:///{(tmp_path / 'filters.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteAnalysisShadowComparisonStore(sessions, clock=lambda: now)
    service = AnalysisShadowComparisonService(store)

    assert service.summary().total == 0
    assert service.list_page(page=1, page_size=20).items == ()


def test_primary_delivery_is_not_vetoed_by_shadow_comparison_projection() -> None:
    """A passive comparison outcome cannot decide an already-closed Primary view."""

    planned = _planned_proceed()
    expected_view = _view()

    class _Execution:
        def run(self, *_args, **_kwargs):
            return SimpleNamespace(
                comparison_record=None,
                evidence=object(),
                sufficiency=SimpleNamespace(assessed_at=datetime.now(UTC)),
                legacy_projection=object(),
            )

    class _Runner:
        def run(self, *, delivery_view_consumer, **_kwargs):
            delivery_view_consumer(expected_view)
            return SimpleNamespace(
                shadow=SimpleNamespace(
                    outcome="failed",
                    reason_codes=("SHADOW_COMPARISON_FAILED",),
                )
            )

    class _Comparison:
        def record_best_effort(self, record):
            return record

    runtime = AnalysisPassiveShadow(
        execution_evidence_shadow=_Execution(),
        runner=_Runner(),
        comparison_service=_Comparison(),
    )

    result = runtime.run_primary(
        object(),
        envelope=_env("request-1"),
        route_plan=planned.plan,
        grant=planned.grant,
        context_packet=None,
    )

    assert result.view_model == expected_view
