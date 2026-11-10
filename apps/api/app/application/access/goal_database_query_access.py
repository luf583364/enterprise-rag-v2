"""One V3 Goal/node proof over the existing governed database access boundary."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass

from app.application.access.database_query_access import (
    DatabaseQueryAccessDenied,
    DatabaseQueryAccessFactory,
    require_current_database_authority,
)
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.core.app_config import DatabaseSlotConfig
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.db.access import supports_governed_database_execution
from app.domain.db.policy import enforce_query_policy
from app.domain.db.order_range_query import (
    OrderRangeQueryV1,
    ORDER_RANGE_CAPABILITY,
    ORDER_RANGE_QUERY_ID,
    build_order_range_query,
)
from app.domain.db.slots import extract_order_identifiers, extract_slots
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    SourceBindingVersionedScopeRegistryProvider,
    source_binding_version,
)


@dataclass(frozen=True)
class CurrentGoalDatabaseQueryAccess:
    factory: "GoalDatabaseQueryAccessFactory"
    context: GoalToolExecutionContext
    handoff: MultiGoalRouteHandoffV1
    node: ExecutionNode
    query_id: str
    db_slot: str
    catalog_hash: str
    range_query: OrderRangeQueryV1 | None = None

    @property
    def query(self) -> str:
        return self.node.inputs["query"]

    @property
    def source_versions(self) -> dict[str, str]:
        versions = {"catalog": self.query_id, "catalog_hash": self.catalog_hash}
        if self.range_query is not None:
            versions.update(
                parameters=self.range_query.content_hash,
                data_profile=self.range_query.data_profile_version,
            )
        return versions

    def require_current(self, *, query_id, db_slot, role, request_id, catalog_fingerprint):
        context, grant, envelope = self.context, self.context.grant, self.handoff.envelope
        scope = context.scope_for(self.node.node_id)
        instance = scope.goal_grant
        now = self.factory.access_factory.clock()
        try:
            # Rebuild from its sealed DTOs; model_copy is never authority.
            GoalToolExecutionContext(context.compilation, context.route, grant)
            context.assert_node_authorized(self.node, at=now)
            goal = next(item for item in context.route.goals if item.goal_id == scope.goal_id)
            slots = extract_slots(self.query)
            identifiers = extract_order_identifiers(self.query)
            runtime, actor = envelope.runtime_snapshot, envelope.actor_context
            is_range = self.range_query is not None
            if is_range:
                expected = build_order_range_query(
                    goal=goal,
                    resolved=self.handoff.resolved,
                    goal_ids=self.handoff.goal_ids,
                    data_profile_version=runtime.data_profile_version,
                )
                if (
                    not self.factory.range_profile_version
                    or runtime.data_profile_version != self.factory.range_profile_version
                    or self.range_query != expected
                    or OrderRangeQueryV1.model_validate_json(self.node.inputs["order_range_query"])
                    != expected
                    or self.query_id != ORDER_RANGE_QUERY_ID
                ):
                    raise ValueError("range parameters/profile changed")
            if (
                self.handoff.route != context.route
                or self.handoff.grant != grant
                or grant.query_envelope_hash != canonical_sha256(envelope)
                or context.route.request_ref.query_envelope_hash != canonical_sha256(envelope)
                or context.route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
                or self.node.tool_name
                != (ORDER_RANGE_CAPABILITY if is_range else "business_lookup")
                or scope.capability_id
                != (ORDER_RANGE_CAPABILITY if is_range else "business_lookup")
                or scope.output_type
                != ("order_range_records.v1" if is_range else "business_records.v1")
                or goal.goal_type != "business.order.lookup"
                or goal.output_intent not in {"answer", "list"}
                or goal.standalone_query != self.query
                or (
                    not is_range
                    and (
                        slots.query_type != "sales_order"
                        or identifiers != (slots.order_number,)
                        or slots.order_number is None
                        or not slots.order_number.startswith("RD")
                    )
                )
                or instance.authorized_source_ids != (self.db_slot,)
                or instance.authorized_entity_ids
                or instance.knowledge_base_ids
                or instance.document_ids
                or instance.attachment_refs
                or instance.row_policy_refs
                or instance.field_policy_refs
                or query_id != self.query_id
                or db_slot != self.db_slot
                or role != grant.role
                or role != actor.role
                or request_id != grant.request_id
                or grant.request_id != envelope.request_context.request_id
                or grant.trace_id != envelope.request_context.trace_id
                or grant.actor_id != actor.actor_id
                or actor.identity_version != "identity.v1"
                or grant.authorization_mode != "enforce"
                or grant.authorization_revision != actor.authorization_revision
                or grant.release_id != runtime.release_id
                or grant.capability_registry_version != runtime.capability_registry_version
                or grant.source_binding_version != runtime.source_binding_version
                or grant.data_profile_version != runtime.data_profile_version
                or catalog_fingerprint != self.catalog_hash
            ):
                raise ValueError("Goal database proof mismatch")
            config = self.factory.databases.get(db_slot)
            if not (
                config
                and config.enabled
                and config.is_complete
                and config.readonly
                and supports_governed_database_execution(config.driver)
                and (not is_range or config.driver in {"oracle", "oracle+oracledb"})
            ):
                raise ValueError("database execution unavailable")
            registry_context = ScopeRegistryContext(
                actor_id=actor.actor_id,
                role=actor.role,
                workspace_preference=grant.workspace,
                authorization_revision=actor.authorization_revision,
                auth_session_id=actor.auth_session_id,
                identity_version=actor.identity_version,
                primary_department_id=actor.primary_department_id,
            )
            provider = self.factory.registry
            registry = provider.snapshot(registry_context)
            version = (
                provider.source_binding_version(registry)
                if isinstance(provider, SourceBindingVersionedScopeRegistryProvider)
                else source_binding_version(registry)
            )
            source = registry.enabled_source(db_slot)
            if (
                version != grant.source_binding_version
                or source is None
                or "governed_database_lookup" not in source.capability_ids()
            ):
                raise ValueError("database source changed")
            catalog = self.factory.access_factory.catalog
            item = catalog.resolve(ORDER_RANGE_QUERY_ID) if is_range else catalog.match(slots)
            if item is None or item.id != query_id or item.db_slot != db_slot:
                raise ValueError("catalog selection changed")
            if is_range:
                from app.domain.db.order_range_catalog import ORDER_RANGE_SQL, RANGE_COLUMNS
                from app.domain.db.order_range_query import ORDER_RANGE_ROW_LIMIT

                if (
                    item.sql != ORDER_RANGE_SQL
                    or item.result_fields != RANGE_COLUMNS
                    or item.max_rows != ORDER_RANGE_ROW_LIMIT + 1
                    or item.row_filters
                    or item.role_fields
                    or item.enum_labels
                ):
                    raise ValueError("range catalog is not the approved template")
            enforce_query_policy(item, role=role)
        except Exception as exc:
            raise DatabaseQueryAccessDenied("governed_database_node_scope_mismatch") from exc
        factory = self.factory.access_factory
        require_current_database_authority(
            grant=grant,
            envelope=envelope,
            query_id=query_id,
            db_slot=db_slot,
            role=role,
            catalog_hash=self.catalog_hash,
            catalog=factory.catalog,
            identity_reader=factory.identity_reader,
            resource_reader=factory.resource_reader,
            now=now,
        )

    def revalidate(self):
        self.require_current(
            query_id=self.query_id,
            db_slot=self.db_slot,
            role=self.context.grant.role,
            request_id=self.context.grant.request_id,
            catalog_fingerprint=self.catalog_hash,
        )


class GoalDatabaseQueryAccessFactory:
    def __init__(
        self,
        access_factory: DatabaseQueryAccessFactory,
        *,
        registry: ScopeRegistryProvider,
        databases: Mapping[str, DatabaseSlotConfig],
        range_profile_version: str | None = None,
    ):
        self.access_factory, self.registry, self.databases = access_factory, registry, databases
        self.range_profile_version = range_profile_version

    def bind(
        self,
        *,
        context: GoalToolExecutionContext,
        handoff: MultiGoalRouteHandoffV1,
        node: ExecutionNode,
    ) -> CurrentGoalDatabaseQueryAccess:
        range_query = None
        if node.tool_name == ORDER_RANGE_CAPABILITY:
            if not self.range_profile_version:
                raise DatabaseQueryAccessDenied("governed_database_query_not_registered")
            range_query = OrderRangeQueryV1.model_validate_json(node.inputs["order_range_query"])
            item = self.access_factory.catalog.resolve(ORDER_RANGE_QUERY_ID)
        else:
            item = self.access_factory.catalog.match(extract_slots(node.inputs.get("query", "")))
        if item is None:
            raise DatabaseQueryAccessDenied("governed_database_query_not_registered")
        access = CurrentGoalDatabaseQueryAccess(
            self,
            context,
            handoff,
            node,
            item.id,
            item.db_slot,
            canonical_sha256(asdict(item)),
            range_query,
        )
        access.revalidate()
        return access
