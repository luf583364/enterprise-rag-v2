"""Native V2 Execution tool for the governed P0 monthly sales query."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
import re
from time import monotonic_ns
from typing import ClassVar
import anyio

from app.application.agent_tools import ToolExecutionContext
from app.application.governed_monthly_sales_execution import (
    GovernedMonthlySalesAggregateRowV1,
    GovernedMonthlySalesExecutionInputV1,
    map_monthly_sales_rows_to_data_view,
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
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.db.catalog import QueryCatalog
from app.domain.db.executor import SqlExecutor
from app.domain.db.sql_builder import compile_analytics_query, require_catalog_compiled_query
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

_CAPABILITY_ID = "descriptive_analytics"
_ADAPTER_ID = "governed-monthly-sales"
_POLICY_FILTER_COUNTS_UNAVAILABLE = "POLICY_FILTER_COUNTS_UNAVAILABLE"
_ORACLE_MONTH_RE = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])", flags=re.ASCII)
_ORACLE_DECIMAL_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?", flags=re.ASCII)
_COUNT_FIELDS = frozenset({"sales_order_count", "locked_sales_order_count"})
_MONEY_FIELDS = frozenset(
    {
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    }
)


class GovernedMonthlySalesToolError(RuntimeError):
    """Safe tool-boundary failure that never includes backend details."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GovernedMonthlySalesToolV2:
    """Execute exactly one catalog-owned query and seal its V2 result."""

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
        catalog: QueryCatalog,
        executor: SqlExecutor,
        clock: Callable[[], datetime] | None = None,
        monotonic_clock_ns: Callable[[], int] = monotonic_ns,
    ) -> None:
        self._catalog = catalog
        self._executor = executor
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic_clock_ns = monotonic_clock_ns

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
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
            if not idempotency_key.strip() or execution_round < 1 or superstep < 0:
                raise ValueError("invalid execution identity")
            resolved = self._preflight(
                node=node,
                context=context,
                typed_input=typed_input,
                runtime_lineage_ref=runtime_lineage_ref,
            )
            query, catalog_item = self._compile(resolved)
        except GovernedMonthlySalesToolError:
            raise
        except Exception:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_INPUT_REJECTED") from None

        if cancellation.is_cancelled:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_CANCELLED")

        try:
            raw_rows = await anyio.to_thread.run_sync(
                partial(
                    self._executor.execute,
                    query,
                    cancellation_token=cancellation,
                ),
                abandon_on_cancel=True,
            )
        except Exception:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_EXECUTION_FAILED") from None

        try:
            rows = _validate_result_rows(
                raw_rows,
                catalog_item.result_fields,
                max_rows=query.result_limit,
            )
            retrieved_at = self._aware_now()
            provenance = SourceProvenance(
                source_kind="analytics_snapshot",
                source_id=resolved.resolved_policies.source_ids[0],
                source_version=resolved.data_profile.profile_version,
                release_id=runtime_lineage_ref.release_id,
                snapshot_id=resolved.data_profile.profile_id,
                connector_id=_ADAPTER_ID,
                connector_version="v1",
                data_profile_id=resolved.data_profile.profile_id,
                data_profile_version=resolved.data_profile.profile_version,
                retrieved_at=retrieved_at,
            )
            payload = map_monthly_sales_rows_to_data_view(
                execution_input=resolved,
                rows=rows,
                data_view_id=(f"monthly-sales:{node.node_id}:{execution_round}:{superstep}"),
                source_provenance_hash=provenance.provenance_hash,
            )
            completed_at = self._aware_now()
            return ToolResultEnvelopeV2(
                tool_call_id=_tool_call_id(
                    idempotency_key=idempotency_key,
                    node_id=node.node_id,
                    execution_round=execution_round,
                    superstep=superstep,
                ),
                idempotency_key=f"{idempotency_key}:{node.node_id}:attempt-1",
                request_ref=context.control.binding.request_ref,
                plan_ref=context.control.plan_ref,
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
                            requirement_id,
                            "unspecified",
                        ),
                        subject_refs=tuple(node.entity_refs or context.entity_refs),
                    )
                    for requirement_id in node.requirement_ids
                ),
                policy_proof=_policy_proof(resolved, context),
                provenance=(provenance,),
                entity_refs=context.entity_refs,
                temporal_scope=TemporalScope(
                    period_start=_parameter_value(resolved, "period_start"),
                    period_end=_parameter_value(resolved, "period_end_exclusive")
                    - timedelta(days=1),
                    timezone=resolved.timezone,
                ),
                freshness=Freshness(
                    status="known",
                    data_as_of=resolved.data_profile.data_as_of,
                ),
                payload_descriptor=describe_inline_payload_v2(payload),
                payload=payload,
                limitation_codes=_limitation_codes(resolved, catalog_item.limitation_codes),
                execution_metrics=ExecutionMetrics(
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=max(0, (self._monotonic_clock_ns() - started_ns) // 1_000_000),
                    cancellation_observed=cancellation.is_cancelled,
                ),
            )
        except GovernedMonthlySalesToolError:
            raise
        except Exception:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_RESULT_REJECTED") from None

    def _preflight(
        self,
        *,
        node: ExecutionNode,
        context: ToolExecutionContext,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> GovernedMonthlySalesExecutionInputV1:
        if type(typed_input) is not GovernedMonthlySalesExecutionInputV1:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_INPUT_REJECTED")
        resolved = GovernedMonthlySalesExecutionInputV1.model_validate(
            typed_input.model_dump(mode="python", round_trip=True)
        )
        runtime = RuntimeLineageRefV1.model_validate(
            runtime_lineage_ref.model_dump(mode="python", round_trip=True)
        )
        if runtime != resolved.runtime_lineage:
            raise ValueError("runtime lineage mismatch")
        binding = context.control.binding
        grant = resolved.scope_grant
        if (
            node.tool_name != self.tool_name
            or (node.capability_id or node.tool_name) != self.capability_ref.capability_id
            or binding.scope_grant_ref != grant.to_execution_ref()
            or binding.request_ref.request_id != grant.request_id
            or binding.request_ref.trace_id != grant.trace_id
            or binding.authorized_source_ids != resolved.resolved_policies.source_ids
            or binding.authorized_entity_ids != resolved.resolved_policies.entity_ids
            or binding.row_policy_refs != (resolved.row_policy.policy_id,)
            or binding.field_policy_refs != (resolved.field_policy.policy_id,)
            or node.source_ids != resolved.resolved_policies.source_ids
            or context.source_ids != resolved.resolved_policies.source_ids
            or node.entity_refs != resolved.resolved_policies.entity_ids
            or context.entity_refs != resolved.resolved_policies.entity_ids
            or (
                context.period_start is not None
                and context.period_start != _parameter_value(resolved, "period_start")
            )
            or (
                context.period_end is not None
                and context.period_end
                != _parameter_value(resolved, "period_end_exclusive") - timedelta(days=1)
            )
        ):
            raise ValueError("execution scope mismatch")
        legacy_runtime = binding.runtime_ref
        if (
            legacy_runtime.release_id != runtime.release_id
            or legacy_runtime.runtime_data_profile_id != resolved.data_profile.profile_id
            or legacy_runtime.runtime_data_profile_version != resolved.data_profile.profile_version
            or legacy_runtime.capability_registry_version != runtime.capability_registry_version
            or legacy_runtime.source_binding_version != resolved.source_binding.binding_version
            or legacy_runtime.policy_snapshot_version != runtime.policy_snapshot_version
        ):
            raise ValueError("execution runtime mismatch")
        context.assert_node_authorized(node)
        return resolved

    def _compile(self, resolved: GovernedMonthlySalesExecutionInputV1):
        spec = resolved.query_spec
        item = self._catalog.resolve_analytics(spec.query_id)
        status_definitions = {
            value.status_policy_id: value
            for value in resolved.semantic_closure.status_policy_definitions
        }
        default_statuses = status_definitions["sales_order_metric_validity"].included_statuses
        locked_statuses = status_definitions["locked_sales_order_only"].included_statuses
        if (
            item.id != spec.query_id
            or item.query_version != spec.query_version
            or item.capability_id != spec.capability_id
            or item.authorized_source_id != resolved.resolved_policies.source_ids[0]
            or item.metric_ids != tuple(ref.metric_id for ref in spec.metric_refs)
            or item.dimension_ids != tuple(ref.dimension_id for ref in spec.dimension_refs)
            or item.time_role_id != spec.time_role_ref.time_role_id
            or item.status_policy_refs
            != tuple(
                f"{ref.status_policy_id}.{ref.definition_version}"
                for ref in spec.filter_policy_refs
            )
            or item.included_statuses != default_statuses
            or item.separately_reported_statuses != locked_statuses
            or item.separate_status_result_fields
            != tuple(value for value in item.metric_ids if value.startswith("locked_"))
            or item.fact_grain != spec.expected_fact_grain
            or item.dedupe_key_refs != tuple(ref.logical_field_id for ref in spec.dedupe_key_refs)
            or item.source_binding_ref != resolved.source_binding.to_ref()
            or item.data_profile_ref != resolved.data_profile.to_ref()
            or item.scope_grant_ref != resolved.scope_grant.to_execution_ref()
            or item.row_policy_refs != tuple(ref.artifact_id for ref in spec.row_policy_refs)
            or item.field_policy_refs != tuple(ref.artifact_id for ref in spec.field_policy_refs)
            or item.budget != spec.budget
            or item.result_fields != tuple(GovernedMonthlySalesAggregateRowV1.model_fields)
        ):
            raise ValueError("catalog closure mismatch")
        parameters = {
            value.parameter_name: value.value for value in resolved.parameter_bindings.parameters
        }
        query = compile_analytics_query(self._catalog, spec.query_id, parameters)
        require_catalog_compiled_query(query, self._catalog)
        execution_aliases = self._catalog.execution_result_aliases(spec.query_id)
        if (
            query.query_id != spec.query_id
            or query.db_slot != self._catalog.execution_db_slot(spec.query_id)
            or tuple(query.columns) != execution_aliases
            or tuple(query.allowed_fields) != execution_aliases
            or query.timeout_ms != spec.budget.timeout_ms
            or query.result_limit != spec.budget.row_limit
            or query.byte_budget != spec.budget.byte_budget
        ):
            raise ValueError("compiled query closure mismatch")
        return query, item

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_CLOCK_INVALID")
        return value


def _validate_result_rows(
    rows: object,
    columns: tuple[str, ...],
    *,
    max_rows: int,
) -> tuple[GovernedMonthlySalesAggregateRowV1, ...]:
    if not isinstance(rows, list) or not rows or len(rows) > max_rows:
        raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
    validated: list[GovernedMonthlySalesAggregateRowV1] = []
    for raw in rows:
        if not isinstance(raw, (list, tuple)) or len(raw) != len(columns):
            raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
        logical_row = dict(zip(columns, raw, strict=True))
        logical_row["period_month"] = _normalize_period_month(logical_row.get("period_month"))
        for field_name in _COUNT_FIELDS | _MONEY_FIELDS:
            value = logical_row.get(field_name)
            if isinstance(value, int) and not isinstance(value, bool):
                logical_row[field_name] = Decimal(value)
        for field_name in _MONEY_FIELDS:
            value = logical_row.get(field_name)
            if isinstance(value, str):
                if _ORACLE_DECIMAL_RE.fullmatch(value) is None:
                    raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
                logical_row[field_name] = Decimal(value)
        validated.append(GovernedMonthlySalesAggregateRowV1.model_validate(logical_row))
    return tuple(validated)


def _normalize_period_month(value: object) -> object:
    if not isinstance(value, str):
        return value
    if _ORACLE_MONTH_RE.fullmatch(value) is None:
        raise GovernedMonthlySalesToolError("GOVERNED_ANALYTICS_RESULT_REJECTED")
    year_text, month_text = value.split("-", maxsplit=1)
    return date(int(year_text), int(month_text), 1)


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


def _parameter_value(
    resolved: GovernedMonthlySalesExecutionInputV1,
    name: str,
) -> date:
    return next(
        value.value
        for value in resolved.parameter_bindings.parameters
        if value.parameter_name == name
    )


def _policy_proof(
    resolved: GovernedMonthlySalesExecutionInputV1,
    context: ToolExecutionContext,
) -> PolicyProof:
    grant_ref = resolved.scope_grant.to_execution_ref()
    binding = context.control.binding
    return PolicyProof(
        grant_id=grant_ref.grant_id,
        grant_version=grant_ref.grant_version,
        grant_hash=grant_ref.grant_hash,
        authorized_capability_id=_CAPABILITY_ID,
        authorized_source_ids=binding.authorized_source_ids,
        authorized_entity_refs=binding.authorized_entity_ids,
        decision="filtered",
        row_policy_refs=binding.row_policy_refs,
        field_policy_refs=binding.field_policy_refs,
        output_classification="confidential",
        policy_snapshot_version=resolved.runtime_lineage.policy_snapshot_version,
    )


def _limitation_codes(
    resolved: GovernedMonthlySalesExecutionInputV1,
    catalog_codes: Sequence[str],
) -> tuple[str, ...]:
    semantic_codes = (
        code
        for definition in resolved.semantic_closure.metric_definitions
        for code in definition.limitation_codes
    )
    return tuple(
        sorted(
            {
                _POLICY_FILTER_COUNTS_UNAVAILABLE,
                *catalog_codes,
                *resolved.scope_grant.limitation_codes,
                *semantic_codes,
            }
        )
    )


__all__ = ["GovernedMonthlySalesToolError", "GovernedMonthlySalesToolV2"]
