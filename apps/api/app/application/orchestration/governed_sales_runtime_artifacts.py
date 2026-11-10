"""Injectable resolver for the governed P0 sales runtime artifact closure.

This application boundary resolves already-published control-plane artifacts.
It does not create authorization grants, parse user language, inspect the
system clock, access Oracle, or introduce an alternate execution pipeline.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol
from zoneinfo import ZoneInfo

from app.application.execution.governed_monthly_sales_execution import (
    P0_MONTHLY_SALES_TIMEZONE,
    GovernedMonthlySalesExecutionInputV1,
    compile_governed_monthly_sales_execution,
)
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_DIMENSION_IDS,
    P0_SALES_FIELD_POLICY_ID,
    P0_SALES_METRIC_IDS,
    P0_SALES_ROW_POLICY_ID,
    P0_SALES_SOURCE_IDS,
    FieldPolicyArtifactV1,
    ResolvedGovernedAnalyticsPoliciesV1,
    RowPolicyArtifactV1,
    resolve_governed_analytics_policies,
)
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.analytics.data_profile import (
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityGateRefV1,
    SalesLogisticsDataQualityGateV1,
)
from app.domain.analytics.source_binding import (
    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    SourceBindingV2,
)
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    QueryCatalog,
    build_p0_sales_analytics_catalog,
)
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

P0_SALES_SOURCE_ID = P0_SALES_SOURCE_IDS[0]
P0_SALES_CAPABILITY_IDS = ("descriptive_analytics",)
P0_SALES_GOAL_TYPES = ("business.descriptive_analysis",)

RowPolicyLoader = Callable[[str], RowPolicyArtifactV1]
FieldPolicyLoader = Callable[[str], FieldPolicyArtifactV1]
DataQualityGateLoader = Callable[
    [SalesLogisticsDataQualityGateRefV1],
    SalesLogisticsDataQualityGateV1,
]


class AnalyticsDataProfileRegistry(Protocol):
    """Narrow read boundary implemented by the existing profile registry."""

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_profile_family: str,
        expected_source_system: str,
        expected_source_binding_version: str,
    ) -> SingleSourceDataProfileV1: ...


class AnalyticsSourceBindingRegistry(Protocol):
    """Narrow read boundary for one exact published SourceBinding artifact."""

    def load(
        self,
        ref: VersionedArtifactRefV1,
        *,
        expected_binding_version: str,
        expected_profile_ref: VersionedArtifactRefV1,
    ) -> SourceBindingV2: ...


class GovernedSalesRuntimeArtifactError(ValueError):
    """One resolved runtime artifact is absent, forged, or outside P0 scope."""


@dataclass(frozen=True, slots=True)
class GovernedP0SalesRuntimeArtifactBundleV1:
    """Resolved existing artifacts for the single governed P0 sales slice."""

    data_profile: SingleSourceDataProfileV1
    source_binding: SourceBindingV2
    scope_grant: AuthorizedScopeGrant
    row_policy: RowPolicyArtifactV1
    field_policy: FieldPolicyArtifactV1
    data_quality_gate: SalesLogisticsDataQualityGateV1
    resolved_policies: ResolvedGovernedAnalyticsPoliciesV1
    catalog: QueryCatalog

    def __post_init__(self) -> None:
        _require_bundle_closure(self)

    @property
    def source_reference_date(self) -> date:
        """Return the source-owned business date; never consult system time."""

        return self.data_profile.data_as_of.astimezone(ZoneInfo(P0_MONTHLY_SALES_TIMEZONE)).date()

    def build_monthly_execution_input(
        self,
        *,
        execution_input_id: str,
        analysis_directive: AnalysisDirectiveV2,
        runtime_lineage: RuntimeLineageRefV1,
        period_start: date,
        period_end_exclusive: date,
    ) -> GovernedMonthlySalesExecutionInputV1:
        """Compile through the existing Execution input contract only."""

        _require_bundle_closure(self)
        return compile_governed_monthly_sales_execution(
            execution_input_id=execution_input_id,
            catalog=self.catalog,
            query_id=P0_SALES_MONTHLY_QUERY_ID,
            grant=self.scope_grant,
            analysis_directive=analysis_directive,
            data_profile=self.data_profile,
            source_binding=self.source_binding,
            data_quality_gate=self.data_quality_gate,
            row_policy=self.row_policy,
            field_policy=self.field_policy,
            runtime_lineage=runtime_lineage,
            period_start=period_start,
            period_end_exclusive=period_end_exclusive,
        )


class GovernedP0SalesRuntimeArtifactProvider:
    """Resolve one exact profile and its server-owned P0 artifact closure."""

    def __init__(
        self,
        *,
        profile_registry: AnalyticsDataProfileRegistry,
        source_binding_registry: AnalyticsSourceBindingRegistry,
        row_policy_loader: RowPolicyLoader,
        field_policy_loader: FieldPolicyLoader,
        data_quality_gate_loader: DataQualityGateLoader,
    ) -> None:
        self._profile_registry = profile_registry
        self._source_binding_registry = source_binding_registry
        self._row_policy_loader = row_policy_loader
        self._field_policy_loader = field_policy_loader
        self._data_quality_gate_loader = data_quality_gate_loader

    def resolve(
        self,
        *,
        profile_id: str,
        profile_version: str,
        profile_ref: VersionedArtifactRefV1,
        source_binding_ref: VersionedArtifactRefV1,
        data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1,
        scope_grant: AuthorizedScopeGrant,
    ) -> GovernedP0SalesRuntimeArtifactBundleV1:
        """Load without active/latest/system-date fallback and close all refs."""

        try:
            resolved_ref = VersionedArtifactRefV1.model_validate(
                profile_ref.model_dump(mode="json", round_trip=True)
            )
            if not profile_id or resolved_ref.artifact_id != profile_id:
                raise ValueError("profile id does not match the exact artifact ref")
            if not profile_version:
                raise ValueError("profile version is required")
            profile = self._profile_registry.load(
                resolved_ref,
                expected_profile_family=OR_EP_OPERATIONAL_PROFILE_FAMILY,
                expected_source_system=P0_SALES_SOURCE_ID,
                expected_source_binding_version=(
                    P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
                ),
            )
            profile = SingleSourceDataProfileV1.model_validate(
                profile.model_dump(mode="json", round_trip=True)
            )
            if (
                profile.profile_id != profile_id
                or profile.profile_version != profile_version
                or profile.to_ref() != resolved_ref
            ):
                raise ValueError("loaded DataProfile identity does not match the request")

            grant = AuthorizedScopeGrant.model_validate(
                scope_grant.model_dump(mode="json", round_trip=True)
            )
            binding_ref = VersionedArtifactRefV1.model_validate(
                source_binding_ref.model_dump(mode="json", round_trip=True)
            )
            binding = self._source_binding_registry.load(
                binding_ref,
                expected_binding_version=P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
                expected_profile_ref=profile.to_ref(),
            )
            binding = SourceBindingV2.model_validate(
                binding.model_dump(mode="json", round_trip=True)
            )
            if binding.to_ref() != binding_ref:
                raise ValueError("loaded SourceBinding identity does not match the request")
            _require_exact_grant_closure(grant, profile, binding)

            row_policy = _load_row_policy(
                self._row_policy_loader,
                grant.row_policy_refs[0],
            )
            field_policy = _load_field_policy(
                self._field_policy_loader,
                grant.field_policy_refs[0],
            )
            gate_ref = SalesLogisticsDataQualityGateRefV1.model_validate(
                data_quality_gate_ref.model_dump(mode="json", round_trip=True)
            )
            data_quality_gate = _load_data_quality_gate(
                self._data_quality_gate_loader,
                gate_ref,
            )
            if data_quality_gate.to_ref() != gate_ref:
                raise ValueError("loaded data quality gate identity mismatch")
            _require_data_quality_gate_closure(data_quality_gate, profile)
            resolved_policies = resolve_governed_analytics_policies(
                grant=grant,
                row_policies=(row_policy,),
                field_policies=(field_policy,),
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                source_ids=P0_SALES_SOURCE_IDS,
                entity_ids=(),
                metric_ids=P0_SALES_METRIC_IDS,
                dimension_ids=P0_SALES_DIMENSION_IDS,
            )
            catalog = build_p0_sales_analytics_catalog(profile=profile, grant=grant)
            return GovernedP0SalesRuntimeArtifactBundleV1(
                data_profile=profile,
                source_binding=binding,
                scope_grant=grant,
                row_policy=row_policy,
                field_policy=field_policy,
                data_quality_gate=data_quality_gate,
                resolved_policies=resolved_policies,
                catalog=catalog,
            )
        except GovernedSalesRuntimeArtifactError:
            raise
        except Exception as exc:
            raise GovernedSalesRuntimeArtifactError(
                "P0 governed sales runtime artifact closure is invalid"
            ) from exc


def _load_row_policy(loader: RowPolicyLoader, policy_id: str) -> RowPolicyArtifactV1:
    policy = loader(policy_id)
    return RowPolicyArtifactV1.model_validate(policy.model_dump(mode="json", round_trip=True))


def _load_field_policy(loader: FieldPolicyLoader, policy_id: str) -> FieldPolicyArtifactV1:
    policy = loader(policy_id)
    return FieldPolicyArtifactV1.model_validate(policy.model_dump(mode="json", round_trip=True))


def _load_data_quality_gate(
    loader: DataQualityGateLoader,
    gate_ref: SalesLogisticsDataQualityGateRefV1,
) -> SalesLogisticsDataQualityGateV1:
    gate = loader(gate_ref)
    return SalesLogisticsDataQualityGateV1.model_validate(
        gate.model_dump(mode="json", round_trip=True)
    )


def _require_exact_grant_closure(
    grant: AuthorizedScopeGrant,
    profile: SingleSourceDataProfileV1,
    binding: SourceBindingV2,
) -> None:
    if grant.scope_outcome == "denied" or grant.workspace not in {"business", "hybrid"}:
        raise ValueError("P0 sales analytics requires a usable business scope")
    exact_fields = {
        "requested_goal_types": P0_SALES_GOAL_TYPES,
        "authorized_goal_types": P0_SALES_GOAL_TYPES,
        "authorized_capability_ids": P0_SALES_CAPABILITY_IDS,
        "authorized_source_ids": P0_SALES_SOURCE_IDS,
        "authorized_entity_ids": (),
        "knowledge_base_ids": (),
        "document_ids": (),
        "attachment_refs": (),
        "row_policy_refs": (P0_SALES_ROW_POLICY_ID,),
        "field_policy_refs": (P0_SALES_FIELD_POLICY_ID,),
    }
    if any(getattr(grant, field) != expected for field, expected in exact_fields.items()):
        raise ValueError("ScopeGrant does not exactly authorize the P0 sales slice")
    if grant.data_profile_version != profile.profile_version:
        raise ValueError("ScopeGrant DataProfile version mismatch")
    if (
        grant.source_binding_version != profile.source_binding_version
        or binding.binding_version != profile.source_binding_version
        or binding.profile_ref != profile.to_ref()
    ):
        raise ValueError("ScopeGrant or SourceBinding lineage mismatch")


def _require_bundle_closure(bundle: GovernedP0SalesRuntimeArtifactBundleV1) -> None:
    try:
        profile = SingleSourceDataProfileV1.model_validate(
            bundle.data_profile.model_dump(mode="json", round_trip=True)
        )
        binding = SourceBindingV2.model_validate(
            bundle.source_binding.model_dump(mode="json", round_trip=True)
        )
        grant = AuthorizedScopeGrant.model_validate(
            bundle.scope_grant.model_dump(mode="json", round_trip=True)
        )
        row_policy = RowPolicyArtifactV1.model_validate(
            bundle.row_policy.model_dump(mode="json", round_trip=True)
        )
        field_policy = FieldPolicyArtifactV1.model_validate(
            bundle.field_policy.model_dump(mode="json", round_trip=True)
        )
        data_quality_gate = SalesLogisticsDataQualityGateV1.model_validate(
            bundle.data_quality_gate.model_dump(mode="json", round_trip=True)
        )
        _require_data_quality_gate_closure(data_quality_gate, profile)
        resolved = ResolvedGovernedAnalyticsPoliciesV1.model_validate(
            bundle.resolved_policies.model_dump(mode="json", round_trip=True)
        )
        expected_binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
            profile=profile,
            status="enabled",
        )
        if binding != expected_binding:
            raise ValueError("runtime SourceBinding is not the server-owned P0 publication")
        _require_exact_grant_closure(grant, profile, binding)
        expected_policies = resolve_governed_analytics_policies(
            grant=grant,
            row_policies=(row_policy,),
            field_policies=(field_policy,),
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            source_ids=P0_SALES_SOURCE_IDS,
            entity_ids=(),
            metric_ids=P0_SALES_METRIC_IDS,
            dimension_ids=P0_SALES_DIMENSION_IDS,
        )
        if resolved != expected_policies:
            raise ValueError("runtime policy resolution does not match its artifacts")

        expected_catalog = build_p0_sales_analytics_catalog(profile=profile, grant=grant)
        query_id = P0_SALES_MONTHLY_QUERY_ID
        if (
            bundle.catalog.all() != expected_catalog.all()
            or bundle.catalog.analytics_all() != expected_catalog.analytics_all()
            or bundle.catalog.execution_sql_template(query_id)
            != expected_catalog.execution_sql_template(query_id)
            or bundle.catalog.execution_db_slot(query_id)
            != expected_catalog.execution_db_slot(query_id)
            or bundle.catalog.execution_result_aliases(query_id)
            != expected_catalog.execution_result_aliases(query_id)
        ):
            raise ValueError("runtime catalog is not the fixed P0 sales catalog")
    except GovernedSalesRuntimeArtifactError:
        raise
    except Exception as exc:
        raise GovernedSalesRuntimeArtifactError(
            "P0 governed sales runtime artifact bundle is invalid"
        ) from exc


def _require_data_quality_gate_closure(
    gate: SalesLogisticsDataQualityGateV1,
    profile: SingleSourceDataProfileV1,
) -> None:
    if gate.data_profile_refs != (profile.to_ref(),):
        raise ValueError("data quality gate must bind the exact P0 DataProfile")
    order_key = next(
        (item for item in profile.key_uniqueness if item.semantic_key_id == "source_order_id"),
        None,
    )
    if (
        order_key is None
        or not order_key.is_unique
        or not order_key.is_non_null
        or order_key.null_key_count != 0
        or order_key.duplicate_key_count != 0
    ):
        raise ValueError("DataProfile source_order_id quality is not aggregation-safe")
    sales_grain = next(item for item in gate.grain_gates if item.entity_kind == "sales_order")
    if (
        sales_grain.dedupe_key_id != "source_order_id"
        or sales_grain.input_row_count != profile.row_count
        or sales_grain.unique_row_count != order_key.distinct_key_count
        or sales_grain.duplicate_row_count != order_key.duplicate_key_count
        or not sales_grain.aggregation_eligible
    ):
        raise ValueError("data quality gate sales-order observation mismatch")
    gate.require_query_scope(
        data_profile_refs=(profile.to_ref(),),
        fact_grain="sales_order_head",
        dedupe_key_ids=("source_order_id",),
    )


__all__ = [
    "AnalyticsDataProfileRegistry",
    "AnalyticsSourceBindingRegistry",
    "GovernedP0SalesRuntimeArtifactBundleV1",
    "GovernedP0SalesRuntimeArtifactProvider",
    "GovernedSalesRuntimeArtifactError",
]
