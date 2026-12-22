"""One authorized material.lookup tool. Maximum one catalog read and two queries."""

import logging
from uuid import uuid4

import anyio

from app.domain.agent_run.material_lookup import (
    CatalogVersion,
    MaterialAccess,
    MaterialFailure,
    MaterialPlan,
    MaterialResult,
    MaterialScope,
    MaterialSelection,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope

logger = logging.getLogger(__name__)


class MaterialLookupTool:
    capability_id = "material.lookup"

    def __init__(self, access: MaterialAccess):
        self.access = access

    async def bind(self, envelope: QueryEnvelope, expected: MaterialScope | None = None):
        try:
            connection = await anyio.to_thread.run_sync(
                self.access.bind, envelope, abandon_on_cancel=True
            )
        except MaterialFailure:
            raise
        except Exception as exc:
            logger.warning("material.lookup authorization unavailable: %s", type(exc).__name__)
            raise MaterialFailure("UNAVAILABLE", "authorization") from exc
        if expected is not None and connection.scope != expected:
            raise MaterialFailure("CHANGED", "authorization")
        return connection

    async def catalog(
        self, envelope: QueryEnvelope, plan: MaterialPlan
    ) -> tuple[MaterialScope, CatalogVersion]:
        if plan.envelope_hash != canonical_sha256(envelope):
            raise MaterialFailure("DENIED", "authorization")
        connection = await self.bind(envelope)
        fields = plan.readable_fields(connection.scope.fields)
        if (
            not fields
            or not set(fields).issubset(connection.scope.fields)
            or any(r.key not in fields for r in plan.filters.ranges or ())
            or any(base and base not in connection.scope.bases for base in plan.target_bases)
            or not set(plan.filters.bases or ()).issubset(connection.scope.bases)
        ):
            raise MaterialFailure("DENIED", "authorization")
        version = await connection.catalog(uuid4().hex, envelope.request_context.trace_id)
        if version.rules_version != "pp1":
            raise MaterialFailure("CHANGED")
        return connection.scope, version

    async def execute(
        self,
        envelope: QueryEnvelope,
        plan: MaterialPlan,
        scope: MaterialScope,
        version: CatalogVersion,
        ids: tuple[str, ...] = (),
    ) -> MaterialResult:
        connection = await self.bind(envelope, scope)
        selection = MaterialSelection(
            **version.model_dump(),
            fields=plan.readable_fields(scope.fields),
            operation=plan.operation if ids else "search",
            record_ids=ids or None,
            filters=None if ids else plan.filters,
            limit=None if ids else 100,
        )
        rid, trace = uuid4().hex, envelope.request_context.trace_id
        receipt = await connection.query(selection, rid, trace)
        return MaterialResult(
            plan=plan,
            scope=scope,
            request_id=rid,
            trace_id=trace,
            selection=selection,
            receipt=receipt,
        )
