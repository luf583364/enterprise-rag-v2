"""Run approved LF metrics through their bound data adapter."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
import logging
import re
from time import monotonic_ns
from typing import ClassVar, Protocol

import anyio

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.data_services.lf_runtime_closure import (
    ExactLfRuntimeClosureProvider,
    LfRuntimeClosureError,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    CapabilityRef,
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PolicyProof,
    RequirementBinding,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    AnalyticsDimensionCoordinateV1,
    AnalyticsObservationV1,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.analytics.metric_registry import SOURCE_CURRENCY_UNCONFIRMED_LIMITATION
from app.domain.db.catalog import (
    LF_ACCEPTANCE_EXECUTION_RESULT_MAP,
    LF_ACCEPTANCE_QUERY_IDS,
    QueryCatalog,
)
from app.domain.db.executor import SqlExecutor, has_precise_datetime_support
from app.domain.analytics.sales_provider import (
    ADAPTER_ID as SALES_PROVIDER_ID,
    QUERY_ID,
    SalesProviderError,
    SalesReceipt,
)
from app.domain.db.sql_builder import compile_analytics_query, require_catalog_compiled_query
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

_CAPABILITY_ID = "descriptive_analytics"
_ADAPTER_ID = "governed-lf-analytics"
_POLICY_FILTER_COUNTS_UNAVAILABLE = "POLICY_FILTER_COUNTS_UNAVAILABLE"
_ORACLE_MONTH_RE = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])", flags=re.ASCII)
_ORACLE_DECIMAL_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?", flags=re.ASCII)
logger = logging.getLogger(__name__)


class GovernedAnalyticsToolError(RuntimeError):
    """Stable payload-free error at the governed LF tool boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class MonthlySalesProvider(Protocol):
    def query(
        self,
        *,
        resolved: GovernedAnalyticsExecutionInputV2,
        node_id: str,
        start: date,
        end: date,
        definition_hash: str,
        cancellation: ExecutionCancellation,
    ) -> SalesReceipt: ...


