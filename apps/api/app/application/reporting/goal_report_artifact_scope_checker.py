"""Current authorization metadata only; report reads never execute source queries."""

from dataclasses import asdict
from datetime import UTC, datetime

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    validate_authorized_knowledge_base_snapshot_record,
)
from app.application.access.database_query_access import require_current_database_actor_authority
from app.application.access.knowledge_base_access_guard import (
    KnowledgeBaseAccessTarget,
    DefaultKnowledgeBaseAccessGuard,
)
from app.domain.db.access import supports_governed_database_execution
from app.domain.db.policy import enforce_query_policy
from app.domain.db.slots import extract_slots
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.ports import KnowledgeBaseDocumentAdmissionState
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.domain.reporting.goal_report_artifact import GoalReportSnapshotV1


class CurrentGoalReportArtifactScopeChecker:
    def __init__(
        self,
        *,
        effective_capability_service,
        identity_reader,
        resource_reader,
        runtime_snapshot_provider,
        registry_provider,
        snapshot_source,
        document_reader,
        catalog,
        databases,
        clock=None,
    ):
        self.capabilities = effective_capability_service
        self.identity, self.resources = identity_reader, resource_reader
        self.runtime, self.registry = runtime_snapshot_provider, registry_provider
        self.snapshots, self.documents = snapshot_source, document_reader
        self.catalog, self.databases = catalog, databases
        self.clock = clock or (lambda: datetime.now(UTC))

    def require_current_scope(self, *, actor, snapshot, action):
        snapshot = GoalReportSnapshotV1.model_validate(snapshot.model_dump(mode="json"))
        request = snapshot.input
        grant, original = request.composite.grant, request.actor_context
        current = self.capabilities.resolve_actor(actor.actor_id)
        now = self.clock()
        required = {
            "report.generate"
            if action == "report.generate"
            else "report.export"
            if action == "report.export"
            else "report.read"
        }
        goals = {goal.goal_id: goal for goal in request.composite.route_plan.goals}
        if request.knowledge_scopes:
            required.add("knowledge.query.execute")
        if any(goals[gid].goal_type == "business.order.lookup" for gid in snapshot.source_goal_ids):
            required.add("business.analytics.execute")
        session = self.identity.get_session(original.auth_session_id)
        user = self.identity.get_user(actor.actor_id)
        resources = self.resources.resolve(actor_id=actor.actor_id)
        if (
            now.tzinfo is None
            or now.utcoffset() is None
            or actor.actor_id != grant.actor_id
            or original.identity_version != "identity.v1"
            or actor.credential_kind != "auth_session"
            or current.user_status is not UserStatus.ACTIVE
            or user is None
            or not user.is_active
            or (
                current.authorization_revision,
                actor.authorization_revision,
                resources.authorization_revision,
            )
            != (grant.authorization_revision,) * 3
            or actor.role_keys != current.role_keys
            or actor.capability_keys != current.capability_keys
            or not required <= current.capability_keys
            or grant.authorization_mode != "enforce"
            or session is None
            or session.session_id != original.auth_session_id
            or session.user_id != actor.actor_id
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            raise PermissionError("GOAL_REPORT_CURRENT_SCOPE_DENIED")
        department = self.identity.get_primary_department(actor.actor_id)
        if getattr(department, "department_id", None) != original.primary_department_id:
            raise PermissionError("GOAL_REPORT_CURRENT_SCOPE_DENIED")
        context = ScopeRegistryContext(
            actor_id=actor.actor_id,
            role=original.role,
            workspace_preference=grant.workspace,
            authorization_revision=current.authorization_revision,
            auth_session_id=original.auth_session_id,
            identity_version=original.identity_version,
            primary_department_id=original.primary_department_id,
        )
        if self.runtime.freeze(context) != request.runtime_snapshot:
            raise PermissionError("GOAL_REPORT_RUNTIME_CHANGED")
        registry = self.registry.snapshot(context)
        selected_kbs = tuple(
            sorted(
                {
                    ref.kb_id
                    for scope in request.knowledge_scopes
                    for ref in scope.snapshot.knowledge_bases
                }
            )
        )
        if not set(selected_kbs) <= set(resources.knowledge_base_ids()):
            raise PermissionError("GOAL_REPORT_CURRENT_SCOPE_DENIED")
        records = (
            self.snapshots.read_authorized_release_records(selected_kbs) if selected_kbs else ()
        )
        by_kb = {record.knowledge_base.kb_id: record for record in records}
        if len(by_kb) != len(records) or set(by_kb) != set(selected_kbs):
            raise PermissionError("GOAL_REPORT_CURRENT_RELEASE_UNAVAILABLE")
        for scope in request.knowledge_scopes:
            for ref in scope.snapshot.knowledge_bases:
                record = by_kb[ref.kb_id]
                current_ref, _ = validate_authorized_knowledge_base_snapshot_record(record)
                if current_ref != ref:
                    raise PermissionError("GOAL_REPORT_CURRENT_RELEASE_CHANGED")
            for source in scope.sources:
                current_source = registry.enabled_source(source.source_id)
                if (
                    current_source is None
                    or source.kb_id not in current_source.knowledge_base_ids
                    or current_source.document_ids
                    and not set(source.document_ids) <= set(current_source.document_ids)
                ):
                    raise PermissionError("GOAL_REPORT_CURRENT_SOURCE_CHANGED")
                # Check the complete frozen permitted manifest: revocations cannot hide in a citation projection.
                for document in by_kb[source.kb_id].content_version.manifest:
                    if (
                        not document.enabled
                        or source.document_ids
                        and document.document_id not in source.document_ids
                    ):
                        continue
                    state = self.documents.inspect_document_admission_state(
                        source.kb_id, document.document_id
                    )
                    if type(state) is not KnowledgeBaseDocumentAdmissionState:
                        raise PermissionError("GOAL_REPORT_CURRENT_DOCUMENT_UNAVAILABLE")
                    DefaultKnowledgeBaseAccessGuard._validate_document_state(
                        state=state,
                        target=KnowledgeBaseAccessTarget(
                            kb_id=source.kb_id,
                            document_id=document.document_id,
                            source_id=source.source_id,
                        ),
                    )
        results = {result.goal_id: result for result in request.execution_batch.results}
        for gid in snapshot.source_goal_ids:
            goal = goals[gid]
            if goal.goal_type != "business.order.lookup":
                continue
            item = self.catalog.match(extract_slots(goal.standalone_query))
            if item is None:
                raise PermissionError("GOAL_REPORT_CURRENT_CATALOG_UNAVAILABLE")
            config, source = self.databases.get(item.db_slot), registry.enabled_source(item.db_slot)
            result = results[gid]
            if (
                config is None
                or not config.enabled
                or not config.is_complete
                or not config.readonly
                or not supports_governed_database_execution(config.driver)
                or source is None
                or "governed_database_lookup" not in source.capability_ids()
                or result.source_versions
                != {"catalog": item.id, "catalog_hash": canonical_sha256(asdict(item))}
            ):
                raise PermissionError("GOAL_REPORT_CURRENT_SOURCE_CHANGED")
            enforce_query_policy(item, role=grant.role)
            require_current_database_actor_authority(
                grant=grant,
                actor=original,
                query_id=item.id,
                db_slot=item.db_slot,
                role=grant.role,
                catalog_hash=canonical_sha256(asdict(item)),
                catalog=self.catalog,
                identity_reader=self.identity,
                resource_reader=self.resources,
                now=now,
            )
