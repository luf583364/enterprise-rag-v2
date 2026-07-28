from app.application.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis_shadow_runner import AnalysisShadowRunner
from app.application.delivery_shadow_v1 import DeliveryShadowV1
from app.application.evidence_citation_catalog_v1 import (
    EvidenceCitationCatalogBuilderV1,
)
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.delivery_ports import DeliveryShadowObserverPort
from app.domain.agent_run.execution_result import ArtifactRef
from app.application.legacy_capability_projector import LegacyCapabilityProjection
from app.tests._analysis_v2_fixtures import (
    comparison_input,
    metric_envelope,
    requirement,
)
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.tests.test_route_plan_cutover import _planned_proceed


class _RecordingSink:
    def __init__(self) -> None:
        self.spans = []

    def record_query(self, record) -> None:
        return None

    def record_audit(self, record) -> None:
        return None

    def record_span(self, record) -> None:
        self.spans.append(record)


class _FailingSink(_RecordingSink):
    def record_span(self, record) -> None:
        raise RuntimeError("observability unavailable")


def _snapshot_result(snapshot) -> AnalysisSnapshotBuildResultV2:
    return AnalysisSnapshotBuildResultV2(
        build_result_id="delivery-shadow-snapshot-build",
        verification_result_ref=ArtifactRef(
            artifact_id="delivery-shadow-verification",
            revision=1,
            artifact_hash="a" * 64,
        ),
        outcome="built",
        snapshot=snapshot,
        reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
    )


def test_evidence_catalog_is_authoritative_and_delivery_shadow_is_payload_free() -> None:
    handoff, snapshot, *_ = _delivery_case("analytics")
    assert handoff.analysis_input is not None
    evidence = handoff.analysis_input.evidence
    catalog = EvidenceCitationCatalogBuilderV1().build(evidence)

    assert len(catalog.items) == 1
    assert catalog.items[0].source_type == "analytics_snapshot"
    assert catalog.items[0].evidence_id == evidence.items[0].evidence_id
    catalog_text = catalog.model_dump_json()
    assert '"value":3500' not in catalog_text
    assert "MPa" not in catalog_text

    sink = _RecordingSink()
    observer = DeliveryShadowV1(observability_sink=sink)
    assert isinstance(observer, DeliveryShadowObserverPort)
    projection = observer.observe_best_effort(
        evidence=evidence,
        handoff=handoff,
        snapshot_result=_snapshot_result(snapshot),
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=snapshot.data_as_of,
    )

    assert projection.outcome == "projected"
    assert projection.section_count > 0
    assert projection.block_count > 0
    assert projection.citation_count == 1
    assert len(sink.spans) == 1
    assert sink.spans[0].name == "delivery.shadow"
    span_text = sink.spans[0].model_dump_json()
    assert "3500" not in span_text
    assert "MPa" not in span_text


def test_delivery_shadow_is_best_effort_when_observability_fails() -> None:
    handoff, snapshot, *_ = _delivery_case("analytics")
    assert handoff.analysis_input is not None

    projection = DeliveryShadowV1(
        observability_sink=_FailingSink(),
    ).observe_best_effort(
        evidence=handoff.analysis_input.evidence,
        handoff=handoff,
        snapshot_result=_snapshot_result(snapshot),
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=snapshot.data_as_of,
    )

    assert projection.outcome == "projected"


def test_delivery_shadow_publishes_the_exact_projected_view_model() -> None:
    handoff, snapshot, *_ = _delivery_case("analytics")
    assert handoff.analysis_input is not None
    captured = []

    projection = DeliveryShadowV1(
        observability_sink=_RecordingSink(),
    ).observe_best_effort(
        evidence=handoff.analysis_input.evidence,
        handoff=handoff,
        snapshot_result=_snapshot_result(snapshot),
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=snapshot.data_as_of,
        view_model_consumer=captured.append,
    )

    assert projection.outcome == "projected"
    assert len(captured) == 1
    assert captured[0].content_hash == projection.view_model_hash
    assert captured[0].request_id == handoff.decision.request_ref.request_id


def test_delivery_shadow_projects_verified_record_view_as_data_table() -> None:
    handoff, snapshot, output, *_ = _delivery_case("db")
    assert handoff.analysis_input is not None
    captured = []

    projection = DeliveryShadowV1(
        observability_sink=_RecordingSink(),
    ).observe_best_effort(
        evidence=handoff.analysis_input.evidence,
        handoff=handoff,
        snapshot_result=_snapshot_result(snapshot),
        verified_data_views=output.verified_data_views,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=snapshot.data_as_of,
        view_model_consumer=captured.append,
    )

    assert projection.outcome == "projected"
    assert len(captured) == 1
    table_blocks = [block for block in captured[0].blocks if block.kind == "data_table"]
    assert len(table_blocks) == 1
    assert table_blocks[0].data_view_id == output.verified_data_views[0].data_view_id


def test_analysis_shadow_uses_handoff_v2_before_delivery_projection() -> None:
    subjects = ("subject-a", "subject-b")
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="a",
                subjects=("subject-a",),
                requirement_id="requirement-a",
                metric_id="strength",
                value=10,
                unit="MPa",
            ),
            metric_envelope(
                suffix="b",
                subjects=("subject-b",),
                requirement_id="requirement-b",
                metric_id="strength",
                value=12,
                unit="MPa",
            ),
        ),
        requirements=(
            requirement("requirement-a", ("subject-a",)),
            requirement("requirement-b", ("subject-b",)),
        ),
        subjects=subjects,
    )
    planned = _planned_proceed()
    comparison_goal = planned.plan.goals[0].model_copy(
        update={
            "goal_type": "business.comparison",
            "entity_refs": subjects,
        }
    )
    route_plan = planned.plan.model_copy(
        update={
            "route_plan_id": analysis_input.evidence.plan_ref.route_plan_id,
            "revision": analysis_input.evidence.plan_ref.route_plan_revision,
            "goals": (comparison_goal,),
        }
    )
    routing = AnalysisDirectiveService().build(route_plan)
    assert routing.directive is not None
    sink = _RecordingSink()

    record = AnalysisShadowRunner(
        delivery_shadow=DeliveryShadowV1(observability_sink=sink),
    ).run(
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
        analysis_directive=routing.directive,
        analysis_directive_decision=routing.decision,
        execution_evidence_comparison_id=None,
        observed_at=analysis_input.handoff_at,
        locale="zh-CN",
        timezone="Asia/Shanghai",
    )

    assert record.verdict == "shadow_verified"
    assert len(sink.spans) == 1
    assert sink.spans[0].name == "delivery.shadow"
    assert sink.spans[0].attributes["outcome"] == "projected"
