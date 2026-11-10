"""Pure per-call policy. The caller must persist its decision before transport."""

from __future__ import annotations

import re
import ipaddress
from hashlib import sha256
from datetime import datetime
from typing import TYPE_CHECKING

from app.domain.identity.models import StoredSession, UserStatus
from app.domain.network_policy.contracts import (
    EgressCallV1,
    EgressDecisionV1,
    NetworkPolicyFactsV1,
    MAX_OCR_IMAGE_PIXELS,
    AnalyticsSummaryPermitV1,
    SyntheticPlanningPermitV1,
    BusinessPlanningPermitV1,
    SkillPackagePermitV1,
    AttachmentModelPreauthorizationRuleV1,
    SourceAuthorizationV1,
    ResolvedNetworkContextV1,
    PurposeDestinationBindingV1,
    ORIGINAL_ATTACHMENT_SOURCE_PREFIX,
)
from app.domain.network_policy.targets import parse_target, DestinationDenied

if TYPE_CHECKING:
    from app.application.access.effective_capability_service import AuthorizationContext


# One predicate for model input, derived text and search keywords. This checks
# obvious credentials only; it does not classify all commercially sensitive data.
_OBVIOUS_CREDENTIAL = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    r"|\bBearer\s+[A-Za-z0-9._~+/-]{8,}"
    r"|\bsk-[A-Za-z0-9_-]{16,}"
    r"|\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|password)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9._~+/-]{8,}",
    re.IGNORECASE,
)


def contains_obvious_credentials(text: str) -> bool:
    return bool(_OBVIOUS_CREDENTIAL.search(text))


def attachment_preauthorization(
    source: SourceAuthorizationV1,
    context: ResolvedNetworkContextV1,
    binding: PurposeDestinationBindingV1,
    rules: tuple[AttachmentModelPreauthorizationRuleV1, ...],
) -> AttachmentModelPreauthorizationRuleV1 | None:
    """Match only a currently resolved original; all common gates still apply."""
    if (
        source.source.kind != "attachment"
        or source.parents
        or not source.in_request_scope
        or not source.currently_readable
        or not source.lineage_resolved
        or not source.source.source_id.startswith(ORIGINAL_ATTACHMENT_SOURCE_PREFIX)
        or source.source.version != "sha256:" + source.source.content_hash
        or context.answer_method != "cloud"
        or binding.network_mode != "connected"
    ):
        return None
    return next(
        (
            rule
            for rule in rules
            if (
                rule.workspace_id == context.workspace_id
                and rule.data_profile_version == context.data_profile_version
                and rule.destination_id == binding.destination_id
                and rule.destination_revision == binding.destination_revision
                and binding.purpose in rule.purposes
            )
        ),
        None,
    )


