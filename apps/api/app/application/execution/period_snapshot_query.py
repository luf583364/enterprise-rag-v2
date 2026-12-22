"""Conditional aggregate fetch for a fully authorized structured analytics node."""

from datetime import timedelta
from typing import Protocol

import anyio

from app.domain.analytics.period_dataset import (
    PERIOD_RULES,
    PeriodOutsideCoverage,
    PeriodReceipt,
    StoredPeriodSnapshot,
)
from app.domain.query_routing.hashing import canonical_sha256


class PeriodProvider(Protocol):
    binding: str

    async def fetch(self, payload: dict) -> PeriodReceipt: ...


class PeriodVerificationFailed(RuntimeError):
    code = "period_verification_failed"

    def __init__(self, verified_at=None, *, code="period_verification_failed"):
        self.code = code
        super().__init__(self.code)
        self.verified_at = verified_at


class PeriodSnapshotQuery:
    def __init__(self, provider: PeriodProvider, store, organization_id, clock, current_rule):
        self.provider = provider
        self.store = store
        self.organization_id = organization_id
        self.clock = clock
        self.current_rule = current_rule

    async def execute(self, envelope, route, grant):
        request = envelope.data_query
        source_id = PERIOD_RULES[request.rule_id][1]
        request_id = envelope.request_context.request_id
        if (
            grant.authorization_mode != "enforce"
            or grant.scope_outcome != "full"
            or grant.actor_id != envelope.actor_context.actor_id
            or grant.request_id != request_id
            or grant.trace_id != envelope.request_context.trace_id
            or grant.workspace != "business"
            or route.disposition != "proceed"
            or grant.authorized_source_ids != (source_id,)
            or "descriptive_analytics" not in grant.authorized_capability_ids
            or grant.authorization_revision != envelope.actor_context.authorization_revision
            or route.scope.authorized_scope_grant_ref != grant.to_ref()
            or route.request_ref.query_envelope_hash != canonical_sha256(envelope)
            or len(route.goals) != 1
            or route.goals[0].objective != request.rule_id
            or route.goals[0].goal_type != "business.descriptive_analysis"
        ):
            raise PermissionError("period_scope_mismatch")

        def authority():
            now = self.clock()
            if (
                not grant.issued_at
                <= now
                < min(grant.expires_at, grant.authorization_revalidate_at or grant.expires_at)
            ):
                raise PermissionError("period_scope_expired")
            rule = self.current_rule(envelope, request.rule_id)
            if rule.definition_hash != request.definition_hash or rule.source_id != source_id:
                raise PermissionError("period_rule_changed")
            return rule.revision

        revision = authority()
        selection = {
            "query": request.model_dump(mode="json"),
            "source_id": source_id,
            "binding": self.provider.binding,
            "organization_id": self.organization_id,
            "actor_id": grant.actor_id,
            "workspace": grant.workspace,
            "authorization_revision": grant.authorization_revision,
            "rule_revision": revision,
            "entities": list(grant.authorized_entity_ids),
            "row_policies": list(grant.row_policy_refs),
            "field_policies": list(grant.field_policy_refs),
            "timezone": envelope.query_input.timezone,
            "runtime": envelope.runtime_snapshot.model_dump(mode="json"),
            "profile_version": grant.data_profile_version,
            "source_binding_version": grant.source_binding_version,
        }
        key = canonical_sha256(selection)
        started = self.clock()
        version, previous = self.store.read(key, started)
        conditional = previous and previous.created_at + timedelta(days=1) > started + timedelta(
            seconds=10
        )
        payload = dict(
            schema_version="period-query.v1",
            request_id=request_id,
            trace_id=grant.trace_id,
            node_id=route.goals[0].goal_id,
            selection=selection,
            selection_hash=key,
            expires_at=min(
                grant.expires_at,
                grant.authorization_revalidate_at or grant.expires_at,
                self.clock() + timedelta(seconds=10),
            ).isoformat(),
            known_hash=previous.content_hash if conditional else None,
            known_version=previous.data_version if conditional else None,
        )
        try:
            with anyio.fail_after(10):
                receipt = await self.provider.fetch(payload)
            data = receipt.evidence(request, key, request_id, previous if conditional else None)
        except (PermissionError, PeriodOutsideCoverage):
            raise
        except Exception as exc:
            if authority() != revision:
                raise PermissionError("period_rule_changed") from None
            code = PeriodVerificationFailed.code
            if isinstance(exc, TimeoutError):
                code = "period_source_timeout"
            elif isinstance(exc, ConnectionError):
                code = "period_source_unavailable"
            raise PeriodVerificationFailed(
                previous.verified_at if previous else None, code=code
            ) from exc
        if authority() != revision:
            raise PermissionError("period_rule_changed")
        now = self.clock()
        if receipt.data_as_of > now or previous and receipt.data_as_of < previous.data_as_of:
            raise PeriodVerificationFailed()
        reused = bool(
            previous
            and previous.created_at + timedelta(days=1) > now
            and previous.content_hash == receipt.content_hash
            and previous.data_version == receipt.data_version
        )
        if receipt.outcome == "unchanged" and not reused:
            raise PeriodVerificationFailed()
        snapshot = StoredPeriodSnapshot(
            data=previous.data if reused else data,
            data_as_of=receipt.data_as_of,
            content_hash=receipt.content_hash,
            data_version=receipt.data_version,
            created_at=previous.created_at if reused else now,
            verified_at=now,
        )
        self.store.publish(key, version, snapshot)
        state = "reused" if reused else "updated" if previous else "created"
        return snapshot, receipt, state