class GovernedAnalyticsToolV2:
    """Execute one exact LF catalog query and seal monthly Decimal observations."""

    tool_name: ClassVar[str] = _CAPABILITY_ID
    capability_ref: ClassVar[CapabilityRef] = CapabilityRef(
        capability_id=_CAPABILITY_ID,
        capability_version="v2",
        adapter_id=_ADAPTER_ID,
        adapter_version="v1",
    )

    def __init__(
        self,
        *,
        catalog: QueryCatalog | None = None,
        request_catalog_factory: Callable[[GovernedAnalyticsExecutionInputV2], QueryCatalog]
        | None = None,
        executor: SqlExecutor,
        runtime_closure_provider: ExactLfRuntimeClosureProvider,
        clock: Callable[[], datetime] | None = None,
        monotonic_clock_ns: Callable[[], int] = monotonic_ns,
        query_access_guard: Callable[[GovernedAnalyticsExecutionInputV2], None] | None = None,
        sales_provider: MonthlySalesProvider | None = None,
    ) -> None:
        if (catalog is None) == (request_catalog_factory is None):
            raise ValueError("LF tool requires exactly one catalog source")
        if catalog is not None and tuple(item.id for item in catalog.analytics_all()) != tuple(
            sorted(LF_ACCEPTANCE_QUERY_IDS)
        ):
            raise ValueError("static LF tool catalog requires exactly the five approved queries")
        self._catalog = catalog
        self._request_catalog_factory = request_catalog_factory
        self._executor = executor
        self._runtime_closure_provider = runtime_closure_provider
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic_clock_ns = monotonic_clock_ns
        self._query_access_guard = query_access_guard
        self._sales_provider = sales_provider

    def attach_query_access_guard(
        self,
        guard: Callable[[GovernedAnalyticsExecutionInputV2], None],
    ) -> None:
        self._query_access_guard = guard

    def _require_query_access(self, resolved: GovernedAnalyticsExecutionInputV2) -> None:
        if self._query_access_guard is not None:
            try:
                self._query_access_guard(resolved)
            except Exception:
                raise GovernedAnalyticsToolError("DATA_QUERY_ACCESS_DENIED") from None

    def supports_timezone_aware_datetime_parameters(
        self, resolved: GovernedAnalyticsExecutionInputV2
    ) -> bool:
        try:
            catalog = (
                self._catalog
                if self._catalog is not None
                else self._request_catalog_factory(resolved)
            )
            return has_precise_datetime_support(
                self._executor, catalog.execution_db_slot(resolved.query_spec.query_id)
            )
        except Exception:
            logger.exception("governed LF precise datetime capability unavailable")
            return False

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2:
        started_at = self._aware_now()
        started_ns = self._monotonic_clock_ns()
        try:
            resolved = self._preflight(
                node=node,
                context=context,
                typed_input=typed_input,
                runtime_lineage_ref=runtime_lineage_ref,
                now=started_at,
            )
            provider_call = (
                self._sales_provider is not None and resolved.query_spec.query_id == QUERY_ID
            )
            query, item = self._compile(resolved)
            if not provider_call:
                _require_precise_time_support(self._executor, resolved, db_slot=query.db_slot)
        except GovernedAnalyticsToolError:
            raise
        except LfRuntimeClosureError as exc:
            raise GovernedAnalyticsToolError(exc.code) from None
        except Exception:
            logger.exception("governed LF analytics input preflight failed")
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_INPUT_REJECTED") from None
        if cancellation.is_cancelled:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_CANCELLED")
        try:
            receipt = None
            if provider_call:
                from app.application.data_services.data_platform_runtime import (
                    published_sales_query_rules,
                )

                rule = next(
                    r
                    for r in published_sales_query_rules(resolved.data_profile, provider=True)
                    if r.query_id == QUERY_ID
                )
                params = _parameters(resolved)
                receipt = await anyio.to_thread.run_sync(
                    partial(
                        self._sales_provider.query,
                        resolved=resolved,
                        node_id=node.node_id,
                        start=params["period_start"],
                        end=params["period_end_exclusive"],
                        definition_hash=rule.definition_hash,
                        cancellation=cancellation,
                    ),
                    abandon_on_cancel=True,
                )
                raw_rows = [(m.month, m.value) for m in receipt.months]
            else:
                raw_rows = await anyio.to_thread.run_sync(
                    partial(self._executor.execute, query, cancellation_token=cancellation),
                    abandon_on_cancel=True,
                )
        except SalesProviderError as exc:
            raise GovernedAnalyticsToolError(exc.code) from None
        except Exception:
            logger.exception("governed LF analytics adapter execution failed")
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_EXECUTION_FAILED") from None
        try:
            self._require_query_access(resolved)
            rows = _validate_monthly_metric_rows(raw_rows, max_rows=query.result_limit)
            retrieved_at = self._aware_now()
            provenance = SourceProvenance(
                source_kind="analytics_snapshot",
                source_id=resolved.query_spec.source_id,
                source_version=resolved.data_profile.profile_version,
                release_id=runtime_lineage_ref.release_id,
                snapshot_id=resolved.data_profile.profile_id,
                connector_id=SALES_PROVIDER_ID if receipt else _ADAPTER_ID,
                connector_version="v1",
                provider_receipt_id=receipt.receipt_id if receipt else None,
                provider_data_version=receipt.selection.data_version if receipt else None,
                data_profile_id=resolved.data_profile.profile_id,
                data_profile_version=resolved.data_profile.profile_version,
                retrieved_at=retrieved_at,
            )
            payload = _map_rows_to_payload(
                resolved,
                rows=rows,
                data_view_id=(
                    f"lf-report-window:{node.node_id}:{execution_round}:{superstep}"
                    if resolved.report_window is not None
                    else f"lf-monthly:{node.node_id}:{execution_round}:{superstep}"
                ),
                source_provenance_hash=provenance.provenance_hash,
            )
            completed_at = self._aware_now()
            parameters = _parameters(resolved)
            return ToolResultEnvelopeV2(
                tool_call_id=_tool_call_id(
                    idempotency_key=idempotency_key,
                    node_id=node.node_id,
                    execution_round=execution_round,
                    superstep=superstep,
                ),
                idempotency_key=f"{idempotency_key}:{node.node_id}:attempt-1",
                request_ref=context.control.binding.request_ref,
                plan_ref=context.control.binding.plan_ref,
                scope_grant_ref=resolved.scope_grant.to_execution_ref(),
                runtime_lineage_ref=runtime_lineage_ref,
                node_ref=NodeRef(
                    node_id=node.node_id,
                    attempt=1,
                    execution_round=execution_round,
                    superstep=superstep,
                ),
                capability_ref=self.capability_ref,
                status="ok",
                requirement_bindings=tuple(
                    RequirementBinding(
                        requirement_id=requirement_id,
                        evidence_kind=context.control.plan.requirement_types.get(
                            requirement_id, "unspecified"
                        ),
                        subject_refs=resolved.analysis_directive.subject_refs,
                    )
                    for requirement_id in node.requirement_ids
                ),
                policy_proof=PolicyProof(
                    grant_id=resolved.scope_grant.grant_id,
                    grant_version=resolved.scope_grant.grant_version,
                    grant_hash=resolved.scope_grant.grant_hash,
                    authorized_capability_id=_CAPABILITY_ID,
                    authorized_source_ids=(resolved.query_spec.source_id,),
                    authorized_entity_refs=resolved.resolved_policies.entity_ids,
                    decision="filtered",
                    row_policy_refs=tuple(item.artifact_id for item in resolved.row_policy_refs),
                    field_policy_refs=tuple(
                        item.artifact_id for item in resolved.field_policy_refs
                    ),
                    output_classification="confidential",
                    policy_snapshot_version=resolved.runtime_lineage.policy_snapshot_version,
                ),
                provenance=(provenance,),
                entity_refs=context.entity_refs,
                temporal_scope=TemporalScope(
                    period_start=(
                        parameters["period_start"].date()
                        if isinstance(parameters["period_start"], datetime)
                        else parameters["period_start"]
                    ),
                    period_end=(
                        (parameters["period_end_exclusive"] - timedelta(microseconds=1)).date()
                        if isinstance(parameters["period_end_exclusive"], datetime)
                        else parameters["period_end_exclusive"] - timedelta(days=1)
                    ),
                    timezone=resolved.timezone,
                ),
                freshness=Freshness(status="known", data_as_of=resolved.data_profile.data_as_of),
                payload_descriptor=describe_inline_payload_v2(payload),
                payload=payload,
                limitation_codes=_limitation_codes(resolved, item.limitation_codes),
                execution_metrics=ExecutionMetrics(
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=max(0, (self._monotonic_clock_ns() - started_ns) // 1_000_000),
                    cancellation_observed=cancellation.is_cancelled,
                ),
            )
        except GovernedAnalyticsToolError:
            raise
        except Exception:
            logger.exception("governed LF analytics result validation failed")
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED") from None

    def _preflight(
        self,
        *,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        now: datetime,
    ) -> GovernedAnalyticsExecutionInputV2:
        if type(typed_input) is not GovernedAnalyticsExecutionInputV2:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_INPUT_REJECTED")
        resolved = GovernedAnalyticsExecutionInputV2.model_validate(
            typed_input.model_dump(mode="python", round_trip=True)
        )
        self._require_query_access(resolved)
        if runtime_lineage_ref != resolved.runtime_lineage:
            raise ValueError("runtime lineage mismatch")
        spec = resolved.query_spec
        binding = context.control.binding
        parameters = _parameters(resolved)
        report_window = resolved.report_window
        if report_window is not None:
            _require_report_node_binding(node, resolved)
        if (
            spec.query_id not in LF_ACCEPTANCE_QUERY_IDS
            or node.tool_name != self.tool_name
            or (node.capability_id or node.tool_name) != self.capability_ref.capability_id
            or binding.scope_grant_ref != resolved.scope_grant.to_execution_ref()
            or binding.request_ref.request_id != resolved.scope_grant.request_id
            or binding.request_ref.trace_id != resolved.scope_grant.trace_id
            or binding.runtime_ref != resolved.runtime_lineage
            or binding.authorized_source_ids != (spec.source_id,)
            or binding.authorized_entity_ids != resolved.resolved_policies.entity_ids
            or binding.row_policy_refs != resolved.row_policy_refs
            or binding.field_policy_refs != resolved.field_policy_refs
            or node.source_ids != (spec.source_id,)
            or context.source_ids != (spec.source_id,)
            or node.entity_refs != resolved.resolved_policies.entity_ids
            or context.entity_refs != resolved.resolved_policies.entity_ids
            or (report_window is None and context.period_start != parameters["period_start"])
            or (
                report_window is None
                and context.period_end != parameters["period_end_exclusive"] - timedelta(days=1)
            )
        ):
            raise ValueError("execution scope mismatch")
        context.assert_node_authorized(node, at=now)
        closure = self._runtime_closure_provider.resolve(
            query_id=spec.query_id,
            scope_grant=resolved.scope_grant,
            request_id=resolved.scope_grant.request_id,
            now=now,
        )
        if (
            closure.provider_data_version != resolved.provider_data_version
            or resolved.provider_data_version is not None
            and self._sales_provider is None
        ):
            raise GovernedAnalyticsToolError("SALES_PROVIDER_DATA_VERSION_UNAVAILABLE")
        if (
            closure.source_id != spec.source_id
            or closure.data_profile != resolved.data_profile
            or closure.source_binding != resolved.source_binding
            or closure.data_quality_gate != resolved.data_quality_gate
            or closure.schema_fingerprint != resolved.data_profile.schema_fingerprint
        ):
            raise ValueError("live LF artifact closure mismatch")
        return resolved

    def _compile(self, resolved: GovernedAnalyticsExecutionInputV2):
        catalog = (
            self._catalog if self._catalog is not None else self._request_catalog_factory(resolved)
        )
        if catalog is None:
            raise ValueError("LF request catalog is unavailable")
        catalog_ids = tuple(item.id for item in catalog.analytics_all())
        if self._catalog is None and catalog_ids != (resolved.query_spec.query_id,):
            raise ValueError("LF request catalog must contain only the selected approved query")
        spec = resolved.query_spec
        item = catalog.resolve_analytics(spec.query_id)
        if (
            item.id != spec.query_id
            or item.query_version != spec.query_version
            or item.capability_id != spec.capability_id
            or item.authorized_source_id != spec.source_id
            or item.metric_ids != spec.metric_ids
            or item.dimension_ids != spec.dimension_ids
            or item.time_role_id != spec.time_role_ref.time_role_id
            or item.status_policy_refs
            != tuple(
                f"{ref.status_policy_id}.{ref.definition_version}"
                for ref in spec.filter_policy_refs
            )
            or item.fact_grain != spec.expected_fact_grain
            or item.dedupe_key_refs != tuple(ref.logical_field_id for ref in spec.dedupe_key_refs)
            or item.source_binding_ref != resolved.source_binding.to_ref()
            or item.data_profile_ref != resolved.data_profile.to_ref()
            or item.scope_grant_ref != resolved.scope_grant.to_execution_ref()
            or item.row_policy_refs != tuple(ref.artifact_id for ref in resolved.row_policy_refs)
            or item.field_policy_refs
            != tuple(ref.artifact_id for ref in resolved.field_policy_refs)
            or item.budget != spec.budget
            or item.sql_template_hash != spec.query_template_hash
            or item.result_fields != ("period_month", "metric_value")
        ):
            raise ValueError("catalog closure mismatch")
        query = compile_analytics_query(catalog, spec.query_id, _parameters(resolved))
        require_catalog_compiled_query(query, catalog)
        aliases = catalog.execution_result_aliases(spec.query_id)
        mismatches = tuple(
            name
            for name, matches in (
                ("columns", tuple(query.columns) == aliases),
                (
                    "aliases",
                    aliases == tuple(alias for _, alias in LF_ACCEPTANCE_EXECUTION_RESULT_MAP),
                ),
                ("db_slot", query.db_slot == catalog.execution_db_slot(spec.query_id)),
                ("timeout_ms", query.timeout_ms == spec.budget.timeout_ms),
                ("result_limit", query.result_limit == spec.budget.row_limit),
                ("byte_budget", query.byte_budget == spec.budget.byte_budget),
            )
            if not matches
        )
        if mismatches:
            raise ValueError("compiled query closure mismatch: " + ",".join(mismatches))
        return query, item

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_CLOCK_INVALID")
        return value


def _validate_monthly_metric_rows(
    rows: object,
    *,
    max_rows: int,
) -> tuple[tuple[date, Decimal | None], ...]:
    if not isinstance(rows, list) or not rows or len(rows) > max_rows:
        raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
    validated: list[tuple[date, Decimal | None]] = []
    for raw in rows:
        if not isinstance(raw, (list, tuple)) or len(raw) != 2:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        month_raw, value_raw = raw
        if not isinstance(month_raw, str) or _ORACLE_MONTH_RE.fullmatch(month_raw) is None:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        year_text, month_text = month_raw.split("-", maxsplit=1)
        month = date(int(year_text), int(month_text), 1)
        value: Decimal | None
        if value_raw is None:
            value = None
        elif isinstance(value_raw, bool) or isinstance(value_raw, float):
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        elif isinstance(value_raw, Decimal):
            value = value_raw
        elif isinstance(value_raw, int):
            value = Decimal(value_raw)
        elif isinstance(value_raw, str) and _ORACLE_DECIMAL_RE.fullmatch(value_raw):
            value = Decimal(value_raw)
        else:
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        if value is not None and not value.is_finite():
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        validated.append((month, value))
    months = tuple(month for month, _ in validated)
    if months != tuple(sorted(set(months))):
        raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
    return tuple(validated)


def _map_rows_to_payload(
    resolved: GovernedAnalyticsExecutionInputV2,
    *,
    rows: Sequence[tuple[date, Decimal | None]],
    data_view_id: str,
    source_provenance_hash: str,
) -> AnalyticsDataViewPayloadV1:
    spec = resolved.query_spec
    if len(resolved.semantic_closure.metric_definitions) != 1 or len(spec.metric_refs) != 1:
        raise ValueError("LF tool requires one metric definition")
    metric = resolved.semantic_closure.metric_definitions[0]
    if metric.metric_id != spec.metric_ids[0] or len(spec.dimension_refs) != 1:
        raise ValueError("LF tool requires one catalog metric and month dimension")
    dimension = resolved.semantic_closure.dimension_definitions[0]
    data_as_of_date = resolved.data_profile.data_as_of.astimezone(UTC).date()
    report_window = resolved.report_window
    if report_window is not None:
        if len(rows) != 1 or rows[0][0] != report_window.start_at.date().replace(day=1):
            raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
    observations = []
    for month, value in rows:
        period_start = report_window.start_at.date() if report_window is not None else month
        period_end = (
            (report_window.end_at_exclusive - timedelta(microseconds=1)).date()
            if report_window is not None
            else date(month.year, month.month, monthrange(month.year, month.month)[1])
        )
        limitations = list(metric.limitation_codes)
        if metric.unit_semantics_status == "UNCONFIRMED" and (
            SOURCE_CURRENCY_UNCONFIRMED_LIMITATION not in limitations
        ):
            limitations.append(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION)
        if period_end > data_as_of_date:
            limitations.append("PARTIAL_PERIOD_DATA_AS_OF")
        observations.append(
            AnalyticsObservationV1(
                observation_id=(
                    f"{data_view_id}:{report_window.window_role}:"
                    f"{report_window.point_index}:{metric.metric_id}"
                    if report_window is not None
                    else f"{data_view_id}:{month:%Y-%m}:{metric.metric_id}"
                ),
                observation_kind="source_fact",
                metric_id=metric.metric_id,
                metric_definition_version=metric.definition_version,
                value_decimal=value,
                null_state="present" if value is not None else "missing",
                unit_code=metric.unit_code,
                unit_semantics_status={
                    "CONFIRMED": "confirmed",
                    "UNCONFIRMED": "unconfirmed",
                    "NOT_APPLICABLE": "not_applicable",
                }[metric.unit_semantics_status],
                fact_grain=metric.fact_grain,
                dedupe_key_refs=metric.dedupe_key_refs,
                source_logical_field_ref=metric.logical_source_field,
                dimension_coordinates=(
                    AnalyticsDimensionCoordinateV1(
                        dimension_id=dimension.dimension_id,
                        dimension_definition_version=dimension.definition_version,
                        coordinate_value=f"{month:%Y-%m}",
                    ),
                ),
                time_role_id=metric.time_role_id,
                time_role_definition_version=metric.time_role_version,
                period_start=period_start,
                period_end=period_end,
                timezone=resolved.timezone,
                report_window=report_window,
                filter_policy_refs=metric.status_policy_refs,
                source_query_ref=spec.to_ref(),
                source_provenance_refs=(source_provenance_hash,),
                limitation_codes=tuple(dict.fromkeys(limitations)),
            )
        )
    return AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(spec,),
        semantic_closures=(resolved.semantic_closure,),
        data_view_id=data_view_id,
        observations=tuple(observations),
        row_count=len(rows),
    )


