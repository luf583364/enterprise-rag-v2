"""Explicit local typed sources for multi-Batch Evidence; no real data/model acceptance."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.application.execution.governed_analytics_execution_v2 import _single_node_plan
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.domain.agent_run.evidence_v2 import (
    EvidenceCandidateV2,
    EvidenceSafeCitationV2,
    GovernedEvidenceItemV2,
)
from app.domain.agent_run.evidence_v3 import (
    EvidenceCitationCatalogV3,
    EvidenceSufficiencyDecisionV3,
    GovernedEvidenceBundleV3,
    build_root_requirement_coverage_v3,
    select_original_facts_v3,
    revalidate_citation_catalog,
)
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopReceiptV1,
    ExecutionStepReceiptV1,
)
from app.domain.agent_run.execution_loop_evidence import (
    ExecutionLoopEvidenceChildBindingV1,
    ExecutionLoopEvidenceInputV1,
    ExecutionLoopEvidenceNodeBindingV1,
    require_manifest_receipt_v1,
)
from app.domain.agent_run.execution_result import PlanRef
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_governed_evidence_pipeline_input_v2 import _batch, _compiled
from app.tests.test_governed_query_candidate_v1 import COUNT_QUERY, _candidate, _compile, _root


def _ref(name, schema):
    return VersionedArtifactRefV1(
        artifact_id=name,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=canonical_sha256(name),
    )


def _fixture(
    monkeypatch,
    *,
    windows=((1, 7), (7, 13)),
    year=2025,
    alias_limited=False,
    alias_warning=False,
    value_updates=None,
    freshness_updates=None,
    prepare_only=False,
    output_shapes=None,
):
    seed_input, seed_plan = _compiled(monkeypatch)
    template = _batch(seed_input, seed_plan, month_count=12)
    root_values = _root(
        monkeypatch,
        query_id=COUNT_QUERY,
        time_scope=f"{year}-01-01/{year}-12-31",
        period_start=date(year, 1, 1),
        period_end_exclusive=date(year + 1, 1, 1),
        output_shapes=output_shapes,
    )
    root = root_values[2]
    root_plan = _single_node_plan(
        execution_input=root,
        route_plan_ref=root.route_plan_ref,
        item=root_values[0].resolve_analytics(COUNT_QUERY),
    )
    root_plan_ref = PlanRef(
        route_plan_id=root.route_plan_ref.artifact_id,
        route_plan_revision=root.route_plan_ref.revision,
        route_plan_hash=root.route_plan_ref.artifact_hash,
        execution_plan_id=root_plan.execution_id,
        execution_plan_revision=1,
        execution_plan_hash=canonical_sha256(root_plan),
    )
    request = template.request_ref.model_copy(
        update={
            "request_id": root.scope_grant.request_id,
            "trace_id": root.scope_grant.trace_id,
            "actor_id": root.scope_grant.actor_id,
            "workspace": root.scope_grant.workspace,
            "query_envelope_hash": root.query_envelope_ref.artifact_hash,
        }
    )
    now = root.scope_grant.issued_at + timedelta(seconds=1)
    children, plans, batches, steps, bindings, items = [], [], [], [], [], []
    for index, (start, end) in enumerate(windows, 1):
        end_date = date(year + 1, 1, 1) if end == 13 else date(year, end, 1)
        child, plan = _compile(
            root_values,
            _candidate(
                root,
                candidate_id=f"candidate:source:{index}",
                period_start=date(year, start, 1),
                period_end_exclusive=end_date,
            ),
            execution_input_id=f"input:source:{index}",
        )
        plan_ref = root_plan_ref.model_copy(
            update={
                "execution_plan_id": plan.execution_id,
                "execution_plan_hash": canonical_sha256(plan),
            }
        )
        provenance = template.results[0].provenance[0].model_copy(update={"retrieved_at": now})
        payload = _map_rows_to_payload(
            child,
            rows=tuple(
                (date(year, month, 1), (value_updates or {}).get((index, month), Decimal(month)))
                for month in range(start, end)
            ),
            data_view_id=f"view:{index}",
            source_provenance_hash=provenance.provenance_hash,
        )
        envelope_values = template.results[0].model_dump()
        envelope_values.update(
            tool_call_id=f"call:{index}",
            idempotency_key=f"batch:{index}:call",
            request_ref=request,
            plan_ref=plan_ref,
            scope_grant_ref=root.scope_grant.to_execution_ref(),
            runtime_lineage_ref=root.runtime_lineage,
            node_ref=dict(
                node_id=plan.nodes[0].node_id, attempt=1, execution_round=1, superstep=index - 1
            ),
            payload=payload,
            payload_descriptor=describe_inline_payload_v2(payload),
            provenance=(provenance,),
            temporal_scope=dict(
                period_start=payload.observations[0].period_start,
                period_end=payload.observations[-1].period_end,
                timezone=child.timezone,
            ),
            freshness=(freshness_updates or {}).get(
                index, dict(status="known", data_as_of=root.data_profile.data_as_of)
            ),
            warning_codes=("ALIAS_SOURCE_WARNING",) if alias_warning and index > 1 else (),
            execution_metrics=dict(started_at=now, completed_at=now, duration_ms=0),
        )
        envelope = ToolResultEnvelopeV2.model_validate(envelope_values)
        batch_values = template.model_dump()
        batch_values.update(
            batch_id=f"batch:{index}",
            idempotency_key=f"batch:{index}",
            request_ref=request,
            plan_ref=plan_ref,
            scope_grant_ref=root.scope_grant.to_execution_ref(),
            runtime_lineage_ref=root.runtime_lineage,
            superstep=index - 1,
            results=(envelope,),
            content_summary=summarize_content_v2((envelope,)),
            failure_summary=summarize_failures_v2((envelope,)),
            started_at=now,
            completed_at=now,
            budget_usage=dict(max_calls=1, used_calls=1, max_elapsed_ms=1000, elapsed_ms=0),
        )
        batch = ExecutionResultBatchV2.model_validate(batch_values)
        budget = dict(
            execution=dict(
                total_calls=index,
                calls_by_tool={"descriptive_analytics": index},
                elapsed_ms=index,
                state="active",
                reason_code=None,
            ),
            model_steps_used=index,
            evidence_replans_used=0,
        )
        step = ExecutionStepReceiptV1(
            artifact_id=f"step:{index}",
            step_index=index,
            proposal_ref=_ref(f"proposal:{index}", "execution-step-proposal.v1"),
            plan_ref=plan_ref,
            batch_ref=_ref(f"batch:{index}", "execution-result-batch.v2").model_copy(
                update={"artifact_hash": batch.batch_hash}
            ),
            request_ref=request,
            scope_grant_ref=root.scope_grant.to_execution_ref(),
            runtime_lineage_ref=root.runtime_lineage,
            query_fingerprints=(canonical_sha256(child.query_spec),),
            status="executed",
            budget=budget,
        )
        bindings.append(
            ExecutionLoopEvidenceChildBindingV1(
                step_receipt_ref=step.to_ref(),
                plan_ref=plan_ref,
                batch_ref=step.batch_ref,
                node_bindings=(
                    ExecutionLoopEvidenceNodeBindingV1(
                        node_id=plan.nodes[0].node_id,
                        execution_input_ref=child.to_ref(),
                        query_spec_ref=child.query_spec.to_ref(),
                        control_context_ref=_ref(
                            f"control:{index}", "execution-control-context.v2"
                        ),
                    ),
                ),
            )
        )
        for observation in payload.observations:
            item_id = f"evidence:{index}:{observation.period_start.month}"
            candidate = EvidenceCandidateV2.from_execution(
                batch=batch,
                envelope=envelope,
                observation_id=observation.observation_id,
                query_spec=child.query_spec,
                requirement_id="metric:sales_order_count",
                candidate_id=f"candidate:{item_id}",
            )
            items.append(
                GovernedEvidenceItemV2(
                    evidence_id=item_id,
                    candidate=candidate,
                    admission_decision_ref=f"admission:{item_id}",
                    admission_decision_hash="1" * 64,
                    provenance_assessment_ref=f"provenance:{item_id}",
                    provenance_assessment_hash="2" * 64,
                    freshness_assessment_ref=f"freshness:{item_id}",
                    freshness_assessment_hash="3" * 64,
                    admission_limitation_codes=("ALIAS_SOURCE_LIMITATION",)
                    if alias_limited and index > 1
                    else (),
                )
            )
        children.append(child)
        plans.append(plan)
        batches.append(batch)
        steps.append(step)
    anchor = ExecutionLoopAnchorV1(
        artifact_id="anchor:evidence-v3",
        request_ref=request,
        root_plan_ref=root_plan_ref,
        directive_ref=root.analysis_directive.to_ref(),
        scope_grant_ref=root.scope_grant.to_execution_ref(),
        runtime_lineage_ref=root.runtime_lineage,
        execution_budget=dict(max_calls=8, max_elapsed_ms=15000),
        max_model_steps=8,
        max_parallel_tools=1,
        max_evidence_replans=1,
        started_at=now,
        deadline_at=now + timedelta(seconds=15),
    )
    receipt = ExecutionLoopReceiptV1(
        artifact_id="receipt:evidence-v3",
        anchor=anchor,
        steps=tuple(steps),
        budget=steps[-1].budget,
        stop_reason="completed",
    )
    manifest = ExecutionLoopEvidenceInputV1(
        artifact_id="manifest:evidence-v3",
        request_ref=request,
        plan_ref=root_plan_ref,
        execution_input_ref=root.to_ref(),
        root_query_spec_ref=root.query_spec.to_ref(),
        directive_ref=root.analysis_directive.to_ref(),
        scope_grant_ref=root.scope_grant.to_execution_ref(),
        runtime_lineage_ref=root.runtime_lineage,
        loop_receipt_ref=receipt.to_ref(),
        child_bindings=tuple(bindings),
    )
    require_manifest_receipt_v1(manifest, receipt)
    h = SimpleNamespace(
        root_input=root,
        root_plan=root_plan,
        directive=root.analysis_directive,
        children=tuple(children),
        plans=tuple(plans),
        batches=tuple(batches),
        receipt=receipt,
        manifest=manifest,
        original_items=tuple(items),
        now=now,
        request=request,
        root_plan_ref=root_plan_ref,
    )
    if not prepare_only:
        _seal(h)
    return h


def _seal(h):
    specs = tuple(child.query_spec for child in h.children)
    envelopes = tuple(result for batch in h.batches for result in batch.results)
    selections = select_original_facts_v3(
        h.original_items, envelopes=envelopes, root_query_spec=h.root_input.query_spec
    )
    by_id = {item.evidence_id: item for item in h.original_items}
    coverage = build_root_requirement_coverage_v3(
        coverage_id="coverage:evidence-v3",
        root_query_spec=h.root_input.query_spec,
        query_specs=specs,
        original_items=h.original_items,
        fact_selections=selections,
        metric_id="sales_order_count",
    )
    h.bundle = GovernedEvidenceBundleV3(
        bundle_id="bundle:evidence-v3",
        source_manifest_ref=h.manifest.to_ref(),
        source_manifest=h.manifest,
        root_query_spec=h.root_input.query_spec,
        execution_batches=h.batches,
        execution_envelope_hashes=tuple(envelope.envelope_hash for envelope in envelopes),
        request_ref=h.request,
        plan_ref=h.root_plan_ref,
        scope_grant_ref=h.root_input.scope_grant.to_execution_ref(),
        runtime_lineage_ref=h.root_input.runtime_lineage,
        directive_ref=h.directive.to_ref(),
        query_specs=specs,
        original_items=h.original_items,
        items=tuple(by_id[s.selected_evidence_id] for s in selections),
        fact_selections=selections,
        requirement_coverage=(coverage,),
        built_at=h.now + timedelta(milliseconds=100),
    )
    outcome = (
        "sufficient"
        if coverage.status == "covered"
        else "stop_with_limitations"
        if coverage.status == "limited"
        and len(coverage.matching_item_ids) == coverage.required_distinct_items
        else "refused"
    )
    h.decision = EvidenceSufficiencyDecisionV3.from_bundle(
        decision_id="decision:evidence-v3",
        bundle=h.bundle,
        outcome=outcome,
        unresolved_requirement_ids=() if outcome == "sufficient" else (coverage.requirement_id,),
        reason_codes=("TEST_SOURCE_ASSESSED",),
        next_action=dict(
            action="continue_to_analysis"
            if outcome == "sufficient"
            else "continue_to_analysis_limited"
            if outcome == "stop_with_limitations"
            else "refuse",
            reason_code="TEST_SOURCE_ASSESSED",
        ),
        assessed_at=h.bundle.built_at,
    )
    h.catalog = EvidenceCitationCatalogV3.create(
        catalog_id="catalog:evidence-v3",
        bundle_ref=h.bundle.to_ref(),
        bundle=h.bundle,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"citation:{item.evidence_id}",
                evidence_id=item.evidence_id,
                source_label_key="sales_order_analytics",
            )
            for item in h.bundle.items
        ),
    )
    return h


def test_disjoint_halves_cover_root_twelve_months_and_keep_original_child_identities(monkeypatch):
    h = _fixture(monkeypatch)
    assert len(h.bundle.items) == len(h.bundle.original_items) == 12
    assert h.bundle.requirement_coverage[0].status == "covered"
    assert h.decision.outcome == "sufficient"
    assert h.bundle.plan_ref != h.batches[0].plan_ref != h.batches[1].plan_ref
    assert h.bundle.requirement_coverage[0].source_query_refs == tuple(
        child.query_spec.to_ref() for child in h.children
    )
    assert GovernedEvidenceBundleV3.model_validate_json(h.bundle.model_dump_json()) == h.bundle


def test_only_october_cannot_redefine_full_year_requirement(monkeypatch):
    h = _fixture(monkeypatch, windows=((10, 11),))
    coverage = h.bundle.requirement_coverage[0]
    assert coverage.required_distinct_items == 12 and coverage.status == "insufficient"
    assert h.decision.outcome != "sufficient"


def test_full_year_plus_october_preserves_alias_and_selects_first_actual_fact(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)))
    assert len(h.bundle.original_items) == 13 and len(h.bundle.items) == 12
    october = h.bundle.fact_selections[9]
    assert october.selected_evidence_id == "evidence:1:10"
    assert october.alias_evidence_ids == ("evidence:2:10",)


def test_alias_limits_and_warnings_survive_without_modifying_selected_item(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)), alias_limited=True, alias_warning=True)
    coverage = h.bundle.requirement_coverage[0]
    assert "evidence:1:10" in coverage.limited_item_ids
    assert h.bundle.items[9].admission_limitation_codes == ()
    assert {"ALIAS_SOURCE_LIMITATION", "ALIAS_SOURCE_WARNING"} <= set(h.decision.reason_codes)


@pytest.mark.parametrize("updates", [{(2, 10): Decimal("99")}, {(2, 10): None}])
def test_later_overlap_value_or_null_conflict_is_not_hidden(monkeypatch, updates):
    with pytest.raises(ValueError, match="conflict"):
        _fixture(monkeypatch, windows=((1, 13), (10, 11)), value_updates=updates)


def test_alias_cannot_win_by_id_hash_or_later_step(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)))
    values = h.bundle.model_dump()
    selection = values["fact_selections"][9]
    selection["selected_evidence_id"], selection["alias_evidence_ids"] = (
        "evidence:2:10",
        ("evidence:1:10",),
    )
    with pytest.raises(ValueError, match="first actual source"):
        GovernedEvidenceBundleV3.model_validate(values)


def test_missing_or_reordered_original_member_is_rejected(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)))
    for original in (h.bundle.original_items[:-1], tuple(reversed(h.bundle.original_items))):
        with pytest.raises(ValueError):
            GovernedEvidenceBundleV3.model_validate(
                {**h.bundle.model_dump(), "original_items": original}
            )


@pytest.mark.parametrize(
    "freshness",
    [
        dict(status="unknown"),
        dict(status="not_applicable"),
        dict(status="known", data_as_of=datetime(2024, 12, 31, tzinfo=UTC)),
    ],
)
def test_unknown_or_different_original_watermark_cannot_enter_bundle(monkeypatch, freshness):
    with pytest.raises(ValueError, match="watermark"):
        _fixture(monkeypatch, freshness_updates={2: freshness})


def test_root_coverage_cannot_be_replaced_with_last_narrow_window(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)))
    values = h.bundle.model_dump()
    values["requirement_coverage"][0].update(
        required_period_start=date(2025, 10, 1),
        required_period_end=date(2025, 10, 31),
        required_distinct_items=1,
        matching_item_ids=("evidence:1:10",),
        qualified_item_ids=("evidence:1:10",),
    )
    with pytest.raises(ValueError, match="complete root months"):
        GovernedEvidenceBundleV3.model_validate(values)


def test_unchanged_manifest_cannot_reseal_october_as_the_original_annual_root(monkeypatch):
    from app.tests.test_analysis_input_contract_v3 import _from_fixture

    h = _fixture(monkeypatch, windows=((10, 11),))
    original_manifest_ref = h.manifest.to_ref()
    original_root_input_ref = h.manifest.execution_input_ref
    narrow = h.children[0].query_spec
    coverage = build_root_requirement_coverage_v3(
        coverage_id="fixture:forged-root-coverage",
        root_query_spec=narrow,
        query_specs=h.bundle.query_specs,
        original_items=h.bundle.original_items,
        fact_selections=h.bundle.fact_selections,
        metric_id=narrow.metric_ids[0],
    )
    assert h.decision.outcome == "refused"
    values = h.bundle.model_dump() | {
        "root_query_spec": narrow,
        "requirement_coverage": (coverage,),
    }
    assert h.bundle.source_manifest_ref == original_manifest_ref
    assert h.bundle.source_manifest.execution_input_ref == original_root_input_ref
    with pytest.raises(ValueError, match="root QuerySpec"):
        h.bundle = GovernedEvidenceBundleV3.model_validate(values)
        h.decision = EvidenceSufficiencyDecisionV3.from_bundle(
            decision_id="fixture:forged-root-sufficient",
            bundle=h.bundle,
            outcome="sufficient",
            unresolved_requirement_ids=(),
            reason_codes=("ROOT_MONTHS_COVERED",),
            next_action=dict(action="continue_to_analysis", reason_code="ROOT_MONTHS_COVERED"),
            assessed_at=h.bundle.built_at,
        )
        assert h.bundle.source_manifest.to_ref() == original_manifest_ref
        assert _from_fixture(h).sufficiency_decision.outcome == "sufficient"


def test_alias_limit_cannot_be_reclassified_as_qualified(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)), alias_limited=True)
    values = h.bundle.model_dump()
    coverage = values["requirement_coverage"][0]
    coverage.update(
        status="covered", limited_item_ids=(), qualified_item_ids=coverage["matching_item_ids"]
    )
    with pytest.raises(ValueError, match="selected facts"):
        GovernedEvidenceBundleV3.model_validate(values)


def test_first_actual_october_survives_later_full_year_and_natural_display_order(monkeypatch):
    h = _fixture(monkeypatch, windows=((10, 11), (1, 13)))
    assert h.bundle.fact_selections[9].selected_evidence_id == "evidence:1:10"
    assert h.bundle.fact_selections[9].alias_evidence_ids == ("evidence:2:10",)
    assert tuple(
        item.candidate.content.observation.period_start.month for item in h.bundle.items
    ) == tuple(range(1, 13))


def test_equal_decimal_values_keep_both_original_hashes_and_one_selected_fact(monkeypatch):
    h = _fixture(
        monkeypatch, windows=((1, 13), (10, 11)), value_updates={(2, 10): Decimal("10.00")}
    )
    assert len(h.bundle.original_items) == 13 and len(h.bundle.items) == 12
    assert h.bundle.fact_selections[9].alias_evidence_ids == ("evidence:2:10",)


def test_insufficient_limited_month_cannot_be_relabelled_as_analysis_ready(monkeypatch):
    h = _fixture(monkeypatch, windows=((10, 11),), prepare_only=True)
    h.original_items = (
        h.original_items[0].model_copy(update={"admission_limitation_codes": ("TEST_LIMIT",)}),
    )
    _seal(h)
    assert h.decision.outcome == "refused"
    values = h.decision.model_dump()
    values.update(
        outcome="stop_with_limitations",
        next_action=dict(action="continue_to_analysis_limited", reason_code="TEST"),
    )
    with pytest.raises(ValueError, match="complete original root months"):
        EvidenceSufficiencyDecisionV3.model_validate(values)


def test_catalog_dispatch_accepts_only_exact_v2_v3_and_deeply_revalidates(monkeypatch):
    from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
    from app.tests.test_evidence_bundle_contract_v2 import _bundle as v2_bundle

    old = v2_bundle()
    old_catalog = EvidenceCitationCatalogV2.create(
        catalog_id="catalog:old",
        bundle_ref=old.to_ref(),
        bundle=old,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"citation:{item.evidence_id}",
                evidence_id=item.evidence_id,
                source_label_key="sales_order_analytics",
            )
            for item in old.items
        ),
    )
    new = _fixture(monkeypatch).catalog
    for catalog in (old_catalog, new):
        assert revalidate_citation_catalog(catalog).to_ref() == catalog.to_ref()
        with pytest.raises(ValueError):
            revalidate_citation_catalog(catalog.model_copy(update={"content_hash": "a" * 64}))
    for values in (
        {**new.model_dump(), "schema_version": "evidence-citation-catalog.v9"},
        {**new.model_dump(), "schema_version": "evidence-citation-catalog.v2"},
        {**old_catalog.model_dump(), "schema_version": "evidence-citation-catalog.v3"},
    ):
        with pytest.raises(ValueError):
            revalidate_citation_catalog(values)


def test_catalog_alias_or_cross_bundle_reference_cannot_replace_selected_bijection(monkeypatch):
    h = _fixture(monkeypatch, windows=((1, 13), (10, 11)))
    values = h.catalog.model_dump()
    values["citations"][9]["evidence_id"] = "evidence:2:10"
    with pytest.raises(ValueError, match="every Bundle Evidence ID"):
        EvidenceCitationCatalogV3.model_validate(values)
    values = h.catalog.model_dump()
    values["bundle_ref"]["artifact_hash"] = "b" * 64
    with pytest.raises(ValueError, match="Bundle ref"):
        EvidenceCitationCatalogV3.model_validate(values)
