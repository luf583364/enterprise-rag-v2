"""Local multi-source Evidence ingress; no real model or database acceptance."""

from datetime import timedelta

import pytest

from app.application.orchestration.artifact_resolver import ArtifactResolverError
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.evidence.execution_loop_evidence_pipeline import (
    build_execution_loop_evidence_pipeline_v3,
)
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_loop import ExecutionLoopReceiptV1, ExecutionStepReceiptV1
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.tests.test_execution_loop_evidence_v1 import _LocalKnownMonthlyTool, _known_loop, _manifest


def _source(monkeypatch, windows=(((1, 7),), ((7, 13),))):
    h = _known_loop(monkeypatch, windows=windows)
    h.manifest = _manifest(h)
    h.ref = h.env.artifacts.put("execution-loop-evidence-input.v1", h.manifest)
    h.env.artifacts.put("analysis-directive.v2", h.env.h.root_input.analysis_directive)
    h.evidence = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "evidence"}))
    return h


def _pipeline(h, **updates):
    values = dict(
        pipeline_id="fixture:loop-evidence",
        source_manifest_ref=h.ref,
        artifacts=h.evidence,
        analysis_budget=AnalysisBudget(
            max_claims=64, max_comparison_cells=64, max_output_tokens=2048, max_duration_ms=3000
        ),
        coordinated_at=h.env.h.clock(),
    )
    return build_execution_loop_evidence_pipeline_v3(**(values | updates))


def test_actual_child_sources_build_one_evidence_analysis_handoff(monkeypatch):
    h = _source(monkeypatch)
    result = _pipeline(h)
    assert result.analysis_input is not None
    assert result.evidence_bundle.source_manifest_ref == h.ref
    assert len(result.evidence_bundle.original_items) == 12
    assert result.analysis_input.evidence_data_as_of() == h.env.h.root_input.data_profile.data_as_of
    assert result.analysis_input.handoff_mode == "full"
    assert "POLICY_FILTER_COUNTS_UNAVAILABLE" in result.analysis_input.limitations
    assert len(result.citation_catalog.citations) == 12


def test_one_composite_step_keeps_both_nodes_and_all_original_months(monkeypatch):
    h = _source(monkeypatch, windows=(((1, 7), (7, 13)),))
    result = _pipeline(h)
    assert result.analysis_input is not None
    assert len(result.evidence_bundle.execution_batches) == 1
    assert len(result.evidence_bundle.query_specs) == 2
    assert len(result.evidence_bundle.items) == 12


def test_annual_plus_october_retains_alias_and_computes_month_coverage_once(monkeypatch):
    h = _source(monkeypatch, windows=(((1, 13),), ((10, 11),)))
    result = _pipeline(h)
    bundle = result.evidence_bundle
    assert result.analysis_input is not None
    assert len(bundle.original_items) == 13 and len(bundle.items) == 12
    selected = next(
        selection for selection in bundle.fact_selections if selection.alias_evidence_ids
    )
    assert selected.selected_evidence_id.startswith("fixture:loop-evidence:s0:")
    assert selected.alias_evidence_ids[0].startswith("fixture:loop-evidence:s1:")
    assert len(result.citation_catalog.citations) == 12
    assert bundle.requirement_coverage[0].required_distinct_items == 12


