from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import timedelta

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.governed_sales_artifact_codecs import (
    EXECUTION_INPUT_ARTIFACT_KIND,
    QUERY_ENVELOPE_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
)
from app.application.orchestration.governed_sales_runtime_artifacts import (
    GovernedP0SalesRuntimeArtifactBundleV1,
)
from app.application.orchestration.governed_sales_runtime_selection import (
    GovernedP0SalesRuntimeSelectionResolver,
    GovernedP0SalesRuntimeSelectionV1,
    GovernedSalesRuntimeSelectionError,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1
from app.domain.db.catalog import build_p0_sales_analytics_catalog
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_governed_sales_artifact_codecs import _seed_artifacts
from app.tests.test_governed_sales_runtime_artifacts import _quality_gate


class _Provider:
    def __init__(self, bundle: GovernedP0SalesRuntimeArtifactBundleV1) -> None:
        self.bundle = bundle
        self.calls: list[dict[str, object]] = []
        self.error: Exception | None = None

    def resolve(self, **values):
        self.calls.append(values)
        if self.error is not None:
            raise self.error
        return self.bundle


def _case():
    artifacts, _ = _seed_artifacts()
    original_envelope = artifacts[QUERY_ENVELOPE_ARTIFACT_KIND]
    original_plan = artifacts[ROUTE_PLAN_ARTIFACT_KIND]
    compiled = artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    gate = _quality_gate(compiled.data_profile)
    bundle = GovernedP0SalesRuntimeArtifactBundleV1(
        data_profile=compiled.data_profile,
        source_binding=compiled.source_binding,
        scope_grant=compiled.scope_grant,
        row_policy=compiled.row_policy,
        field_policy=compiled.field_policy,
        data_quality_gate=gate,
        resolved_policies=compiled.resolved_policies,
        catalog=build_p0_sales_analytics_catalog(
            profile=compiled.data_profile,
            grant=compiled.scope_grant,
        ),
    )
    selection = GovernedP0SalesRuntimeSelectionV1(
        profile_ref=compiled.data_profile.to_ref(),
        profile_version=compiled.data_profile.profile_version,
        source_binding_ref=compiled.source_binding.to_ref(),
        source_binding_version=compiled.source_binding.binding_version,
        data_quality_gate_ref=SalesLogisticsDataQualityGateRefV1.model_validate(
            gate.to_ref().model_dump(mode="json", round_trip=True)
        ),
        policy_snapshot_version="policy-snapshot:p0-sales.v1",
    )
    envelope = original_envelope.model_copy(
        update={
            "runtime_snapshot": original_envelope.runtime_snapshot.model_copy(
                update={
                    "capability_registry_version": (
                        compiled.scope_grant.capability_registry_version
                    ),
                    "data_profile_version": compiled.data_profile.profile_version,
                    "source_binding_version": compiled.source_binding.binding_version,
                }
            )
        }
    )
    plan = original_plan.model_copy(
        update={
            "request_ref": original_plan.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)}
            )
        }
    )
    directive = AnalysisDirectiveService().build_v2(plan)
    planning = RoutePlanningResult(
        status="planned",
        plan=plan,
        grant=compiled.scope_grant,
        analysis_directive_decision_v2=directive.decision,
        analysis_directive_v2=directive.directive,
    )
    provider = _Provider(bundle)
    now = compiled.scope_grant.issued_at + timedelta(seconds=1)
    return selection, envelope, planning, provider, now


def test_resolver_closes_exact_selection_grant_snapshot_and_lineage() -> None:
    selection, envelope, planning, provider, now = _case()

    resolved = GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
        selection=selection,
        envelope=envelope,
        route_planning=planning,
        now=now,
    )

    assert resolved.selection is selection
    assert resolved.selection_hash == selection.selection_hash
    assert resolved.artifacts is provider.bundle
    assert resolved.runtime_lineage_ref.release_id == envelope.runtime_snapshot.release_id
    assert resolved.runtime_lineage_ref.runtime_data_profile_refs == (selection.profile_ref,)
    assert resolved.runtime_lineage_ref.source_binding_versions == (
        selection.source_binding_version,
    )
    assert resolved.runtime_lineage_ref.capability_registry_version == (
        planning.grant.capability_registry_version
    )
    assert resolved.runtime_lineage_ref.policy_snapshot_version == (
        selection.policy_snapshot_version
    )
    assert resolved.runtime_lineage_ref.lineage_hash == (
        resolved.runtime_lineage_ref.computed_lineage_hash
    )
    assert len(provider.calls) == 1
    assert provider.calls[0]["profile_ref"] == selection.profile_ref
    assert provider.calls[0]["source_binding_ref"] == selection.source_binding_ref
    assert provider.calls[0]["data_quality_gate_ref"] == selection.data_quality_gate_ref
    assert provider.calls[0]["scope_grant"] == planning.grant


