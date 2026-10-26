"""Current catalog admission for the original DbService's per-Goal typed results."""

from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_business_evidence


from datetime import datetime

from app.application.goal_database_query_access import GoalDatabaseQueryAccessFactory
from app.application.multi_goal_execution_context import GoalToolExecutionContext
from app.application.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.execution_result import BusinessRecordsPayload, OrderRangeRecordsPayloadV1
from app.domain.db.order_range_query import ORDER_RANGE_CAPABILITY, ORDER_RANGE_LIMITATIONS
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.db.catalog import QueryCatalog
from app.domain.db.models import DbResultDTO
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query
from app.domain.evidence.citation_mapper import canonical_citations_from_business_records
from app.domain.evidence.goal_business_records import (
    GoalBusinessEvidenceBatchV1,
    GoalBusinessEvidenceEntryV1,
    GoalBusinessEvidenceEntryV2,
    GoalBusinessEvidenceBatchV2,
)
from app.domain.query_routing.hashing import canonical_sha256


@observe_result("evidence.goal_business", goal_business_evidence)
def build_goal_business_evidence(
    handoff: MultiGoalRouteHandoffV1,
    compilation: GoalExecutionPlanCompilationV1,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
    access_factory: GoalDatabaseQueryAccessFactory,
    *,
    assessed_at: datetime,
) -> GoalBusinessEvidenceBatchV1:
    """Admit only successful scheduled orders; every denial terminates the request."""
    compilation = GoalExecutionPlanCompilationV1.model_validate(compilation.model_dump(mode="json"))
    if type(batch) not in {GoalExecutionBatchV1, GoalExecutionBatchV2}:
        raise ValueError("GOAL_BUSINESS_BATCH_VERSION_UNSUPPORTED")
    batch = type(batch).model_validate(batch.model_dump(mode="json"))
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    grant = context.grant
    if (
        batch.disposition == "denied"
        or any(result.status == "denied" for result in batch.results)
        or (
            batch.request_id,
            batch.trace_id,
            batch.actor_id,
            batch.release_id,
            batch.parent_grant_hash,
            batch.compilation_hash,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            grant.grant_hash,
            compilation.content_hash,
        )
        or assessed_at.tzinfo is None
        or assessed_at.utcoffset() is None
        or not grant.issued_at
        <= assessed_at
        < min(
            filter(
                None,
                (
                    grant.expires_at,
                    grant.authorization_revalidate_at,
                ),
            )
        )
        or any(
            not grant.issued_at <= result.started_at <= result.completed_at <= assessed_at
            for result in batch.results
        )
        or {result.node_id for result in batch.results}
        != {node.node_id for node in compilation.plan.nodes}
    ):
        raise ValueError("GOAL_BUSINESS_EVIDENCE_LINEAGE_MISMATCH")
    nodes = {node.node_id: node for node in compilation.plan.nodes}
    reused = (
        {ref.goal_id for ref in batch.continuation_refs}
        if type(batch) is GoalExecutionBatchV2
        else set()
    )
    goals = {goal.goal_id: goal for goal in handoff.route.goals}
    entries = []
    for result in batch.results:
        node = nodes[result.node_id]
        if node.tool_name not in {
            "business_lookup",
            ORDER_RANGE_CAPABILITY,
        } or result.status not in {"ok", "empty"}:
            continue
        scope = context.scope_for(node.node_id)
        if scope.goal_id in reused:
            raise ValueError("GOAL_BUSINESS_STALE_RESULT_REFUSED")
        goal = goals[scope.goal_id]
        if (
            result.goal_id,
            result.requirement_id,
            result.tool_name,
            result.capability_id,
            result.node_scope_hash,
        ) != (
            scope.goal_id,
            scope.requirement_id,
            node.tool_name,
            scope.capability_id,
            scope.content_hash,
        ):
            raise ValueError("GOAL_BUSINESS_EVIDENCE_NODE_MISMATCH")
        access = access_factory.bind(context=context, handoff=handoff, node=node)
        if result.source_versions != access.source_versions:
            raise ValueError("GOAL_BUSINESS_CATALOG_CHANGED")
        payload = result.typed_payload
        evidence_ids, citations = (), ()
        if node.tool_name == ORDER_RANGE_CAPABILITY:
            if type(payload) is not OrderRangeRecordsPayloadV1:
                raise ValueError("ORDER_RANGE_PAYLOAD_MISSING")
            payload = OrderRangeRecordsPayloadV1.model_validate(payload.model_dump(mode="json"))
            item = access_factory.access_factory.catalog.resolve(access.query_id)
            if (
                payload.query != access.range_query
                or payload.catalog_hash != access.catalog_hash
                or payload.query_id != access.query_id
                or item.row_filters
                or item.role_fields
                or result.limitation_codes != ORDER_RANGE_LIMITATIONS
            ):
                raise ValueError("ORDER_RANGE_EVIDENCE_BINDING_INVALID")
            for row in payload.records:
                if any(row.values.get(key) not in {None, "***"} for key in item.sensitive_fields):
                    raise ValueError("ORDER_RANGE_FIELD_POLICY_MISMATCH")
        elif result.status == "ok":
            if not isinstance(payload, BusinessRecordsPayload) or not payload.records:
                raise ValueError("GOAL_BUSINESS_RECORDS_MISSING")
            item = access_factory.access_factory.catalog.resolve(access.query_id)
            query = build_query(extract_slots(access.query), QueryCatalog((item,)), role=grant.role)
            if query is None:
                raise ValueError("GOAL_BUSINESS_CATALOG_CHANGED")
            # Reconstruct only the catalog-owned base fields, then run the same
            # policy once. Its enum labels, masking and role projection must
            # reproduce the already-governed payload exactly.
            base_columns = tuple(column for column in query.columns if column in payload.columns)
            allowed = set(query.allowed_fields or query.columns)
            if base_columns != tuple(column for column in query.columns if column in allowed):
                raise ValueError("GOAL_BUSINESS_FIELD_POLICY_MISMATCH")
            protected = apply_result_policy(
                DbResultDTO(
                    columns=list(base_columns),
                    rows=[
                        [row.values[column] for column in base_columns] for row in payload.records
                    ],
                    missing_fields=list(payload.missing_fields),
                ),
                query,
            )
            if (
                tuple(protected.columns) != payload.columns
                or tuple(tuple(row) for row in protected.rows)
                != tuple(
                    tuple(row.values[column] for column in payload.columns)
                    for row in payload.records
                )
                or "result_truncated" in protected.warnings
            ):
                raise ValueError("GOAL_BUSINESS_RESULT_POLICY_MISMATCH")
        if payload is not None:
            evidence_ids = tuple(
                "order-evidence:"
                + canonical_sha256(
                    {
                        "goal": goal.goal_id,
                        "result": result.content_hash,
                        "record": row.model_dump(mode="json"),
                    }
                )[:32]
                for row in payload.records
            )
            citations = tuple(
                canonical_citations_from_business_records(
                    payload,
                    citation_namespace="goal:" + canonical_sha256(goal.goal_id)[:16],
                )
            )
        access.revalidate()
        entries.append(
            (
                GoalBusinessEvidenceEntryV2
                if type(payload) is OrderRangeRecordsPayloadV1
                else GoalBusinessEvidenceEntryV1
            )(
                ordinal=goal.ordinal,
                goal_id=goal.goal_id,
                requirement_id=goal.requirement_id,
                node_id=node.node_id,
                result_hash=result.content_hash,
                node_scope_hash=scope.content_hash,
                query_id=access.query_id,
                db_slot=access.db_slot,
                catalog_hash=access.catalog_hash,
                outcome="ready" if payload is not None else "empty",
                payload=payload,
                evidence_ids=evidence_ids,
                citations=citations,
                limitation_codes=result.limitation_codes,
            )
        )
    if not entries:
        raise ValueError("GOAL_BUSINESS_NO_ADMISSIBLE_RESULTS")
    range_batch = any(type(entry) is GoalBusinessEvidenceEntryV2 for entry in entries)
    if range_batch:
        entries = [
            GoalBusinessEvidenceEntryV2.model_validate(entry.model_dump(mode="json"))
            for entry in entries
        ]
    return (GoalBusinessEvidenceBatchV2 if range_batch else GoalBusinessEvidenceBatchV1).build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=canonical_sha256(handoff.route),
        grant_hash=grant.grant_hash,
        batch_hash=batch.content_hash,
        entries=tuple(sorted(entries, key=lambda entry: entry.ordinal)),
        assessed_at=assessed_at,
    )
