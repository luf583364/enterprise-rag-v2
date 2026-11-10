"""Request-bound database authorization; no connection or SQL execution here."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from collections.abc import Callable

from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.db.catalog import QueryCatalog
from app.domain.db.policy import QueryPolicyError
from app.domain.db.slots import extract_slots
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    KNOWLEDGE_RECORD_GOAL_TYPES,
    has_knowledge_record_composite_binding,
)
from app.domain.query_routing.route_plan import RoutePlan


class DatabaseQueryAccessDenied(QueryPolicyError):
    def __init__(self, code: str = "governed_database_access_denied") -> None:
        super().__init__(code, "database authorization is no longer available")


@dataclass(frozen=True)
class CurrentDatabaseQueryAccess:
    grant: AuthorizedScopeGrant
    envelope: QueryEnvelope
    query: str
    query_id: str
    db_slot: str
    catalog_hash: str
    catalog: QueryCatalog
    identity_reader: object
    resource_reader: object
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    route_plan: RoutePlan | None = None
    execution_plan: ExecutionPlan | None = None
    execution_plan_hash: str | None = None
    node: ExecutionNode | None = None

    def require_current(
        self,
        *,
        query_id: str,
        db_slot: str,
        role: str,
        request_id: str,
        catalog_fingerprint: str,
    ) -> None:
        grant = self.grant
        actor = self.envelope.actor_context
        now = self.clock()
        composite = self.execution_plan is not None
        if composite:
            _require_composite_node(
                grant=grant,
                envelope=self.envelope,
                route_plan=self.route_plan,
                execution_plan=self.execution_plan,
                expected_plan_hash=self.execution_plan_hash,
                node=self.node,
                query=self.query,
                db_slot=self.db_slot,
                now=now,
            )
        elif self.node is not None or self.execution_plan_hash is not None:
            raise DatabaseQueryAccessDenied("governed_database_node_scope_mismatch")
        if (
            query_id != self.query_id
            or db_slot != self.db_slot
            or catalog_fingerprint != self.catalog_hash
            or role != grant.role
            or request_id != grant.request_id
            or grant.actor_id != actor.actor_id
            or grant.role != actor.role
            or grant.request_id != self.envelope.request_context.request_id
            or grant.trace_id != self.envelope.request_context.trace_id
            or actor.identity_version != "identity.v1"
            or grant.authorization_mode != "enforce"
            or grant.authorization_revision != actor.authorization_revision
            or not grant.issued_at <= now < grant.expires_at
            or (not composite and grant.authorized_source_ids != (self.db_slot,))
            or (not composite and grant.authorized_goal_types != ("business.order.lookup",))
            or "business_lookup" not in grant.authorized_capability_ids
            or grant.scope_outcome not in {"full", "partial"}
            or (
                not composite
                and (grant.knowledge_base_ids or grant.attachment_refs or grant.document_ids)
            )
        ):
            raise DatabaseQueryAccessDenied()
        if grant.row_policy_refs or grant.field_policy_refs:
            raise DatabaseQueryAccessDenied("governed_database_policy_unresolved")
        require_current_database_authority(
            grant=grant,
            envelope=self.envelope,
            query_id=query_id,
            db_slot=db_slot,
            role=role,
            catalog_hash=self.catalog_hash,
            catalog=self.catalog,
            identity_reader=self.identity_reader,
            resource_reader=self.resource_reader,
            now=now,
        )

    def revalidate(self) -> None:
        self.require_current(
            query_id=self.query_id,
            db_slot=self.db_slot,
            role=self.grant.role,
            request_id=self.grant.request_id,
            catalog_fingerprint=self.catalog_hash,
        )


def require_current_database_authority(
    *,
    grant,
    envelope,
    query_id,
    db_slot,
    role,
    catalog_hash,
    catalog,
    identity_reader,
    resource_reader,
    now,
) -> None:
    """Shared live catalog/identity/resource policy for legacy and instance Grants."""
    require_current_database_actor_authority(
        grant=grant,
        actor=envelope.actor_context,
        query_id=query_id,
        db_slot=db_slot,
        role=role,
        catalog_hash=catalog_hash,
        catalog=catalog,
        identity_reader=identity_reader,
        resource_reader=resource_reader,
        now=now,
    )


def require_current_database_actor_authority(
    *,
    grant,
    actor,
    query_id,
    db_slot,
    role,
    catalog_hash,
    catalog,
    identity_reader,
    resource_reader,
    now,
) -> None:
    """The same live policy for execution and authenticated artifact reads."""
    try:
        item = catalog.resolve(query_id)
        user = identity_reader.get_user(actor.actor_id)
        session = identity_reader.get_session(actor.auth_session_id)
        formal = identity_reader.roles.resolve_user_authorization(actor.actor_id)
        resources = resource_reader.resolve(actor_id=actor.actor_id)
    except Exception as exc:
        raise DatabaseQueryAccessDenied("governed_database_security_unavailable") from exc
    if (
        canonical_sha256(asdict(item)) != catalog_hash
        or item.db_slot != db_slot
        or user is None
        or not user.is_active
        or session is None
        or session.user_id != actor.actor_id
        or session.session_id != actor.auth_session_id
        or session.revoked_at is not None
        or session.expires_at <= now
        or resources.authorization_revision != grant.authorization_revision
        or formal.authorization_revision != grant.authorization_revision
        or "business.analytics.execute" not in formal.capability_keys
        or db_slot not in resources.database_source_ids()
    ):
        raise DatabaseQueryAccessDenied()
    # The new authority decides access; existing actual-role row/field
    # filters remain mandatory. Missing mappings never mean all data.
    if (item.row_filters and role not in item.row_filters) or (
        item.role_fields and (role not in item.role_fields or not item.role_fields[role])
    ):
        raise DatabaseQueryAccessDenied("governed_database_policy_unresolved")


class DatabaseQueryAccessFactory:
    def __init__(self, *, catalog, identity_reader, resource_reader, clock=None):
        self.catalog = catalog
        self.identity_reader = identity_reader
        self.resource_reader = resource_reader
        self.clock = clock or (lambda: datetime.now(UTC))

    def bind(
        self,
        *,
        grant: AuthorizedScopeGrant,
        envelope: QueryEnvelope,
        route_plan: RoutePlan,
        query: str,
        execution_plan: ExecutionPlan | None = None,
        node: ExecutionNode | None = None,
    ):
        if (execution_plan is None) != (node is None):
            raise DatabaseQueryAccessDenied("governed_database_node_scope_mismatch")
        if (
            route_plan.disposition != "proceed"
            or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
            or route_plan.request_ref.query_envelope_hash != canonical_sha256(envelope)
            or route_plan.request_ref.request_id != grant.request_id
            or route_plan.request_ref.trace_id != grant.trace_id
            or (execution_plan is None and query != route_plan.query_resolution.effective_query)
        ):
            raise DatabaseQueryAccessDenied("governed_database_query_mismatch")
        item = self.catalog.match(extract_slots(query))
        if item is None:
            raise DatabaseQueryAccessDenied("governed_database_query_not_registered")
        access = CurrentDatabaseQueryAccess(
            grant=grant,
            envelope=envelope,
            query=query,
            query_id=item.id,
            db_slot=item.db_slot,
            catalog_hash=canonical_sha256(asdict(item)),
            catalog=self.catalog,
            identity_reader=self.identity_reader,
            resource_reader=self.resource_reader,
            clock=self.clock,
            route_plan=route_plan,
            execution_plan=execution_plan,
            execution_plan_hash=canonical_sha256(execution_plan)
            if execution_plan is not None
            else None,
            node=node,
        )
        access.revalidate()
        return access


def _require_composite_node(
    *, grant, envelope, route_plan, execution_plan, expected_plan_hash, node, query, db_slot, now
) -> None:
    """The parent grant is provenance; only one sealed Goal/node may invoke DB."""
    try:
        if (
            not has_knowledge_record_composite_binding(grant)
            or route_plan is None
            or node is None
            or route_plan.disposition != "proceed"
            or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
            or route_plan.request_ref.query_envelope_hash != canonical_sha256(envelope)
            or route_plan.request_ref.request_id != grant.request_id
            or route_plan.request_ref.trace_id != grant.trace_id
            or tuple(sorted(goal.goal_type for goal in route_plan.goals))
            != KNOWLEDGE_RECORD_GOAL_TYPES
            or execution_plan.shape != "composite"
            or canonical_sha256(execution_plan) != expected_plan_hash
            or node not in execution_plan.nodes
            or node.tool_name != "business_lookup"
            or node.capability_id not in {None, "business_lookup"}
            or node.source_ids != (db_slot,)
            or db_slot not in grant.authorized_source_ids
            or node.knowledge_base_ids
            or node.document_ids
            or node.attachment_refs
        ):
            raise ValueError("composite database node mismatch")
        goal = next(goal for goal in route_plan.goals if goal.goal_type == "business.order.lookup")
        if (
            query != goal.standalone_query
            or node.inputs != {"query": query, "goal_id": goal.goal_id}
            or not goal.evidence_requirements
            or any(item.evidence_kind != "business_record" for item in goal.evidence_requirements)
            or set(node.requirement_ids)
            != {item.requirement_id for item in goal.evidence_requirements}
            or node.entity_refs != goal.entity_refs
            or sum(item.tool_name == "business_lookup" for item in execution_plan.nodes) != 1
            or any(
                item.tool_name not in {"knowledge_search", "business_lookup"}
                for item in execution_plan.nodes
            )
        ):
            raise ValueError("composite database Goal mismatch")
        knowledge_goal = next(
            goal for goal in route_plan.goals if goal.goal_type == "knowledge.question_answer"
        )
        knowledge_nodes = [
            item for item in execution_plan.nodes if item.tool_name == "knowledge_search"
        ]
        if not knowledge_nodes or any(
            item.inputs
            != {"query": knowledge_goal.standalone_query, "goal_id": knowledge_goal.goal_id}
            or len(item.source_ids) != 1
            or len(item.knowledge_base_ids) != 1
            or item.attachment_refs
            or item.entity_refs
            or item.capability_id not in {None, "knowledge_search"}
            or set(item.requirement_ids)
            != {requirement.requirement_id for requirement in knowledge_goal.evidence_requirements}
            for item in knowledge_nodes
        ):
            raise ValueError("composite knowledge Goal mismatch")
        binding = execution_plan.scope_binding
        if binding is None:
            raise ValueError("composite plan requires parent authorization")
        request = binding.request_ref
        runtime = binding.runtime_ref
        if (
            request.query_envelope_hash != canonical_sha256(envelope)
            or request.context_packet_id != route_plan.request_ref.context_packet_id
            or request.context_packet_revision != route_plan.request_ref.context_packet_revision
            or runtime.release_id != envelope.runtime_snapshot.release_id
            or runtime.policy_snapshot_version != route_plan.policy_summary.policy_snapshot_version
        ):
            raise ValueError("composite request/runtime mismatch")
        # Reuse the existing exact grant-binding validator, rather than retaining
        # only a grant-id check that would accept an overbroad node projection.
        bind_execution_plan(
            execution_plan,
            grant=grant,
            request_ref=request,
            runtime_ref=runtime,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
        )
        build_execution_control_context(execution_plan, validated_at=now).assert_can_invoke(
            node, source_ids=(db_slot,), entity_refs=node.entity_refs, at=now
        )
    except Exception as exc:
        raise DatabaseQueryAccessDenied("governed_database_node_scope_mismatch") from exc


class AuthorizedDatabaseQueryService:
    """One request's tool adapter, bound before PlanExecutor can invoke it."""

    def __init__(self, service, access: CurrentDatabaseQueryAccess):
        self._service = service
        self._access = access

    def query(self, user_input: str, *, role: str, request_id: str):
        if user_input != self._access.query:
            raise DatabaseQueryAccessDenied("governed_database_query_mismatch")
        return self._service.query(
            user_input, role=role, request_id=request_id, query_access=self._access
        )
