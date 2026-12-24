"""Deterministic resolution of an untrusted semantic candidate."""

from __future__ import annotations

import re
import hashlib
import logging
from app.domain.query_routing.metric_choice import MetricChoiceV1, MetricSelectionV1
from app.domain.query_routing.analysis_binding import (
    ANALYSIS_VERSION,
    AnalysisAnswerV1,
    AnalysisBindingV1,
    AnalysisPeriodV1,
    compatible_measure_edit,
)
from collections.abc import Callable
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    SlotCandidate,
    FILENAME_SUFFIX_HINT,
    QUOTED_DOCUMENT_TITLE as _QUOTED_TITLE_RE,
    SERIES_TITLE_PAIR,
    MultiGoalUnderstandingError,
    GoalConstraintCandidateV1,
    GoalUnderstandingCandidateV2,
    RequirementSpanV1,
    SubjectMentionV1,
    UnderstandingCandidate,
    UnderstandingCandidateV2,
    retain_unregistered_requirements,
    validate_shared_constraint_scope,
)
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.analytics.time_model import (
    TimeRange,
    TimeResolution,
    followup_months,
    resolve_time_expression,
    split_complete_report_month,
)
from app.domain.context.requested_fields import specification_lookup
from app.domain.db.slots import (
    DbQueryType,
    extract_brand_identifiers,
    extract_order_identifiers,
    extract_slots,
    mask_order_identifiers,
)
from app.domain.knowledge_base.snapshots import AuthorizedDocumentIdentityV1
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.hashing import resolved_slot_ref as _slot_ref
from app.domain.query_routing.intent_taxonomy import (
    NAMED_FILE_REFERENCE_RE,
    document_field_lookup,
    document_point_difference,
    historical_market_lookup,
)
from app.domain.query_routing.lf_metric_intent import (
    LF_METRIC_IDS,
    SalesMeasureEvidence,
    approved_goal_metric,
    comparison_condition_text,
    changes_metric_choice_scope,
    metric_condition_text,
    mask_bound_metric,
    calendar_half_comparison_year,
    analytical_metric_status,
    is_lf_two_month_comparison_request,
    inline_monthly_metrics,
    requests_inline_monthly_metrics,
    select_lf_metric_intent,
)


class EntityReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    display_name: str
    entity_type: str


class SourceBindingReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    binding_id: str
    status: Literal["draft", "owner_confirmed", "enabled", "unavailable"]


class EvaluationFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    current_period: TimeRange
    benchmarks: list[Literal["previous_period", "year_over_year", "business_target"]]
    evaluation_rule: str


class ResolvedUnderstanding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate: UnderstandingCandidate
    entity_refs: list[EntityReference] = Field(default_factory=list)
    time_range: TimeRange | None = None
    comparison_time_range: TimeRange | None = None
    source_binding: SourceBindingReference | None = None
    evaluation_frame: EvaluationFrame | None = None
    missing_slots: list[str] = Field(default_factory=list)
    resolved_slot_refs: list[str] = Field(default_factory=list)
    deterministic_rule_hits: list[str] = Field(default_factory=list)
    candidate_conflicts: list[str] = Field(default_factory=list)