def authorize_egress(
    call: EgressCallV1,
    facts: NetworkPolicyFactsV1,
    *,
    actor: AuthorizationContext,
    auth_session: StoredSession,
    now: datetime,
) -> EgressDecisionV1:
    """Evaluate only fresh, trusted facts; an allow is not a replayable token.

    The application loads current authorization/resource/grant state, calls this
    predicate, records the result, and only then invokes the governed transport.
    DNS/address validation remains at that transport boundary.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("an aware evaluation time is required")
    context, binding = call.context, call.binding

    def decision(code: str, allowed: bool = False) -> EgressDecisionV1:
        return EgressDecisionV1(
            outcome="allow" if allowed else "deny",
            reason_code=code,
            policy_revision=facts.network_policy_revision,
            checked_at=now,
            call_id=call.call_id,
        )

    # 1. Current authentication and capabilities never come from a query DTO.
    if (
        actor.actor_id != context.actor_id
        or actor.user_status != UserStatus.ACTIVE
        or actor.credential_kind != "auth_session"
        or actor.authorization_revision != context.authorization_revision
        or auth_session.session_id != context.auth_session_id
        or auth_session.user_id != context.actor_id
        or auth_session.revoked_at is not None
        or auth_session.expires_at.tzinfo is None
        or auth_session.created_at.tzinfo is None
        or auth_session.expires_at <= now
        or auth_session.created_at > now
        or not facts.original_purpose_authorized
    ):
        return decision("network_permission_denied")
    destination = next(
        (item for item in facts.destinations if item.destination_id == binding.destination_id), None
    )
    if binding.purpose == "web_search":
        if not actor.has_capability("network.web_search.use"):
            return decision("network_permission_denied")
    elif destination is not None and destination.network_mode == "connected":
        if not actor.has_capability("network.external_model.use"):
            return decision("network_permission_denied")

    # 2. Expand all source parents before checking individual egress grants.
    media = call.media
    if (binding.purpose == "ocr") != (media is not None) or (
        media is not None
        and (
            media.source.kind not in {"document", "attachment"}
            or media.source not in call.input_sources
        )
    ):
        return decision("egress_source_denied")
    source_map = {(item.source.kind, item.source.source_id): item for item in facts.sources}
    if len(source_map) != len(facts.sources):
        return decision("egress_source_denied")
    planning = call.synthetic_planning
    synthetic_sources = tuple(
        item for item in call.input_sources if item.kind == "synthetic_tool_observation"
    )
    business = call.business_planning
    business_sources = tuple(s for s in call.input_sources if s.kind == "business_tool_observation")
    if business is not None or business_sources:
        from app.domain.query_routing.hashing import canonical_sha256

        try:
            if business is None or destination is None:
                return decision("egress_source_denied")
            business = BusinessPlanningPermitV1.model_validate(business.model_dump())
            approval, projection = business.approval, business.input
            # Literal loopback plus exact host/port IP policy: an intranet label,
            # private address, DNS name or proxy destination alone cannot qualify.
            _, origin, _ = parse_target(destination.base_url)
            address = ipaddress.ip_address(origin[1])
            if not address.is_loopback:
                return decision("egress_destination_denied")
            destination.check_ip(str(address))
        except (ValueError, DestinationDenied):
            return decision("egress_source_denied")
        if (
            binding.purpose != "analysis_planning"
            or context.answer_method != "intranet"
            or binding.network_mode != "intranet"
            or approval.binding != binding
            or approval.context != context
            or call.analytics_summary is not None
            or call.synthetic_planning is not None
            or call.media is not None
            or call.input_sources != (projection.source,)
            or business_sources != (projection.source,)
            or projection.approval_hash != canonical_sha256(approval)
            or projection.prompt_hash
            != sha256(call.input_text.get_secret_value().encode()).hexdigest()
            or not approval.issued_at
            <= now
            < projection.authorized_until
            <= min(call.deadline, approval.expires_at)
            or source_map.get((projection.source.kind, projection.source.source_id)) is None
            or source_map[(projection.source.kind, projection.source.source_id)].parents
        ):
            return decision("egress_source_denied")
    if (
        planning is not None
        or synthetic_sources
        or (binding.purpose == "analysis_planning" and business is None)
    ):
        if planning is None:
            return decision("egress_source_denied")
        try:
            planning = SyntheticPlanningPermitV1.model_validate(planning.model_dump())
        except ValueError:
            return decision("egress_source_denied")
        projection = planning.input
        turn_sources = tuple(
            item for item in call.input_sources if item.kind == "conversation_turn"
        )
        if (
            binding.purpose != "analysis_planning"
            or planning.context != context
            or planning.binding != binding
            or call.analytics_summary is not None
            or synthetic_sources != (projection.source,)
            or len(turn_sources) > 1
            or len(call.input_sources) != 1 + len(turn_sources)
            or projection.request_id != context.request_id
            or projection.trace_id != context.trace_id
            or projection.actor_id != context.actor_id
            or projection.workspace_id != context.workspace_id
            or projection.data_profile_version != context.data_profile_version
            or projection.release_id != context.release_id
            or projection.source_binding_version != context.source_binding_version
            or projection.authorization_revision != context.authorization_revision
            or projection.grant_issued_at > now
            or not now
            < projection.authorized_until
            <= min(call.deadline, projection.grant_expires_at)
            or (
                projection.grant_revalidate_at is not None
                and projection.authorized_until > projection.grant_revalidate_at
            )
            or projection.prompt_hash
            != sha256(call.input_text.get_secret_value().encode()).hexdigest()
            or any(
                source_map.get((source.kind, source.source_id)) is None
                or source_map[(source.kind, source.source_id)].parents
                for source in call.input_sources
            )
            or any(
                not any(
                    entry.source == source
                    and entry.request_id == context.request_id
                    and entry.session_id == context.conversation_session_id
                    and entry.network_binding_revision == context.network_binding_revision
                    and entry.recipient_set_hash == context.recipient_set_hash
                    and binding.purpose in entry.purposes
                    for entry in facts.turn_admissions
                )
                for source in turn_sources
            )
        ):
            return decision("egress_source_denied")
    permit = call.analytics_summary
    if permit is not None:
        try:
            AnalyticsSummaryPermitV1.model_validate(permit.model_dump())
        except ValueError:
            return decision("egress_source_denied")
    summary_sources = tuple(item for item in call.input_sources if item.kind == "analytics_summary")
    if permit is not None or summary_sources:
        if (
            permit is None
            or summary_sources != (permit.summary.source,)
            or permit.context != context
            or permit.binding != binding
            or binding.purpose != "answer"
            or context.answer_method != "cloud"
            or permit.summary.authorized_until <= now
            or permit.summary.prompt_hash
            != sha256(call.input_text.get_secret_value().encode()).hexdigest()
            or source_map.get((permit.summary.source.kind, permit.summary.source.source_id)) is None
            or source_map[(permit.summary.source.kind, permit.summary.source.source_id)].parents
        ):
            return decision("egress_source_denied")
    visited, visiting = set(), set()
    ordered = []
    stack = [(source, False) for source in reversed(call.input_sources)]
    while stack:
        source, leaving = stack.pop()
        key = (source.kind, source.source_id)
        if leaving:
            visiting.remove(key)
            visited.add(key)
            ordered.append(source)
            continue
        fact = source_map.get(key)
        if (
            fact is None
            or not fact.lineage_resolved
            or not fact.in_request_scope
            or not fact.currently_readable
        ):
            return decision("egress_source_denied")
        if fact.source != source:
            return decision("source_version_changed")
        if key in visiting:
            return decision("egress_source_denied")
        if key in visited:
            continue
        visiting.add(key)
        stack.append((source, True))
        stack.extend((parent, False) for parent in reversed(fact.parents))

    skill_sources = tuple(source for source in ordered if source.kind == "skill_package")
    skill_permit = call.skill_packages
    if skill_sources or skill_permit is not None:
        try:
            if skill_permit is None:
                return decision("egress_source_denied")
            skill_permit = SkillPackagePermitV1.model_validate(skill_permit.model_dump())
        except ValueError:
            return decision("egress_source_denied")
        approved = {item.source for item in skill_permit.sources}
        if (
            binding.purpose != "answer"
            or skill_permit.context != context
            or skill_permit.binding != binding
            or len(approved) != len(skill_permit.sources)
            or approved != set(skill_sources)
            or any(
                not item.in_request_scope
                or not item.currently_readable
                or not item.lineage_resolved
                or source_map[(item.source.kind, item.source.source_id)].parents
                for item in skill_permit.sources
            )
            or (
                binding.network_mode == "connected"
                and any(
                    item.model_use_scope != "configured_models" for item in skill_permit.sources
                )
            )
        ):
            return decision("egress_source_denied")

    # 3. A retained model release is allowed; the owned session binding is not mutable.
    session = facts.session_binding
    if (
        facts.workspace_id != context.workspace_id
        or facts.data_profile_version != context.data_profile_version
        or facts.network_policy_revision < context.network_policy_revision
        or session.session_id != context.conversation_session_id
        or session.actor_id != context.actor_id
        or session.workspace_id != context.workspace_id
        or session.data_profile_version != context.data_profile_version
        or session.answer_method != context.answer_method
        or (
            context.answer_model_entry_id is not None
            and session.answer_model_entry_id != context.answer_model_entry_id
        )
        or session.recipient_set_hash != context.recipient_set_hash
        or session.revision != context.network_binding_revision
    ):
        return decision("network_context_changed")
    if (
        binding.model_access_release_id != context.model_access_release_id
        or binding not in facts.purpose_bindings
        or binding.network_mode
        != ("intranet" if context.answer_method == "intranet" else "connected")
        or (binding.purpose == "web_search" and context.answer_method != "web_search")
    ):
        return decision("purpose_model_unavailable")

    # 4. Current destination policy and emergency disable override retained releases.
    if (
        destination is None
        or destination.destination_revision != binding.destination_revision
        or binding.connection_id in facts.disabled_connection_ids
        or (context.answer_method == "intranet" and destination.network_mode != "intranet")
        or len({item.destination_id for item in facts.destinations}) != len(facts.destinations)
    ):
        return decision("egress_destination_denied")

    # 5. Local calls still needed source access above, but do not export content.
    if destination.network_mode == "connected" or binding.purpose == "web_search":
        if len({grant.grant_id for grant in facts.grants}) != len(facts.grants):
            return decision("egress_source_denied")
        for source in ordered:
            if source.kind in {"database_record", "business_tool_observation"}:
                return decision("egress_source_denied")
            if source.kind == "synthetic_tool_observation":
                # Origin is proved by the trusted producer/resolver before facts are supplied.
                if planning is None or source != planning.input.source:
                    return decision("egress_source_denied")
                continue
            if source.kind == "analytics_summary":
                # This request-bound declassification never authorizes its raw database parents.
                if permit is None or source != permit.summary.source:
                    return decision("egress_source_denied")
                continue
            if source.kind == "public_web":
                continue
            if source.kind == "skill_package":
                # The exact package, current authorization and recipient are bound above.
                continue
            if source.kind == "attachment" and source_map[(source.kind, source.source_id)].parents:
                # The source resolver binds extracted attachment text to its
                # exact original file. Every parent was traversed above and
                # still requires its own current version/destination grant.
                continue
            if (
                attachment_preauthorization(
                    source_map[(source.kind, source.source_id)],
                    context,
                    binding,
                    facts.attachment_preauthorizations,
                )
                is not None
            ):
                continue
            if source.kind == "conversation_turn":
                if source_map[(source.kind, source.source_id)].parents:
                    # A fully resolved derived summary inherits every parent;
                    # it cannot turn one unapproved parent into a new user input.
                    continue
                if not any(
                    entry.source == source
                    and entry.session_id == context.conversation_session_id
                    and entry.network_binding_revision == context.network_binding_revision
                    and entry.recipient_set_hash == context.recipient_set_hash
                    and binding.purpose in entry.purposes
                    for entry in facts.turn_admissions
                ):
                    return decision("egress_source_denied")
                continue
            if not any(
                grant.workspace_id == context.workspace_id
                and grant.data_profile_version == context.data_profile_version
                and grant.source_kind == source.kind
                and grant.source_id == source.source_id
                and grant.source_version == source.version
                and grant.content_hash == source.content_hash
                and grant.destination_id == binding.destination_id
                and grant.destination_revision == binding.destination_revision
                and grant.purpose == binding.purpose
                and grant.status == "ACTIVE"
                and grant.approved_at <= now
                and grant.revoked_at is None
                and (grant.expires_at is None or grant.expires_at > now)
                for grant in facts.grants
            ):
                return decision("egress_source_denied")

        # 6. Run the same check on actual model text and search keywords.
        if contains_obvious_credentials(call.input_text.get_secret_value()):
            return decision("sensitive_input_detected")

    # 7/8. Keep existing budgets and the mandatory audit gate.
    text_bytes = len(call.input_text.get_secret_value().encode("utf-8"))
    if (
        now >= call.deadline
        or call.input_tokens > call.max_input_tokens
        or text_bytes > call.max_input_bytes
        or media is not None
        and (
            media.width * media.height > MAX_OCR_IMAGE_PIXELS
            or media.wire_bytes > call.max_input_bytes
            # Base64 expansion and data-URI prefix are part of the actual JSON
            # payload. This lower bound cannot replace adapter byte measurement.
            or media.wire_bytes
            < 4 * ((media.image_byte_size + 2) // 3)
            + len(f"data:{media.media_type};base64,")
            + text_bytes
        )
    ):
        return decision("egress_budget_exceeded")
    if not facts.audit_available:
        return decision("required_audit_unavailable")
    return decision("egress_allowed", True)
