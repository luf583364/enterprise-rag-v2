from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.api.auth import get_identity_service, require_authenticated
from app.api.reports import require_report_generate
from app.application.bootstrap.container import get_container
from app.application.access.current_historical_analysis_scope import (
    CurrentHistoricalAnalysisScopeRevalidator,
    HistoricalAnalysisReportArtifactScopeRevalidator,
)
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.application.reporting.governed_ad_hoc_report_coordinator import (
    GovernedAdHocReportCoordinator,
)
from app.application.access.historical_analysis_access import HistoricalAnalysisAccessService
from app.application.reporting.report_service import ReportService
from app.domain.agent_run.registry import (
    AgentRunRegistry,
    RolePolicy,
    SourceRegistration,
)
from app.domain.identity.models import UserRole, UserStatus
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelopeV2
from app.domain.query_routing.route_plan import RoutePlanV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant, AuthorizedScopeGrantV2
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.domain.reporting.historical_analysis import (
    FrozenHistoricalAnalysisScopeV1,
    HistoricalAnalysisArtifactV1,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_historical_analysis_store import (
    HistoricalAnalysisConflict,
    SqliteHistoricalAnalysisStore,
)
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import HistoricalAnalysisArtifactRow
from app.main import create_app
from app.tests._report_export_fixtures import report_authorization, report_principal
from app.tests.test_dynamic_adaptive_delivery_shapes import _chat
from app.tests.test_goal_routing_service import _envelope, _packet
from app.tests.test_governed_sales_delivery import _analysis_output, _catalog, _deliver
from app.tests.test_report_snapshot_v4_projection import _v4
from app.tests.test_route_plan_v2 import _plan as _route_plan


NOW = datetime(2026, 9, 9, 8, 0, tzinfo=UTC)


class _RegistryProvider:
    def __init__(self, registry: AgentRunRegistry) -> None:
        self.registry = registry

    def snapshot(self, context: ScopeRegistryContext | None = None) -> AgentRunRegistry:
        return self.registry


class _Identities:
    def __init__(self, user: object) -> None:
        self.user = user

    def get_user(self, actor_id: str) -> object:
        return self.user


class _Capabilities:
    def __init__(self, current: AuthorizationContext) -> None:
        self.current = current

    def resolve_actor(self, actor_id: str) -> AuthorizationContext:
        return self.current


class _ApiAuthorization:
    def resolve(self, principal) -> AuthorizationContext:
        return report_authorization(principal)

    def require(self, context: AuthorizationContext, capability: str) -> AuthorizationContext:
        if not context.has_capability(capability):
            raise CapabilityDenied((capability,))
        return context


def _artifact(*, chat_composition: bool | None = None) -> HistoricalAnalysisArtifactV1:
    output = _analysis_output()
    catalog = _catalog(output)
    if chat_composition is None:
        result, _, _ = _deliver(output, catalog=catalog)
    else:
        result, _, _ = _chat(output, catalog, compose=chat_composition)
    assert result.plan is not None
    return HistoricalAnalysisArtifactV1.create(
        organization_id="org-1",
        owner_actor_id=output.request_ref.actor_id,
        analysis_output=output,
        citation_catalog=catalog,
        delivery_plan=result.plan,
        frozen_scope=FrozenHistoricalAnalysisScopeV1.from_output(
            output,
            primary_department_id="dept-sales",
        ),
        stored_at=result.plan.created_at,
    )


def _store(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'historical.db'}")
    init_db(engine)
    sessions = make_session_factory(engine)
    return SqliteHistoricalAnalysisStore(sessions), sessions


def _actor(artifact: HistoricalAnalysisArtifactV1, *capabilities: str) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id=artifact.owner_actor_id,
        actor_username="owner",
        user_status=UserStatus.ACTIVE,
        role_keys=("analyst",),
        capability_keys=frozenset(capabilities),
        authorization_revision=7,
    )


def _revalidator(artifact: HistoricalAnalysisArtifactV1):
    row_ids = {item.artifact_id for item in artifact.frozen_scope.row_policy_refs}
    field_ids = {item.artifact_id for item in artifact.frozen_scope.field_policy_refs}
    registry = AgentRunRegistry(
        roles={
            "analyst": RolePolicy(
                capabilities={"report_generation"},
                row_policy_refs=row_ids,
                field_policy_refs=field_ids,
            )
        },
        sources=[
            SourceRegistration(
                source_id=source_id,
                source_type="analytics",
                status="enabled",
            )
            for source_id in artifact.frozen_scope.source_ids
        ],
    )
    user = SimpleNamespace(
        is_active=True,
        status=UserStatus.ACTIVE,
        primary_department_id="dept-sales",
    )
    current = _actor(artifact, "report.generate", "report.read", "report.export")
    capabilities = _Capabilities(current)
    revalidator = CurrentHistoricalAnalysisScopeRevalidator(
        identities=_Identities(user),
        capabilities=capabilities,
        registry_provider=_RegistryProvider(registry),
    )
    return revalidator, user, capabilities


