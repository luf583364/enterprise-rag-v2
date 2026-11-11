"""Report reads recheck current metadata without executing an order query."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.reporting.goal_report_artifact_scope_checker import (
    CurrentGoalReportArtifactScopeChecker,
)
from app.application.access.database_query_access import DatabaseQueryAccessDenied
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.domain.knowledge_base.errors import KnowledgeBaseReleaseError
from app.domain.knowledge_base.ports import KnowledgeBaseDocumentAdmissionState
from app.domain.reporting.goal_report_artifact import GoalReportSnapshotV1
from app.tests.test_goal_database_query_access import NOW, _case
from app.tests.test_goal_report_html_artifact import report_case
from app.tests.test_goal_report_catalog_artifact import catalog_report_case
from app.tests.test_multi_goal_document_authorization import _registry_for_documents


class _Forbidden:
    def __getattr__(self, name):
        raise AssertionError(f"unexpected source operation: {name}")


async def _order_checker(tmp_path):
    request, actor, service, _, _, _, engine = await report_case(tmp_path)
    _, _, tool, state, _, _ = _case(two_orders=True, include_report=True)
    actor = replace(actor, capability_keys=actor.capability_keys | {"business.analytics.execute"})
    state.actor = actor
    state.resources.knowledge_base_ids = lambda: ()
    state.runtime = request.runtime_snapshot
    state.factory = tool._factory
    identity = state.factory.access_factory.identity_reader
    identity.get_primary_department = lambda _actor_id: None
    checker = CurrentGoalReportArtifactScopeChecker(
        effective_capability_service=SimpleNamespace(resolve_actor=lambda _actor_id: state.actor),
        identity_reader=identity,
        resource_reader=state.factory.access_factory.resource_reader,
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _context: state.runtime),
        registry_provider=SimpleNamespace(snapshot=lambda _context: state.registry),
        snapshot_source=_Forbidden(),
        document_reader=_Forbidden(),
        catalog=state.factory.access_factory.catalog,
        databases=state.factory.databases,
        clock=lambda: state.now,
    )
    return (
        request,
        GoalReportSnapshotV1.freeze(request, frozen_at=NOW),
        actor,
        checker,
        state,
        service,
        engine,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("action", ["report.generate", "report.read", "report.export"])
async def test_current_order_authority_allows_metadata_only_report_access(tmp_path, action):
    _, snapshot, actor, checker, _, _, engine = await _order_checker(tmp_path)
    try:
        checker.require_current_scope(actor=actor, snapshot=snapshot, action=action)
    finally:
        engine.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault",
    [
        "revision",
        "role",
        "business_capability",
        "report_capability",
        "session",
        "runtime",
        "source",
        "catalog",
        "config",
        "database_acl",
        "user",
    ],
)
async def test_order_report_scope_checker_refuses_revocation_and_current_changes(tmp_path, fault):
    request, snapshot, actor, checker, state, _, engine = await _order_checker(tmp_path)
    if fault == "revision":
        state.actor = replace(
            state.actor, authorization_revision=state.actor.authorization_revision + 1
        )
    elif fault == "role":
        state.actor = replace(state.actor, role_keys=())
    elif fault.endswith("capability"):
        capability = (
            "business.analytics.execute" if fault == "business_capability" else "report.read"
        )
        state.actor = replace(
            state.actor, capability_keys=state.actor.capability_keys - {capability}
        )
        actor = state.actor
    elif fault == "session":
        state.session.revoked_at = NOW
    elif fault == "runtime":
        state.runtime = type(request.runtime_snapshot).model_validate(
            request.runtime_snapshot.model_dump() | {"configuration_version": "changed"}
        )
    elif fault == "source":
        state.registry = state.registry.model_copy(update={"sources": ()})
    elif fault == "catalog":
        checker.catalog = SimpleNamespace(match=lambda _slots: None)
    elif fault == "config":
        checker.databases = {}
    elif fault == "database_acl":
        state.databases = ()
    else:
        state.user.is_active = False
    try:
        with pytest.raises((PermissionError, DatabaseQueryAccessDenied)):
            checker.require_current_scope(actor=actor, snapshot=snapshot, action="report.read")
    finally:
        engine.dispose()


@pytest.mark.anyio
async def test_original_grant_expiry_keeps_current_authorized_immutable_report_download(tmp_path):
    request, snapshot, actor, checker, state, service, engine = await _order_checker(tmp_path)
    service._goal_report_artifacts._checker = checker
    try:
        result = service.create_goal_report_html(request, actor)
        assert result.outcome == "ready"
        state.now = request.composite.grant.expires_at + timedelta(seconds=1)
        assert state.now < state.session.expires_at
        checker.require_current_scope(actor=actor, snapshot=snapshot, action="report.export")
        downloaded = service.read_goal_report_html(
            result.artifact.report_snapshot_id, actor, action="report.export"
        )
        assert downloaded.snapshot == snapshot and downloaded.artifact == result.artifact
    finally:
        engine.dispose()


async def _catalog_checker():
    request, _, source, _ = await catalog_report_case()
    grant, original = request.composite.grant, request.actor_context
    actor = AuthorizationContext(
        actor_id=grant.actor_id,
        actor_username="synthetic-actor",
        user_status=UserStatus.ACTIVE,
        role_keys=(grant.role,),
        capability_keys=frozenset(
            {"report.generate", "report.read", "report.export", "knowledge.query.execute"}
        ),
        authorization_revision=grant.authorization_revision,
    )
    state = SimpleNamespace(
        now=NOW + timedelta(seconds=6),
        resources=grant.knowledge_base_ids,
        inspected=[],
        disabled=None,
        source=source,
    )

    def document_state(kb_id, document_id):
        state.inspected.append((kb_id, document_id))
        return KnowledgeBaseDocumentAdmissionState(
            kb_id=kb_id,
            document_id=document_id,
            kb_status="active",
            migration_state="release_v1",
            kb_emergency_disabled=False,
            document_status="active",
            document_emergency_disabled=document_id == state.disabled,
        )

    checker = CurrentGoalReportArtifactScopeChecker(
        effective_capability_service=SimpleNamespace(resolve_actor=lambda _actor_id: actor),
        identity_reader=SimpleNamespace(
            get_user=lambda _actor_id: SimpleNamespace(is_active=True),
            get_session=lambda _session_id: SimpleNamespace(
                session_id=original.auth_session_id,
                user_id=grant.actor_id,
                revoked_at=None,
                expires_at=NOW + timedelta(hours=1),
            ),
            get_primary_department=lambda _actor_id: None,
        ),
        resource_reader=SimpleNamespace(
            resolve=lambda **_kwargs: SimpleNamespace(
                authorization_revision=grant.authorization_revision,
                knowledge_base_ids=lambda: state.resources,
            )
        ),
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _context: request.runtime_snapshot),
        registry_provider=SimpleNamespace(snapshot=lambda _context: _registry_for_documents()),
        snapshot_source=source,
        document_reader=SimpleNamespace(inspect_document_admission_state=document_state),
        catalog=_Forbidden(),
        databases={},
        clock=lambda: state.now,
    )
    return GoalReportSnapshotV1.freeze(request, frozen_at=state.now), actor, checker, state


@pytest.mark.anyio
async def test_catalog_report_current_metadata_checks_every_permitted_document_without_queries():
    snapshot, actor, checker, state = await _catalog_checker()
    checker.require_current_scope(actor=actor, snapshot=snapshot, action="report.read")
    assert set(state.inspected) == {("kb-a", "doc-a"), ("kb-b", "doc-b")}
    assert not snapshot.citation_catalog
    state.now = snapshot.input.composite.grant.expires_at + timedelta(seconds=1)
    checker.require_current_scope(actor=actor, snapshot=snapshot, action="report.export")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "fault",
    [
        "active_release",
        "document_emergency",
        "second_document_emergency",
        "kb_emergency",
        "knowledge_acl",
        "source",
    ],
)
async def test_catalog_report_scope_refuses_release_changes_and_emergency_revocation(fault):
    snapshot, actor, checker, state = await _catalog_checker()
    if fault == "active_release":
        record = state.source.records[0]
        release = type(record.release).model_validate(
            record.release.model_dump()
            | {
                "release_id": "release-current-changed",
                "release_number": record.release.release_number + 1,
            }
        )
        current_record = replace(
            record,
            release=release,
            knowledge_base=type(record.knowledge_base).model_validate(
                record.knowledge_base.model_dump() | {"active_release_id": release.release_id}
            ),
        )
        state.source.records = (current_record, *state.source.records[1:])
    elif fault in {"document_emergency", "second_document_emergency"}:
        state.disabled = "doc-a" if fault == "document_emergency" else "doc-b"
    elif fault == "kb_emergency":
        record = state.source.records[0]
        state.source.records = (
            replace(
                record,
                knowledge_base=type(record.knowledge_base).model_validate(
                    record.knowledge_base.model_dump() | {"emergency_disabled": True}
                ),
            ),
            *state.source.records[1:],
        )
    elif fault == "knowledge_acl":
        state.resources = ()
    else:
        checker.registry = SimpleNamespace(
            snapshot=lambda _context: _registry_for_documents().model_copy(update={"sources": ()})
        )
    with pytest.raises((PermissionError, KnowledgeBaseReleaseError)):
        checker.require_current_scope(actor=actor, snapshot=snapshot, action="report.read")
