"""Passive Skill Resolver Shadow over the existing pure server validator."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError

from app.core.config import FeatureFlags
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.catalog import AuthorizedSkillSnapshotV1
from app.domain.skill_runtime.resolver_shadow import (
    SkillResolverShadowRecordV1,
    SkillSelectionValidationRefV1,
)
from app.domain.skill_runtime.selection import (
    SkillSelectionCandidateV1,
    SkillSelectionValidationError,
    validate_skill_selection_candidate,
)


class SkillResolverShadowAuditSink(Protocol):
    def record(self, record: SkillResolverShadowRecordV1) -> None: ...


class NullSkillResolverShadowAuditSink:
    def record(self, record: SkillResolverShadowRecordV1) -> None:
        del record


class SkillResolverShadowV1:
    """Observe a model candidate without changing authoritative selection."""

    def __init__(
        self,
        *,
        audit_sink: SkillResolverShadowAuditSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._audit_sink = audit_sink or NullSkillResolverShadowAuditSink()
        self._clock = clock or (lambda: datetime.now(UTC))

    def observe(
        self,
        *,
        candidate: SkillSelectionCandidateV1 | Mapping[str, Any],
        snapshot: AuthorizedSkillSnapshotV1,
    ) -> SkillResolverShadowRecordV1:
        observed_at = _aware(self._clock())
        candidate_hash = (
            candidate.content_hash
            if isinstance(candidate, SkillSelectionCandidateV1)
            else canonical_sha256(dict(candidate))
        )
        parsed = candidate if isinstance(candidate, SkillSelectionCandidateV1) else None
        validation_ref = None
        decision = "rejected"
        accepted = ()
        reasons: tuple[str, ...] = ()
        try:
            validated = validate_skill_selection_candidate(candidate, snapshot, now=observed_at)
            if parsed is None:
                parsed = SkillSelectionCandidateV1.model_validate(dict(candidate))
            validation_ref = SkillSelectionValidationRefV1(
                validation_id=validated.validation_id,
                content_hash=validated.content_hash,
            )
            decision = validated.decision
            accepted = validated.accepted_goal_skill_selections
            reasons = validated.safe_reason_codes
        except SkillSelectionValidationError as exc:
            reasons = (exc.code,)
        except (ValidationError, TypeError, ValueError):
            reasons = ("INVALID_SKILL_SELECTION_CANDIDATE",)

        record = SkillResolverShadowRecordV1.build(
            shadow_id=f"skill-resolver-shadow:{candidate_hash[:24]}",
            request_id=snapshot.request_id,
            trace_id=snapshot.trace_id,
            authorized_skill_snapshot_id=snapshot.snapshot_id,
            authorized_skill_snapshot_hash=snapshot.content_hash,
            candidate_hash=candidate_hash,
            model_disposition=parsed.disposition if parsed is not None else None,
            proposed_goal_skill_selections=(
                parsed.goal_skill_selections if parsed is not None else ()
            ),
            validation_ref=validation_ref,
            server_decision=decision,
            accepted_goal_skill_selections=accepted,
            safe_reason_codes=tuple(sorted(set(reasons))),
            observed_at=observed_at,
        )
        try:
            self._audit_sink.record(record)
        except Exception:
            # Shadow observability is deliberately unable to affect Primary.
            pass
        return record


def build_skill_resolver_shadow_v1(
    *,
    flags: FeatureFlags,
    audit_sink: SkillResolverShadowAuditSink | None = None,
    clock: Callable[[], datetime] | None = None,
) -> SkillResolverShadowV1 | None:
    if not flags.skill_resolver_shadow_v1:
        return None
    return SkillResolverShadowV1(audit_sink=audit_sink, clock=clock)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Resolver Shadow clock must be timezone-aware")
    return value
