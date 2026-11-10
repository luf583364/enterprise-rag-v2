"""Known synthetic source contracts; these are not real business acceptance."""

from datetime import timedelta

import pytest

from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2, _upstream_limitation_codes
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3, revalidate_analysis_input
from app.domain.agent_run.evidence_v2 import EvidenceCandidateV2
from app.domain.agent_run.execution_loop import ExecutionLoopReceiptV1, ExecutionStepReceiptV1
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2, ToolResultEnvelopeV2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.tests.test_evidence_bundle_contract_v3 import _fixture, _seal


def _input(monkeypatch, **fixture_updates):
    h = _fixture(monkeypatch, **fixture_updates)
    return _from_fixture(h)


def _from_fixture(h):
    return AnalysisInputV3.create(
        analysis_input_id="input:multi-source",
        request_ref=h.bundle.request_ref,
        plan_ref=h.bundle.plan_ref,
        scope_grant_ref=h.bundle.scope_grant_ref,
        runtime_lineage_ref=h.bundle.runtime_lineage_ref,
        directive_ref=h.directive.to_ref(),
        directive=h.directive,
        evidence_bundle_ref=h.bundle.to_ref(),
        evidence=h.bundle,
        sufficiency_decision_ref=VersionedArtifactRefV1(
            artifact_id=h.decision.decision_id,
            artifact_schema_version=h.decision.schema_version,
            revision=1,
            artifact_hash=h.decision.decision_hash,
        ),
        sufficiency_decision=h.decision,
        handoff_mode="full" if h.decision.outcome == "sufficient" else "limited",
        limitations=tuple(sorted(_upstream_limitation_codes(h.bundle, h.decision))),
        budget=AnalysisBudget(
            max_claims=64, max_comparison_cells=64, max_output_tokens=2048, max_duration_ms=30000
        ),
        handoff_at=h.bundle.built_at + timedelta(microseconds=1),
    )


def test_resealed_alias_wrong_subject_is_rejected_when_selected_subjects_still_match(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)), prepare_only=True)
    batch = h.batches[-1]
    envelope = batch.results[0]
    bindings = tuple(
        binding.model_copy(update={"subject_refs": ("fixture:unrelated-subject",)})
        for binding in envelope.requirement_bindings
    )
    envelope = ToolResultEnvelopeV2.model_validate(
        envelope.model_dump() | {"requirement_bindings": bindings}
    )
    batch = ExecutionResultBatchV2.model_validate(batch.model_dump() | {"results": (envelope,)})
    batch_ref = h.manifest.child_bindings[-1].batch_ref.model_copy(
        update={"artifact_hash": batch.batch_hash}
    )
    step = ExecutionStepReceiptV1.model_validate(
        h.receipt.steps[-1].model_dump() | {"batch_ref": batch_ref}
    )
    h.receipt = ExecutionLoopReceiptV1.model_validate(
        h.receipt.model_dump() | {"steps": (*h.receipt.steps[:-1], step)}
    )
    child = h.manifest.child_bindings[-1].model_copy(
        update={"batch_ref": batch_ref, "step_receipt_ref": step.to_ref()}
    )
    h.manifest = ExecutionLoopEvidenceInputV1.model_validate(
        h.manifest.model_dump()
        | {
            "loop_receipt_ref": h.receipt.to_ref(),
            "child_bindings": (*h.manifest.child_bindings[:-1], child),
        }
    )
    alias = h.original_items[-1]
    candidate = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id=envelope.payload.observations[0].observation_id,
        query_spec=h.children[-1].query_spec,
        requirement_id=alias.candidate.requirement_id,
        candidate_id=alias.candidate.candidate_id,
    )
    h.original_items = (*h.original_items[:-1], alias.model_copy(update={"candidate": candidate}))
    h.batches = (*h.batches[:-1], batch)
    _seal(h)
    assert all(item.candidate.subject_refs == h.directive.subject_refs for item in h.bundle.items)
    assert h.bundle.original_items[-1].candidate.subject_refs != h.directive.subject_refs
    with pytest.raises(ValueError, match="subject"):
        _from_fixture(h)


def test_two_halves_bind_one_exact_root_and_all_original_watermarks(monkeypatch):
    value = _input(monkeypatch)
    assert len(value.evidence.items) == 12
    assert (
        value.evidence_data_as_of()
        == value.evidence.execution_batches[0].results[0].freshness.data_as_of
    )
    assert revalidate_analysis_input(value) == value
    assert AnalysisInputV3.model_validate_json(value.model_dump_json()) == value


def test_overlap_is_calculated_once_and_alias_limits_cannot_be_removed(monkeypatch):
    value = _input(monkeypatch, windows=((1, 13), (10, 11)), alias_limited=True, alias_warning=True)
    assert len(value.evidence.original_items) == 13 and len(value.evidence.items) == 12
    assert {"ALIAS_SOURCE_LIMITATION", "ALIAS_SOURCE_WARNING"} <= set(value.limitations)
    with pytest.raises(ValueError, match="preserve"):
        AnalysisInputV3.create(**(value.model_dump() | {"limitations": ()}))


def test_incomplete_root_year_cannot_enter_analysis(monkeypatch):
    with pytest.raises(ValueError):
        _input(monkeypatch, windows=((10, 11),))


def test_old_input_rejects_new_bundle_and_dispatch_rejects_unknown_versions(monkeypatch):
    value = _input(monkeypatch)
    with pytest.raises(ValueError):
        AnalysisInputV2.model_validate(value.model_dump() | {"schema_version": "analysis-input.v2"})
    with pytest.raises(ValueError, match="unknown"):
        revalidate_analysis_input(value.model_dump() | {"schema_version": "analysis-input.v4"})


@pytest.mark.parametrize(
    "field", ["evidence_bundle_ref", "sufficiency_decision_ref", "directive_ref"]
)
def test_resealed_input_cannot_change_its_embedded_ref(monkeypatch, field):
    value = _input(monkeypatch)
    ref = getattr(value, field).model_dump() | {"artifact_hash": "f" * 64}
    with pytest.raises(ValueError):
        AnalysisInputV3.create(**(value.model_dump() | {field: ref}))


def test_dispatch_revalidates_copied_model_and_old_decision_schema_is_rejected(monkeypatch):
    value = _input(monkeypatch)
    with pytest.raises(ValueError):
        revalidate_analysis_input(value.model_copy(update={"limitations": ("forged",)}))
    decision = value.sufficiency_decision.model_dump() | {
        "schema_version": "evidence-sufficiency-decision.v2"
    }
    with pytest.raises(ValueError):
        AnalysisInputV3.create(**(value.model_dump() | {"sufficiency_decision": decision}))