def _parameters(
    resolved: GovernedAnalyticsExecutionInputV2,
) -> dict[str, date | datetime]:
    return {item.parameter_name: item.value for item in resolved.parameter_bindings.parameters}


def _require_report_node_binding(
    node: ExecutionNode,
    resolved: GovernedAnalyticsExecutionInputV2,
) -> None:
    window = resolved.report_window
    if window is None:
        raise ValueError("report node binding requires a report window")
    expected = {
        "execution_input_id": resolved.execution_input_id,
        "execution_input_hash": resolved.content_hash,
        "report_request_plan_id": window.report_request_plan_ref.artifact_id,
        "report_request_plan_hash": window.report_request_plan_ref.artifact_hash,
        "report_window_role": window.window_role,
        "report_period_type": window.period_type,
        "report_point_index": str(window.point_index),
        "report_point_count": str(window.point_count),
        "period_start_at": window.start_at.isoformat(),
        "period_end_at_exclusive": window.end_at_exclusive.isoformat(),
    }
    if node.inputs != expected:
        raise ValueError("execution node does not exactly bind its report input window")


def _require_precise_time_support(
    executor: SqlExecutor,
    resolved: GovernedAnalyticsExecutionInputV2,
    *,
    db_slot: str,
) -> None:
    if resolved.report_window is not None and not has_precise_datetime_support(executor, db_slot):
        raise GovernedAnalyticsToolError("GOVERNED_ANALYTICS_PRECISE_TIME_UNAVAILABLE")


def _limitation_codes(
    resolved: GovernedAnalyticsExecutionInputV2,
    catalog_codes: Sequence[str],
) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                _POLICY_FILTER_COUNTS_UNAVAILABLE,
                *catalog_codes,
                *resolved.scope_grant.limitation_codes,
                *(
                    code
                    for definition in resolved.semantic_closure.metric_definitions
                    for code in definition.limitation_codes
                ),
            }
        )
    )


def _tool_call_id(
    *,
    idempotency_key: str,
    node_id: str,
    execution_round: int,
    superstep: int,
) -> str:
    return "tool-call:" + canonical_sha256(
        {
            "idempotency_key": idempotency_key,
            "node_id": node_id,
            "attempt": 1,
            "execution_round": execution_round,
            "superstep": superstep,
        }
    )


__all__ = ["GovernedAnalyticsToolError", "GovernedAnalyticsToolV2"]