class ResolvedGoalV1(BaseModel):
    """Deterministic, non-authorizing conditions for one candidate instance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str
    entity_refs: tuple[EntityReference, ...] = ()
    source_binding: SourceBindingReference | None = None
    record_query_type: DbQueryType = "unknown"
    resolved_slot_refs: tuple[str, ...] = ()
    time_scope: TimeRange | None = None
    pending_time_text: str | None = Field(
        default=None, max_length=512, exclude_if=lambda v: v is None
    )
    threshold_reply: AnalysisAnswerV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    analysis_version: Literal["analysis-binding.v1"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    confirmed_proposal_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    metric_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    comparison_period: TimeRange | None = Field(default=None, exclude_if=lambda v: v is None)
    comparison_direction: Literal["primary_minus_comparison"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    version_intent: str | None = None
    missing_requirements: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    inherited_constraint_origins: tuple[str, ...] = ()

    @property
    def comparison_state(self) -> Literal["single", "missing_basis", "paired", "invalid"]:
        """Only the merged operands matter. A withdrawn basis still has an audit reference."""
        if (self.comparison_period is None) != (self.comparison_direction is None):
            return "invalid"
        if "comparison_basis" in self.missing_requirements:
            return "missing_basis" if self.comparison_period is None else "invalid"
        return "paired" if self.comparison_period is not None else "single"

    @property
    def analysis_ready(self) -> bool:
        """Slot completeness only. Authorization and signed plan validation remain independent."""
        return (
            self.analysis_version == ANALYSIS_VERSION
            and self.metric_id in LF_METRIC_IDS
            and self.time_scope is not None
            and not self.missing_requirements
            and not self.conflicts
            and self.comparison_state in {"single", "paired"}
        )

    def analysis_answer_for(self, goal: GoalUnderstandingCandidateV2) -> AnalysisAnswerV1 | None:
        return self.threshold_reply or goal.analysis_answer


def resolve_inline_sales_month(
    query: str, envelope: QueryEnvelope, *, relative_periods: bool = True
) -> tuple[TimeRange, tuple[str, ...]] | None:
    """Bind the complete original instruction, never an edited or inherited fragment."""
    text = "".join(query.split())
    if not requests_inline_monthly_metrics(text):
        return None
    resources = envelope.requested_resources
    if (
        query != envelope.query_input.raw_query
        or envelope.workspace_preference == "knowledge"
        or resources.selection_mode not in {"auto", "all_authorized"}
        or resources.attachment_refs
        or resources.knowledge_base_ids
        or resources.document_ids
        or envelope.delivery_preference.mode == "report"
        or envelope.delivery_preference.export_formats
        or getattr(envelope, "requested_analysis_output_ref", None)
    ):
        return None
    try:
        zone = ZoneInfo(envelope.query_input.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    month = split_complete_report_month(
        text,
        envelope.request_context.received_at.astimezone(zone).date(),
        relative_periods=relative_periods,
    )
    if month is None:
        return None
    period, remainder = month
    metrics = inline_monthly_metrics(remainder)
    return (period, metrics) if metrics else None


class ResolvedGoalsV1(BaseModel):
    """Per-goal results; request-level consumers may aggregate but not overwrite them."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate: UnderstandingCandidateV2
    sales_monthly_period: TimeRange | None = Field(default=None, exclude_if=lambda v: v is None)
    metric_choice: MetricChoiceV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    metric_selection: MetricSelectionV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    analysis_proposal: AnalysisBindingV1 | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    review_followup: Literal["explain", "unsupported_metric", "year", "explicit"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    goal_resolutions: tuple[ResolvedGoalV1, ...]

    @model_validator(mode="after")
    def _all_registered_instances_are_resolved_once(self) -> "ResolvedGoalsV1":
        expected = [item.candidate_id for item in self.candidate.goal_candidates]
        actual = [item.candidate_id for item in self.goal_resolutions]
        if actual != expected:
            raise ValueError("goal resolutions must match candidate instances in order")
        return self

    def validate_sources(self, query: str, *, envelope: QueryEnvelope | None = None) -> None:
        """One verified report requirement can expand to the registered set of child goals."""
        if self.sales_monthly_period is None:
            validate_requirement_spans(self.candidate, query)
            return
        from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS, LF_SALES_SOURCE_ID
        from app.domain.query_routing.lf_metric_intent import requests_lf_fixed_sales_monthly_report

        goals = self.candidate.goal_candidates
        period = self.sales_monthly_period
        inline = self.candidate.desired_output == "answer"
        if inline:
            selection = (
                resolve_inline_sales_month(query, envelope) if envelope is not None else None
            )
            if (
                not selection
                or selection[0] != period
                or self.candidate.deliverable_spec != DeliverableSpec(response_mode="answer_only")
            ):
                raise MultiGoalUnderstandingError("MONTHLY_REPORT_SOURCE_MISMATCH")
            keys = selection[1]
            metrics = goals
        else:
            keys = P0_SALES_DEFAULT_METRIC_IDS
            metrics = goals[:-1]
            if (
                not requests_lf_fixed_sales_monthly_report(query)
                or len(goals) != len(keys) + 1
                or goals[-1].goal_type != "delivery.report_request"
                or goals[-1].depends_on_candidate_ids != tuple(g.candidate_id for g in metrics)
            ):
                raise MultiGoalUnderstandingError("MONTHLY_REPORT_SOURCE_MISMATCH")
        if (
            period.period_type != "month"
            or self.candidate.unmapped_requirements
            or self.candidate.shared_constraints
            or len(metrics) != len(keys)
            or any(
                g.standalone_query != query
                or g.requirement_span != goals[0].requirement_span
                or g.subject_mentions
                or g.per_goal_constraints
                for g in goals
            )
        ):
            raise MultiGoalUnderstandingError("MONTHLY_REPORT_SOURCE_MISMATCH")
        validate_requirement_span_coverage((goals[0].requirement_span,), query)
        for goal, local, key in zip(
            metrics, self.goal_resolutions[: len(metrics)], keys, strict=True
        ):
            if (
                goal.goal_type != "business.descriptive_analysis"
                or goal.depends_on_candidate_ids
                or (
                    inline
                    and (
                        goal.output_intent != "answer"
                        or goal.analysis_answer
                        != AnalysisAnswerV1(operation="total", presentation="brief")
                        or goal.slot_candidates != (SlotCandidate(slot_type="metric", value=key),)
                        or local.threshold_reply
                    )
                )
                or local.metric_id != key
                or local.time_scope != period
                or local.comparison_period
                or not local.analysis_version
                or not local.source_binding
                or local.source_binding.binding_id != LF_SALES_SOURCE_ID
            ):
                raise MultiGoalUnderstandingError("MONTHLY_REPORT_METRIC_MISMATCH")

    @property
    def missing_by_goal(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Request-level summary that cannot mutate per-goal conditions."""

        return tuple(
            (item.candidate_id, item.missing_requirements)
            for item in self.goal_resolutions
            if item.missing_requirements
        )


class GoalDocumentBindingV1(BaseModel):
    """One exact original-text match to a grant-scoped active Release identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str
    kb_id: str
    release_id: str
    document_id: str
    revision_id: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    matched_name_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class GoalDocumentMatchV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str
    binding: GoalDocumentBindingV1 | None = None
    missing_requirements: tuple[Literal["document_identity"], ...] = ()

    @model_validator(mode="after")
    def _binding_or_clarification(self) -> "GoalDocumentMatchV1":
        if (self.binding is None) != bool(self.missing_requirements):
            raise ValueError("document match requires binding or clarification")
        if self.binding is not None and self.binding.candidate_id != self.candidate_id:
            raise ValueError("document binding candidate mismatch")
        return self


class GoalDocumentSubjectBindingV1(BaseModel):
    """One subject's non-authorizing exact document identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str
    binding: GoalDocumentBindingV1


class GoalDocumentMatchV2(BaseModel):
    """Complete same-Goal document match; a partial set is never executable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str
    subject_bindings: tuple[GoalDocumentSubjectBindingV1, ...] = Field(
        default_factory=tuple,
        max_length=16,
    )
    missing_requirements: tuple[Literal["document_identity"], ...] = ()

    @model_validator(mode="after")
    def _complete_or_clarify(self) -> "GoalDocumentMatchV2":
        if bool(self.subject_bindings) == bool(self.missing_requirements):
            raise ValueError("document subjects require complete bindings or clarification")
        if any(item.binding.candidate_id != self.candidate_id for item in self.subject_bindings):
            raise ValueError("document subject candidate mismatch")
        subject_ids = [item.subject_id for item in self.subject_bindings]
        document_keys = [
            (item.binding.kb_id, item.binding.document_id) for item in self.subject_bindings
        ]
        if len(subject_ids) != len(set(subject_ids)) or len(document_keys) != len(
            set(document_keys)
        ):
            raise ValueError("document subject bindings must be one-to-one")
        return self


def resolve_goal_document_subjects(
    candidate: UnderstandingCandidateV2,
    effective_query: str,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    *,
    document_available: Callable[[str, str], bool],
    allow_title_aliases: bool = False,
) -> tuple[GoalDocumentMatchV2, ...]:
    """Resolve exact, span-proven document subjects without issuing authority.

    A subject with no verified local title span, an ambiguous title, or an
    unavailable document leaves the whole Goal unbound. V1 callers are unchanged.
    """

    validate_requirement_spans(candidate, effective_query)
    keys = [(item.kb_id, item.document_id) for item in identities]
    if len(keys) != len(set(keys)):
        raise MultiGoalUnderstandingError("DOCUMENT_PROJECTION_INVALID")
    results: list[GoalDocumentMatchV2] = []
    for goal in candidate.goal_candidates:
        if goal.goal_type != "knowledge.question_answer":
            continue
        bindings: list[GoalDocumentSubjectBindingV1] = []
        for subject in goal.subject_mentions:
            binding = _match_document_subject(
                goal.candidate_id,
                goal.requirement_span,
                subject,
                effective_query,
                identities,
                document_available,
                allow_title_aliases and goal.document_answer_purpose == "document_content",
            )
            if binding is None:
                break
            bindings.append(binding)
        if (
            not goal.subject_mentions
            or len(bindings) != len(goal.subject_mentions)
            or len({(item.binding.kb_id, item.binding.document_id) for item in bindings})
            != len(bindings)
        ):
            results.append(
                GoalDocumentMatchV2(
                    candidate_id=goal.candidate_id,
                    missing_requirements=("document_identity",),
                )
            )
            continue
        results.append(
            GoalDocumentMatchV2(
                candidate_id=goal.candidate_id,
                subject_bindings=tuple(bindings),
            )
        )
    return tuple(results)


def resolve_goal_document_subjects_partial(
    candidate: UnderstandingCandidateV2,
    effective_query: str,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    *,
    document_available: Callable[[str, str], bool],
    allow_title_aliases: bool = False,
) -> dict[str, tuple[GoalDocumentSubjectBindingV1 | None, ...]]:
    """Clarification-only view; missing subjects never become executable bindings."""

    validate_requirement_spans(candidate, effective_query)
    keys = [(item.kb_id, item.document_id) for item in identities]
    if len(keys) != len(set(keys)):
        raise MultiGoalUnderstandingError("DOCUMENT_PROJECTION_INVALID")
    result: dict[str, tuple[GoalDocumentSubjectBindingV1 | None, ...]] = {}
    for goal in candidate.goal_candidates:
        if goal.goal_type != "knowledge.question_answer":
            continue
        matched = [
            _match_document_subject(
                goal.candidate_id,
                goal.requirement_span,
                subject,
                effective_query,
                identities,
                document_available,
                allow_title_aliases and goal.document_answer_purpose == "document_content",
            )
            for subject in goal.subject_mentions
        ]
        pairs = [
            (item.binding.kb_id, item.binding.document_id) for item in matched if item is not None
        ]
        if len(pairs) != len(set(pairs)):
            matched = [None] * len(matched)
        result[goal.candidate_id] = tuple(matched)
    return result


def _matches_title(local: str, title: re.Match[str], name: str) -> bool:
    """Match only a complete quoted stem, or both exact parts of a series reference."""
    if not NAMED_FILE_REFERENCE_RE.fullmatch(f"《{name}》") or _NEGATED_SOURCE.search(local):
        return False
    if NAMED_FILE_REFERENCE_RE.fullmatch(title[0]):
        return False
    stem = name.rsplit(".", 1)[0]
    prefix = FILENAME_SUFFIX_HINT.search(local)
    if prefix and prefix.end() == title.start():
        return stem.startswith((title[1] + "：", title[1] + ":")) and stem.endswith(
            prefix["suffix"]
        )
    series = SERIES_TITLE_PAIR.match(local)
    if series and title.end() <= series.end():
        family, sep, part = stem.replace("：", ":").partition(":")
        return bool(
            sep
            and family == series["series"]
            and (part == title[1] or re.fullmatch(re.escape(title[1]) + r"[0-9]{8}", part))
        )
    return stem == title[1]


def mask_bound_document_titles(text: str, names: tuple[str, ...]) -> str:
    """Mask source selectors only when the authorized file names prove their scope."""

    def mask(line: str) -> str:
        titles = list(_QUOTED_TITLE_RE.finditer(line))
        if len(titles) != len(names) or not titles:
            return line
        if not all(_matches_title(line, title, name) for title, name in zip(titles, names)):
            return line
        series = SERIES_TITLE_PAIR.match(line)
        prefix = FILENAME_SUFFIX_HINT.search(line)
        if series and len(titles) == 2:
            return line[: series.start("series")] + " " + line[series.end() :]
        if prefix and prefix.end() == titles[0].start():
            return line[: prefix.start()] + " " + line[titles[0].end() :]
        return _QUOTED_TITLE_RE.sub(" ", line)

    return "\n".join(mask(line) for line in text.split("\n"))


def _matches_quoted_subject(
    requirement: RequirementSpanV1, subject: SubjectMentionV1, query: str, name: str
) -> bool:
    span = subject.span
    if span is None or query[span.start : span.end] != subject.label:
        return False
    local = query[requirement.start : requirement.end]
    position = span.start - requirement.start, span.end - requirement.start
    return any(
        position in (title.span(), title.span(1)) and _matches_title(local, title, name)
        for title in _QUOTED_TITLE_RE.finditer(local)
    )


def _reviewed_title_match(
    requirement, subject, query: str, identity: AuthorizedDocumentIdentityV1
) -> bool:
    alias = identity.reviewed_title
    span = subject.span
    if not alias or span is None or query[span.start : span.end] != subject.label:
        return False
    local = query[requirement.start : requirement.end]
    if _NEGATED_SOURCE.search(local):
        return False
    start, end = span.start - requirement.start, span.end - requirement.start
    if subject.label == alias and local[start:end] == alias:
        if start > 0 and local[start - 1 : end + 1] == f"《{alias}》":
            return True
        return start == 0 and (
            not local[end:] or local[end:].startswith(("中", "里", "的", "，", " "))
        )
    return subject.label == f"《{alias}》" and local[start:end] == subject.label


def derived_subject_label(grant, goal_id, source, subject, query: str) -> str:
    """Keep the original verified mention in the candidate and the canonical name in the plan."""
    proof = grant.document_scope_derivation
    if proof and source.document_answer_purpose == "document_content":
        for pair in proof.pairs:
            if (
                pair.goal_id == goal_id
                and pair.subject_id == subject.subject_id
                and (
                    _matches_quoted_subject(
                        source.requirement_span, subject, query, pair.identity.display_name
                    )
                    or _reviewed_title_match(source.requirement_span, subject, query, pair.identity)
                )
            ):
                return pair.identity.display_name
    return subject.label


def _match_document_subject(
    candidate_id: str,
    requirement: RequirementSpanV1,
    subject: SubjectMentionV1,
    effective_query: str,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    document_available: Callable[[str, str], bool],
    allow_title_aliases: bool,
) -> GoalDocumentSubjectBindingV1 | None:
    span = subject.span
    if (
        span is None
        or span.start < requirement.start
        or span.end > requirement.end
        or span.end > len(effective_query)
        or effective_query[span.start : span.end] != subject.label
        or hashlib.sha256(subject.label.encode("utf-8")).hexdigest() != span.text_sha256
    ):
        logging.getLogger(__name__).info(
            "document subject match unavailable reason=SPAN_MISMATCH span_present=%s",
            span is not None,
        )
        return None
    matching = [
        item
        for item in identities
        if item.display_name == subject.label
        or (
            allow_title_aliases
            and (
                _matches_quoted_subject(requirement, subject, effective_query, item.display_name)
                or _reviewed_title_match(requirement, subject, effective_query, item)
            )
        )
    ]
    if historical_market_lookup(effective_query[requirement.start : requirement.end]):
        matching = [
            item
            for item in matching
            if allow_title_aliases
            and _reviewed_title_match(requirement, subject, effective_query, item)
        ]
    if any(_reviewed_title_match(requirement, subject, effective_query, item) for item in matching):
        alias = subject.label.removeprefix("《").removesuffix("》")
        if len(matching) != 1 or any(
            item != matching[0]
            and alias in (item.display_name.rsplit(".", 1)[0], item.reviewed_title)
            for item in identities
        ):
            return None
    live: list[AuthorizedDocumentIdentityV1] = []
    for identity in matching:
        try:
            available = document_available(identity.kb_id, identity.document_id)
        except Exception as exc:
            raise MultiGoalUnderstandingError("DOCUMENT_ADMISSION_UNAVAILABLE") from exc
        if available:
            live.append(identity)
    if len(live) != 1:
        logging.getLogger(__name__).info(
            "document subject match unavailable reason=TITLE_IDENTITY_UNRESOLVED title_matches=%d available_matches=%d",
            len(matching),
            len(live),
        )
        return None
    identity = live[0]
    return GoalDocumentSubjectBindingV1(
        subject_id=subject.subject_id,
        binding=GoalDocumentBindingV1(
            candidate_id=candidate_id,
            kb_id=identity.kb_id,
            release_id=identity.release_id,
            document_id=identity.document_id,
            revision_id=identity.revision_id,
            content_hash=identity.content_hash,
            matched_name_sha256=hashlib.sha256(identity.display_name.encode("utf-8")).hexdigest(),
        ),
    )


def resolve_goal_document_identities(
    candidate: UnderstandingCandidateV2,
    effective_query: str,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    *,
    document_available: Callable[[str, str], bool],
) -> tuple[GoalDocumentMatchV1, ...]:
    """Match only literal names inside each Goal's verified local span."""

    validate_requirement_spans(candidate, effective_query)
    keys = [(item.kb_id, item.document_id) for item in identities]
    if len(keys) != len(set(keys)):
        raise MultiGoalUnderstandingError("DOCUMENT_PROJECTION_INVALID")
    results: list[GoalDocumentMatchV1] = []
    for goal in candidate.goal_candidates:
        if goal.goal_type != "knowledge.question_answer":
            continue
        span = goal.requirement_span
        local_text = effective_query[span.start : span.end]
        matches: list[AuthorizedDocumentIdentityV1] = []
        for identity in identities:
            if identity.display_name not in local_text:
                continue
            try:
                live = document_available(identity.kb_id, identity.document_id)
            except Exception as exc:
                raise MultiGoalUnderstandingError("DOCUMENT_ADMISSION_UNAVAILABLE") from exc
            if live:
                matches.append(identity)
        if len(matches) != 1:
            results.append(
                GoalDocumentMatchV1(
                    candidate_id=goal.candidate_id,
                    missing_requirements=("document_identity",),
                )
            )
            continue
        matched = matches[0]
        results.append(
            GoalDocumentMatchV1(
                candidate_id=goal.candidate_id,
                binding=GoalDocumentBindingV1(
                    candidate_id=goal.candidate_id,
                    kb_id=matched.kb_id,
                    release_id=matched.release_id,
                    document_id=matched.document_id,
                    revision_id=matched.revision_id,
                    content_hash=matched.content_hash,
                    matched_name_sha256=hashlib.sha256(
                        matched.display_name.encode("utf-8")
                    ).hexdigest(),
                ),
            )
        )
    return tuple(results)


def resolve_goal_document_reply(
    candidate: UnderstandingCandidateV2,
    original_effective_query: str,
    target_candidate_id: str,
    reply_text: str,
    identities: tuple[AuthorizedDocumentIdentityV1, ...],
    *,
    document_available: Callable[[str, str], bool],
) -> GoalDocumentMatchV1:
    """Match one pinned Goal's reply against a caller-supplied authorized projection.

    This pure result is not a Grant. The caller must reauthorize and obtain a
    fresh active-Release projection before using it, then persist any identity
    through an independently versioned, non-executable state contract.
    """

    validate_requirement_spans(candidate, original_effective_query)
    target = next(
        (
            goal
            for goal in candidate.goal_candidates
            if goal.candidate_id == target_candidate_id
            and goal.goal_type == "knowledge.question_answer"
        ),
        None,
    )
    if target is None:
        raise MultiGoalUnderstandingError("DOCUMENT_TARGET_INVALID")
    keys = [(item.kb_id, item.document_id) for item in identities]
    if len(keys) != len(set(keys)):
        raise MultiGoalUnderstandingError("DOCUMENT_PROJECTION_INVALID")
    exact_name = reply_text.strip()
    matches: list[AuthorizedDocumentIdentityV1] = []
    for identity in identities:
        if identity.display_name != exact_name:
            continue
        try:
            live = document_available(identity.kb_id, identity.document_id)
        except Exception as exc:
            raise MultiGoalUnderstandingError("DOCUMENT_ADMISSION_UNAVAILABLE") from exc
        if live:
            matches.append(identity)
    if len(matches) != 1:
        return GoalDocumentMatchV1(
            candidate_id=target_candidate_id,
            missing_requirements=("document_identity",),
        )
    matched = matches[0]
    return GoalDocumentMatchV1(
        candidate_id=target_candidate_id,
        binding=GoalDocumentBindingV1(
            candidate_id=target_candidate_id,
            kb_id=matched.kb_id,
            release_id=matched.release_id,
            document_id=matched.document_id,
            revision_id=matched.revision_id,
            content_hash=matched.content_hash,
            matched_name_sha256=hashlib.sha256(matched.display_name.encode("utf-8")).hexdigest(),
        ),
    )


class ApprovedEntityRegistry(Protocol):
    def resolve(self, mentions: list[str]) -> list[EntityReference]: ...


class ApprovedSourceBindingRegistry(Protocol):
    def resolve(self, workspace: str) -> SourceBindingReference | None: ...


class EmptyEntityRegistry:
    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        del mentions
        return []


class EmptySourceBindingRegistry:
    def resolve(self, workspace: str) -> SourceBindingReference | None:
        del workspace
        return None


def validate_requirement_spans(candidate: UnderstandingCandidateV2, query: str) -> None:
    """Recheck model-selected spans before either resolution or authorization."""

    validate_shared_constraint_scope(candidate, query)
    validate_requirement_span_coverage(
        tuple(
            item.requirement_span
            for item in (*candidate.goal_candidates, *candidate.unmapped_requirements)
        ),
        query,
        shared_spans=tuple(item.source_span for item in candidate.shared_constraints),
    )


def validate_requirement_span_coverage(
    requirement_spans: tuple[RequirementSpanV1, ...],
    query: str,
    *,
    shared_spans: tuple[RequirementSpanV1, ...] = (),
) -> None:
    """The same source/hash/coverage guard for candidates and nonexecuting refs."""
    covered = [False] * len(query)
    spans = []
    for span in requirement_spans:
        if (
            span.end > len(query)
            or hashlib.sha256(query[span.start : span.end].encode("utf-8")).hexdigest()
            != span.text_sha256
        ):
            raise MultiGoalUnderstandingError("REQUIREMENT_SPAN_MISMATCH")
        covered[span.start : span.end] = [True] * (span.end - span.start)
        spans.append((span.start, span.end))
    for span in shared_spans:
        covered[span.start : span.end] = [True] * (span.end - span.start)
    if any(char.isalnum() and not covered[index] for index, char in enumerate(query)):
        raise MultiGoalUnderstandingError("REQUIREMENT_COVERAGE_INCOMPLETE")
    spans.sort()
    if any(left[1] > right[0] for left, right in zip(spans, spans[1:])):
        raise MultiGoalUnderstandingError("AMBIGUOUS_REQUIREMENT_SPANS")


_QUALITY_JUDGMENT_RE = re.compile(r"(?:好不好|怎么样|优[秀异]|差|增长|下降|表现)")
_VERSION_SIGNAL_RE = re.compile(
    r"(?:最新|新版|旧版|两版|新旧版|历史版本?|修订版|(?:19|20)\d{2}\s*年?\s*版|"
    r"第[一二三四五六七八九十\d]+版|版本(?:号)?)"
)
_MEASUREMENT_DURATION_RE = re.compile(
    r"(?:每|[一二两三四五六七八九十百\d]+\s*(?:个\s*)?)(?:秒钟?|分钟|小时|天|日|班次?|周)(?:里)?"
)
_CALENDAR_DURATION_PREFIX_RE = re.compile(
    r"(?:(?:过去|最近|近|前|后|这|上|本|下|第)(?:的|个)?|\d)\s*$"
)
_CALENDAR_DURATION_SUFFIX_RE = re.compile(r"^\s*(?:前|后|以来|之前|之后|之内|以内|内)")
_MEASUREMENT_CAPACITY_RE = re.compile(r"能|可|最多")
_NEGATED_SOURCE = re.compile(
    r"(?:不要|无需|别|勿|不)(?:按|依据|使用|看|查阅|查|根据|对照|比较|对比)"
)
_DURATION_COUNT = r"(?:\d{1,2}|[一二两三四五六七八九十百]{1,4})\s*"
_POLICY_DURATION_RE = re.compile(
    r"(?:员工|职工)?(?:当年)?(?:累计|连续)?(?:工作(?:年限)?|任职|在职|入职|工龄|司龄|年资|服务年限|[病事休请]假)"
    r"(?:累计|连续)?(?:正好|达到|已达|已满|未满|满|超过|不足|为|有|了)?\s*"
    rf"(?:{_DURATION_COUNT}年?(?:至|到|[-~])\s*)?{_DURATION_COUNT}"
    rf"(?:年(?:\s*{_DURATION_COUNT}个月)?|个月|天)(?!前|后|以来|内)"
    rf"|(?<!\d){_DURATION_COUNT}年(?:的)?(?:工龄|司龄|工作经验)"
)


_LEAVE_RULE_DURATION = re.compile(
    r"(?:正常|带薪)?(?:年休假|年假|[病事]假)(?:累计|连续)?(?:是|有|为)?(?:多久|多少天|几天|几个月|多少个月)"
    r"|(?:不(?:能|再|得)?|可(?:以)?)享受当年(?:年休假|年假)"
)


def _mask_policy_durations(text: str) -> str:
    """Keep offsets for candidate validation while removing non-calendar units."""
    return _POLICY_DURATION_RE.sub(lambda match: " " * len(match.group()), text)


def requires_source_name_confirmation(resolved: ResolvedGoalsV1) -> bool:
    """A file hint can require clarification. It cannot identify a document."""
    goals = resolved.candidate.goal_candidates
    if len(goals) != 1:
        return False
    goal = goals[0]
    if (
        goal.goal_type != "knowledge.question_answer"
        or goal.document_answer_purpose != "document_content"
        or goal.output_intent not in {"answer", "list"}
    ):
        return False
    if len(goal.subject_mentions) == 2:
        return (
            document_point_difference(goal.standalone_query) is not None
            or document_field_lookup(goal.standalone_query) is not None
        )
    if len(goal.subject_mentions) != 1:
        return False
    subject = goal.subject_mentions[0]
    text, requirement, span = goal.standalone_query, goal.requirement_span, subject.span
    if historical_market_lookup(text) or specification_lookup(text):
        return True
    title = _QUOTED_TITLE_RE.search(text)
    if (
        span is None
        or title is None
        or NAMED_FILE_REFERENCE_RE.fullmatch(title.group())
        or text.count("《") != 1
        or text.count("》") != 1
        or not requirement.start <= span.start < span.end <= requirement.end
        or (span.start - requirement.start, span.end - requirement.start)
        not in (title.span(), (title.start() + 1, title.end() - 1))
        or hashlib.sha256(text.encode()).hexdigest() != requirement.text_sha256
        or text[span.start - requirement.start : span.end - requirement.start] != subject.label
        or hashlib.sha256(subject.label.encode()).hexdigest() != span.text_sha256
    ):
        return False
    before, after = text[: title.start()], text[title.end() :]
    if _NEGATED_SOURCE.search(before):
        return False
    if FILENAME_SUFFIX_HINT.search(text):
        return True
    file_hint = re.search(r"(?:文件|文档|工作表)(?:中|里|的)?$", before) or re.match(
        r"(?:的)?(?:文件|文档|[^，。；！？\n]{0,16}工作表)", after
    )
    if file_hint:
        return True
    if not re.search(r"(?:按|根据|依据|仅看|只看|列出|对照)$", before):
        return False
    return bool(
        re.search(r"手册|说明书|资料表|图册|折页", subject.label)
        or re.search(r"(?:仅看|只看)$", before)
        and title.group().endswith("页》")
        or extract_brand_identifiers(before + " " + after)
    )


def _document_measurement_duration(
    goal: GoalUnderstandingCandidateV2, constraint: GoalConstraintCandidateV1, query: str
) -> bool:
    if (
        goal.goal_type != "knowledge.question_answer"
        or goal.output_intent != "answer"
        or goal.document_answer_purpose != "document_content"
    ):
        return False
    span = goal.requirement_span
    text = query[span.start : span.end]
    value = constraint.value_candidate.strip()
    offset = text.find(value)
    end = offset + len(value)
    if not value or offset < 0 or text.find(value, offset + 1) >= 0:
        return False
    # A semantic span may include a role or be absent. Re-anchor only a unique
    # literal inside a confirmed non-calendar clause of this same requirement.
    if any(
        match.start() <= offset and end <= match.end()
        for pattern in (_POLICY_DURATION_RE, _LEAVE_RULE_DURATION)
        for match in pattern.finditer(text)
    ):
        return True
    if not _MEASUREMENT_DURATION_RE.fullmatch(value):
        return False
    if constraint.span is not None:
        if (constraint.span.start, constraint.span.end) != (span.start + offset, span.start + end):
            return False
    following = text[end:]
    clause = re.split(r"[，,。！？!?；;\n]", following, maxsplit=1)[0]
    return (
        not _CALENDAR_DURATION_PREFIX_RE.search(text[:offset])
        and not _CALENDAR_DURATION_SUFFIX_RE.search(following)
        and (value.startswith("每") or _MEASUREMENT_CAPACITY_RE.search(clause) is not None)
    )


def mask_filename_suffix_hints(query: str) -> str:
    return FILENAME_SUFFIX_HINT.sub(lambda match: " " * len(match[0]), query)


def _document_condition_text(goal: GoalUnderstandingCandidateV2, query: str) -> str:
    """Named source text is not a business condition; verify its span before masking."""
    requirement = goal.requirement_span
    text = query[requirement.start : requirement.end]
    if goal.goal_type != "knowledge.question_answer" or goal.output_intent not in {
        "answer",
        "list",
        "summary",
        "comparison",
    }:
        return text
    # Preserve source offsets. A length of service or leave is not a calendar
    # year, even when the semantic candidate labels it as a time constraint.
    text = _mask_policy_durations(text)
    if goal.document_answer_purpose == "document_content":
        # Leave entitlement and its duration are fields in the rule. Keep calendar
        # references outside these clauses available to the original time guard.
        text = _LEAVE_RULE_DURATION.sub(lambda match: " " * len(match[0]), text)
        text = mask_filename_suffix_hints(text)
        if (
            goal.output_intent == "answer"
            and not goal.per_goal_constraints
            and len(goal.subject_mentions) == 1
            and (historical := historical_market_lookup(text))
            and goal.subject_mentions[0].label == historical[0]
        ):
            return re.sub(r"[0-9]{4}年", " " * 5, text)
    characters = list(text)
    for subject in goal.subject_mentions:
        span = subject.span
        if span is None:
            continue
        if not requirement.start <= span.start < span.end <= requirement.end:
            raise MultiGoalUnderstandingError("REQUIREMENT_SPAN_MISMATCH")
        inner_title = (
            requirement.start < span.start
            and span.end < requirement.end
            and query[span.start - 1] == "《"
            and query[span.end] == "》"
        )
        literal_file = inner_title and NAMED_FILE_REFERENCE_RE.fullmatch(f"《{subject.label}》")
        quoted_title = (inner_title or _QUOTED_TITLE_RE.fullmatch(subject.label)) and not (
            extract_order_identifiers(subject.label)
        )
        if goal.output_intent in {"answer", "list"} and not (literal_file or quoted_title):
            continue
        if (
            query[span.start : span.end] != subject.label
            or hashlib.sha256(subject.label.encode("utf-8")).hexdigest() != span.text_sha256
        ):
            raise MultiGoalUnderstandingError("REQUIREMENT_SPAN_MISMATCH")
        if any(
            constraint.span is not None
            and constraint.span.start < span.end
            and span.start < constraint.span.end
            and not (
                literal_file
                and constraint.kind == "version"
                and span.start <= constraint.span.start < constraint.span.end <= span.end
            )
            for constraint in goal.per_goal_constraints
        ):
            continue  # A named source cannot erase an explicit semantic condition.
        start, end = span.start - requirement.start, span.end - requirement.start
        characters[start:end] = " " * (end - start)
    return "".join(characters)


def _has_resolved_comparison_basis(query: str, resolution: TimeResolution) -> bool:
    return (
        resolution.comparison_time_range is not None
        or calendar_half_comparison_year(query) is not None
        or "同比" in query
        or "环比" in query
    )


def _requires_comparison(
    goal: GoalUnderstandingCandidateV2,
    condition: str,
    original: str,
    threshold: AnalysisAnswerV1 | None,
    has_basis: bool,
) -> bool:
    """A comparison requirement survives even if the second operand is missing."""
    if (
        has_basis
        or goal.goal_type == "business.comparison"
        or goal.output_intent == "comparison"
        or is_lf_two_month_comparison_request(condition)
    ):
        return True
    start = goal.requirement_span.start
    return any(
        item.kind == "comparison_basis"
        and not (
            threshold
            and item.span
            and threshold.repeats_limit(
                item.value_candidate, original, item.span.start - start, item.span.end - start
            )
        )
        for item in goal.per_goal_constraints
    )


class DeterministicResolver:
    """Binds only approved registry values; it never trusts LLM identifiers."""

    def __init__(
        self,
        *,
        entity_registry: ApprovedEntityRegistry | None = None,
        source_binding_registry: ApprovedSourceBindingRegistry | None = None,
        reference_date: date,
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
        record_range_lookup_enabled: bool = False,
        order_range_reference_date: date | None = None,
    ) -> None:
        self._entity_registry = entity_registry or EmptyEntityRegistry()
        self._source_binding_registry = source_binding_registry or EmptySourceBindingRegistry()
        self._reference_date = reference_date
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled
        self._record_range_lookup_enabled = record_range_lookup_enabled
        self._order_range_reference_date = order_range_reference_date

    def resolve(
        self,
        candidate: UnderstandingCandidate,
        packet: ContextPacket,
        *,
        entity_query: str | None = None,
        entity_mentions: list[str] | None = None,
    ) -> ResolvedUnderstanding:
        if (entity_query is None) != (entity_mentions is None):
            raise ValueError("entity projection requires both query and mentions")
        missing: list[str] = []
        rule_hits: list[str] = []
        conflicts: list[str] = []
        resolved_slot_refs: list[str] = []

        db_slots = extract_slots(packet.effective_query)
        business_identifier = (
            db_slots.order_number
            or db_slots.express_no
            or db_slots.brand_number
            or db_slots.driver_name
        )
        query_entity_refs = self._entity_registry.resolve([entity_query or packet.effective_query])
        candidate_mentions = (
            entity_mentions
            if entity_mentions is not None
            else list(
                dict.fromkeys(
                    [
                        *candidate.entity_mentions,
                        *(
                            mention
                            for goal in candidate.goal_candidates
                            for mention in goal.entity_mentions
                        ),
                    ]
                )
            )
        )
        candidate_entity_refs = self._entity_registry.resolve(candidate_mentions)
        entity_refs = query_entity_refs or candidate_entity_refs
        if query_entity_refs:
            rule_hits.append("ENTITY_REGISTRY_MATCH")
            if candidate_mentions and {item.entity_id for item in query_entity_refs} != {
                item.entity_id for item in candidate_entity_refs
            }:
                conflicts.append("ENTITY_CANDIDATE_OVERRIDDEN")
        if candidate_mentions and not entity_refs:
            # A record identifier is not an additional company/entity scope.
            # Disambiguate only exact mentions in lookup-only candidates;
            # unknown entities and composite analysis keep the existing gate.
            identifier_mentions_only = (
                business_identifier is not None
                and (
                    entity_query is not None
                    or {goal.goal_type for goal in candidate.goal_candidates}
                    == {"business.order.lookup"}
                )
                and all(
                    is_business_identifier_mention(mention, business_identifier)
                    for mention in candidate_mentions
                )
            )
            if identifier_mentions_only:
                rule_hits.append("BUSINESS_IDENTIFIER_ENTITY_DISAMBIGUATED")
            else:
                missing.append("entity")

        def resolve_period(text: str) -> TimeResolution:
            return resolve_time_expression(
                text,
                reference_date=self._reference_date,
                compact_same_year_ranges=self._compact_date_range_enabled,
                relative_periods=self._relative_time_enabled,
            )

        time_query = calendar_query = packet.effective_query
        candidate_time_expression = _candidate_time_expression(candidate)
        if candidate.workspace_candidate == "knowledge":
            time_query = _mask_policy_durations(time_query)
            # V1 has no verified title subjects. Prefer a period explicitly
            # outside the title without discarding the only time condition.
            calendar_query = _QUOTED_TITLE_RE.sub(" ", time_query)
            if (
                candidate_time_expression in packet.effective_query
                and candidate_time_expression not in time_query
            ):
                candidate_time_expression = ""
        query_time_resolution = resolve_period(calendar_query)
        if calendar_query != time_query and query_time_resolution.time_range is None:
            query_time_resolution = resolve_period(time_query)
        candidate_time_resolution = resolve_period(candidate_time_expression)
        time_resolution = (
            query_time_resolution
            if query_time_resolution.time_range is not None
            else candidate_time_resolution
        )
        if query_time_resolution.time_range is not None:
            rule_hits.append("TIME_EXPRESSION_DETERMINISTIC")
            if (
                candidate_time_resolution.time_range is not None
                and candidate_time_resolution.time_range != query_time_resolution.time_range
            ):
                conflicts.append("TIME_CANDIDATE_OVERRIDDEN")
        missing.extend(time_resolution.missing_slots)
        if time_resolution.time_range is not None:
            resolved_slot_refs.append(
                _slot_ref(
                    "time_scope",
                    f"{time_resolution.time_range.start.isoformat()}:{time_resolution.time_range.end.isoformat()}",
                )
            )

        candidate_identifiers = {
            slot.value
            for goal in candidate.goal_candidates
            for slot in goal.slot_candidates
            if slot.slot_type == "business_identifier"
        }
        if business_identifier:
            rule_hits.append("BUSINESS_IDENTIFIER_DETERMINISTIC")
            resolved_slot_refs.append(_slot_ref("business_identifier", business_identifier))
            if candidate_identifiers and candidate_identifiers != {business_identifier}:
                conflicts.append("BUSINESS_IDENTIFIER_CANDIDATE_OVERRIDDEN")

        if _has_resolved_comparison_basis(packet.effective_query, time_resolution):
            rule_hits.append("COMPARISON_BASIS_DETERMINISTIC")
            resolved_slot_refs.append(_slot_ref("comparison_basis", packet.effective_query))

        source_binding = None
        if candidate.workspace_candidate in {"business", "hybrid"}:
            source_binding = self._source_binding_registry.resolve(candidate.workspace_candidate)
            if source_binding is None or source_binding.status != "enabled":
                missing.append("source_binding")

        evaluation_frame = _evaluation_frame(
            query=packet.effective_query,
            time_range=time_resolution.time_range,
            comparison_time_range=time_resolution.comparison_time_range,
            missing=missing,
        )
        return ResolvedUnderstanding(
            candidate=candidate,
            entity_refs=entity_refs,
            time_range=time_resolution.time_range,
            comparison_time_range=time_resolution.comparison_time_range,
            source_binding=source_binding,
            evaluation_frame=evaluation_frame,
            missing_slots=list(dict.fromkeys(missing)),
            resolved_slot_refs=list(dict.fromkeys(resolved_slot_refs)),
            deterministic_rule_hits=list(dict.fromkeys(rule_hits)),
            candidate_conflicts=list(dict.fromkeys(conflicts)),
        )

    def resolve_goals(
        self,
        candidate: UnderstandingCandidateV2,
        packet: ContextPacket,
        *,
        goal_registry: GoalRegistry,
        bind_analysis: bool = False,
        sales_clarification: bool = False,
        reviewed_metric: SalesMeasureEvidence | None = None,
    ) -> ResolvedGoalsV1:
        """Resolve v2 goals only from their server-verified original query spans.

        This does not grant scope or route a capability. In particular, the
        model's standalone_query and candidate slots cannot become bindings.
        """

        # Shared conditions require a provenance-bound contract. Until then,
        # overlapping spans may silently borrow another Goal's conditions.
        validate_requirement_spans(candidate, packet.effective_query)
        registered_types = frozenset(item.goal_type for item in goal_registry.goals)
        if any(
            goal.goal_type not in registered_types
            for goal in candidate.goal_candidates
            if any(
                goal.candidate_id in shared.target_candidate_ids
                for shared in candidate.shared_constraints
            )
        ):
            raise MultiGoalUnderstandingError("SHARED_CONDITION_TARGET_UNREGISTERED")
        candidate = retain_unregistered_requirements(
            candidate,
            registered_goal_types=registered_types,
        )
        shared_times: dict[str, tuple[TimeRange, str]] = {}
        for shared in candidate.shared_constraints:
            source = shared.source_span
            original_source = packet.effective_query[source.start : source.end]
            years = set(re.findall(r"(?:19|20)\d{2}", original_source))
            time_resolution = resolve_time_expression(
                original_source,
                reference_date=self._reference_date,
                require_contiguous_months=bind_analysis,
                compact_same_year_ranges=self._compact_date_range_enabled,
                relative_periods=self._relative_time_enabled,
            )
            if (
                len(years) > 1
                or time_resolution.time_range is None
                or time_resolution.comparison_time_range is not None
                or time_resolution.missing_slots
            ):
                raise MultiGoalUnderstandingError("SHARED_CONDITION_UNRESOLVED")
            for target_id in shared.target_candidate_ids:
                shared_times[target_id] = (
                    time_resolution.time_range,
                    f"shared:time:{source.text_sha256}",
                )
        results: list[ResolvedGoalV1] = []
        canonical_goals = []
        for goal in candidate.goal_candidates:
            definition = goal_registry.require(goal.goal_type)
            span = goal.requirement_span
            original = packet.effective_query[span.start : span.end]
            condition_text = _document_condition_text(goal, packet.effective_query)

            missing: list[str] = []
            conflicts: list[str] = []
            slot_refs: list[str] = []
            metric_id = None
            checked_threshold = None
            analytics = goal.goal_type in {"business.descriptive_analysis", "business.comparison"}
            single_analysis = (
                sales_clarification
                and bind_analysis
                and analytics
                and len(candidate.goal_candidates) == 1
                and not candidate.shared_constraints
                and not candidate.unmapped_requirements
            )
            anchor = packet.analysis_anchor if goal.analysis_followup else None
            threshold_edit = goal.analysis_followup == "replace_threshold"
            metric_edit = goal.analysis_followup == "replace_metric"
            if goal.analysis_followup in {"replace_metric", "replace_period"} and (
                not sales_clarification
                or not anchor
                or anchor.metric_id not in SALES_METRICS
                or candidate.desired_output == "report"
                or candidate.deliverable_spec.export_formats
                or changes_metric_choice_scope(metric_condition_text(goal, original))
                or any(c.kind == "comparison_basis" for c in goal.per_goal_constraints)
            ):
                raise MultiGoalUnderstandingError("LF_FOLLOWUP_SCOPE_INVALID")
            if goal.analysis_followup and (
                not analytics
                or not bind_analysis
                or len(candidate.goal_candidates) != 1
                or candidate.shared_constraints
                or candidate.unmapped_requirements
                or original != packet.effective_query
                or goal.recent_business_review
                or (goal.analysis_followup == "prior_year_comparison")
                != (goal.goal_type == "business.comparison")
                or anchor
                and bool(anchor.threshold_only) != threshold_edit
                or threshold_edit
                and (
                    not anchor
                    or not goal.analysis_answer
                    or goal.analysis_answer.operation != "threshold"
                )
                or not threshold_edit
                and goal.analysis_answer
                and goal.analysis_answer.operation != "total"
            ):
                raise MultiGoalUnderstandingError("LF_FOLLOWUP_SCOPE_INVALID")
            if analytics and bind_analysis:
                if _NEGATED_SOURCE.search(original):
                    raise MultiGoalUnderstandingError("LF_ANALYTICS_SCOPE_UNSUPPORTED")
                if single_analysis and goal.goal_type == "business.comparison":
                    condition_text = comparison_condition_text(condition_text)
                metric_id = approved_goal_metric(
                    goal,
                    packet.effective_query,
                    reviewed_metric=reviewed_metric if single_analysis else None,
                )
                if goal.metric_alternatives and metric_id:
                    # A partial or duplicate menu must never collapse into a direct query.
                    raise MultiGoalUnderstandingError("LF_METRIC_CHOICE_SCOPE_INVALID")
                if goal.analysis_followup:
                    if anchor and not compatible_measure_edit(
                        metric_condition_text(goal, original),
                        anchor.metric_id,
                        metric_id,
                        goal.analysis_followup,
                    ):
                        raise MultiGoalUnderstandingError("LF_ANALYTICS_METRIC_CONFLICT")
                    if not metric_edit:
                        metric_id = anchor.metric_id if anchor else None
                    # A default presentation carries no new display constraint.
                    if (
                        anchor
                        and not threshold_edit
                        and goal.goal_type == "business.descriptive_analysis"
                        and (
                            not goal.analysis_answer
                            or goal.analysis_answer.presentation == "standard"
                        )
                        and anchor.presentation != "standard"
                    ):
                        answer = AnalysisAnswerV1(
                            operation="total", presentation=anchor.presentation
                        )
                        goal = goal.model_copy(update={"analysis_answer": answer})
                if goal.analysis_answer and goal.analysis_answer.needs_threshold:
                    if (
                        len(candidate.goal_candidates) != 1
                        or candidate.unmapped_requirements
                        or goal.analysis_followup
                        or goal.goal_type != "business.descriptive_analysis"
                    ):
                        raise MultiGoalUnderstandingError("LF_THRESHOLD_INVALID")
                    missing.append("threshold")
                elif (
                    goal.analysis_answer
                    and goal.analysis_answer.threshold is not None
                    and metric_id
                ):
                    try:
                        if threshold_edit:
                            goal.analysis_answer.verify_threshold_edit(original, metric_id)
                        else:
                            goal.analysis_answer.limit(original, metric_id)
                    except ValueError as exc:
                        raise MultiGoalUnderstandingError("LF_THRESHOLD_INVALID") from exc
                    # A numeric threshold can look like a calendar year.
                    checked_threshold = goal.analysis_answer
                    condition_text = condition_text.replace(goal.analysis_answer.threshold, " ")
                if metric_id:
                    slot_refs.extend(
                        (_slot_ref("objective", original), _slot_ref("metric", metric_id))
                    )
                else:
                    missing.append("objective")
                goal = goal.model_copy(update={"standalone_query": original})
            elif analytics:
                metric_status = analytical_metric_status(original)
                if metric_status == "unconfirmed":
                    missing.append("objective")
                elif metric_status == "unapproved":
                    slot_refs.append(_slot_ref("objective", original))
                elif select_lf_metric_intent(original) is not None:
                    slot_refs.append(_slot_ref("objective", original))
            entity_refs = tuple(self._entity_registry.resolve([original]))
            slots = extract_slots(condition_text)
            identifiers = extract_order_identifiers(condition_text)
            identifier = (
                slots.order_number or slots.express_no or slots.brand_number or slots.driver_name
            )
            from app.domain.db.lf_order_detail import (
                DETAIL_GOAL_RULES,
                DETAIL_SOURCES,
                ORDER_GRADE_GOAL,
                PRODUCT_TREND_GOAL,
                resolve_detail_buyer,
            )

            detail_rule = DETAIL_GOAL_RULES.get(goal.goal_type)
            if goal.goal_type == PRODUCT_TREND_GOAL and not goal.depends_on_candidate_ids:
                products = extract_brand_identifiers(condition_text)
                identifier = products[0] if len(products) == 1 else None
                if not identifier:
                    missing.append("business_identifier")
                if len(products) > 1:
                    conflicts.append("AMBIGUOUS_BUSINESS_IDENTIFIER")
            if goal.goal_type == ORDER_GRADE_GOAL:
                from app.domain.query_routing.order_grade import (
                    ORDER_GRADE_REFERENCE,
                    order_grade_identifiers,
                )

                history = (
                    packet.recent_window
                    if (
                        packet.query_plan.rule_hit == ORDER_GRADE_REFERENCE
                        and original == packet.envelope.raw_query
                    )
                    else ()
                )
                identifiers = (
                    order_grade_identifiers(original, history)
                    if (
                        original == packet.envelope.raw_query[span.start : span.end]
                        and not goal.depends_on_candidate_ids
                    )
                    else ()
                )
                identifier = identifiers[0] if len(identifiers) == 1 else None
            if goal.goal_type == "business.order.lookup":
                identifier = (
                    slots.brand_number
                    if self._record_range_lookup_enabled and slots.is_record_range
                    else slots.order_number
                    if slots.query_type == "sales_order"
                    else None
                )
            record_range = (
                self._record_range_lookup_enabled
                and goal.goal_type == "business.order.lookup"
                and slots.is_record_range
            )
            if (
                record_range
                or detail_rule
                or (
                    goal.goal_type == "knowledge.question_answer"
                    and goal.document_answer_purpose == "document_content"
                    and (
                        FILENAME_SUFFIX_HINT.search(original)
                        or document_point_difference(original) is not None
                        or document_field_lookup(original)
                        or historical_market_lookup(original)
                        or specification_lookup(original)
                    )
                )
            ):
                goal = goal.model_copy(update={"standalone_query": original})
            if len(identifiers) > 1 and "business_identifier" in definition.blocking_slot_types:
                identifier = None
                conflicts.append("AMBIGUOUS_BUSINESS_IDENTIFIER")
            if identifier:
                slot_refs.append(_slot_ref("business_identifier", identifier))
                proposed = {
                    item.value
                    for item in goal.slot_candidates
                    if item.slot_type == "business_identifier"
                }
                if proposed and {value.upper() for value in proposed} != {identifier.upper()}:
                    conflicts.append("BUSINESS_IDENTIFIER_CANDIDATE_OVERRIDDEN")

            if (
                bind_analysis
                and goal.goal_type == "business.descriptive_analysis"
                and goal.analysis_answer
                and goal.analysis_answer.operation in {"monthly_mean", "total"}
                and re.search(r"合计|总计|平均|月均|均值", condition_text)
            ):
                # A standalone opt-out is not a missing comparison operand.
                # Keep the user's original spans intact for all provenance checks.
                condition_text = re.sub(
                    r"(?:^|(?<=[，,。；;]))\s*(?:不要|不需要|不用|无需|别|不)"
                    r"(?:计算|算|看|做)?(?:同比|环比)(?=\s*(?:[，,。；;！？!?]|$))",
                    lambda m: " " * len(m[0]),
                    condition_text,
                )
            calendar_text = (
                mask_bound_metric(condition_text, metric_id) if metric_id else condition_text
            )
            if goal.analysis_followup:
                if entity_refs or identifier:
                    raise MultiGoalUnderstandingError("LF_FOLLOWUP_SCOPE_INVALID")
                time = (
                    followup_months(
                        calendar_text,
                        goal.analysis_followup,
                        *anchor.primary_period.bounds,
                        reference_date=self._reference_date,
                    )
                    if anchor
                    else TimeResolution(missing_slots=["time_range"])
                )
            else:
                time = resolve_time_expression(
                    mask_order_identifiers(calendar_text),
                    reference_date=self._reference_date,
                    before_metric_mask=(
                        mask_order_identifiers(condition_text)
                        if calendar_text != condition_text
                        else None
                    ),
                    require_contiguous_months=bind_analysis and analytics,
                    comparison_requested=(
                        single_analysis
                        and goal.goal_type == "business.comparison"
                        and metric_id in SALES_METRICS
                    ),
                    share_comparison_year=single_analysis and metric_id in SALES_METRICS,
                    compact_same_year_ranges=self._compact_date_range_enabled,
                    relative_periods=self._relative_time_enabled,
                    unscoped_month_year=(
                        self._order_range_reference_date.year
                        if record_range and self._order_range_reference_date is not None
                        else None
                    ),
                )
            if bind_analysis and analytics:
                # A day or open month cannot be represented by a monthly binding.
                for period in (time.time_range, time.comparison_time_range):
                    if period:
                        try:
                            AnalysisPeriodV1.from_range(period)
                        except ValueError:
                            time = TimeResolution(missing_slots=["time_range"])
                            break
            if (
                single_analysis
                and goal.goal_type == "business.comparison"
                and original == packet.effective_query
                and not goal.analysis_followup
                and not goal.recent_business_review
                and metric_id in SALES_METRICS
                and candidate.desired_output != "report"
                and not candidate.deliverable_spec.export_formats
                and time.comparison_time_range
            ):
                # An explicit opt-out survives an omitted optional presentation hint.
                display = goal.analysis_answer or AnalysisAnswerV1(
                    operation="total", presentation="standard"
                )
                if display.is_comparison_display(original):
                    goal = goal.model_copy(
                        update={"analysis_answer": display, "standalone_query": original}
                    )
                elif goal.analysis_answer:
                    raise MultiGoalUnderstandingError("LF_ANSWER_SCOPE_INVALID")
            elif goal.analysis_answer and (
                time.comparison_time_range or goal.goal_type == "business.comparison"
            ):
                raise MultiGoalUnderstandingError("LF_ANSWER_SCOPE_INVALID")
            canonical_goals.append(goal)
            inherited_origins: tuple[str, ...] = ()
            shared_time = shared_times.get(goal.candidate_id)
            effective_time = time.time_range
            time_conflict = bool(
                shared_time
                and (
                    (
                        time.missing_slots
                        and any(item.kind == "time" for item in goal.per_goal_constraints)
                    )
                    or time.comparison_time_range is not None
                    or effective_time is not None
                    and effective_time != shared_time[0]
                )
            )
            if time_conflict:
                effective_time = None
                missing.append("time_scope")
                conflicts.append("SHARED_TIME_CONFLICT")
            elif shared_time and effective_time is None:
                effective_time = shared_time[0]
                inherited_origins = (shared_time[1],)
            if (
                "time_scope" in definition.blocking_slot_types
                or any(
                    item.kind == "time"
                    and not _document_measurement_duration(goal, item, packet.effective_query)
                    and not (
                        goal.goal_type == "knowledge.question_answer"
                        and item.span is not None
                        and span.start <= item.span.start < item.span.end <= span.end
                        and item.value_candidate
                        == packet.effective_query[item.span.start : item.span.end]
                        and not condition_text[
                            item.span.start - span.start : item.span.end - span.start
                        ].strip()
                    )
                    for item in goal.per_goal_constraints
                )
                or record_range
            ) and not shared_time:
                missing.extend(
                    "time_scope" if record_range else item for item in time.missing_slots
                )
            if effective_time is not None:
                slot_refs.append(
                    _slot_ref(
                        "time_scope",
                        f"{effective_time.start.isoformat()}:{effective_time.end.isoformat()}",
                    )
                )
            has_basis = _has_resolved_comparison_basis(condition_text, time)
            if (
                bind_analysis
                and analytics
                and time.comparison_time_range is None
                and _requires_comparison(
                    goal, condition_text, original, checked_threshold, has_basis
                )
            ):
                missing.append("comparison_basis")
            elif has_basis:
                slot_refs.append(_slot_ref("comparison_basis", original))

            version_intent = None
            if _VERSION_SIGNAL_RE.search(condition_text) or any(
                item.kind == "version"
                for item in goal.per_goal_constraints
                if item.span is None
                or not span.start <= item.span.start < item.span.end <= span.end
                or condition_text[item.span.start - span.start : item.span.end - span.start].strip()
            ):
                # Catalog-backed effective-version selection belongs to a later
                # boundary. A model claim of "latest" is not a resolved version.
                version_intent = "unresolved"
                missing.append("version_basis")
            for required in definition.blocking_slot_types:
                if not any(ref.startswith(f"slot:{required}:") for ref in slot_refs):
                    missing.append(required)
            if goal.goal_type == "business.customer_orders":
                buyer = resolve_detail_buyer(goal, original, entity_refs)
                if buyer:
                    slot_refs.append(_slot_ref("detail_buyer", buyer))
                else:
                    missing.append("entity")
            if (
                goal.goal_type == "business.order_shipments"
                and not identifiers
                and not goal.depends_on_candidate_ids
            ):
                missing.append("business_identifier")
            results.append(
                ResolvedGoalV1(
                    candidate_id=goal.candidate_id,
                    entity_refs=entity_refs,
                    source_binding=(
                        SourceBindingReference(
                            binding_id=DETAIL_SOURCES[detail_rule], status="enabled"
                        )
                        if detail_rule
                        else self._source_binding_registry.resolve(candidate.workspace_candidate)
                        if definition.domain == "business"
                        else None
                    ),
                    record_query_type="order_by_brand" if record_range else slots.query_type,
                    resolved_slot_refs=tuple(dict.fromkeys(slot_refs)),
                    time_scope=effective_time,
                    analysis_version=ANALYSIS_VERSION if bind_analysis and analytics else None,
                    metric_id=metric_id,
                    comparison_period=time.comparison_time_range
                    if bind_analysis and analytics
                    else None,
                    comparison_direction="primary_minus_comparison"
                    if bind_analysis and analytics and time.comparison_time_range
                    else None,
                    version_intent=version_intent,
                    missing_requirements=tuple(dict.fromkeys(missing)),
                    conflicts=tuple(dict.fromkeys(conflicts)),
                    inherited_constraint_origins=inherited_origins,
                )
            )
        return ResolvedGoalsV1(
            candidate=candidate.model_copy(update={"goal_candidates": tuple(canonical_goals)}),
            goal_resolutions=tuple(results),
        )


def is_business_identifier_mention(mention: str, identifier: str) -> bool:
    """A mention denotes only the already deterministic record identifier."""
    return mention.strip().casefold().replace("\uff0d", "-") == identifier.casefold()


def _candidate_time_expression(candidate: UnderstandingCandidate) -> str:
    if candidate.time_expression:
        return candidate.time_expression
    return next(
        (item.time_expression for item in candidate.goal_candidates if item.time_expression),
        "",
    )


def _evaluation_frame(
    *,
    query: str,
    time_range: TimeRange | None,
    comparison_time_range: TimeRange | None,
    missing: list[str],
) -> EvaluationFrame | None:
    if not _QUALITY_JUDGMENT_RE.search(query):
        return None
    benchmarks: list[Literal["previous_period", "year_over_year", "business_target"]] = []
    if "同比" in query or comparison_time_range is not None:
        benchmarks.append("year_over_year")
    if "环比" in query:
        benchmarks.append("previous_period")
    if "目标" in query:
        benchmarks.append("business_target")
    if not benchmarks:
        missing.append("evaluation_benchmark")
        return None
    if time_range is None:
        return None
    return EvaluationFrame(
        current_period=time_range,
        benchmarks=benchmarks,
        evaluation_rule=";".join(benchmarks),
    )
