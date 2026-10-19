"""Published LF rules and current-session checks shared by Agent and HTTP."""

from datetime import UTC, datetime
from uuid import uuid4

from app.application.lf_analytics_request import select_lf_metric_request
from app.domain.analytics.metric_registry import lf_governed_metric_by_id
from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS, lf_acceptance_execution_shape
from app.domain.query_routing.hashing import canonical_sha256
from app.schemas.data_query_rules import DataQueryRuleDefinition


def published_sales_query_rules(profile=None) -> tuple[DataQueryRuleDefinition, ...]:
    from app.application.lf_runtime_closure import (
        LF_SALES_BINDING_REF,
        LF_SALES_GATE_REF,
        LF_SALES_PROFILE_REF,
    )

    rules = []
    for metric_id in P0_SALES_DEFAULT_METRIC_IDS:
        selection = select_lf_metric_request(metric_id)
        metric = lf_governed_metric_by_id(metric_id)
        sql_template, database_slot = lf_acceptance_execution_shape(selection.query_id)
        rules.append(
            DataQueryRuleDefinition(
                rule_id=metric_id,
                source_id=selection.source_id,
                display_name=metric.display_name,
                metric_id=metric_id,
                query_id=selection.query_id,
                source_version=profile.profile_version if profile else "",
                data_as_of=profile.data_as_of.isoformat() if profile else None,
                definition_version_hash=canonical_sha256(
                    {
                        "metric": metric.model_dump(mode="json"),
                        "query_id": selection.query_id,
                        "query_version": "v1",
                        "execution_shape_hash": canonical_sha256(
                            {"sql_template": sql_template, "database_slot": database_slot}
                        ),
                        "profile": LF_SALES_PROFILE_REF.model_dump(mode="json"),
                        "binding": LF_SALES_BINDING_REF.model_dump(mode="json"),
                        "quality_gate": LF_SALES_GATE_REF.model_dump(mode="json"),
                    }
                ),
            )
        )
    return tuple(rules)


class CurrentDataQueryRuleAccess:
    def __init__(self, *, identities, capabilities, rules, clock=None, record_access=None) -> None:
        self._identities = identities
        self._capabilities = capabilities
        self._rules = rules
        self._clock = clock or (lambda: datetime.now(UTC))
        self._record_access = record_access

    def __call__(self, envelope, rule_ids: tuple[str, ...], *, stage: str = "primary") -> None:
        actor = envelope.actor_context
        outcome = "denied"
        try:
            session = self._identities.get_session(actor.auth_session_id)
            current = self._capabilities.resolve_actor(actor.actor_id)
            if (
                session is None
                or session.user_id != actor.actor_id
                or session.revoked_at is not None
                or session.expires_at <= self._clock()
                or current.authorization_revision != actor.authorization_revision
            ):
                raise PermissionError("data_query_authority_changed")
            for rule_id in rule_ids:
                self._rules.require_query(actor=current, rule_id=rule_id)
            outcome = "allowed"
        finally:
            if self._record_access is not None:
                self._record(actor, envelope.request_context.request_id, rule_ids, stage, outcome)

    def require_tool_input(self, typed_input) -> None:
        grant = typed_input.scope_grant
        rule_ids = tuple(
            metric_id
            for metric_id in typed_input.query_spec.metric_ids
            if metric_id in P0_SALES_DEFAULT_METRIC_IDS
        )
        self._require_current_rules(grant, grant.request_id, rule_ids, "tool")

    def require_historical_artifact(self, actor, artifact, action) -> None:
        from app.application.current_historical_analysis_scope import (
            historical_sales_query_rule_ids,
        )

        rule_ids = historical_sales_query_rule_ids(artifact)
        if rule_ids:
            self._require_current_rules(actor, str(uuid4()), rule_ids, "historical")

    def require_report_artifact(self, actor, snapshot, action) -> None:
        from app.application.lf_runtime_closure import LF_SALES_PROFILE_REF

        if not any(
            ref.artifact_id == LF_SALES_PROFILE_REF.artifact_id
            for ref in snapshot.data_profile_refs
        ):
            return
        metric_ids = tuple(ref.metric_id for ref in snapshot.metric_definition_versions)
        rule_ids = tuple(metric for metric in metric_ids if metric in P0_SALES_DEFAULT_METRIC_IDS)
        if snapshot.report_family == "sales_standard_v1" and (
            not rule_ids or set(metric_ids) - set(P0_SALES_DEFAULT_METRIC_IDS)
        ):
            raise PermissionError("data_query_rule_scope_unavailable")
        if rule_ids:
            self._require_current_rules(actor, str(uuid4()), rule_ids, "report_artifact")

    def _require_current_rules(self, actor, request_id, rule_ids, stage) -> None:
        outcome = "denied"
        try:
            current = self._capabilities.resolve_actor(actor.actor_id)
            if current.authorization_revision != actor.authorization_revision:
                raise PermissionError("data_query_authority_changed")
            for rule_id in rule_ids:
                self._rules.require_query(actor=current, rule_id=rule_id)
            outcome = "allowed"
        finally:
            if self._record_access is not None:
                self._record(actor, request_id, rule_ids, stage, outcome)

    def _record(self, actor, request_id, rule_ids, stage, outcome):
        for rule_id in rule_ids:
            self._record_access(
                rule_id=rule_id,
                actor_id=actor.actor_id,
                request_id=request_id,
                stage=stage,
                outcome=outcome,
                authorization_revision=actor.authorization_revision,
            )


