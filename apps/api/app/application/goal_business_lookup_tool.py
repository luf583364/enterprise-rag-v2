"""Request-bound order adapter; the original DbService owns all SQL and filtering."""

from collections.abc import Mapping
from threading import BoundedSemaphore

import anyio

from app.application.agent_tools import _DatabaseQueryPermit
from app.application.execution_control_context import ExecutionScopeViolation
from app.application.goal_database_query_access import GoalDatabaseQueryAccessFactory
from app.application.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalNodeInvocation,
    GoalToolBinding,
    GoalToolExecutionContext,
)
from app.application.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.tool_payload_adapters import db_result_to_business_records
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.db.models import DbResultDTO
from app.domain.db.policy import QueryPolicyError
from app.domain.db.result_status import classify_db_result, DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
from app.domain.observability.sink import AuditPersistenceError


class GoalBusinessLookupTool:
    supports_goal_dependencies = False
    tool_name = "business_lookup"
    capability_id = "business_lookup"
    output_type = "business_records.v1"

    def __init__(
        self,
        service,
        *,
        access_factory: GoalDatabaseQueryAccessFactory,
        query_slots: BoundedSemaphore,
    ):
        self._service, self._factory, self._slots = service, access_factory, query_slots
        self._accesses = {}

    async def bind_request(
        self, context: GoalToolExecutionContext, handoff: MultiGoalRouteHandoffV1
    ) -> GoalToolBinding:
        bound = type(self)(self._service, access_factory=self._factory, query_slots=self._slots)

        def bind():
            for node in context.compilation.plan.nodes:
                if node.tool_name == self.tool_name:
                    bound._accesses[node.node_id] = self._factory.bind(
                        context=context,
                        handoff=handoff,
                        node=node,
                    )
            return {
                access.context.scope_for(key).goal_id: access.source_versions
                for key, access in bound._accesses.items()
            }

        try:
            versions = await anyio.to_thread.run_sync(bind)
        except QueryPolicyError as exc:
            raise ExecutionScopeViolation(exc.code.upper()) from exc
        return GoalToolBinding(tool=bound, source_versions=versions)

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1:
        access = self._accesses.get(invocation.node_id)
        if (
            access is None
            or access.context.scope_for(invocation.node_id) != invocation.scope
            or access.query != invocation.query
            or invocation.goal_id != invocation.scope.goal_id
            or invocation.requirement_id != invocation.scope.requirement_id
        ):
            raise ExecutionScopeViolation("GOAL_DATABASE_REQUEST_BINDING_MISSING")
        if dependencies:
            return GoalToolResponseV1(
                status="failed", error_code="GOAL_DATABASE_DEPENDENCY_UNSUPPORTED"
            )
        if cancellation.is_cancelled:
            return GoalToolResponseV1(status="failed", error_code="EXECUTION_CANCELLED")
        permit = _DatabaseQueryPermit(self._slots)
        if not permit.acquired:
            return GoalToolResponseV1(status="failed", error_code="DATABASE_CONCURRENCY_LIMIT")

        def query():
            # DbService revalidates this exact proof both before and after SQL.
            return self._service.query(
                invocation.query,
                role=access.context.grant.role,
                request_id=access.context.grant.request_id,
                query_access=access,
            )

        try:
            result: DbResultDTO = await anyio.to_thread.run_sync(
                lambda: permit.run(query),
                abandon_on_cancel=True,
            )
        except AuditPersistenceError as exc:
            return GoalToolResponseV1(status="failed", error_code=exc.code.upper())
        except QueryPolicyError as exc:
            return GoalToolResponseV1(status="denied", error_code=exc.code.upper())
        finally:
            permit.release_if_unstarted()
        disposition = classify_db_result(result)
        if disposition.status in {"denied", "failed"}:
            return GoalToolResponseV1(
                status=disposition.status,
                error_code=disposition.error_code,
                source_versions=access.source_versions,
            )
        # Final check also protects a provider implementation that returned a DTO directly.
        try:
            await anyio.to_thread.run_sync(access.revalidate)
        except QueryPolicyError as exc:
            return GoalToolResponseV1(status="denied", error_code=exc.code.upper())
        return GoalToolResponseV1(
            status=disposition.status,
            source_versions=access.source_versions,
            typed_payload=db_result_to_business_records(result) if result.rows else None,
            limitation_codes=(DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN, *disposition.limitation_codes),
        )