def test_store_is_owner_scoped_and_verifies_output_and_closure_hashes(tmp_path) -> None:
    artifact = _artifact()
    store, sessions = _store(tmp_path)
    stored = store.put(artifact)

    assert (
        store.get_exact(
            organization_id="org-1",
            owner_actor_id=artifact.owner_actor_id,
            analysis_output_ref=artifact.analysis_output.to_ref(),
        )
        == stored
    )
    assert (
        store.get_exact(
            organization_id="org-1",
            owner_actor_id="other-owner",
            analysis_output_ref=artifact.analysis_output.to_ref(),
        )
        is None
    )

    with sessions.begin() as session:
        session.execute(update(HistoricalAnalysisArtifactRow).values(closure_hash="f" * 64))
    with pytest.raises(HistoricalAnalysisConflict, match="persisted metadata"):
        store.get_exact(
            organization_id="org-1",
            owner_actor_id=artifact.owner_actor_id,
            analysis_output_ref=artifact.analysis_output.to_ref(),
        )


def test_list_requires_current_generate_capability_and_active_persisted_user(tmp_path) -> None:
    artifact = _artifact()
    store, _ = _store(tmp_path)
    store.put(artifact)
    revalidator, user, capabilities = _revalidator(artifact)
    access = HistoricalAnalysisAccessService(
        organization_id="org-1",
        store=store,
        revalidator=revalidator,
    )
    actor = capabilities.current

    assert len(access.list_authorized(actor=actor)) == 1

    capabilities.current = _actor(artifact, "report.read")
    assert access.list_authorized(actor=actor) == ()

    capabilities.current = actor
    user.status = UserStatus.DISABLED
    user.is_active = False
    assert access.list_authorized(actor=actor) == ()


def test_analysis_output_api_requires_generate_and_fails_safe_when_unavailable(
    tmp_path,
) -> None:
    app = create_app()
    app.dependency_overrides[require_authenticated] = lambda: report_principal(
        "viewer", role=UserRole.VIEWER
    )
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=_ApiAuthorization()
    )
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(
        governed_standard_reports_v1_enabled=False
    )
    try:
        with TestClient(app) as client:
            denied = client.get("/api/reports/analysis-outputs")
        assert denied.status_code == 403

        actor = _actor(_artifact(), "report.generate")
        app.dependency_overrides[require_report_generate] = lambda: actor
        with TestClient(app) as client:
            flag_off = client.get("/api/reports/analysis-outputs")
        assert flag_off.status_code == 200
        assert flag_off.json() == {"items": []}

        store, _ = _store(tmp_path)
        unavailable_access = HistoricalAnalysisAccessService(
            organization_id="org-1",
            store=store,
            revalidator=None,
        )
        app.dependency_overrides[get_container] = lambda: SimpleNamespace(
            governed_standard_reports_v1_enabled=True,
            historical_analysis_access_service=unavailable_access,
        )
        with TestClient(app) as client:
            unavailable = client.get("/api/reports/analysis-outputs")
        assert unavailable.status_code == 200
        assert unavailable.json() == {"items": []}
    finally:
        app.dependency_overrides.clear()


def test_on_demand_standard_v4_reads_frozen_closure_after_release_change_and_denies_tamper(
    tmp_path,
) -> None:
    report, output, catalog, plan = _v4()
    artifact = HistoricalAnalysisArtifactV1.create(
        organization_id="org-1",
        owner_actor_id=output.request_ref.actor_id,
        analysis_output=output,
        citation_catalog=catalog,
        delivery_plan=plan,
        frozen_scope=FrozenHistoricalAnalysisScopeV1.from_output(
            output,
            primary_department_id="dept-sales",
        ),
        stored_at=plan.created_at,
    )
    store, sessions = _store(tmp_path)
    store.put(artifact)
    current_scope, _, capabilities = _revalidator(artifact)
    actor = capabilities.current
    access = HistoricalAnalysisAccessService(
        organization_id="org-1",
        store=store,
        revalidator=current_scope,
    )
    revalidator = HistoricalAnalysisReportArtifactScopeRevalidator(access)

    assert report.runtime_ref.release_id == "release:p0-sales"
    assert revalidator.is_currently_authorized(
        actor=actor,
        snapshot=report,
        action="report.list",
    )

    with sessions.begin() as session:
        session.execute(update(HistoricalAnalysisArtifactRow).values(closure_hash="e" * 64))
    assert not revalidator.is_currently_authorized(
        actor=actor,
        snapshot=report,
        action="report.list",
    )