def configure_data_platform(container, settings, app_config) -> None:
    from app.application.authorized_scope_service import AuthorizedScopeService
    from app.application.controlled_data_query_service import ControlledDataQueryService
    from app.application.data_query_rule_service import DataQueryRuleService
    from app.application.effective_capability_service import EffectiveCapabilityService
    from app.domain.db.access import supports_governed_database_execution
    from app.infrastructure.persistence.identity_store import IdentityStore
    from app.infrastructure.persistence.sqlite_data_query_rule_store import SqliteDataQueryRuleStore
    from app.infrastructure.persistence.sqlite_knowledge_base_governance_store import (
        SqliteKnowledgeBaseGovernanceStore,
    )
    from app.infrastructure.persistence.sqlite_resource_authorization_store import (
        SqliteResourceAuthorizationStore,
    )

    container.data_query_rule_service = None
    container.controlled_data_query_service = None
    container.data_query_audit = None
    sessions = container.state_sessions
    if sessions is None:
        if settings.flags.data_query_rule_access_v1 or settings.flags.controlled_data_api_v1:
            raise RuntimeError("controlled data requires migrated state persistence")
        return
    rule_store = SqliteDataQueryRuleStore(sessions)
    history = rule_store.has_history()
    if not (
        settings.flags.data_query_rule_access_v1 or settings.flags.controlled_data_api_v1 or history
    ):
        return
    closure = getattr(container, "governed_analytics_closure", None)
    profile = None
    if closure is not None:
        try:
            profile = closure.published_profile("sales_amount_total_by_month")
        except Exception:
            # Missing optional source metadata must not stop unrelated RAG capabilities.
            profile = None
    rules = published_sales_query_rules(profile)
    rule_ids = tuple(rule.rule_id for rule in rules)
    source_ids = tuple(
        source.source_id
        for source in container.database_authorization_sources
        if source.status == "enabled"
    )
    grants = SqliteKnowledgeBaseGovernanceStore(
        sessions,
        canonical_organization_id=settings.canonical_organization_id,
        database_source_ids=source_ids,
        data_query_rule_ids=rule_ids,
    )
    resolver = SqliteResourceAuthorizationStore(
        sessions,
        canonical_organization_id=settings.canonical_organization_id,
        enterprise_resource_authorization_enabled=settings.flags.enterprise_resource_authorization_v1,
        database_source_ids=source_ids,
        data_query_rule_ids=rule_ids,
    )
    sales = app_config.databases.get("sales_db")

    def source_ready(source_id):
        configured = bool(
            source_id in source_ids
            and profile is not None
            and sales is not None
            and sales.enabled
            and sales.is_complete
            and sales.readonly
            and supports_governed_database_execution(sales.driver)
            and container.governed_analytics_chat_primary is not None
        )
        if not configured:
            return False
        try:
            closure.published_profile("sales_amount_total_by_month")
        except Exception:
            return False
        return True

    container.data_query_rule_service = DataQueryRuleService(
        rule_store,
        grants,
        resolver,
        rules=rules,
        source_ready=source_ready,
    )
    container.data_query_audit = rule_store.record_access
    identities = IdentityStore(sessions)
    access = CurrentDataQueryRuleAccess(
        identities=identities,
        capabilities=EffectiveCapabilityService(identities),
        rules=container.data_query_rule_service,
        record_access=container.data_query_audit,
    )
    # Persisted restrictions survive a rollout switch being turned off.
    if container.governed_analytics_chat_primary is not None and (
        settings.flags.data_query_rule_access_v1 or history
    ):
        container.governed_analytics_chat_primary.attach_query_access_guard(access)
        container.governed_analytics_tool.attach_query_access_guard(access.require_tool_input)
    if settings.flags.data_query_rule_access_v1 or history:
        routing = getattr(container, "goal_routing_service", None)
        if routing is not None:
            routing.attach_data_query_rule_guard(
                lambda envelope, rule_ids: access(envelope, rule_ids, stage="routing"),
                enable_single_lf_projection=(
                    settings.flags.data_query_rule_access_v1
                    and settings.flags.sales_logistics_analytics_v1
                ),
            )
        historical = getattr(container, "historical_analysis_scope_revalidator", None)
        if historical is not None:
            historical.attach_query_access_guard(access.require_historical_artifact)
        reports = getattr(container, "report_artifact_scope_authorizer", None)
        if reports is not None:
            reports.attach_query_access_guard(access.require_report_artifact)
    if settings.flags.controlled_data_api_v1:
        if container.governed_analytics_chat_primary is None:
            raise RuntimeError("controlled data requires the governed LF runtime")
        container.controlled_data_query_service = ControlledDataQueryService(
            primary=container.governed_analytics_chat_primary,
            authorization=AuthorizedScopeService(
                container.agent_run_registry,
                registry_provider=container.scope_registry_provider,
            ),
            resource_authorization=container.resource_authorization_runtime_service,
            validator=container.route_plan_validator,
            rule_access=lambda actor, rule_id: container.data_query_rule_service.require_query(
                actor=actor, rule_id=rule_id
            ),
        )
