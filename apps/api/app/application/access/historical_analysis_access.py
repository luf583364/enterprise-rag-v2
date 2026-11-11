"""Current-authorization boundary for durable historical Analysis output."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.identity.models import UserStatus
from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.domain.query_routing.query_envelope import QueryEnvelope, QueryEnvelopeV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant, AuthorizedScopeGrantV2
from app.domain.reporting.historical_analysis import (
    FrozenHistoricalAnalysisScopeV1,
    HistoricalAnalysisArtifactV1,
    HistoricalAnalysisSummaryV1,
)
from app.infrastructure.persistence.sqlite_historical_analysis_store import (
    SqliteHistoricalAnalysisStore,
)


class HistoricalAnalysisAccessDenied(PermissionError):
    pass


class HistoricalAnalysisScopeRevalidator(Protocol):
    def is_currently_authorized(
        self,
        *,
        actor: AuthorizationContext,
        artifact: HistoricalAnalysisArtifactV1,
        action: str,
    ) -> bool:
        """Recheck current source/entity/field policy for the sealed closure."""


class HistoricalAnalysisRoutingScopeRevalidator(Protocol):
    def is_currently_authorized_for_route(
        self,
        *,
        envelope: QueryEnvelopeV2,
        base_grant: AuthorizedScopeGrant,
        artifact: HistoricalAnalysisArtifactV1,
    ) -> bool:
        """Intersect current request authorization with the sealed frozen scope."""


class HistoricalAnalysisRoutingAuthorizationUnavailable(PermissionError):
    pass


class HistoricalAnalysisRoutingAuthorizer:
    def __init__(
        self,
        *,
        organization_id: str,
        store: SqliteHistoricalAnalysisStore,
        revalidator: HistoricalAnalysisRoutingScopeRevalidator | None,
    ) -> None:
        self._organization_id = organization_id
        self._store = store
        self._revalidator = revalidator

    def authorize(
        self,
        *,
        envelope: QueryEnvelopeV2,
        base_grant: AuthorizedScopeGrant,
    ) -> tuple[AuthorizedScopeGrantV2, HistoricalAnalysisArtifactV1 | None]:
        requested = envelope.requested_analysis_output_ref
        values = base_grant.model_dump(
            mode="json",
            exclude={"schema_version", "grant_version"},
        )
        if base_grant.scope_outcome == "denied":
            return (
                AuthorizedScopeGrantV2.model_validate(
                    {
                        **values,
                        "resolved_analysis_output_ref": requested.model_dump(mode="json"),
                        "authorized_analysis_output_ref": None,
                    }
                ),
                None,
            )
        artifact = self._store.get_exact(
            organization_id=self._organization_id,
            owner_actor_id=envelope.actor_context.actor_id,
            analysis_output_ref=requested,
        )
        if artifact is None or self._revalidator is None:
            raise HistoricalAnalysisRoutingAuthorizationUnavailable(
                "historical Analysis authorization unavailable"
            )
        try:
            allowed = self._revalidator.is_currently_authorized_for_route(
                envelope=envelope,
                base_grant=base_grant,
                artifact=artifact,
            )
        except Exception as exc:
            raise HistoricalAnalysisRoutingAuthorizationUnavailable(
                "historical Analysis scope revalidation failed"
            ) from exc
        if not allowed:
            raise HistoricalAnalysisRoutingAuthorizationUnavailable(
                "historical Analysis scope denied"
            )
        grant = AuthorizedScopeGrantV2.model_validate(
            {
                **values,
                "resolved_analysis_output_ref": requested.model_dump(mode="json"),
                "authorized_analysis_output_ref": requested.model_dump(mode="json"),
            }
        )
        return grant, artifact


class HistoricalAnalysisAccessService:
    def __init__(
        self,
        *,
        organization_id: str,
        store: SqliteHistoricalAnalysisStore,
        revalidator: HistoricalAnalysisScopeRevalidator | None,
    ) -> None:
        self._organization_id = organization_id
        self._store = store
        self._revalidator = revalidator

    def require_exact(
        self,
        *,
        actor: AuthorizationContext,
        analysis_output_ref: AnalysisOutputArtifactRefV2,
        action: str = "report.create",
    ) -> HistoricalAnalysisArtifactV1:
        if actor.user_status is not UserStatus.ACTIVE or self._revalidator is None:
            raise HistoricalAnalysisAccessDenied("historical Analysis authorization unavailable")
        try:
            artifact = self._store.get_exact(
                organization_id=self._organization_id,
                owner_actor_id=actor.actor_id,
                analysis_output_ref=analysis_output_ref,
            )
        except Exception as exc:
            raise HistoricalAnalysisAccessDenied(
                "historical Analysis persistence unavailable"
            ) from exc
        if artifact is None:
            raise HistoricalAnalysisAccessDenied("historical Analysis output not found")
        try:
            allowed = self._revalidator.is_currently_authorized(
                actor=actor,
                artifact=artifact,
                action=action,
            )
        except Exception as exc:
            raise HistoricalAnalysisAccessDenied(
                "historical Analysis scope revalidation failed"
            ) from exc
        if not allowed:
            raise HistoricalAnalysisAccessDenied("historical Analysis scope denied")
        return artifact

    def list_authorized(
        self,
        *,
        actor: AuthorizationContext,
        limit: int = 50,
    ) -> tuple[HistoricalAnalysisSummaryV1, ...]:
        if actor.user_status is not UserStatus.ACTIVE or self._revalidator is None:
            return ()
        visible: list[HistoricalAnalysisSummaryV1] = []
        try:
            artifacts = self._store.list_owned(
                organization_id=self._organization_id,
                owner_actor_id=actor.actor_id,
                limit=limit,
            )
        except Exception:
            return ()
        for artifact in artifacts:
            try:
                allowed = self._revalidator.is_currently_authorized(
                    actor=actor,
                    artifact=artifact,
                    action="report.create",
                )
            except Exception:
                continue
            if allowed:
                visible.append(HistoricalAnalysisSummaryV1.from_artifact(artifact))
        return tuple(visible)


class HistoricalAnalysisRecorder:
    """Persist only a successfully delivered, fully closed Analysis result."""

    def __init__(
        self,
        *,
        organization_id: str,
        store: SqliteHistoricalAnalysisStore,
    ) -> None:
        self._organization_id = organization_id
        self._store = store

    def record(
        self,
        *,
        query_envelope: QueryEnvelope,
        analysis_output: AnalysisOutputEnvelopeV2,
        citation_catalog: EvidenceCitationCatalogV2,
        delivery_plan: DeliveryPlanV2,
        stored_at: datetime,
    ) -> HistoricalAnalysisArtifactV1:
        if analysis_output.request_ref.actor_id != query_envelope.actor_context.actor_id:
            raise ValueError("historical Analysis producer does not match current actor")
        artifact = HistoricalAnalysisArtifactV1.create(
            organization_id=self._organization_id,
            owner_actor_id=query_envelope.actor_context.actor_id,
            analysis_output=analysis_output,
            citation_catalog=citation_catalog,
            delivery_plan=delivery_plan,
            frozen_scope=FrozenHistoricalAnalysisScopeV1.from_output(
                analysis_output,
                primary_department_id=query_envelope.actor_context.primary_department_id,
            ),
            stored_at=stored_at,
        )
        return self._store.put(artifact)


__all__ = [
    "HistoricalAnalysisAccessDenied",
    "HistoricalAnalysisAccessService",
    "HistoricalAnalysisRecorder",
    "HistoricalAnalysisRoutingAuthorizationUnavailable",
    "HistoricalAnalysisRoutingAuthorizer",
    "HistoricalAnalysisRoutingScopeRevalidator",
    "HistoricalAnalysisScopeRevalidator",
]
