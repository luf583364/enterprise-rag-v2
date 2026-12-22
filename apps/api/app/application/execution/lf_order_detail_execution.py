"""Read LF detail records under a request-bound Goal and current canonical rule access."""

from datetime import UTC, datetime, timedelta
from functools import partial

import anyio

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.multi_goal_execution_context import GoalToolBinding
from app.domain.agent_run.execution_result import BusinessRecord, BusinessRecordsPayload
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.agent_run.goal_recovery import GoalRecoveryPolicyV1
from app.domain.db.lf_order_detail import (
    SALES_DETAIL,
    SHIPMENT_DETAIL,
    GRADE_DETAIL,
    ORDER_BATCH_SIZE,
    DETAIL_ROW_POLICY,
    DETAIL_GOAL_RULES,
    DETAIL_SOURCES,
    customer_orders_query,
    order_grade_query,
    order_shipments_query,
    read_detail_page,
    detail_field_policy,
    resolve_detail_buyer,
    PRODUCT_TREND,
    product_trend_query,
)
from app.domain.db.slots import extract_order_identifiers
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE, order_grade_identifiers


class LfOrderDetailExecution:
    """Execution port. The consumer cannot submit its own replacement for predecessor rows."""

    def __init__(
        self,
        catalog,
        sql,
        access,
        closure,
        *,
        clock=lambda: datetime.now(UTC),
        relation_provider=None,
    ):
        self.catalog, self.sql, self.access, self.closure, self.clock = (
            catalog,
            sql,
            access,
            closure,
            clock,
        )
        self.relation_provider = relation_provider

    @property
    def result_relations(self):
        from app.domain.db.result_relations import APPROVED_RESULT_RELATIONS

        return self.relation_provider() if self.relation_provider else APPROVED_RESULT_RELATIONS

    def current_versions(self, context, handoff, node, stage):
        envelope = handoff.envelope
        if context.route != handoff.route or context.grant != handoff.grant:
            raise ExecutionScopeViolation("LF_DETAIL_HANDOFF_CHANGED")
        scope = context.scope_for(node.node_id)
        rule_id = node.capability_id
        source = DETAIL_SOURCES.get(rule_id)
        if (
            source is None
            or scope.goal_grant.authorized_source_ids != (source,)
            or scope.goal_grant.row_policy_refs != (DETAIL_ROW_POLICY,)
            or scope.goal_grant.field_policy_refs != (detail_field_policy(rule_id),)
            or DETAIL_GOAL_RULES.get(scope.goal_grant.goal_type) != rule_id
        ):
            raise ExecutionScopeViolation("LF_DETAIL_SOURCE_OUTSIDE_SCOPE")
        context.assert_node_authorized(node, at=self.clock())
        return self.current_rule_versions(envelope, rule_id, context.request_id, stage=stage)

    def current_rule_versions(self, envelope, rule_id, request_id, *, stage):
        source = DETAIL_SOURCES.get(rule_id)
        if source is None:
            raise ExecutionScopeViolation("LF_DETAIL_SOURCE_OUTSIDE_SCOPE")
        permission = self.access.require_detail(envelope, rule_id, stage=stage)
        pinned = self.closure.detail_source_versions(source, request_id)
        if permission.source_id != source or not permission.source_version:
            raise ExecutionScopeViolation("LF_DETAIL_SOURCE_OUTSIDE_SCOPE")
        return {
            **pinned,
            "definition": permission.definition_hash,
            "revision": str(permission.revision),
            "rule": rule_id,
        }

    def execute(self, context, handoff, node, dependencies, cancellation):
        rule_id = node.capability_id
        scope = context.scope_for(node.node_id)
        nodes = {n.node_id: n for n in context.compilation.plan.nodes}

        def check(stage):
            if cancellation.is_cancelled:
                raise ValueError("EXECUTION_CANCELLED")
            targets = [nodes[p] for p in node.depends_on] + [node]
            return {
                n.capability_id: self.current_versions(context, handoff, n, stage) for n in targets
            }

        before = check("detail_before_sql")
        goal = next(g for g in context.route.goals if g.goal_id == scope.goal_id)
        (local,) = (
            r
            for r in handoff.resolved.goal_resolutions
            if handoff.goal_ids[r.candidate_id] == goal.goal_id
        )
        candidate = next(
            g
            for g in handoff.resolved.candidate.goal_candidates
            if g.candidate_id == local.candidate_id
        )
        span = candidate.requirement_span
        text = handoff.envelope.query_input.raw_query[span.start : span.end]
        if text != handoff.packet.effective_query[span.start : span.end]:
            raise ExecutionScopeViolation("LF_DETAIL_REQUIREMENT_CHANGED")
        from app.domain.agent_run.resolver import _slot_ref

        if rule_id == SALES_DETAIL:
            if node.depends_on or dependencies:
                raise ExecutionScopeViolation("LF_DETAIL_UNEXPECTED_DEPENDENCY")
            buyer = resolve_detail_buyer(candidate, text, local.entity_refs)
            if (
                local.missing_requirements
                or local.conflicts
                or local.time_scope is None
                or not buyer
                or _slot_ref("detail_buyer", buyer) not in goal.resolved_slot_refs
                or any(
                    e.entity_id not in scope.goal_grant.authorized_entity_ids
                    for e in local.entity_refs
                )
            ):
                raise ExecutionScopeViolation("LF_DETAIL_BUYER_OR_DATE_UNRESOLVED")
            query = customer_orders_query(
                self.catalog,
                buyer,
                local.time_scope.start,
                local.time_scope.end + timedelta(days=1),
            )
            keys = ()
        elif rule_id == GRADE_DETAIL:
            if node.depends_on or dependencies:
                raise ExecutionScopeViolation("LF_DETAIL_UNEXPECTED_DEPENDENCY")
            packet = handoff.packet
            history = (
                packet.recent_window
                if (
                    packet.query_plan.rule_hit == ORDER_GRADE_REFERENCE
                    and text == packet.envelope.raw_query
                )
                else ()
            )
            keys = order_grade_identifiers(text, history)
            if (
                len(keys) != 1
                or local.missing_requirements
                or local.conflicts
                or _slot_ref("business_identifier", keys[0]) not in goal.resolved_slot_refs
            ):
                raise ExecutionScopeViolation("LF_DETAIL_ORDER_IDENTIFIER_UNRESOLVED")
            query = order_grade_query(self.catalog, keys[0])
        elif rule_id == PRODUCT_TREND:
            from app.application.execution.product_result_binding import bound_order_grade
            from app.domain.query_routing.aggregation_grain import requested_time_grains

            if requested_time_grains(text) - {"month"}:
                return GoalToolResponseV1(
                    status="failed", error_code="CAPABILITY_GRAIN_UNAVAILABLE"
                )
            if local.missing_requirements or local.conflicts or local.time_scope is None:
                raise ExecutionScopeViolation("PRODUCT_TREND_PERIOD_UNRESOLVED")
            try:
                if node.depends_on:
                    grade = bound_order_grade(context, handoff, node, dependencies, self)
                else:
                    from app.domain.db.slots import extract_brand_identifiers

                    products = extract_brand_identifiers(text)
                    if (
                        dependencies
                        or len(products) != 1
                        or _slot_ref("business_identifier", products[0])
                        not in goal.resolved_slot_refs
                    ):
                        raise ExecutionScopeViolation("PRODUCT_SELECTOR_UNRESOLVED")
                    grade = products[0]
            except ExecutionScopeViolation:
                raise
            except ValueError as exc:
                return GoalToolResponseV1(status="failed", error_code=str(exc))
            query = product_trend_query(
                self.catalog,
                grade,
                local.time_scope.start,
                local.time_scope.end + timedelta(days=1),
                data_as_of=getattr(
                    self.access.require_detail(handoff.envelope, rule_id, stage="trend_coverage"),
                    "data_as_of",
                    None,
                ),
            )
            keys = (grade,)
        else:
            if node.depends_on:
                from app.application.execution.result_relation_binding import bind_result_relation

                _, selection = bind_result_relation(
                    context,
                    handoff,
                    node,
                    dependencies,
                    relations=self.result_relations,
                    current_versions=self.current_versions,
                    now=self.clock(),
                )
                keys = tuple(key[0] for key in selection)
            else:
                if dependencies:
                    raise ExecutionScopeViolation("LF_DETAIL_UNEXPECTED_DEPENDENCY")
                keys = extract_order_identifiers(text)
            if not keys or len(keys) > ORDER_BATCH_SIZE:
                return GoalToolResponseV1(status="failed", error_code="LF_DETAIL_ORDER_SET_LIMIT")
            query = order_shipments_query(self.catalog, keys)

        rows = self.sql.execute(query, cancellation_token=cancellation)
        try:
            page = read_detail_page(rows, width=len(query.columns))
        except ValueError as exc:
            if str(exc) != "LF_DETAIL_QUALITY_UNVERIFIED":
                raise
            return GoalToolResponseV1(status="failed", error_code=str(exc))
        if check("detail_after_sql") != before:
            raise ExecutionScopeViolation("LF_DETAIL_AUTHORITY_OR_SOURCE_CHANGED")
        versions = before[rule_id]
        if page.next_key is not None:
            # shortcut: fail above one page until paging can preserve one Oracle read snapshot.
            return GoalToolResponseV1(
                status="failed", error_code="LF_DETAIL_RESULT_LIMIT", source_versions=versions
            )
        if not page.rows:
            return GoalToolResponseV1(status="empty", source_versions=versions)
        columns = tuple(query.columns[:-1])
        records = []
        for row in page.rows:
            if (
                rule_id == SHIPMENT_DETAIL
                and row[1] not in keys
                or rule_id == GRADE_DETAIL
                and row[0] not in keys
                or rule_id == PRODUCT_TREND
                and row[1] not in keys
            ):
                raise ExecutionScopeViolation("LF_DETAIL_RESULT_OUTSIDE_SELECTION")
            records.append(
                BusinessRecord(
                    record_id="lf-" + canonical_sha256([rule_id, row[0]])[:32],
                    values=dict(zip(columns, row, strict=True)),
                )
            )
        return GoalToolResponseV1(
            status="ok",
            source_versions=versions,
            typed_payload=BusinessRecordsPayload(columns=columns, records=tuple(records)),
        )


