"""Current-request RoutePlan with explicit original-Goal provenance."""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import model_validator

from app.domain.query_routing.continuation_context import GoalContinuationContextV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6


class RoutePlanV4(RoutePlanV3):
    """Internal continuation plan; not accepted by the legacy executor."""

    schema_version: Literal["route-plan.v4"] = "route-plan.v4"
    continuation_context: GoalContinuationContextV1

    @model_validator(mode="after")
    def _current_request_and_old_semantics_have_lineage(self) -> "RoutePlanV4":
        context = self.continuation_context
        grant_ref = self.scope.authorized_scope_grant_ref
        packet_id = f"continuation:{canonical_sha256(context)[:32]}"
        if (
            self.disposition != "proceed"
            or self.route_plan_id != context.route_plan_id
            or self.revision != context.next_route_plan_revision
            or self.request_ref.request_id != context.current_request_id
            or self.request_ref.query_envelope_hash != context.current_query_envelope_hash
            or self.request_ref.context_packet_id != packet_id
            or self.query_resolution.memory_selection_ref != packet_id
            or grant_ref is None
            or grant_ref.grant_hash != context.current_grant_hash
            or self.lineage.resumes_pending_state_id != context.pending_state_id
            or self.lineage.previous_route_plan_id != context.route_plan_id
            or self.lineage.previous_route_plan_revision != self.revision - 1
            or self.clarification is not None
        ):
            raise ValueError("continuation RoutePlan lineage mismatch")
        return self


class RoutePlanV5(RoutePlanV4):
    """Per-subject continuation; the source seal is verified at the handoff."""

    schema_version: Literal["route-plan.v5"] = "route-plan.v5"
    document_subject_source_hash: str

    @model_validator(mode="after")
    def _source_hash_is_valid(self) -> "RoutePlanV5":
        if len(self.document_subject_source_hash) != 64 or any(
            char not in "0123456789abcdef" for char in self.document_subject_source_hash
        ):
            raise ValueError("document subject source hash is invalid")
        return self


# Composite handoffs must preserve the exact signed route, including LF bindings.
CompositeRoutePlan = RoutePlanV3 | RoutePlanV4 | RoutePlanV5 | RoutePlanV6
COMPOSITE_ROUTE_TYPES = get_args(CompositeRoutePlan)
