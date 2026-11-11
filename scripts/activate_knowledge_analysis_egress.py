"""Activate knowledge-analysis egress for already approved test documents.

The command intentionally derives its source set from active, exact-version
document embedding grants.  It never broadens the source set and only mirrors
those grants to the currently published knowledge-analysis binding when both
purposes use the same governed destination revision.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from uuid import uuid4

from app.application.bootstrap.container import get_container
from app.application.access.effective_capability_service import EffectiveCapabilityService
from app.application.model_access.model_access_runtime import ModelAccessRuntime
from app.application.observability.runtime_snapshot_provider import _version
from app.core.app_config import get_app_config
from app.core.config import get_settings
from app.domain.identity.models import UserStatus
from app.domain.network_policy.contracts import (
    EgressGrantCreateV1,
    PurposeDestinationBindingV1,
    ScopedEgressGrantV1,
)
from app.infrastructure.model_access_secrets import ModelAccessCipher
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    SQLiteModelAccessStore,
)
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)


SOURCE_PURPOSE = "embedding"
TARGET_PURPOSE = "knowledge_analysis"
ACTIVATION_REASON = (
    "Owner approved test-stage cloud processing; mirrored from the active exact-version "
    "embedding grant for governed knowledge analysis."
)


@dataclass(frozen=True, slots=True)
class KnowledgeAnalysisGrantPlan:
    payloads: tuple[EgressGrantCreateV1, ...]
    source_count: int
    already_active_count: int


def plan_knowledge_analysis_grants(
    grants: tuple[ScopedEgressGrantV1, ...],
    binding: PurposeDestinationBindingV1,
) -> KnowledgeAnalysisGrantPlan:
    """Return missing exact-version grants for the published analysis binding."""

    if binding.purpose != TARGET_PURPOSE or binding.network_mode != "connected":
        raise ValueError("a connected knowledge-analysis binding is required")

    active = tuple(item for item in grants if item.status == "ACTIVE")
    existing = {
        (
            item.source_kind,
            item.source_id,
            item.source_version,
            item.content_hash,
            item.destination_id,
            item.destination_revision,
            item.purpose,
        )
        for item in active
    }
    sources = {
        (item.source_id, item.source_version, item.content_hash)
        for item in active
        if item.source_kind == "document"
        and item.purpose == SOURCE_PURPOSE
        and item.destination_id == binding.destination_id
        and item.destination_revision == binding.destination_revision
    }
    payloads = []
    already_active = 0
    for source_id, source_version, content_hash in sorted(sources):
        key = (
            "document",
            source_id,
            source_version,
            content_hash,
            binding.destination_id,
            binding.destination_revision,
            TARGET_PURPOSE,
        )
        if key in existing:
            already_active += 1
            continue
        payloads.append(
            EgressGrantCreateV1(
                source_kind="document",
                source_id=source_id,
                source_version=source_version,
                content_hash=content_hash,
                destination_id=binding.destination_id,
                destination_revision=binding.destination_revision,
                purpose=TARGET_PURPOSE,
                reason=ACTIVATION_REASON,
            )
        )
    return KnowledgeAnalysisGrantPlan(
        payloads=tuple(payloads),
        source_count=len(sources),
        already_active_count=already_active,
    )


def _all_grants(
    store: SQLiteNetworkPolicyStore, scope: NetworkPolicyScope
) -> tuple[ScopedEgressGrantV1, ...]:
    grants: list[ScopedEgressGrantV1] = []
    cursor = None
    while True:
        page = store.list_grants(scope, source_kind="document", limit=100, cursor=cursor)
        grants.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return tuple(grants)


def activate(*, actor_id: str, apply: bool) -> dict[str, object]:
    settings = get_settings()
    app_config = get_app_config()
    container = get_container()
    if settings.persistence_backend != "sqlite" or container.state_sessions is None:
        raise RuntimeError("durable sqlite application state is required")

    actor = EffectiveCapabilityService(IdentityStore(container.state_sessions)).resolve_actor(
        actor_id
    )
    if (
        actor.user_status is not UserStatus.ACTIVE
        or not actor.has_capability("network.egress_grant.manage")
    ):
        raise PermissionError("network.egress_grant.manage is required")

    profile_id = str(app_config.analytics.get("source_profile") or "smoke")
    model_store = SQLiteModelAccessStore(
        container.state_sessions,
        ModelAccessCipher(
            settings.model_access_encryption_key.get_secret_value(),
            settings.model_access_encryption_key_id,
        ),
    )
    models = ModelAccessRuntime(
        model_store,
        ModelAccessScope(settings.canonical_organization_id, profile_id),
        settings.model_access_destinations,
    )
    snapshot = models.freeze()
    connection, _model, _purpose = snapshot.model_binding(TARGET_PURPOSE, "cloud")
    models.destination(connection)
    binding = next(
        item
        for item in snapshot.policy_bindings("cloud")
        if item.purpose == TARGET_PURPOSE
    )
    data_profile_version = _version(
        "data-profile",
        {
            "source_profile": str(app_config.analytics.get("source_profile") or "").strip(),
            "source_name": app_config.analytics.get("source_name"),
            "source_limitations": app_config.analytics.get("source_limitations", []),
        },
    )
    scope = NetworkPolicyScope(
        settings.canonical_organization_id,
        data_profile_version,
    )
    network_store = SQLiteNetworkPolicyStore(container.state_sessions)
    plan = plan_knowledge_analysis_grants(_all_grants(network_store, scope), binding)
    created = []
    if apply:
        request_id = f"knowledge-analysis-egress-{uuid4().hex}"
        for payload in plan.payloads:
            created.append(
                network_store.create_grant(
                    scope,
                    payload,
                    actor_id=actor.actor_id,
                    request_id=request_id,
                    trace_id=request_id,
                ).grant_id
            )
    return {
        "mode": "apply" if apply else "dry-run",
        "workspace_id": scope.workspace_id,
        "data_profile_version": scope.data_profile_version,
        "model_access_release_id": snapshot.release.release_id,
        "destination_id": binding.destination_id,
        "destination_revision": binding.destination_revision,
        "source_count": plan.source_count,
        "already_active_count": plan.already_active_count,
        "pending_count": len(plan.payloads),
        "created_count": len(created),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--actor-id", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(activate(actor_id=args.actor_id, apply=args.apply), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
