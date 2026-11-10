"""Empty actor resource projections never authorize a knowledge Goal."""

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.domain.agent_run.registry import SourceRegistration
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests.test_authorized_scope_grant import NOW, _envelope, _registry, _resolved


def _empty_knowledge_source():
    return SourceRegistration(
        source_id="empty-kb-capability", source_type="knowledge", status="enabled"
    )


@pytest.mark.parametrize("selection_mode", ["auto", "all_authorized"])
def test_empty_enabled_registration_does_not_grant_knowledge(selection_mode):
    registry = _registry().model_copy(update={"sources": [_empty_knowledge_source()]})
    grant = AuthorizedScopeService(registry).authorize(
        envelope=_envelope(requested_resources=RequestedResources(selection_mode=selection_mode)),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="empty-projection",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.authorized_goal_types == grant.authorized_source_ids == ()
    assert grant.knowledge_base_ids == grant.document_ids == grant.attachment_refs == ()


@pytest.mark.parametrize("selection_mode", ["auto", "all_authorized"])
def test_empty_registration_is_excluded_when_another_source_has_resources(selection_mode):
    registry = _registry()
    registry = registry.model_copy(
        update={"sources": [*registry.sources, _empty_knowledge_source()]}
    )
    grant = AuthorizedScopeService(registry).authorize(
        envelope=_envelope(requested_resources=RequestedResources(selection_mode=selection_mode)),
        goal_types=("knowledge.question_answer",),
        resolved=_resolved(),
        grant_id="nonempty-projection",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "full"
    assert grant.authorized_source_ids == ("kb_default",)
    assert grant.knowledge_base_ids == ("kb-default",)
    assert grant.document_ids == ("doc-public",)


@pytest.mark.parametrize("composite", [False, True])
def test_missing_knowledge_scope_does_not_remove_valid_database_authority(composite):
    registry = _registry().model_copy(
        update={
            "sources": [
                _empty_knowledge_source(),
                SourceRegistration(
                    source_id="sales_db",
                    source_type="analytics",
                    status="enabled",
                    capabilities={"governed_database_lookup"},
                ),
            ]
        }
    )
    goals = (
        ("business.order.lookup", "knowledge.question_answer")
        if composite
        else ("business.order.lookup",)
    )
    grant = AuthorizedScopeService(
        registry,
        record_query_source_bindings={"sales_order": "sales_db"},
    ).authorize(
        envelope=_envelope(),
        goal_types=goals,
        resolved=_resolved(),
        grant_id="database-projection",
        issued_at=NOW,
        record_query_type="sales_order",
    )

    assert grant.scope_outcome == ("partial" if composite else "full")
    assert grant.authorized_goal_types == ("business.order.lookup",)
    assert grant.authorized_source_ids == ("sales_db",)
    assert grant.authorized_capability_ids == ("business_lookup",)
    assert grant.limitation_codes == (("AUTHORIZED_GOALS_LIMITED",) if composite else ())