def test_only_october_is_refused_for_original_annual_goal_without_analysis_input(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    result = _pipeline(h)
    assert result.sufficiency_decision.outcome == "refused"
    assert result.analysis_input is None
    coverage = result.evidence_bundle.requirement_coverage[0]
    assert coverage.required_distinct_items == 12 and len(coverage.matching_item_ids) == 1
    assert result.evidence_bundle.root_query_spec == h.env.h.root_input.query_spec
    assert result.evidence_bundle.plan_ref == h.env.h.anchor.root_plan_ref


def test_later_same_month_conflict_is_rejected_before_analysis_input(monkeypatch):
    original = _LocalKnownMonthlyTool.execute_v2

    async def conflicting(self, node, context, typed_input, lineage, cancellation, **options):
        result = await original(self, node, context, typed_input, lineage, cancellation, **options)
        if len(self.calls) == 2:
            payload = _map_rows_to_payload(
                typed_input,
                rows=tuple(
                    (item.period_start, item.value_decimal + 1)
                    for item in result.payload.observations
                ),
                data_view_id=result.payload.data_view_id,
                source_provenance_hash=result.provenance[0].provenance_hash,
            )
            result = ToolResultEnvelopeV2.model_validate(
                result.model_dump()
                | {
                    "payload": payload,
                    "payload_descriptor": describe_inline_payload_v2(payload),
                }
            )
        return result

    monkeypatch.setattr(_LocalKnownMonthlyTool, "execute_v2", conflicting)
    h = _source(monkeypatch, windows=(((1, 13),), ((10, 11),)))
    with pytest.raises(ValueError, match="conflict"):
        _pipeline(h)


def _reseal_first_batch(h, **envelope_updates):
    """A well-formed sealed artifact still must pass independent Evidence ingress."""
    batch = h.env.artifacts.resolve(
        h.manifest.child_bindings[0].batch_ref,
        expected_kind="execution-result-batch.v2",
        expected_type=ExecutionResultBatchV2,
    )
    result = ToolResultEnvelopeV2.model_validate(batch.results[0].model_dump() | envelope_updates)
    results = (result,)
    altered = ExecutionResultBatchV2.model_validate(
        batch.model_dump()
        | {
            "batch_id": "fixture:resealed-batch",
            "results": results,
            "content_summary": summarize_content_v2(results),
            "failure_summary": summarize_failures_v2(results),
        }
    )
    batch_ref = h.env.artifacts.put("execution-result-batch.v2", altered)
    first = ExecutionStepReceiptV1.model_validate(
        h.outcome.receipt.steps[0].model_dump()
        | {
            "artifact_id": "fixture:resealed-step",
            "batch_ref": batch_ref,
        }
    )
    h.env.artifacts.put("execution-step-receipt.v1", first)
    receipt = ExecutionLoopReceiptV1.model_validate(
        h.outcome.receipt.model_dump()
        | {
            "artifact_id": "fixture:resealed-receipt",
            "steps": (first, *h.outcome.receipt.steps[1:]),
        }
    )
    receipt_ref = h.env.artifacts.put("execution-loop-receipt.v1", receipt)
    child = h.manifest.child_bindings[0].model_copy(
        update={"step_receipt_ref": first.to_ref(), "batch_ref": batch_ref}
    )
    manifest = ExecutionLoopEvidenceInputV1.model_validate(
        h.manifest.model_dump()
        | {
            "artifact_id": "fixture:resealed-manifest",
            "loop_receipt_ref": receipt_ref,
            "child_bindings": (child, *h.manifest.child_bindings[1:]),
        }
    )
    h.ref = h.env.artifacts.put("execution-loop-evidence-input.v1", manifest)


@pytest.mark.parametrize(
    "freshness",
    [
        dict(status="unknown", reason_code="FIXTURE_UNKNOWN"),
        dict(status="not_applicable"),
        "wrong_known",
    ],
)
def test_resealed_source_requires_known_exact_profile_watermark(monkeypatch, freshness):
    h = _source(monkeypatch, windows=(((10, 11),),))
    if freshness == "wrong_known":
        freshness = dict(
            status="known",
            data_as_of=h.env.h.root_input.data_profile.data_as_of - timedelta(days=1),
        )
    _reseal_first_batch(h, freshness=freshness)
    with pytest.raises(ValueError, match="watermark"):
        _pipeline(h)


def test_resealed_result_cannot_drop_an_original_subject_binding(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    batch = h.env.artifacts.resolve(
        h.manifest.child_bindings[0].batch_ref,
        expected_kind="execution-result-batch.v2",
        expected_type=ExecutionResultBatchV2,
    )
    bindings = tuple(
        binding.model_copy(update={"subject_refs": ("fixture:wrong-subject",)})
        for binding in batch.results[0].requirement_bindings
    )
    _reseal_first_batch(h, requirement_bindings=bindings)
    with pytest.raises(ValueError, match="subject"):
        _pipeline(h)


def test_manifest_and_node_input_hashes_are_revalidated(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    with pytest.raises(ArtifactResolverError):
        _pipeline(h, source_manifest_ref=h.ref.model_copy(update={"artifact_hash": "f" * 64}))
    child = h.manifest.child_bindings[0]
    node = child.node_bindings[0]
    changed_node = node.model_copy(
        update={
            "execution_input_ref": node.execution_input_ref.model_copy(
                update={"artifact_hash": "f" * 64}
            )
        }
    )
    manifest = ExecutionLoopEvidenceInputV1.model_validate(
        h.manifest.model_dump()
        | {
            "artifact_id": "fixture:wrong-node-input",
            "child_bindings": (child.model_copy(update={"node_bindings": (changed_node,)}),),
        }
    )
    ref = h.env.artifacts.put("execution-loop-evidence-input.v1", manifest)
    with pytest.raises(ArtifactResolverError):
        _pipeline(h, source_manifest_ref=ref)


def test_current_authorization_revision_and_expiry_cannot_reuse_old_sources(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    changed = h.env.access.scope_grant_ref.model_copy(
        update={"authorization_revision": 1, "grant_hash": "c" * 64}
    )
    current = h.env.resolver.bind_v3(
        h.env.access.model_copy(update={"stage": "evidence", "scope_grant_ref": changed})
    )
    with pytest.raises(ArtifactResolverError):
        _pipeline(h, artifacts=current)
    h.env.h.clock.value = h.env.h.root_input.scope_grant.expires_at
    with pytest.raises(ArtifactResolverError):
        _pipeline(h)


def test_pipeline_never_reads_control_and_evidence_stage_remains_forbidden(monkeypatch):
    h = _source(monkeypatch)
    original, reads = type(h.evidence).resolve, []

    def guarded(self, ref, **kwargs):
        reads.append(kwargs["expected_kind"])
        assert kwargs["expected_kind"] != "execution-control-context.v2"
        return original(self, ref, **kwargs)

    monkeypatch.setattr(type(h.evidence), "resolve", guarded)
    assert _pipeline(h).analysis_input is not None
    assert "execution-loop-receipt.v1" in reads and "execution-step-receipt.v1" in reads
    monkeypatch.undo()
    with pytest.raises(ArtifactResolverError):
        h.evidence.resolve(
            h.manifest.child_bindings[0].node_bindings[0].control_context_ref,
            expected_kind="execution-control-context.v2",
            expected_type=ExecutionControlContextV2,
        )
