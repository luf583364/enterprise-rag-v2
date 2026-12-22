"""Rule lifecycle and source/rule intersection over canonical resource grants."""

from collections.abc import Callable

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.domain.identity.resource_authorization import ResourceGrantSourceKind
from app.domain.analytics.period_dataset import PERIOD_METRIC_RULES
from app.domain.db.lf_order_detail import PROTECTED_DETAIL_RULES
from app.domain.knowledge_base.access_grants import (
    KnowledgeBaseGovernanceValidationError,
    ResourceType,
)
from app.schemas.data_query_rules import DataQueryRuleDefinition, DataQueryRuleResponse


def _authorized(rule, authorization) -> bool:
    allowed_rules = authorization.data_query_rule_ids()
    if (
        rule.source_id not in authorization.database_source_ids()
        or rule.rule_id not in allowed_rules
        or any(dep not in allowed_rules for dep in PERIOD_METRIC_RULES.get(rule.rule_id, ()))
    ):
        return False
    if rule.rule_id not in PROTECTED_DETAIL_RULES:
        return True
    required = {
        (ResourceType.DATABASE_SOURCE, rule.source_id),
        (ResourceType.DATA_QUERY_RULE, rule.rule_id),
    }
    protected = {
        (item.resource_type, item.resource_id)
        for item in authorization.authorized_resources
        if any(
            source.source_kind == ResourceGrantSourceKind.SUPER_ADMIN_ROLE
            for source in item.sources
        )
    }
    return required <= protected


class DataQueryRuleService:
    def __init__(
        self,
        rule_store,
        grant_store,
        resource_resolver,
        *,
        rules: tuple[DataQueryRuleDefinition, ...],
        source_ready: Callable[[str], bool],
        rule_readiness: dict[str, bool] | None = None,
    ) -> None:
        if len({rule.rule_id for rule in rules}) != len(rules):
            raise ValueError("duplicate_data_query_rule")
        self._store = rule_store
        self._grants = grant_store
        self._resolver = resource_resolver
        self._rules = {rule.rule_id: rule for rule in rules}
        self._source_ready = source_ready
        self._rule_readiness = rule_readiness or {}

    def _ready(self, rule):
        if rule.rule_id in self._rule_readiness:
            return self._rule_readiness[rule.rule_id]
        return self._source_ready(rule.source_id)

    def list_rules(
        self, *, actor: AuthorizationContext, management: bool = False
    ) -> tuple[DataQueryRuleResponse, ...]:
        self._require(
            actor, "authorization.grant.read" if management else "business.analytics.execute"
        )

        authorization = self._resolver.resolve(actor_id=actor.actor_id)
        return tuple(
            self._response(rule, authorization)
            for rule in self._rules.values()
            if management or _authorized(rule, authorization)
        )

    @property
    def registered_rule_ids(self) -> tuple[str, ...]:
        return tuple(self._rules)

    def require_query(
        self, *, actor: AuthorizationContext, rule_id: str, expected_revision: int | None = None
    ) -> DataQueryRuleResponse:
        self._require(actor, "business.analytics.execute")
        authorization = self._resolver.resolve(actor_id=actor.actor_id)
        rule = self._rules.get(rule_id)
        if rule is None or not _authorized(rule, authorization):
            raise PermissionError("data_query_rule_forbidden")
        result = self._response(rule, authorization)
        if expected_revision is not None and expected_revision != result.revision:
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_revision_conflict")
        if not result.can_execute:
            raise KnowledgeBaseGovernanceValidationError(result.reason_code)
        return result

    def set_state(
        self,
        *,
        actor: AuthorizationContext,
        rule_id: str,
        enabled: bool,
        expected_revision: int,
        definition_hash: str,
        reason: str,
    ) -> DataQueryRuleResponse:
        self._require(actor, "authorization.grant.manage")
        rule = self._rule(rule_id)
        if definition_hash != rule.definition_hash:
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_definition_conflict")
        if enabled and not self._ready(rule):
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_not_ready")
        self._store.set_state(
            rule_id=rule_id,
            enabled=enabled,
            definition_hash=definition_hash,
            expected_revision=expected_revision,
            actor_id=actor.actor_id,
            reason=reason,
        )
        return self._response(rule, self._resolver.resolve(actor_id=actor.actor_id))

    def list_grants(self, *, actor: AuthorizationContext, rule_id: str):
        self._require(actor, "authorization.grant.read")
        self._rule(rule_id)
        return self._grants.list_grants(rule_id, resource_type=ResourceType.DATA_QUERY_RULE)

    def upsert_grant(self, *, actor: AuthorizationContext, rule_id: str, **values):
        self._require(actor, "authorization.grant.manage")
        self._rule(rule_id)
        if rule_id in PROTECTED_DETAIL_RULES:
            raise KnowledgeBaseGovernanceValidationError("data_query_detail_protected_role_only")
        if values.get("expected_revision") is None:
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_grant_revision_required")
        return self._grants.upsert_grant(
            rule_id, actor_id=actor.actor_id, resource_type=ResourceType.DATA_QUERY_RULE, **values
        )

    def set_grant_status(
        self, *, actor: AuthorizationContext, rule_id: str, grant_id: str, **values
    ):
        self._require(actor, "authorization.grant.manage")
        self._rule(rule_id)
        return self._grants.set_grant_status(
            rule_id,
            grant_id,
            actor_id=actor.actor_id,
            resource_type=ResourceType.DATA_QUERY_RULE,
            **values,
        )

    def _rule(self, rule_id):
        if rule_id not in self._rules:
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_not_registered")
        return self._rules[rule_id]

    def _response(self, rule, authorization):
        state = self._store.get_state(rule.rule_id)
        current = state is None or state["definition_hash"] == rule.definition_hash
        enabled = bool(state["enabled"]) if state else True
        dependencies = PERIOD_METRIC_RULES.get(rule.rule_id, ())
        parents = [self._rules[key] for key in dependencies if key in self._rules]
        current = current and len(parents) == len(dependencies)
        for parent in parents:
            parent_state = self._store.get_state(parent.rule_id)
            if parent_state is not None:
                enabled = enabled and bool(parent_state["enabled"])
                current = current and parent_state["definition_hash"] == parent.definition_hash
        source_ready = bool(self._ready(rule))
        ready = source_ready and current
        authorized = _authorized(rule, authorization)
        reason = (
            "allowed"
            if authorized and ready and enabled
            else "data_query_rule_forbidden"
            if not authorized
            else "data_query_rule_definition_conflict"
            if not current
            else "data_query_rule_not_ready"
            if not ready
            else "data_query_rule_disabled"
        )
        return DataQueryRuleResponse(
            rule_id=rule.rule_id,
            source_id=rule.source_id,
            display_name=rule.display_name,
            metric_id=rule.metric_id,
            rule_version=rule.rule_version,
            definition_hash=rule.definition_hash,
            enabled=enabled,
            ready=ready,
            source_ready=source_ready,
            revision=state["revision"] if state else 0,
            can_execute=authorized and ready and enabled,
            reason_code=reason,
            source_version=rule.source_version,
            data_as_of=rule.data_as_of,
        )

    @staticmethod
    def _require(actor, key):
        if (
            actor.credential_kind
            not in (
                ("auth_session", "persisted_actor")
                if key == "business.analytics.execute"
                else ("auth_session",)
            )
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability(key)
        ):
            raise PermissionError("current session capability required")