class LfDetailGoalTool:
    output_type = "business_records.v1"

    recovery_policy = GoalRecoveryPolicyV1(retryable_error_codes=("TOOL_TIMEOUT",))

    def __init__(self, rule_id, reader, bound=None, relation_provider=None):
        from app.domain.db.result_relations import APPROVED_RESULT_RELATIONS

        self._relation_provider = relation_provider or (lambda: APPROVED_RESULT_RELATIONS)
        self.capability_id = self.tool_name = rule_id
        self.supports_goal_dependencies = rule_id in {SHIPMENT_DETAIL, PRODUCT_TREND}
        self.dependency_input_types = (self.output_type,) if self.supports_goal_dependencies else ()
        self._reader, self._bound = reader, bound

    @property
    def result_relations(self):
        return tuple(
            r for r in self._relation_provider() if r.target_capability == self.capability_id
        )

    async def bind_request(self, context, handoff):
        nodes = {
            n.node_id: n
            for n in context.compilation.plan.nodes
            if n.capability_id == self.capability_id
        }
        versions = {}
        for node in nodes.values():
            versions[context.scope_for(node.node_id).goal_id] = await anyio.to_thread.run_sync(
                self._reader().current_versions, context, handoff, node, "detail_bind"
            )
        return GoalToolBinding(
            type(self)(
                self.capability_id, self._reader, (context, handoff, nodes), self._relation_provider
            ),
            versions,
        )

    async def execute_goal(self, invocation, dependencies, cancellation):
        if self._bound is None:
            raise ExecutionScopeViolation("LF_DETAIL_REQUEST_NOT_BOUND")
        context, handoff, nodes = self._bound
        node = nodes.get(invocation.node_id)
        if node is None or context.for_node(node, at=self._reader().clock()) != invocation:
            raise ExecutionScopeViolation("LF_DETAIL_REQUEST_NOT_BOUND")
        return await anyio.to_thread.run_sync(
            partial(self._reader().execute, context, handoff, node, dependencies, cancellation)
        )
