"""Exact LF runtime artifact closure and read-only Oracle schema preflight.

This boundary is deliberately request-local and source-specific.  It resolves
only the owner-approved LF 2024-2025 artifacts by their complete immutable
references, validates the existing ScopeGrant and DQ contracts, and verifies
the live Oracle table shape before any governed business query can execute.

It has no active/latest discovery, publication path, SQLite fallback, in-memory
artifact fallback, SQL execution pipeline, or orchestration responsibility.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from threading import Lock
from types import MappingProxyType
from typing import Any, ContextManager, Literal, Mapping

from app.application.data_services.analytics_data_profile_registry import (
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    LfPeriodCoverageV1,
    LF_ACCEPTANCE_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.data_quality import (
    SalesLogisticsDataQualityGateRefV1,
    SalesLogisticsDataQualityGateV1,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
    SourceBindingDraftTemplateV2,
    SourceBindingV2,
)
from app.domain.db.catalog import (
    LF_ACCEPTANCE_QUERY_IDS,
    LF_ANALYTICS_GOAL_TYPES,
    LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE,
    LF_LOGISTICS_SOURCE_ID,
    LF_RUNTIME_FAILURE_CODES,
    LF_SALES_SOURCE_ID,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

_IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9_$#]*$")
_SCHEMA_QUERY = """
SELECT owner, table_name, column_name, data_type,
       nullable, column_id, char_length, data_precision, data_scale
  FROM all_tab_columns
 WHERE owner = :owner
   AND table_name = :table_name
 ORDER BY owner, table_name, column_id
