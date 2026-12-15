"""Published LF rules and current-session checks shared by Agent and HTTP."""

from datetime import UTC, datetime
from uuid import uuid4

from app.application.data_services.lf_analytics_request import select_lf_metric_request
from app.domain.analytics.metric_registry import lf_governed_metric_by_id
from app.domain.db.catalog import (
    P0_SALES_DEFAULT_METRIC_IDS,
    LF_LOGISTICS_METRIC_IDS,
    LF_SALES_SOURCE_ID,
    LF_LOGISTICS_SOURCE_ID,
    lf_acceptance_execution_shape,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.db.lf_order_detail import (
    GRADE_DETAIL,
    PROTECTED_DETAIL_RULES,
    SALES_DETAIL,
    SHIPMENT_DETAIL,
    detail_catalog,
    enabled_detail_rules,
)
from app.schemas.data_query_rules import DataQueryRuleDefinition


def published_sales_query_rules(
    profile=None, *, provider=False
) -> tuple[DataQueryRuleDefinition, ...]:
    from app.application.data_services.lf_runtime_closure import (
        LF_SALES_BINDING_REF,
        LF_SALES_GATE_REF,
        LF_SALES_PROFILE_REF,
    )

    return _published_query_rules(
        P0_SALES_DEFAULT_METRIC_IDS,
        profile,
        LF_SALES_PROFILE_REF,
        LF_SALES_BINDING_REF,
        LF_SALES_GATE_REF,
        provider=provider,
    )


def published_logistics_query_rules(profile=None) -> tuple[DataQueryRuleDefinition, ...]:
    from app.application.data_services.lf_runtime_closure import (
        LF_LOGISTICS_BINDING_REF,
        LF_LOGISTICS_GATE_REF,
        LF_LOGISTICS_PROFILE_REF,
    )

    return _published_query_rules(
        LF_LOGISTICS_METRIC_IDS,
        profile,
        LF_LOGISTICS_PROFILE_REF,
        LF_LOGISTICS_BINDING_REF,
        LF_LOGISTICS_GATE_REF,
    )


def _published_query_rules(
    metric_ids, profile, profile_ref, binding_ref, gate_ref, *, provider=False
):
    rules = []
    for metric_id in metric_ids:
        selection = select_lf_metric_request(metric_id)
        metric = lf_governed_metric_by_id(metric_id)
        sql_template, database_slot = lf_acceptance_execution_shape(selection.query_id)
        shape = {"sql_template": sql_template, "database_slot": database_slot}
        if provider and metric_id == "sales_amount_total":
            from app.domain.analytics.sales_provider import ADAPTER_ID, PATH

            shape = {
                "adapter": ADAPTER_ID,
                "operation": PATH,
                "version": "1",
                "approved_query_hash": canonical_sha256(sql_template),
            }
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
                        "execution_shape_hash": canonical_sha256(shape),
                        "profile": profile_ref.model_dump(mode="json"),
                        "binding": binding_ref.model_dump(mode="json"),
                        "quality_gate": gate_ref.model_dump(mode="json"),
                    }
                ),
            )
        )
    return tuple(rules)