def test_selection_is_immutable_and_hash_covers_every_selected_identity() -> None:
    selection, *_ = _case()
    changed = GovernedP0SalesRuntimeSelectionV1(
        profile_ref=selection.profile_ref,
        profile_version=selection.profile_version,
        source_binding_ref=selection.source_binding_ref,
        source_binding_version=selection.source_binding_version,
        data_quality_gate_ref=selection.data_quality_gate_ref.model_copy(
            update={"artifact_hash": "a" * 64}
        ),
        policy_snapshot_version=selection.policy_snapshot_version,
    )

    assert changed.selection_hash != selection.selection_hash
    with pytest.raises(FrozenInstanceError):
        selection.profile_version = "forged"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("profile_version", ""),
        ("source_binding_version", "wrong-binding.v1"),
        ("policy_snapshot_version", ""),
    ),
)
def test_selection_rejects_incomplete_or_wrong_fixed_identity(field: str, value: str) -> None:
    selection, *_ = _case()
    values = {
        "profile_ref": selection.profile_ref,
        "profile_version": selection.profile_version,
        "source_binding_ref": selection.source_binding_ref,
        "source_binding_version": selection.source_binding_version,
        "data_quality_gate_ref": selection.data_quality_gate_ref,
        "policy_snapshot_version": selection.policy_snapshot_version,
    }
    values[field] = value

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionV1(**values)
    assert captured.value.code == "GOVERNED_SALES_SELECTION_INVALID"


@pytest.mark.parametrize(
    "snapshot_field",
    ("data_profile_version", "source_binding_version", "capability_registry_version"),
)
def test_resolver_rejects_snapshot_mismatch_before_loading_artifacts(
    snapshot_field: str,
) -> None:
    selection, envelope, planning, provider, now = _case()
    envelope = envelope.model_copy(
        update={
            "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                update={snapshot_field: f"forged-{snapshot_field}"}
            )
        }
    )
    plan = planning.plan.model_copy(
        update={
            "request_ref": planning.plan.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)}
            )
        }
    )
    directive = AnalysisDirectiveService().build_v2(plan)
    planning = planning.model_copy(
        update={
            "plan": plan,
            "analysis_directive_decision_v2": directive.decision,
            "analysis_directive_v2": directive.directive,
        }
    )

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=now,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_SNAPSHOT_MISMATCH"
    assert provider.calls == []


@pytest.mark.parametrize("status", ("disabled", "failed"))
def test_resolver_rejects_non_planned_route_without_loading(status: str) -> None:
    selection, envelope, planning, provider, now = _case()
    planning = RoutePlanningResult(status=status, reason_codes=("NOT_READY",))

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=now,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_ROUTE_NOT_ELIGIBLE"
    assert provider.calls == []


def test_resolver_rejects_expired_grant_without_loading() -> None:
    selection, envelope, planning, provider, _ = _case()

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=planning.grant.expires_at,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_GRANT_EXPIRED"
    assert provider.calls == []


def test_resolver_rejects_request_actor_mismatch_without_loading() -> None:
    selection, envelope, planning, provider, now = _case()
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(update={"actor_id": "forged-actor"})
        }
    )

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=now,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_REQUEST_MISMATCH"
    assert provider.calls == []


def test_resolver_maps_provider_failure_without_fallback() -> None:
    selection, envelope, planning, provider, now = _case()
    provider.error = ValueError("sensitive registry detail")

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=now,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID"
    assert str(captured.value) == captured.value.code
    assert len(provider.calls) == 1


def test_resolver_rejects_provider_returning_another_exact_profile() -> None:
    selection, envelope, planning, provider, now = _case()
    forged_ref = VersionedArtifactRefV1.model_validate(
        selection.profile_ref.model_copy(update={"artifact_hash": "b" * 64}).model_dump()
    )
    selection = GovernedP0SalesRuntimeSelectionV1(
        profile_ref=forged_ref,
        profile_version=selection.profile_version,
        source_binding_ref=selection.source_binding_ref,
        source_binding_version=selection.source_binding_version,
        data_quality_gate_ref=selection.data_quality_gate_ref,
        policy_snapshot_version=selection.policy_snapshot_version,
    )

    with pytest.raises(GovernedSalesRuntimeSelectionError) as captured:
        GovernedP0SalesRuntimeSelectionResolver(provider=provider).resolve(
            selection=selection,
            envelope=envelope,
            route_planning=planning,
            now=now,
        )
    assert captured.value.code == "GOVERNED_SALES_SELECTION_ARTIFACT_CLOSURE_INVALID"
    assert len(provider.calls) == 1