""".strip()


class LfRuntimeClosureError(RuntimeError):
    """Payload-free stable failure at the LF pre-Execution control boundary."""

    def __init__(self, code: str) -> None:
        self.code = code if code in LF_RUNTIME_FAILURE_CODES else "LF_RUNTIME_ARTIFACT_INVALID"
        super().__init__(self.code)


class LfAnalyticsPeriodOutsideCoverageError(LfRuntimeClosureError):
    def __init__(self, start: date, end_exclusive: date, first_month: date, last_month: date):
        super().__init__(LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE)
        last_day = end_exclusive - timedelta(days=1)
        self.period_coverage = LfPeriodCoverageV1(
            requested_first_month=start.replace(day=1),
            requested_last_month=last_day.replace(day=1),
            covered_first_month=first_month,
            covered_last_month=last_month,
        )


@dataclass(frozen=True, slots=True)
class _LfRuntimeSourcePolicy:
    source_id: str
    source_role: str
    owner: str
    table: str
    profile_version: str
    binding_version: str
    schema_fingerprint: str
    profile_ref: VersionedArtifactRefV1
    binding_ref: VersionedArtifactRefV1
    gate_ref: SalesLogisticsDataQualityGateRefV1
    quality_policy_ref: VersionedArtifactRefV1
    binding_template: SourceBindingDraftTemplateV2
    query_ids: tuple[str, ...]
    fact_grain: str
    dedupe_key_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _LfLogicalPolicyDescriptor:
    """Embedded logical control descriptor; it is not a registry publication."""

    policy_id: str
    policy_kind: Literal["row", "field"]
    policy_version: str
    authorized_source_ids: tuple[str, ...]
    authorized_query_ids: tuple[str, ...]
    logical_rules: tuple[str, ...]
    revision: int = 1

    @property
    def artifact_schema_version(self) -> str:
        return f"{self.policy_kind}-policy.lf-aggregate.v1"

    @property
    def descriptor_hash(self) -> str:
        return canonical_sha256(
            {
                "descriptor_origin": "embedded_server_owned",
                "policy_id": self.policy_id,
                "policy_kind": self.policy_kind,
                "policy_version": self.policy_version,
                "revision": self.revision,
                "authorized_source_ids": self.authorized_source_ids,
                "authorized_query_ids": self.authorized_query_ids,
                "logical_rules": self.logical_rules,
            }
        )

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.policy_id,
            artifact_schema_version=self.artifact_schema_version,
            revision=self.revision,
            artifact_hash=self.descriptor_hash,
        )


LF_SALES_PROFILE_REF = VersionedArtifactRefV1(
    artifact_id="profile:sales-lf-2024-2025",
    artifact_schema_version="single-source-data-profile.v1",
    revision=1,
    artifact_hash="7c3bc6436f39abed25d7c6d8d7b2dc20d545885585006a8de8e8f4b93ca5ea40",
)
LF_SALES_BINDING_REF = VersionedArtifactRefV1(
    artifact_id="sales-lf-2024-2025-sales-order",
    artifact_schema_version="sales-logistics-source-binding.v2",
    revision=1,
    artifact_hash="b92710d7fdd9b81833d5099bec0fe2829ea3c69ed59de564e17c83dd166358c4",
)
LF_SALES_GATE_REF = SalesLogisticsDataQualityGateRefV1(
    artifact_id="data-quality-gate:sales-lf-2024-2025",
    artifact_schema_version="sales-logistics-data-quality-gate.v1",
    revision=1,
    artifact_hash="d0dbfcbaeda05424f0662985757d49db2979b7b5a36a59b2ebd95dfcf53c6f69",
)
_LF_SALES_QUALITY_POLICY_REF = VersionedArtifactRefV1(
    artifact_id="data-quality-policy:sales-lf-2024-2025",
    artifact_schema_version="sales-logistics-data-quality-policy.v1",
    revision=1,
    artifact_hash="e576528726f233623d3ac6cfe505fc1204c88c715db3c68bf630da0eaf763294",
)

LF_LOGISTICS_PROFILE_REF = VersionedArtifactRefV1(
    artifact_id="profile:logistics-lf-2024-2025",
    artifact_schema_version="single-source-data-profile.v1",
    revision=1,
    artifact_hash="e6487bb980e568223602b5bf281f97621aa2728ec8b9b24f5272bcfdb50e4c67",
)
LF_LOGISTICS_BINDING_REF = VersionedArtifactRefV1(
    artifact_id="logistics-lf-2024-2025-logistics-shipment",
    artifact_schema_version="sales-logistics-source-binding.v2",
    revision=1,
    artifact_hash="9475db28fa2fdaf6a4a6ec8522d3c64955b24aa6e869a2fc3da65f075005481a",
)
LF_LOGISTICS_GATE_REF = SalesLogisticsDataQualityGateRefV1(
    artifact_id="data-quality-gate:logistics-lf-2024-2025",
    artifact_schema_version="sales-logistics-data-quality-gate.v1",
    revision=1,
    artifact_hash="238323bded0d9902800f24c2a5f03c17464efa31d50ae90dd27b2b1370c2ddfa",
)
_LF_LOGISTICS_QUALITY_POLICY_REF = VersionedArtifactRefV1(
    artifact_id="data-quality-policy:logistics-lf-2024-2025",
    artifact_schema_version="sales-logistics-data-quality-policy.v1",
    revision=1,
    artifact_hash="bd1c397440ee9231661c5325397e2b35708df3393bc4b7e43ec0c72b8ee329b6",
)

_LF_RUNTIME_POLICIES: dict[str, _LfRuntimeSourcePolicy] = {
    LF_SALES_SOURCE_ID: _LfRuntimeSourcePolicy(
        source_id=LF_SALES_SOURCE_ID,
        source_role="sales",
        owner="DISSUSER",
        table="LF_CESHI",
        profile_version="sales-lf-2024-2025.2026-08-24.v1",
        binding_version=LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint=("c41486a566b64c154f2d844099dd2a271b2d84cfe465b9138a59fd83ff8600b5"),
        profile_ref=LF_SALES_PROFILE_REF,
        binding_ref=LF_SALES_BINDING_REF,
        gate_ref=LF_SALES_GATE_REF,
        quality_policy_ref=_LF_SALES_QUALITY_POLICY_REF,
        binding_template=LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
        query_ids=LF_ACCEPTANCE_QUERY_IDS[:3],
        fact_grain="sales_order_head",
        dedupe_key_ids=("source_order_id",),
    ),
    LF_LOGISTICS_SOURCE_ID: _LfRuntimeSourcePolicy(
        source_id=LF_LOGISTICS_SOURCE_ID,
        source_role="logistics",
        owner="EXPUSER",
        table="LF_CESHI",
        profile_version="logistics-lf-2024-2025.2026-08-24.v1",
        binding_version=LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2.binding_version,
        schema_fingerprint=("75541f95588ac4b6db677581208701b3b95e673676df035dfa1b64df7e1c3561"),
        profile_ref=LF_LOGISTICS_PROFILE_REF,
        binding_ref=LF_LOGISTICS_BINDING_REF,
        gate_ref=LF_LOGISTICS_GATE_REF,
        quality_policy_ref=_LF_LOGISTICS_QUALITY_POLICY_REF,
        binding_template=LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
        query_ids=LF_ACCEPTANCE_QUERY_IDS[3:],
        fact_grain="logistics_shipment",
        dedupe_key_ids=("source_shipment_id",),
    ),
}

_LF_POLICY_VERSION = "lf-aggregate-access.2026-08-24.v1"
_LF_AUTHORIZED_SOURCES = (LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID)
_LF_ROW_LOGICAL_RULES = (
    "logistics_lf_2024_2025:fact=logistics_shipment;dedupe=source_shipment_id;"
    "statuses=6,7,8;leave_out_date=required;invalid_1900_date=excluded",
    "sales_lf_2024_2025:fact=sales_order_head;dedupe=source_order_id;statuses=4,5;"
    "header_conflict=excluded",
)
_LF_FIELD_LOGICAL_RULES = (
    "logistics_lf_2024_2025:source_shipment_id,transport_tonne,leave_out_at,state,"
    "shipment_leave_out_month,shipment_count,delivery_quantity_total",
    "sales_lf_2024_2025:source_order_id,order_date,order_status,total_amount,"
    "actual_payable_amount,sales_month,sales_order_count,sales_amount_total,"
    "sales_actual_payable_total",
)
_LF_ROLE_POLICY_IDS = (
    ("row-policy:admin-smoke-v1", "field-policy:admin-smoke-v1"),
    ("row-policy:analyst-smoke-v1", "field-policy:analyst-smoke-v1"),
    ("row-policy:viewer-smoke-v1", "field-policy:viewer-smoke-v1"),
)

_LF_QUERY_SEMANTIC_SCOPE = MappingProxyType(
    {
        "sales_order_count_by_month": (("sales_order_count",), ("sales_month",)),
        "sales_amount_total_by_month": (("sales_amount_total",), ("sales_month",)),
        "sales_actual_payable_by_month": (
            ("sales_actual_payable_total",),
            ("sales_month",),
        ),
        "shipment_count_by_outbound_month": (
            ("shipment_count",),
            ("shipment_leave_out_month",),
        ),
        "delivery_quantity_total_by_outbound_month": (
            ("delivery_quantity_total",),
            ("shipment_leave_out_month",),
        ),
    }
)


def _policy_descriptors(
    *,
    kind: Literal["row", "field"],
) -> Mapping[str, _LfLogicalPolicyDescriptor]:
    id_index = 0 if kind == "row" else 1
    rules = _LF_ROW_LOGICAL_RULES if kind == "row" else _LF_FIELD_LOGICAL_RULES
    return MappingProxyType(
        {
            ids[id_index]: _LfLogicalPolicyDescriptor(
                policy_id=ids[id_index],
                policy_kind=kind,
                policy_version=_LF_POLICY_VERSION,
                authorized_source_ids=_LF_AUTHORIZED_SOURCES,
                authorized_query_ids=LF_ACCEPTANCE_QUERY_IDS,
                logical_rules=rules,
            )
            for ids in _LF_ROLE_POLICY_IDS
        }
    )


_LF_ROW_POLICY_DESCRIPTORS = _policy_descriptors(kind="row")
_LF_FIELD_POLICY_DESCRIPTORS = _policy_descriptors(kind="field")


@dataclass(frozen=True, slots=True)
class ResolvedLfRuntimeClosure:
    """Validated existing artifacts for exactly one approved LF query/source."""

    query_id: str
    source_id: str
    data_profile: SingleSourceDataProfileV1
    source_binding: SourceBindingV2
    data_quality_gate: SalesLogisticsDataQualityGateV1
    schema_fingerprint: str
    row_policy_refs: tuple[VersionedArtifactRefV1, ...]
    field_policy_refs: tuple[VersionedArtifactRefV1, ...]
    provider_data_version: str | None = None

    def __post_init__(self) -> None:
        policy = _policy_for_query(self.query_id)
        if (
            self.source_id != policy.source_id
            or self.data_profile.to_ref() != policy.profile_ref
            or self.source_binding.to_ref() != policy.binding_ref
            or self.data_quality_gate.to_ref() != policy.gate_ref
            or self.schema_fingerprint != policy.schema_fingerprint
            or self.row_policy_refs
            != _refs_for_ids(self.row_policy_refs, descriptors=_LF_ROW_POLICY_DESCRIPTORS)
            or self.field_policy_refs
            != _refs_for_ids(self.field_policy_refs, descriptors=_LF_FIELD_POLICY_DESCRIPTORS)
        ):
            raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID")


ReadOnlyConnectionFactory = Callable[[str], ContextManager[Any]]


class LfOracleSchemaFingerprintPreflight:
    """Verify the fixed Oracle shape once per request/source, including failures."""

    def __init__(
        self,
        *,
        readonly_connection_for_source: ReadOnlyConnectionFactory,
        max_cached_request_sources: int = 1024,
    ) -> None:
        if max_cached_request_sources < 1:
            raise ValueError("LF schema preflight cache must be bounded and positive")
        self._connections = readonly_connection_for_source
        self._max_entries = max_cached_request_sources
        self._cache: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._lock = Lock()

    def verify(self, *, request_id: str, source_id: str) -> str:
        request_key = request_id.strip()
        if not request_key or source_id not in _LF_RUNTIME_POLICIES:
            raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
        policy = _LF_RUNTIME_POLICIES[source_id]
        key = (request_key, source_id)
        # The lock intentionally spans the one bounded metadata query.  This
        # guarantees concurrent calls for the same request/source cannot issue
        # two probes or observe a partial cache entry.
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                if cached != policy.schema_fingerprint:
                    raise LfRuntimeClosureError(cached)
                return cached
            try:
                with self._connections(source_id) as connection:
                    observed = _observe_schema_fingerprint(
                        connection,
                        owner=policy.owner,
                        table=policy.table,
                    )
                outcome = (
                    observed
                    if observed == policy.schema_fingerprint
                    else "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH"
                )
            except LfRuntimeClosureError as exc:
                outcome = exc.code
            except Exception:
                outcome = "LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED"
            self._cache[key] = outcome
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_entries:
                self._cache.popitem(last=False)
            if outcome != policy.schema_fingerprint:
                raise LfRuntimeClosureError(outcome)
            return outcome


class ExactLfRuntimeClosureProvider:
    """Resolve one fixed LF artifact closure without discovery or fallback."""

    def __init__(
        self,
        *,
        profile_registry: FileSystemAnalyticsDataProfileRegistry,
        source_binding_registry: FileSystemAnalyticsSourceBindingRegistry,
        data_quality_gate_registry: FileSystemAnalyticsDataQualityGateRegistry,
        schema_preflight: LfOracleSchemaFingerprintPreflight,
        published_sales_fingerprint: str | None = None,
        sales_data_version: str | None = None,
        current_sales_version: Callable[[], str | None] | None = None,
    ) -> None:
        if type(profile_registry) is not FileSystemAnalyticsDataProfileRegistry:
            raise TypeError("LF runtime requires the filesystem DataProfile registry")
        if type(source_binding_registry) is not FileSystemAnalyticsSourceBindingRegistry:
            raise TypeError("LF runtime requires the filesystem SourceBinding registry")
        if type(data_quality_gate_registry) is not FileSystemAnalyticsDataQualityGateRegistry:
            raise TypeError("LF runtime requires the filesystem DQ gate registry")
        self._profiles = profile_registry
        self._bindings = source_binding_registry
        self._gates = data_quality_gate_registry
        self._preflight = schema_preflight
        self._sales_fingerprint = published_sales_fingerprint
        self._sales_data_version = sales_data_version
        self._current_sales_version = current_sales_version

    def resolve(
        self,
        *,
        query_id: str,
        scope_grant: AuthorizedScopeGrant,
        request_id: str,
        now: datetime,
        period_bounds: tuple[tuple[date, date], ...] = (),
    ) -> ResolvedLfRuntimeClosure:
        policy = _policy_for_query(query_id)
        row_policy_refs, field_policy_refs = _require_scope(
            scope_grant,
            request_id=request_id,
            policy=policy,
            now=now,
        )
        provider_backed = (
            self._sales_fingerprint is not None and policy.source_id == LF_SALES_SOURCE_ID
        )
        if provider_backed and scope_grant.authorized_entity_ids:
            raise LfRuntimeClosureError("SALES_PROVIDER_SCOPE_UNSUPPORTED")
        profile, binding, gate = self._load_published_artifacts(policy)
        if period_bounds:
            time_role = (
                "sales_order_period"
                if policy.source_id == LF_SALES_SOURCE_ID
                else "shipment_leave_out_period"
            )
            coverage = next((r for r in profile.date_ranges if r.time_role_id == time_role), None)
            if coverage is None or not coverage.non_null_row_count:
                raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID")
            first_month = coverage.range_start.date().replace(day=1)
            last_month = coverage.range_end.date().replace(day=1)
            for start, end in period_bounds:
                if start >= end:
                    raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_CONTRACT_INVALID")
                if (
                    start.replace(day=1) < first_month
                    or (end - timedelta(days=1)).replace(day=1) > last_month
                ):
                    raise LfAnalyticsPeriodOutsideCoverageError(start, end, first_month, last_month)
        data_version = self._sales_data_version if policy.source_id == LF_SALES_SOURCE_ID else None
        if provider_backed:
            from app.domain.analytics.sales_provider import QUERY_ID

            if query_id != QUERY_ID:
                raise LfRuntimeClosureError("SALES_PROVIDER_SCOPE_UNSUPPORTED")
            if not self._sales_fingerprint:
                raise LfRuntimeClosureError("SALES_PROVIDER_SERVICE_UNAVAILABLE")
            if self._current_sales_version:
                from app.domain.analytics.sales_provider import SalesProviderError

                try:
                    data_version = self._current_sales_version()
                except SalesProviderError as exc:
                    raise LfRuntimeClosureError(exc.code) from None
            if not data_version:
                raise LfRuntimeClosureError("SALES_PROVIDER_SNAPSHOT_NOT_READY")
            fingerprint = self._sales_fingerprint
        else:
            fingerprint = self._preflight.verify(request_id=request_id, source_id=policy.source_id)
        return ResolvedLfRuntimeClosure(
            query_id=query_id,
            source_id=policy.source_id,
            data_profile=profile,
            source_binding=binding,
            data_quality_gate=gate,
            schema_fingerprint=fingerprint,
            row_policy_refs=row_policy_refs,
            field_policy_refs=field_policy_refs,
            provider_data_version=data_version,
        )

    def published_profile(self, query_id: str) -> SingleSourceDataProfileV1:
        """Control-plane metadata only; no grant or live-schema readiness is implied."""
        profile, _, _ = self._load_published_artifacts(_policy_for_query(query_id))
        return profile

    def detail_source_versions(self, source_id: str, request_id: str) -> dict[str, str]:
        """Pin the LF source and live schema independently of authorization for a detail rule."""
        source_queries = {
            LF_SALES_SOURCE_ID: "sales_order_count_by_month",
            LF_LOGISTICS_SOURCE_ID: "shipment_count_by_outbound_month",
        }
        if source_id not in source_queries:
            raise ValueError("LF_DETAIL_SOURCE_UNAVAILABLE")
        policy = _policy_for_query(source_queries[source_id])
        profile, binding, gate = self._load_published_artifacts(policy)
        return {
            "profile": profile.content_hash,
            "binding": binding.content_hash,
            "quality_gate": gate.content_hash,
            "schema": self._preflight.verify(request_id=request_id, source_id=source_id),
        }

    def _load_published_artifacts(
        self,
        policy: _LfRuntimeSourcePolicy,
    ) -> tuple[SingleSourceDataProfileV1, SourceBindingV2, SalesLogisticsDataQualityGateV1]:
        try:
            profile = self._profiles.load(
                policy.profile_ref,
                expected_profile_family=LF_ACCEPTANCE_PROFILE_FAMILY,
                expected_source_system=policy.source_id,
                expected_source_binding_version=policy.binding_version,
            )
            binding = self._bindings.load(
                policy.binding_ref,
                expected_binding_version=policy.binding_version,
                expected_profile_ref=policy.profile_ref,
            )
            gate = self._gates.load(
                policy.gate_ref,
                expected_data_profile_refs=(policy.profile_ref,),
                expected_policy_ref=policy.quality_policy_ref,
            )
            _require_artifact_closure(profile, binding, gate, policy)
        except LfRuntimeClosureError:
            raise
        except Exception as exc:
            raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID") from exc
        return profile, binding, gate


def _policy_for_query(query_id: str) -> _LfRuntimeSourcePolicy:
    matches = tuple(
        policy for policy in _LF_RUNTIME_POLICIES.values() if query_id in policy.query_ids
    )
    if len(matches) != 1:
        raise LfRuntimeClosureError("LF_RUNTIME_QUERY_NOT_APPROVED")
    return matches[0]


def lf_runtime_versions_for_query(query_id: str) -> tuple[str, str]:
    """Return the exact published profile/binding versions for one fixed query."""

    policy = _policy_for_query(query_id)
    return lf_runtime_versions_for_source(policy.source_id)


def lf_runtime_versions_for_source(source_id: str) -> tuple[str, str]:
    """Control-plane versions, independent of the eventual Execution query."""

    policy = _LF_RUNTIME_POLICIES[source_id]
    return policy.profile_version, policy.binding_version


def _require_scope(
    grant: AuthorizedScopeGrant,
    *,
    request_id: str,
    policy: _LfRuntimeSourcePolicy,
    now: datetime,
) -> tuple[tuple[VersionedArtifactRefV1, ...], tuple[VersionedArtifactRefV1, ...]]:
    try:
        resolved = AuthorizedScopeGrant.model_validate(
            grant.model_dump(mode="json", round_trip=True)
        )
    except Exception as exc:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_CONTRACT_INVALID") from exc
    if now.tzinfo is None or now.utcoffset() is None:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_CONTRACT_INVALID")
    if not request_id.strip() or resolved.request_id != request_id:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_REQUEST_MISMATCH")
    if (
        not resolved.issued_at
        <= now
        < min(resolved.expires_at, resolved.authorization_revalidate_at or resolved.expires_at)
    ):
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_EXPIRED")
    if (
        resolved.scope_outcome == "denied"
        or resolved.workspace not in {"business", "hybrid"}
        or LF_ANALYTICS_GOAL_TYPES.isdisjoint(resolved.authorized_goal_types)
        or "descriptive_analytics" not in resolved.authorized_capability_ids
    ):
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_CAPABILITY_DENIED")
    if resolved.authorized_source_ids != (policy.source_id,):
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_SOURCE_MISMATCH")
    if resolved.data_profile_version != policy.profile_version:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_PROFILE_VERSION_MISMATCH")
    if resolved.source_binding_version != policy.binding_version:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_BINDING_VERSION_MISMATCH")
    return resolve_lf_policy_refs(grant=resolved, source_id=policy.source_id)


def resolve_lf_policy_refs(
    *,
    grant: AuthorizedScopeGrant,
    source_id: str,
) -> tuple[tuple[VersionedArtifactRefV1, ...], tuple[VersionedArtifactRefV1, ...]]:
    """Resolve exact refs for embedded LF descriptors named by the ScopeGrant.

    The returned hashes identify the immutable descriptors in this module.
    They do not assert that a filesystem registry artifact was published.
    """

    try:
        resolved = AuthorizedScopeGrant.model_validate(
            grant.model_dump(mode="json", round_trip=True)
        )
    except Exception as exc:
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_CONTRACT_INVALID") from exc
    if source_id not in _LF_RUNTIME_POLICIES or resolved.authorized_source_ids != (source_id,):
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_SOURCE_MISMATCH")
    row_refs = _refs_for_grant_ids(
        resolved.row_policy_refs,
        descriptors=_LF_ROW_POLICY_DESCRIPTORS,
    )
    field_refs = _refs_for_grant_ids(
        resolved.field_policy_refs,
        descriptors=_LF_FIELD_POLICY_DESCRIPTORS,
    )
    return row_refs, field_refs


def require_lf_execution_policy_scope(
    *,
    query_id: str,
    source_id: str,
    row_policy_refs: tuple[VersionedArtifactRefV1, ...],
    field_policy_refs: tuple[VersionedArtifactRefV1, ...],
    metric_ids: tuple[str, ...],
    dimension_ids: tuple[str, ...],
) -> None:
    """Recheck each serialized LF QuerySpec against its concrete descriptors."""

    policy = _policy_for_query(query_id)
    if source_id != policy.source_id or _LF_QUERY_SEMANTIC_SCOPE.get(query_id) != (
        metric_ids,
        dimension_ids,
    ):
        raise LfRuntimeClosureError("LF_RUNTIME_POLICY_SCOPE_INVALID")
    for refs, descriptors in (
        (row_policy_refs, _LF_ROW_POLICY_DESCRIPTORS),
        (field_policy_refs, _LF_FIELD_POLICY_DESCRIPTORS),
    ):
        if refs != _refs_for_ids(refs, descriptors=descriptors):
            raise LfRuntimeClosureError("LF_RUNTIME_POLICY_SCOPE_INVALID")
        for ref in refs:
            descriptor = descriptors[ref.artifact_id]
            if (
                source_id not in descriptor.authorized_source_ids
                or query_id not in descriptor.authorized_query_ids
            ):
                raise LfRuntimeClosureError("LF_RUNTIME_POLICY_SCOPE_INVALID")


def _refs_for_grant_ids(
    policy_ids: tuple[str, ...],
    *,
    descriptors: Mapping[str, _LfLogicalPolicyDescriptor],
) -> tuple[VersionedArtifactRefV1, ...]:
    if not policy_ids or any(policy_id not in descriptors for policy_id in policy_ids):
        kind = "ROW" if descriptors is _LF_ROW_POLICY_DESCRIPTORS else "FIELD"
        raise LfRuntimeClosureError(f"LF_RUNTIME_SCOPE_{kind}_POLICY_INVALID")
    return tuple(descriptors[policy_id].to_ref() for policy_id in policy_ids)


def _refs_for_ids(
    refs: tuple[VersionedArtifactRefV1, ...],
    *,
    descriptors: Mapping[str, _LfLogicalPolicyDescriptor],
) -> tuple[VersionedArtifactRefV1, ...]:
    try:
        return _refs_for_grant_ids(
            tuple(item.artifact_id for item in refs),
            descriptors=descriptors,
        )
    except Exception as exc:
        raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID") from exc


def _require_artifact_closure(
    profile: SingleSourceDataProfileV1,
    binding: SourceBindingV2,
    gate: SalesLogisticsDataQualityGateV1,
    policy: _LfRuntimeSourcePolicy,
) -> None:
    if (
        profile.to_ref() != policy.profile_ref
        or profile.profile_version != policy.profile_version
        or profile.source_system != policy.source_id
        or profile.source_role != policy.source_role
        or profile.schema_fingerprint != policy.schema_fingerprint
        or binding.to_ref() != policy.binding_ref
        or binding.source_ref != f"{policy.owner}.{policy.table}"
        or binding
        != policy.binding_template.publish(
            profile=profile,
            status="enabled",
        )
        or gate.to_ref() != policy.gate_ref
    ):
        raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID")
    try:
        gate.require_query_scope(
            data_profile_refs=(profile.to_ref(),),
            fact_grain=policy.fact_grain,
            dedupe_key_ids=policy.dedupe_key_ids,
        )
    except Exception as exc:
        raise LfRuntimeClosureError("LF_RUNTIME_ARTIFACT_INVALID") from exc


def _observe_schema_fingerprint(connection: Any, *, owner: str, table: str) -> str:
    owner_name = _checked_identifier(owner)
    table_name = _checked_identifier(table)
    cursor = connection.cursor()
    try:
        cursor.execute(_SCHEMA_QUERY, owner=owner_name, table_name=table_name)
        rows = tuple(cursor.fetchall())
    finally:
        cursor.close()
    return lf_schema_fingerprint_from_rows(rows, owner=owner_name, table=table_name)


def lf_schema_fingerprint_from_rows(
    rows: Iterable[Sequence[Any]],
    *,
    owner: str,
    table: str,
) -> str:
    """Normalize Oracle dictionary rows exactly as the LF publisher does."""

    owner_name = _checked_identifier(owner)
    table_name = _checked_identifier(table)
    columns: list[dict[str, object]] = []
    positions: set[int] = set()
    for row in rows:
        if len(row) != 9:
            raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
        row_owner, row_table, column, data_type, nullable, position, *details = row
        if (
            _checked_identifier(str(row_owner)) != owner_name
            or _checked_identifier(str(row_table)) != table_name
        ):
            raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
        column_name = _checked_identifier(str(column))
        try:
            resolved_position = int(position)
            char_length = int(details[0]) if details[0] is not None else None
            precision = int(details[1]) if details[1] is not None else None
            scale = int(details[2]) if details[2] is not None else None
        except (TypeError, ValueError) as exc:
            raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED") from exc
        if resolved_position < 1 or resolved_position in positions:
            raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
        positions.add(resolved_position)
        columns.append(
            {
                "name": column_name,
                "data_type": str(data_type),
                "nullable": str(nullable).upper() == "Y",
                "position": resolved_position,
                "char_length": char_length,
                "precision": precision,
                "scale": scale,
            }
        )
    if not columns:
        raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
    columns.sort(key=lambda value: int(value["position"]))
    return canonical_sha256(
        {
            "owner": owner_name,
            "table": table_name,
            "columns": columns,
        }
    )


def _checked_identifier(value: str) -> str:
    normalized = value.strip().upper()
    if not _IDENTIFIER_RE.fullmatch(normalized):
        raise LfRuntimeClosureError("LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED")
    return normalized


__all__ = [
    "ExactLfRuntimeClosureProvider",
    "LF_LOGISTICS_BINDING_REF",
    "LF_LOGISTICS_GATE_REF",
    "LF_LOGISTICS_PROFILE_REF",
    "LF_SALES_BINDING_REF",
    "LF_SALES_GATE_REF",
    "LF_SALES_PROFILE_REF",
    "LfOracleSchemaFingerprintPreflight",
    "LfRuntimeClosureError",
    "ResolvedLfRuntimeClosure",
    "lf_schema_fingerprint_from_rows",
    "resolve_lf_policy_refs",
    "require_lf_execution_policy_scope",
]
