"""Synthetic historical closures only; no DB, model, login or report execution."""

import pytest

from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3, GovernedEvidenceBundleV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.historical_analysis import (
    FrozenHistoricalAnalysisScopeV1,
    HistoricalAnalysisArtifactV1,
    HistoricalAnalysisSummaryV1,
)
from app.tests.test_execution_loop_delivery_compat_v3 import _closed
from app.tests.test_historical_analysis_artifacts import _artifact


@pytest.fixture(scope="module")
def legacy_artifact():
    return _artifact()


@pytest.fixture(scope="module")
def current_parts():
    with pytest.MonkeyPatch.context() as patch:
        output, catalog, plan, _ = _closed(patch)
    return {
        "organization_id": "org:multi-source",
        "owner_actor_id": output.request_ref.actor_id,
        "analysis_output": output,
        "citation_catalog": catalog,
        "delivery_plan": plan,
        "frozen_scope": FrozenHistoricalAnalysisScopeV1.from_output(
            output, primary_department_id="dept:sales"
        ),
        "stored_at": output.produced_at,
    }


@pytest.fixture(scope="module")
def loop_artifact(current_parts):
    return HistoricalAnalysisArtifactV1.create(**current_parts)


def test_legacy_historical_payload_shape_hash_and_restore_are_unchanged(legacy_artifact):
    assert (
        legacy_artifact.content_hash
        == "cb3393da312d4ca165203cde403ae11385b716545486c165917f8a821892b322"
    )
    assert (
        canonical_sha256(legacy_artifact)
        == "6138a5602153a8972ab2b1e62ee107dfd46f05082e7ea99089f8c44c601db085"
    )
    assert len(legacy_artifact.model_dump()) == 9
    assert (
        HistoricalAnalysisArtifactV1.model_validate_json(legacy_artifact.model_dump_json())
        == legacy_artifact
    )


def test_existing_historical_contract_accepts_closed_v3_catalog_and_keeps_sources(loop_artifact):
    snapshot = loop_artifact.analysis_output.verified_snapshot
    bundle = snapshot.analysis_input.evidence
    assert loop_artifact.schema_version == "historical-analysis-artifact.v1"
    assert snapshot.analysis_input.schema_version == "analysis-input.v3"
    assert loop_artifact.citation_catalog.schema_version == "evidence-citation-catalog.v3"
    assert loop_artifact.citation_catalog.bundle == bundle
    assert loop_artifact.delivery_plan.content_inventory.evidence_bundle_ref == bundle.to_ref()
    assert len(bundle.execution_batches) == 2
    assert all(batch.plan_ref != snapshot.plan_ref for batch in bundle.execution_batches)
    assert (
        HistoricalAnalysisArtifactV1.model_validate_json(loop_artifact.model_dump_json())
        == loop_artifact
    )
    summary = HistoricalAnalysisSummaryV1.from_artifact(loop_artifact)
    assert summary.artifact_hash == loop_artifact.analysis_output.content_hash
    assert summary.metric_ids == ("sales_order_count",)


@pytest.mark.parametrize(
    "schema", ["evidence-citation-catalog.v2", "evidence-citation-catalog.v99"]
)
def test_historical_input_rejects_unknown_or_mixed_catalog_schema(current_parts, schema):
    catalog = current_parts["citation_catalog"]
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.create(
            **(
                current_parts
                | {"citation_catalog": catalog.model_dump() | {"schema_version": schema}}
            )
        )


def test_two_independently_valid_catalog_versions_cannot_be_swapped(current_parts, legacy_artifact):
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.create(
            **(current_parts | {"citation_catalog": legacy_artifact.citation_catalog})
        )
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.create(
            **(
                legacy_artifact.model_dump()
                | {"citation_catalog": current_parts["citation_catalog"]}
            )
        )


def test_another_valid_v3_catalog_cannot_replace_the_exact_analysis_bundle(current_parts):
    original = current_parts["citation_catalog"]
    other_bundle = GovernedEvidenceBundleV3.model_validate(
        original.bundle.model_dump() | {"bundle_id": "another:valid-bundle"}
    )
    other_catalog = EvidenceCitationCatalogV3.create(
        catalog_id="another:valid-catalog",
        bundle_ref=other_bundle.to_ref(),
        bundle=other_bundle,
        citations=original.citations,
    )
    assert other_catalog.bundle_ref != original.bundle_ref
    with pytest.raises(ValueError, match="Catalog"):
        HistoricalAnalysisArtifactV1.create(**(current_parts | {"citation_catalog": other_catalog}))


@pytest.mark.parametrize("mutation", ["hash", "citation", "source_group"])
def test_model_copy_cannot_bypass_catalog_and_nested_source_validation(current_parts, mutation):
    catalog = current_parts["citation_catalog"]
    if mutation == "hash":
        bad = catalog.model_copy(update={"content_hash": "f" * 64})
    elif mutation == "citation":
        bad = catalog.model_copy(update={"citations": catalog.citations[:-1]})
    else:
        bundle = catalog.bundle
        coverage = bundle.requirement_coverage[0]
        coverage = coverage.model_copy(update={"source_query_refs": coverage.source_query_refs[:1]})
        bad = catalog.model_copy(
            update={"bundle": bundle.model_copy(update={"requirement_coverage": (coverage,)})}
        )
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.create(**(current_parts | {"citation_catalog": bad}))


@pytest.mark.parametrize("mutation", ["owner", "scope", "plan", "stored_at"])
def test_new_source_version_preserves_existing_owner_scope_and_plan_guards(current_parts, mutation):
    updates = {}
    if mutation == "owner":
        updates["owner_actor_id"] = "another:actor"
    elif mutation == "scope":
        scope = current_parts["frozen_scope"]
        updates["frozen_scope"] = scope.model_copy(update={"entity_ids": ("another:entity",)})
    elif mutation == "plan":
        plan = current_parts["delivery_plan"]
        ref = plan.analysis_output_ref.model_copy(update={"artifact_hash": "f" * 64})
        updates["delivery_plan"] = plan.model_copy(update={"analysis_output_ref": ref})
    else:
        updates["stored_at"] = current_parts["delivery_plan"].created_at.replace(tzinfo=None)
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.create(**(current_parts | updates))


def test_restored_historical_artifact_rejects_catalog_and_top_level_hash_tampering(loop_artifact):
    payload = loop_artifact.model_dump()
    payload["citation_catalog"]["content_hash"] = "f" * 64
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.model_validate(payload)
    with pytest.raises(ValueError):
        HistoricalAnalysisArtifactV1.model_validate(
            loop_artifact.model_dump() | {"content_hash": "f" * 64}
        )
