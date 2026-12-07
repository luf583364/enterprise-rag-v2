from datetime import UTC, datetime, timedelta

import pytest

from app.application.execution.authorized_resource_catalog import (
    AuthorizedResourceCatalog,
    ResourceCatalogError,
)
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 7, 30, 9, 0, tzinfo=UTC)


def _grant(
    *,
    knowledge_base_ids: tuple[str, ...] = ("kb-contract", "kb-procurement"),
    authorized_source_ids: tuple[str, ...] = ("knowledge-main",),
    scope_outcome: str = "full",
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="req-1",
        trace_id="req-1",
        actor_id="actor-1",
        role="viewer",
        workspace="knowledge",
        capability_registry_version="capability-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=(("knowledge.question_answer",) if scope_outcome != "denied" else ()),
        authorized_capability_ids=(("knowledge_search",) if scope_outcome != "denied" else ()),
        authorized_source_ids=(authorized_source_ids if scope_outcome != "denied" else ()),
        knowledge_base_ids=(knowledge_base_ids if scope_outcome != "denied" else ()),
        scope_outcome=scope_outcome,
        denied_reason_codes=(("SCOPE_NOT_AVAILABLE",) if scope_outcome == "denied" else ()),
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def _registry() -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "sources": [
                {
                    "source_id": "knowledge-main",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": [
                        "kb-contract",
                        "kb-hr",
                        "kb-procurement",
                    ],
                },
                {
                    "source_id": "knowledge-hidden",
                    "source_type": "knowledge",
                    "status": "enabled",
                    "knowledge_base_ids": ["kb-hidden"],
                },
            ]
        }
    )


def _kb(kb_id: str, name: str) -> KnowledgeBase:
    return KnowledgeBase(
        kb_id=kb_id,
        name=name,
        owner_actor_id="must-not-leak",
        owner_display_name="must-not-leak",
        collection_name=f"physical-{kb_id}",
        created_at=NOW,
        updated_at=NOW,
    )


def test_catalog_projects_only_scope_grant_knowledge_bases() -> None:
    descriptors = AuthorizedResourceCatalog().build(
        grant=_grant(),
        registry=_registry(),
        knowledge_bases=(
            _kb("kb-contract", "合同制度"),
            _kb("kb-hr", "人事制度"),
            _kb("kb-procurement", "采购制度"),
            _kb("kb-hidden", "隐藏制度"),
        ),
        release_id="release-1",
        index_versions_by_kb={
            "kb-contract": "contract-v3",
            "kb-procurement": "procurement-v2",
        },
    )

    assert tuple(item.resource_id for item in descriptors) == (
        "kb-contract",
        "kb-procurement",
    )
    assert {item.source_id for item in descriptors} == {"knowledge-main"}
    assert descriptors[0].index_version == "contract-v3"
    assert descriptors[0].capability_ids == ("knowledge_text_search",)
    projection = str([item.model_dump() for item in descriptors])
    assert "must-not-leak" not in projection
    assert "physical-" not in projection
    assert "kb-hidden" not in projection


def test_primary_catalog_excludes_resources_without_an_active_index_version() -> None:
    descriptors = AuthorizedResourceCatalog().build(
        grant=_grant(),
        registry=_registry(),
        knowledge_bases=(
            _kb("kb-contract", "合同制度"),
            _kb("kb-procurement", "采购制度"),
        ),
        release_id="release-1",
        index_versions_by_kb={
            "kb-contract": "contract-v3",
            "kb-procurement": "unavailable",
        },
        require_active_index_versions=True,
    )

    assert tuple(item.resource_id for item in descriptors) == ("kb-contract",)


def test_primary_catalog_fails_closed_when_every_index_is_unavailable() -> None:
    with pytest.raises(ResourceCatalogError, match="RESOURCE_CATALOG_INDEX_NOT_READY"):
        AuthorizedResourceCatalog().build(
            grant=_grant(),
            registry=_registry(),
            knowledge_bases=(
                _kb("kb-contract", "合同制度"),
                _kb("kb-procurement", "采购制度"),
            ),
            release_id="release-1",
            index_versions_by_kb={
                "kb-contract": "unavailable",
                "kb-procurement": "unavailable",
            },
            require_active_index_versions=True,
        )


def test_catalog_fails_closed_when_grant_source_does_not_bind_kb() -> None:
    descriptors = AuthorizedResourceCatalog().build(
        grant=_grant(authorized_source_ids=("knowledge-hidden",)),
        registry=_registry(),
        knowledge_bases=(_kb("kb-contract", "合同制度"),),
        release_id="release-1",
    )

    assert descriptors == ()


def test_denied_grant_cannot_build_a_catalog() -> None:
    with pytest.raises(ResourceCatalogError, match="RESOURCE_CATALOG_SCOPE_DENIED"):
        AuthorizedResourceCatalog().build(
            grant=_grant(scope_outcome="denied"),
            registry=_registry(),
            knowledge_bases=(),
            release_id="release-1",
        )


def test_duplicate_logical_kb_ids_are_rejected() -> None:
    with pytest.raises(ResourceCatalogError, match="RESOURCE_CATALOG_DUPLICATE_KB"):
        AuthorizedResourceCatalog().build(
            grant=_grant(knowledge_base_ids=("kb-contract",)),
            registry=_registry(),
            knowledge_bases=(
                _kb("kb-contract", "合同制度"),
                _kb("kb-contract", "合同制度副本"),
            ),
            release_id="release-1",
        )