class CurrentDataQueryRuleAccess:
    def __init__(
        self,
        *,
        identities,
        capabilities,
        rules,
        clock=None,
        record_access=None,
        logistics_managed=False,
    ) -> None:
        self._identities = identities
        self._capabilities = capabilities
        self._rules = rules
        self._clock = clock or (lambda: datetime.now(UTC))
        self._record_access = record_access
        self._logistics_managed = logistics_managed
        self._metric_ids = (
            *P0_SALES_DEFAULT_METRIC_IDS,
            *(LF_LOGISTICS_METRIC_IDS if logistics_managed else ()),
        )

    def __call__(self, envelope, rule_ids: tuple[str, ...], *, stage: str = "primary") -> None:
        rule_ids = tuple(rule for rule in rule_ids if rule in self._metric_ids)
        if not rule_ids:
            return
        self._check_session_rules(envelope, rule_ids, stage)

    def require_period(self, envelope, rule_id):
        from app.domain.analytics.period_dataset import PERIOD_RULES

        if rule_id not in PERIOD_RULES:
            raise PermissionError("period_rule_unknown")
        return self._check_session_rules(envelope, (rule_id,), "tool")[0]

    def require_detail(self, envelope, rule_id: str, *, stage: str):
        if rule_id not in PROTECTED_DETAIL_RULES:
            raise PermissionError("data_query_detail_rule_unavailable")
        return self._check_session_rules(envelope, (rule_id,), stage)[0]

    def _check_session_rules(self, envelope, rule_ids, stage):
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
            rules = tuple(
                self._rules.require_query(actor=current, rule_id=rule_id) for rule_id in rule_ids
            )
            outcome = "allowed"
            return rules
        finally:
            if self._record_access is not None:
                self._record(actor, envelope.request_context.request_id, rule_ids, stage, outcome)

    def require_tool_input(self, typed_input) -> None:
        grant = typed_input.scope_grant
        rule_ids = tuple(
            metric_id
            for metric_id in typed_input.query_spec.metric_ids
            if metric_id in self._metric_ids
        )
        self._require_current_rules(grant, grant.request_id, rule_ids, "tool")

    def require_historical_artifact(self, actor, artifact, action) -> None:
        from app.application.access.current_historical_analysis_scope import (
            historical_sales_query_rule_ids,
        )

        rule_ids = historical_sales_query_rule_ids(
            artifact,
            include_logistics=self._logistics_managed,
        )
        if rule_ids:
            self._require_current_rules(actor, str(uuid4()), rule_ids, "historical")

    def require_report_artifact(self, actor, snapshot, action) -> None:
        from app.application.data_services.lf_runtime_closure import (
            LF_SALES_PROFILE_REF,
            LF_LOGISTICS_PROFILE_REF,
        )

        profile_ids = {LF_SALES_PROFILE_REF.artifact_id}
        if self._logistics_managed:
            profile_ids.add(LF_LOGISTICS_PROFILE_REF.artifact_id)
        if not any(ref.artifact_id in profile_ids for ref in snapshot.data_profile_refs):
            return
        metric_ids = tuple(ref.metric_id for ref in snapshot.metric_definition_versions)
        allowed = (
            P0_SALES_DEFAULT_METRIC_IDS
            if any(
                ref.artifact_id == LF_SALES_PROFILE_REF.artifact_id
                for ref in snapshot.data_profile_refs
            )
            else LF_LOGISTICS_METRIC_IDS
        )
        rule_ids = tuple(metric for metric in metric_ids if metric in allowed)
        if not rule_ids or set(metric_ids) - set(allowed):
            raise PermissionError("data_query_rule_scope_unavailable")
        if rule_ids:
            self._require_current_rules(actor, str(uuid4()), rule_ids, "report_artifact")

    def _require_current_rules(self, actor, request_id, rule_ids, stage) -> None:
        if not rule_ids:
            return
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
    from app.application.access.authorized_scope_service import AuthorizedScopeService
    from app.application.query_routing.controlled_data_query_service import (
        ControlledDataQueryService,
    )
    from app.application.data_services.data_query_rule_service import DataQueryRuleService
    from app.application.access.effective_capability_service import EffectiveCapabilityService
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
    container.lf_detail_catalog = None
    container.lf_order_detail_execution = None
    container.data_query_model_access = None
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
    logistics_enabled = getattr(settings.flags, "controlled_logistics_data_v1", False)
    logistics_managed = logistics_enabled or rule_store.has_history(LF_LOGISTICS_METRIC_IDS)
    source_queries = {LF_SALES_SOURCE_ID: ("sales_amount_total_by_month", "sales_db")}
    if logistics_managed:
        source_queries[LF_LOGISTICS_SOURCE_ID] = (
            "shipment_count_by_outbound_month",
            "express_db",
        )
    profiles = {}
    for source_id, (query_id, _) in source_queries.items():
        try:
            profiles[source_id] = closure.published_profile(query_id)
        except Exception:
            # Missing optional source metadata must not stop unrelated RAG capabilities.
            profiles[source_id] = None
    provider_enabled = getattr(settings.flags, "sales_provider_v1", False)
    rules = published_sales_query_rules(profiles[LF_SALES_SOURCE_ID], provider=provider_enabled)
    if logistics_managed:
        rules += published_logistics_query_rules(
            profiles[LF_LOGISTICS_SOURCE_ID],
        )
    detail_enabled = getattr(settings.flags, "lf_order_shipment_detail_v1", False)
    container.lf_detail_catalog = detail_catalog() if detail_enabled else None
    if detail_enabled:
        from app.domain.db.lf_order_detail import PRODUCT_TREND

        for rule_id, source, title in (
            (SALES_DETAIL, LF_SALES_SOURCE_ID, "按买方和订单日期查销售订单"),
            (SHIPMENT_DETAIL, LF_LOGISTICS_SOURCE_ID, "按订单集合查关联运单"),
            (GRADE_DETAIL, LF_SALES_SOURCE_ID, "按销售订单号查产品牌号"),
            (PRODUCT_TREND, LF_SALES_SOURCE_ID, "按已核实牌号查月度销量（吨）"),
        ):
            if rule_id not in enabled_detail_rules(settings.flags):
                continue
            item = container.lf_detail_catalog.resolve(rule_id)
            profile = profiles[source]
            rules += (
                DataQueryRuleDefinition(
                    rule_id=rule_id,
                    source_id=source,
                    display_name=title,
                    metric_id="",
                    query_id=rule_id,
                    source_version=profile.profile_version if profile else "",
                    data_as_of=profile.data_as_of.isoformat() if profile else None,
                    definition_version_hash=canonical_sha256(
                        {
                            "sql": item.sql,
                            "columns": item.result_fields,
                            "slot": item.db_slot,
                            "profile": profile.content_hash if profile else None,
                            "access": "protected-super-admin.v1",
                        }
                    ),
                ),
            )
    container.driver_contact_executor = None
    container.driver_contact_closure = None
    if settings.flags.product_linkage_v1:
        from app.domain.db.driver_contact import DRIVER_CONTACT, driver_contact_catalog
        from app.infrastructure.db.factory import build_sql_executor

        contact_catalog = driver_contact_catalog()
        item = contact_catalog.resolve(DRIVER_CONTACT)
        profile = profiles[LF_LOGISTICS_SOURCE_ID]
        rules += (
            DataQueryRuleDefinition(
                rule_id=DRIVER_CONTACT,
                source_id=LF_LOGISTICS_SOURCE_ID,
                display_name="受控查看运单司机联系方式",
                metric_id="",
                query_id=DRIVER_CONTACT,
                source_version=profile.profile_version if profile else "",
                data_as_of=profile.data_as_of.isoformat() if profile else None,
                definition_version_hash=canonical_sha256(
                    {
                        "sql": item.sql,
                        "columns": item.result_fields,
                        "profile": profile.content_hash if profile else None,
                        "access": "protected-super-admin.contact.v1",
                    }
                ),
            ),
        )
        container.driver_contact_executor = build_sql_executor(
            settings, app_config, query_catalog=contact_catalog
        )
        container.driver_contact_closure = closure
    period_provider = None
    period_ready = {}
    if getattr(settings.flags, "period_data_snapshots_v1", False):
        from app.domain.analytics.period_dataset import PERIOD_RULES
        from app.infrastructure.db.period_metrics_provider import PeriodMetricsProvider

        try:
            period_provider = PeriodMetricsProvider(settings)
        except (ValueError, TypeError, OSError):
            import logging

            logging.getLogger(__name__).warning(
                "Period business endpoint configuration is unavailable"
            )
        for rule_id, (title, source, subject, unit) in PERIOD_RULES.items():
            if source == LF_LOGISTICS_SOURCE_ID and not logistics_enabled:
                continue
            period_ready[rule_id] = period_provider is not None
            rules += (
                DataQueryRuleDefinition(
                    rule_id=rule_id,
                    source_id=source,
                    display_name=title,
                    metric_id=rule_id,
                    query_id=rule_id,
                    source_version=settings.period_provider_binding,
                    definition_version_hash=canonical_sha256(
                        {
                            "contract": "period-query.v1",
                            "binding": settings.period_provider_binding,
                            "endpoint": settings.period_provider_url,
                            "rule": rule_id,
                            "subject": subject,
                            "unit": unit,
                        }
                    ),
                ),
            )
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

    def source_ready(source_id):
        query_id, slot_name = source_queries[source_id]
        if provider_enabled and source_id == LF_SALES_SOURCE_ID:
            return bool(
                source_id in source_ids
                and profiles[source_id] is not None
                and getattr(container, "sales_provider_client", None) is not None
            )
        slot = app_config.databases.get(slot_name)
        if slot_name == "express_db" and not logistics_enabled:
            return False
        configured = bool(
            source_id in source_ids
            and profiles[source_id] is not None
            and slot is not None
            and slot.enabled
            and slot.is_complete
            and slot.readonly
            and supports_governed_database_execution(slot.driver)
            and container.governed_analytics_chat_primary is not None
        )
        if not configured:
            return False
        try:
            closure.published_profile(query_id)
        except Exception:
            return False
        return True

    container.data_query_rule_service = DataQueryRuleService(
        rule_store,
        grants,
        resolver,
        rules=rules,
        source_ready=source_ready,
        rule_readiness={
            **{
                r.rule_id: False
                for r in rules
                if provider_enabled
                and r.source_id == LF_SALES_SOURCE_ID
                and r.rule_id != "sales_amount_total"
            },
            **{
                r.rule_id: period_ready[r.rule_id]
                and r.source_id in source_ids
                and container.governed_analytics_chat_primary is not None
                for r in rules
                if r.rule_id in period_ready
            },
        },
    )
    container.data_query_audit = rule_store.record_access
    identities = IdentityStore(sessions)
    access = CurrentDataQueryRuleAccess(
        identities=identities,
        capabilities=EffectiveCapabilityService(identities),
        rules=container.data_query_rule_service,
        record_access=container.data_query_audit,
        logistics_managed=logistics_managed,
    )
    container.data_query_model_access = access
    if period_provider is not None and container.governed_analytics_chat_primary is not None:
        from app.application.execution.period_snapshot_query import PeriodSnapshotQuery
        from app.infrastructure.persistence.period_snapshot_store import PeriodSnapshotStore

        container.governed_analytics_chat_primary.attach_period_query(
            PeriodSnapshotQuery(
                period_provider,
                PeriodSnapshotStore(sessions),
                settings.canonical_organization_id,
                lambda: datetime.now(UTC),
                access.require_period,
            )
        )
    if detail_enabled:
        from app.application.execution.lf_order_detail_execution import LfOrderDetailExecution
        from app.infrastructure.db.factory import build_sql_executor

        container.lf_order_detail_execution = LfOrderDetailExecution(
            container.lf_detail_catalog,
            build_sql_executor(settings, app_config, query_catalog=container.lf_detail_catalog),
            access,
            closure,
            relation_provider=container.association_runtime.result_relations
            if getattr(container, "association_runtime", None)
            else None,
        )
        container.goal_routing_service.lf_detail_rule_access = access.require_detail
        container.goal_routing_service.product_linkage_enabled = settings.flags.product_linkage_v1
        container.goal_routing_service.attachment_shipment_continuation_enabled = (
            settings.flags.attachment_shipment_continuation_v1
        )
        if settings.flags.attachment_shipment_continuation_v1:
            container.route_clarification_service.shipment_pending_access = (
                container.route_plan_service.revalidate_pending_shipment
            )
    # Persisted restrictions survive a rollout switch being turned off.
    if container.governed_analytics_chat_primary is not None and (
        settings.flags.data_query_rule_access_v1 or history
    ):
        container.governed_analytics_chat_primary.attach_query_access_guard(access)
        container.governed_analytics_tool.attach_query_access_guard(access.require_tool_input)
        if getattr(container, "goal_descriptive_analytics_tool", None) is not None:
            container.goal_descriptive_analytics_tool.attach_query_access_guard(access)
    if settings.flags.data_query_rule_access_v1 or history:
        routing = getattr(container, "goal_routing_service", None)
        if routing is not None:
            routing.attach_data_query_rule_guard(
                lambda envelope, rule_ids: access(envelope, rule_ids, stage="routing"),
                enable_single_lf_projection=(
                    settings.flags.data_query_rule_access_v1
                    and settings.flags.sales_logistics_analytics_v1
                ),
                enable_logistics_projection=logistics_enabled,
                goal_analytics_available=getattr(container, "goal_descriptive_analytics_tool", None)
                is not None,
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