def _generate_ad_hoc_report(artifact, tmp_path):
    store, sessions = _store(tmp_path)
    store.put(artifact)
    base = _envelope("把这个分析生成报表")
    envelope_payload = base.model_dump(mode="json")
    selected_ref = artifact.analysis_output.to_ref().model_dump(mode="json")
    selected_ref.pop("schema_version", None)
    envelope_payload.update(
        {
            "schema_version": "query-envelope.v2",
            "request_context": base.request_context.model_copy(
                update={"request_id": "req-42", "trace_id": "req-42"}
            ).model_dump(mode="json"),
            "actor_context": base.actor_context.model_copy(
                update={
                    "actor_id": artifact.owner_actor_id,
                    "authorization_revision": 7,
                    "formal_role_keys": ("analyst",),
                    "primary_department_id": "dept-sales",
                }
            ).model_dump(mode="json"),
            "delivery_preference": {"mode": "report", "stream": True},
            "requested_analysis_output_ref": selected_ref,
        }
    )
    envelope = QueryEnvelopeV2.model_validate(envelope_payload)
    issued_at = artifact.analysis_output.produced_at
    grant = AuthorizedScopeGrantV2.model_validate(
        {
            "grant_id": "grant-42",
            "request_id": "req-42",
            "trace_id": "req-42",
            "actor_id": artifact.owner_actor_id,
            "role": "analyst",
            "authorization_revision": 7,
            "workspace": "business",
            "capability_registry_version": "capability-v1",
            "data_profile_version": "profile-v1",
            "source_binding_version": "binding-v1",
            "requested_goal_types": ("delivery.report_request",),
            "authorized_goal_types": ("delivery.report_request",),
            "authorized_capability_ids": ("report_generation",),
            "scope_outcome": "full",
            "issued_at": issued_at,
            "expires_at": issued_at + timedelta(minutes=5),
            "resolved_analysis_output_ref": selected_ref,
            "authorized_analysis_output_ref": selected_ref,
        }
    )
    base_plan = _route_plan()
    plan_payload = base_plan.model_dump(mode="json")
    plan_payload["request_ref"].update(
        {
            "query_envelope_hash": canonical_sha256(envelope),
            "context_packet_id": "context-1",
        }
    )
    plan_payload["scope"]["scope_intent"]["resolved_analysis_output_ref"] = selected_ref
    plan_payload["scope"]["authorized_scope_grant_ref"] = grant.to_ref().model_dump(mode="json")
    plan = RoutePlanV2.model_validate(plan_payload)
    reports = ReportService(SqliteReportStore(sessions))

    generated = GovernedAdHocReportCoordinator(
        organization_id="org-1",
        historical_store=store,
        report_service=reports,
        clock=lambda: issued_at + timedelta(minutes=1),
    ).generate(
        query_envelope=envelope,
        context_packet=_packet("把这个分析生成报表"),
        route_plan=plan,
        grant=grant,
    )
    return generated


@pytest.mark.parametrize("chat_composition", [None, False, True])
def test_ad_hoc_coordinator_uses_historical_closure_without_execution(
    tmp_path, chat_composition
) -> None:
    artifact = _artifact(chat_composition=chat_composition)
    generated = _generate_ad_hoc_report(artifact, tmp_path)
    assert generated.report_request_plan.request.authorized_analysis_output_ref
    assert generated.report_snapshot.report_family == "ad_hoc"
    assert generated.report_snapshot.analysis_output_refs[0].model_dump(
        mode="json"
    ) == artifact.analysis_output.to_ref().model_dump(mode="json")
    assert generated.answer_view.delivery_plan_ref == artifact.delivery_plan.to_ref()
    assert [b.block_id for b in generated.answer_view.blocks] == [
        s.section_id for s in artifact.delivery_plan.sections
    ]


@pytest.mark.parametrize(
    ("disabled", "capabilities"),
    (
        (True, ("report.generate",)),
        (False, ("report.read",)),
    ),
)
def test_routing_rechecks_persisted_identity_and_generate_capability(
    disabled: bool,
    capabilities: tuple[str, ...],
) -> None:
    artifact = _artifact()
    revalidator, user, capability_service = _revalidator(artifact)
    current = _actor(artifact, *capabilities)
    capability_service.current = current
    if disabled:
        user.status = UserStatus.DISABLED
        user.is_active = False
    base = _envelope("把这个分析生成报表")
    payload = base.model_dump(mode="json")
    selected_ref = artifact.analysis_output.to_ref().model_dump(mode="json")
    selected_ref.pop("schema_version", None)
    payload.update(
        {
            "schema_version": "query-envelope.v2",
            "actor_context": base.actor_context.model_copy(
                update={
                    "actor_id": artifact.owner_actor_id,
                    "authorization_revision": current.authorization_revision,
                    "formal_role_keys": current.role_keys,
                    "primary_department_id": "dept-sales",
                }
            ).model_dump(mode="json"),
            "delivery_preference": {"mode": "report", "stream": True},
            "requested_analysis_output_ref": selected_ref,
        }
    )
    envelope = QueryEnvelopeV2.model_validate(payload)
    grant = AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        actor_id=artifact.owner_actor_id,
        role="analyst",
        authorization_revision=current.authorization_revision,
        workspace="business",
        capability_registry_version="capability-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("delivery.report_request",),
        authorized_goal_types=("delivery.report_request",),
        authorized_capability_ids=("report_generation",),
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )

    assert not revalidator.is_currently_authorized_for_route(
        envelope=envelope,
        base_grant=grant,
        artifact=artifact,
    )
