"""Untrusted semantic interpretation for an AgentRun.

The LLM may only fill this candidate DTO. It cannot select a source, assign a
role, form a database query, or produce an executable tool invocation.
"""

from __future__ import annotations

import dataclasses
import json
import hashlib
import logging
import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, get_args
from app.domain.observability.sink import observe_stage

from app.domain.query_routing.analysis_binding import AnalysisAnswerV1, AnalysisFollowup
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
    model_serializer,
)
from pydantic_core import PydanticCustomError

from app.domain.agent_run.models import ContextPacket
from app.domain.context.query_plan import EXPLICIT_CONDITION_EDIT
from app.domain.query_routing.attachment_order_question import OrderCandidate, OrderReviewWindow
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.query_routing.goal_registry import DocumentAnswerPurpose, GoalOutputIntent
from app.domain.query_routing.knowledge_overview import OverviewPoints, is_subject_overview
from app.domain.query_routing.intent_taxonomy import IntentFamily, IntentSubtype
from app.domain.query_routing.lf_metric_intent import file_generation_forbidden
from app.domain.query_routing.query_envelope import DeliveryPreference

if TYPE_CHECKING:
    from app.domain.query_routing.semantic_task_context import AnalysisScopeV1
    from app.domain.query_routing.lf_metric_intent import SalesMeasureEvidence

    SalesReview = Callable[[str, bool, SalesMeasureEvidence | None, bool], bool]

# Explicit document slots remain untrusted names until the authorized catalog binds them.
_EXPLICIT_FULLTEXT_FILENAME = re.compile(
    r"《([^《》\r\n]{1,250}\.(?:pdf|docx|txt|md))》", re.IGNORECASE
)
QUOTED_DOCUMENT_TITLE = re.compile(r"《([^《》\r\n]+)》")
FILENAME_SUFFIX_HINT = re.compile(
    r"(?:文件名|文档名)以\s*(?P<suffix>[0-9]{6,8})\s*(?:结尾|收尾)(?:的)?\s*(?=《[^《》\r\n]+》)"
)
SERIES_TITLE_PAIR = re.compile(
    r"^(?:请)?(?:比较|对比|对照)\s*(?P<series>[^《》\s，,。；;]{1,64}?)"
    r"《[^《》\r\n]+》\s*(?:和|与|及|、)\s*《[^《》\r\n]+》"
)


_MAX_UNDERSTANDING_RESPONSE_CHARS = 65_536
MIN_SEMANTIC_CONFIDENCE = 0.6
ReportCandidateStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DeliverableSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    response_mode: Literal["answer_only", "inline_analysis", "report_only", "analysis_and_report"]
    inline_components: list[
        Literal["summary", "kpi", "chart", "table_preview", "citations", "limitations"]
    ] = Field(default_factory=list)
    report_mode: Literal["none", "offer", "auto"] = "none"
    report_type: str | None = None
    report_detail: Literal["summary", "full"] = "summary"
    export_formats: list[Literal["pdf", "xlsx"]] = Field(default_factory=list)


def requested_export_formats(query: str) -> tuple[str, ...]:
    if file_generation_forbidden(query):
        return ()
    formats = []
    for clause in re.split(r"[，。；,;！!？?]", query):
        if not re.search(r"导出|输出|生成|保存|下载|做成|转成|制作", clause):
            continue
        if re.search(r"不要|不需要|不用|无需|别", clause):
            continue
        for name, expression in (("xlsx", r"Excel|xlsx"), ("pdf", r"PDF")):
            if re.search(expression, clause, re.I) and name not in formats:
                formats.append(name)
    return tuple(formats)


def resolved_candidate_delivery(
    candidate: UnderstandingCandidateV2, preference: DeliveryPreference, query: str
) -> DeliveryPreference:
    """Bind candidate delivery to verified request text; this grants no execution capability."""
    if file_generation_forbidden(query):
        preference = preference.model_copy(update={"export_formats": ()})
        formats = ()
    else:
        formats = tuple(candidate.deliverable_spec.export_formats)
    if not set(formats).issubset({*requested_export_formats(query), *preference.export_formats}):
        raise MultiGoalUnderstandingError("DELIVERY_INTENT_SOURCE_MISMATCH")
    report = any(g.goal_type == "delivery.report_request" for g in candidate.goal_candidates)
    mode = (
        "report"
        if report
        else (candidate.desired_output if preference.mode == "answer" else preference.mode)
    )
    if mode == "report" and not report:
        mode = "analysis" if candidate.desired_output == "analysis" else "answer"
    return DeliveryPreference(
        mode=mode,
        stream=preference.stream,
        export_formats=tuple(dict.fromkeys((*preference.export_formats, *formats))),
    )


class SlotCandidate(BaseModel):
    """Untrusted semantic slot candidate; never an authoritative slot value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot_type: Literal["business_identifier", "time_scope", "entity", "comparison_basis", "metric"]
    value: str = Field(min_length=1, max_length=512)


class GoalUnderstandingCandidate(BaseModel):
    """One untrusted user-outcome candidate emitted by the understanding model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    ordinal: int = Field(ge=1, le=32)
    goal_type: str = Field(pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
    objective: str = Field(min_length=1, max_length=1_000)
    standalone_query: str = Field(min_length=1, max_length=16_000)
    entity_mentions: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    time_expression: str | None = Field(default=None, max_length=256)
    order_intent: OrderCandidate | None = Field(default=None, exclude_if=lambda v: v is None)
    slot_candidates: tuple[SlotCandidate, ...] = Field(default_factory=tuple, max_length=16)
    depends_on_candidate_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _order_intent_scope(self):
        if (
            self.order_intent is not None
            and self.goal_type != "knowledge.attachment_full_text_analysis"
        ):
            raise ValueError("ATTACHMENT_ORDER_INTENT_SCOPE")
        return self


class RequirementSpanV1(BaseModel):
    """Untrusted offsets, verified against the frozen effective query at parse time."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: int = Field(ge=0)
    end: int = Field(gt=0)
    # The model proposes offsets only; this value is filled and verified by the server.
    text_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _ordered(self) -> "RequirementSpanV1":
        if self.end <= self.start:
            raise ValueError("requirement span must be non-empty")
        return self


class SubjectMentionV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    label: str = Field(min_length=1, max_length=256)
    span: RequirementSpanV1 | None = None
    needs_identity_confirmation: bool = False


class GoalConstraintCandidateV1(BaseModel):
    """Semantic constraint only; never a resolved slot or authorization decision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["time", "version", "business_identifier", "entity", "comparison_basis", "metric"]
    value_candidate: str = Field(min_length=1, max_length=512)
    span: RequirementSpanV1 | None = None


class SharedConstraintCandidateV1(BaseModel):
    """Untrusted proposal for a bounded, explicit shared time condition."""

    kind: Literal["time"]
    source_span: RequirementSpanV1
    scope_span: RequirementSpanV1
    target_candidate_ids: tuple[str, ...] = Field(min_length=2, max_length=32)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def _targets_are_distinct(self) -> "SharedConstraintCandidateV1":
        if len(set(self.target_candidate_ids)) != len(self.target_candidate_ids):
            raise ValueError("shared constraint targets must be unique")
        return self


class GoalUnderstandingCandidateV2(GoalUnderstandingCandidate):
    analysis_followup: AnalysisFollowup | None = Field(default=None, exclude_if=lambda v: v is None)
    analysis_answer: AnalysisAnswerV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    metric_alternatives: tuple[str, ...] = Field(
        default=(), max_length=16, exclude_if=lambda v: not v
    )
    recent_business_review: Literal[True] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    overview_points: OverviewPoints = ()
    document_answer_purpose: DocumentAnswerPurpose | None = None
    requirement_span: RequirementSpanV1
    subject_mentions: tuple[SubjectMentionV1, ...] = Field(default_factory=tuple, max_length=16)
    per_goal_constraints: tuple[GoalConstraintCandidateV1, ...] = Field(
        default_factory=tuple, max_length=16
    )
    output_intent: GoalOutputIntent

    @model_serializer(mode="wrap")
    def _omit_absent_purpose(self, handler):
        values = handler(self)
        if self.document_answer_purpose is None:
            values.pop("document_answer_purpose", None)
        if not self.overview_points:
            values.pop("overview_points", None)
        return values

    @model_validator(mode="after")
    def _unique_subjects(self) -> "GoalUnderstandingCandidateV2":
        ids = [item.subject_id for item in self.subject_mentions]
        if len(ids) != len(set(ids)):
            raise ValueError("subject ids must be unique within a goal")
        return self


class UnmappedRequirementV1(BaseModel):
    """An understood request part that cannot become an executable Goal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    ordinal: int = Field(ge=1, le=32)
    requirement_span: RequirementSpanV1
    safe_reason_code: Literal[
        "UNREGISTERED_GOAL",
        "CAPABILITY_NOT_AVAILABLE",
        "CANCELLED_BY_USER",
        "SEMANTIC_UNCERTAIN",
    ]
    depends_on_candidate_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=16)


class UnderstandingCandidateV2(BaseModel):
    """Versioned, non-executable multi-goal candidate; V1 DTO remains strict."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["understanding-candidate.v2"] = "understanding-candidate.v2"
    workspace_candidate: Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]
    task_candidate: str = Field(min_length=1, max_length=256)
    intent_families: tuple[IntentFamily, ...] = Field(default_factory=tuple, max_length=7)
    intent_subtypes: tuple[IntentSubtype, ...] = Field(default_factory=tuple, max_length=2)
    goal_candidates: tuple[GoalUnderstandingCandidateV2, ...] = Field(
        default_factory=tuple, max_length=32
    )
    unmapped_requirements: tuple[UnmappedRequirementV1, ...] = Field(
        default_factory=tuple, max_length=32
    )
    shared_constraints: tuple[SharedConstraintCandidateV1, ...] = Field(
        default_factory=tuple, max_length=32
    )
    entity_mentions: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    time_expression: str | None = None
    desired_output: Literal["answer", "analysis", "report"] = "answer"
    deliverable_spec: DeliverableSpec
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _ordered_requirements(self) -> "UnderstandingCandidateV2":
        if len(self.intent_families) != len(set(self.intent_families)):
            raise PydanticCustomError(
                "intent_families_not_unique", "intent families must be unique"
            )
        if len(self.intent_subtypes) != len(set(self.intent_subtypes)):
            raise PydanticCustomError(
                "intent_subtypes_not_unique", "intent subtypes must be unique"
            )
        has_analytical_delivery = IntentFamily.ANALYTICAL_DELIVERY in self.intent_families
        if has_analytical_delivery != bool(self.intent_subtypes):
            raise PydanticCustomError(
                "intent_subtype_pair_mismatch", "analytical delivery and subtype must be paired"
            )
        if IntentFamily.OTHER in self.intent_families and len(self.intent_families) > 1:
            raise PydanticCustomError(
                "other_intent_not_exclusive", "other intent family must be exclusive"
            )
        combined = sorted(
            [*self.goal_candidates, *self.unmapped_requirements], key=lambda item: item.ordinal
        )
        if not combined or len(combined) > 32:
            raise PydanticCustomError(
                "requirement_count_invalid", "v2 requires 1-32 requirement instances"
            )
        if [item.ordinal for item in combined] != list(range(1, len(combined) + 1)):
            raise PydanticCustomError(
                "requirement_ordinals_invalid", "requirement ordinals must be contiguous"
            )
        ids = [item.candidate_id for item in combined]
        if len(ids) != len(set(ids)):
            raise PydanticCustomError(
                "requirement_ids_not_unique", "requirement candidate ids must be unique"
            )
        ordinal_by_id = {item.candidate_id: item.ordinal for item in combined}
        for item in combined:
            if any(
                dependency not in ordinal_by_id or ordinal_by_id[dependency] >= item.ordinal
                for dependency in item.depends_on_candidate_ids
            ):
                raise PydanticCustomError(
                    "requirement_dependencies_invalid",
                    "requirement dependencies must precede the dependent",
                )
        registered = {item.candidate_id for item in self.goal_candidates}
        for item in self.shared_constraints:
            if not set(item.target_candidate_ids).issubset(registered):
                raise PydanticCustomError(
                    "shared_targets_unregistered",
                    "shared condition targets must be registered goals",
                )
        return self


class UnderstandingCandidate(BaseModel):
    """Strict, non-executable candidate emitted by semantic understanding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_candidate: Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]
    task_candidate: str
    intent_families: tuple[IntentFamily, ...] = Field(default_factory=tuple, max_length=7)
    intent_subtypes: tuple[IntentSubtype, ...] = Field(default_factory=tuple, max_length=2)
    # Compatibility-only input for the current flag-off policy. New semantic
    # routing must use intent_families/intent_subtypes and the governed maps.
    capability_candidates: list[str] = Field(default_factory=list, max_length=8)
    entity_mentions: list[str] = Field(default_factory=list, max_length=16)
    time_expression: str | None = None
    goal_candidates: tuple[GoalUnderstandingCandidate, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    desired_output: Literal["answer", "analysis", "report"] = "answer"
    deliverable_spec: DeliverableSpec
    # Report fields are untrusted semantic candidates. Deterministic resolvers
    # and authorization must produce the governed report_scope separately.
    report_kind: Literal["standard", "ad_hoc"] | None = None
    report_family: ReportCandidateStr | None = Field(default=None, max_length=128)
    report_period: ReportCandidateStr | None = Field(default=None, max_length=256)
    period_mode: Literal["completed", "current_to_date", "exact"] | None = None
    analysis_reference_candidate: ReportCandidateStr | None = Field(
        default=None,
        max_length=512,
    )
    missing_information: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _goal_candidates_form_a_stable_dag(self) -> "UnderstandingCandidate":
        if len(self.intent_families) != len(set(self.intent_families)):
            raise ValueError("intent families must be unique")
        if len(self.intent_subtypes) != len(set(self.intent_subtypes)):
            raise ValueError("intent subtypes must be unique")
        has_analytical_delivery = IntentFamily.ANALYTICAL_DELIVERY in self.intent_families
        if has_analytical_delivery and not self.intent_subtypes:
            raise ValueError("analytical delivery requires a subtype")
        if self.intent_subtypes and not has_analytical_delivery:
            raise ValueError("intent subtype requires analytical delivery")
        if IntentFamily.OTHER in self.intent_families and len(self.intent_families) > 1:
            raise ValueError("other intent family must be exclusive")
        if not self.goal_candidates:
            return self
        candidate_ids = [item.candidate_id for item in self.goal_candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("goal candidate ids must be unique")
        ordinals = [item.ordinal for item in self.goal_candidates]
        if ordinals != list(range(1, len(self.goal_candidates) + 1)):
            raise ValueError("goal candidate ordinals must be contiguous")
        known = set(candidate_ids)
        ordinal_by_id = {item.candidate_id: item.ordinal for item in self.goal_candidates}
        for item in self.goal_candidates:
            if set(item.depends_on_candidate_ids) - known:
                raise ValueError("goal candidate dependency must be local")
            if any(
                ordinal_by_id[dependency_id] >= item.ordinal
                for dependency_id in item.depends_on_candidate_ids
            ):
                raise ValueError("goal candidate dependency must precede dependent goal")
        return self

    @classmethod
    def empty(cls) -> "UnderstandingCandidate":
        return cls(
            workspace_candidate="clarify",
            task_candidate="unknown",
            deliverable_spec=DeliverableSpec(response_mode="answer_only"),
            missing_information=["semantic_understanding_unavailable"],
            confidence=0.0,
        )


@dataclasses.dataclass(slots=True)
class SalesReviewWindow:
    """Two calls per turn, shared by reply interpretation, candidates and review."""

    after_reply: bool = False
    # Only for an isolated single requirement. Never serialized as an execution grant.
    scope: AnalysisScopeV1 | None = None
    _remaining: int = dataclasses.field(init=False, repr=False)
    _review: SalesReview | None = dataclasses.field(default=None, init=False, repr=False)
    _consumed: bool = dataclasses.field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        self._remaining = 1 if self.after_reply else 2

    def candidate_attempts(self) -> Iterator[bool]:
        """Charge before generation and yield whether a repair is still possible."""
        while self._remaining:
            self._remaining -= 1
            self.scope = None
            yield self._remaining > 0

    @property
    def can_reserve_review(self) -> bool:
        return self._remaining == 1 and not self.after_reply

    def reserve_review(self, review: SalesReview) -> None:
        if self.can_reserve_review:
            self._remaining = 0
            self._review = review

    @property
    def can_review(self) -> bool:
        return self._review is not None

    @property
    def review_required(self) -> bool:
        """A spent veto must never become an unreviewed first-pass decision."""
        return self.can_review or self._consumed

    def verify(
        self,
        query: str,
        *,
        has_comparison: bool,
        evidence: SalesMeasureEvidence | None = None,
        calendar_edit: bool = False,
    ) -> bool:
        if self._review is None:
            return False
        review, self._review = self._review, None
        self._consumed = True
        return review(query, has_comparison, evidence, calendar_edit)


class SemanticUnderstander(Protocol):
    def generate(
        self,
        query: str,
        memory: list,
        *,
        attachment_context: bool = False,
        semantic_goals: tuple[str, ...] | None = None,
        knowledge_context: bool = False,
        analysis_followup_available: bool = False,
        order_review: OrderReviewWindow | None = None,
        sales_review: SalesReviewWindow | None = None,
    ) -> str: ...


class SemanticUnderstanding:
    """Fail-safe adapter around the existing LLM generator seam."""

    def __init__(
        self,
        understander: SemanticUnderstander | None = None,
        *,
        contract_version: Literal["v1", "v2"] = "v1",
    ) -> None:
        self._understander = understander
        self._contract_version = contract_version

    def interpret_reply(
        self,
        query: str,
        *,
        goal_types: tuple[str, ...],
        missing: tuple[str, ...],
        target_ordinal: int,
        choice_labels: tuple[str, ...] = (),
    ):
        from app.domain.query_routing.semantic_task_context import PendingReplyDecisionV1

        try:
            method = getattr(self._understander, "interpret_reply", None)
            if not callable(method):
                raise ValueError("reply provider unavailable")
            decision = method(
                query,
                goal_types=goal_types,
                missing=missing,
                target_ordinal=target_ordinal,
                **({"choice_labels": choice_labels} if choice_labels else {}),
            )
            if not isinstance(decision, PendingReplyDecisionV1):
                raise ValueError("reply contract invalid")
            decision.verified_text(query, expected_ordinal=target_ordinal)
            return decision
        except EgressPolicyDenied:
            raise
        except Exception as exc:
            raise MultiGoalUnderstandingError("SEMANTIC_REPLY_UNAVAILABLE") from exc

    def understand(
        self,
        packet: ContextPacket,
        *,
        attachment_context: bool = False,
        semantic_goals: tuple[str, ...] | None = None,
        knowledge_context: bool = False,
        order_review: OrderReviewWindow | None = None,
        sales_review: SalesReviewWindow | None = None,
    ) -> UnderstandingCandidate | UnderstandingCandidateV2:
        if self._understander is None:
            if self._contract_version == "v2":
                raise MultiGoalUnderstandingError("SEMANTIC_UNDERSTANDING_UNAVAILABLE")
            return UnderstandingCandidate.empty()
        try:
            # The resolved user text already includes the active conditions. Older edits are provenance.
            memory = (
                []
                if packet.query_plan.rule_hit == EXPLICIT_CONDITION_EDIT
                else packet.selected_turns
            )
            options = {}
            if semantic_goals is not None:
                options["semantic_goals"] = semantic_goals
                if sales_review is not None and not (attachment_context or knowledge_context):
                    options["sales_review"] = sales_review
                if packet.analysis_anchor and not (attachment_context or knowledge_context):
                    options["analysis_followup_available"] = True
                if knowledge_context:
                    options["knowledge_context"] = True
            if attachment_context:
                options["attachment_context"] = True
                if order_review and callable(
                    getattr(self._understander, "review_order_scope", None)
                ):
                    options["order_review"] = order_review
            raw = self._understander.generate(packet.effective_query, memory, **options)
        except EgressPolicyDenied:
            raise
        except MultiGoalUnderstandingError:
            raise
        except Exception as exc:
            provider_error = exc.__cause__ or exc.__context__
            reason = getattr(exc, "code", None) or getattr(provider_error, "code", None)
            safe_reason = (
                reason
                if isinstance(reason, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,95}", reason)
                else "UNCLASSIFIED_MODEL_FAILURE"
            )
            http_status = getattr(provider_error, "http_status", None)
            logging.getLogger(__name__).warning(
                "semantic understanding unavailable: exception_type=%s reason_code=%s http_status=%s",
                type(exc).__name__,
                safe_reason,
                http_status if type(http_status) is int else None,
            )
            if self._contract_version == "v2":
                raise MultiGoalUnderstandingError("SEMANTIC_UNDERSTANDING_UNAVAILABLE") from exc
            return UnderstandingCandidate.empty()
        if self._contract_version == "v2":
            with observe_stage(
                "routing.candidate_validation", response_chars=len(str(raw or ""))
            ) as diagnosis:
                try:
                    return parse_understanding_candidate_v2(
                        raw, effective_query=packet.effective_query
                    )
                except MultiGoalUnderstandingError as exc:
                    cause = exc.__cause__
                    text = str(raw or "").strip()
                    diagnosis.update(
                        reason_code=exc.code,
                        error_type=type(cause or exc).__name__,
                        response_shape=(
                            "empty"
                            if not text
                            else "code_fence"
                            if text.startswith("```")
                            else "object"
                            if text.startswith("{")
                            else "other"
                        ),
                    )
                    if isinstance(cause, ValidationError):
                        diagnosis["schema_issues"] = "|".join(
                            _safe_validation_location(error["loc"]) + ":" + error["type"]
                            for error in cause.errors(
                                include_input=False, include_context=False, include_url=False
                            )[:8]
                        )
                    raise
        return parse_understanding_candidate(raw)


def parse_understanding_candidate(raw: str) -> UnderstandingCandidate:
    """Parse one bounded, whole-response JSON object or fail closed."""

    response = str(raw or "")
    if len(response) > _MAX_UNDERSTANDING_RESPONSE_CHARS:
        return UnderstandingCandidate.empty()
    text = response.strip()
    if not text:
        return UnderstandingCandidate.empty()
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return UnderstandingCandidate.empty()
    if not isinstance(payload, dict):
        return UnderstandingCandidate.empty()
    try:
        candidate = UnderstandingCandidate.model_validate(payload)
    except (TypeError, ValueError):
        return UnderstandingCandidate.empty()
    return (
        candidate
        if candidate.confidence >= MIN_SEMANTIC_CONFIDENCE
        else UnderstandingCandidate.empty()
    )


class MultiGoalUnderstandingError(ValueError):
    """Safe terminal reason; the raw candidate must not enter ordinary logs."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


_SHARED_TIME_MARKER_RE = re.compile(r"(?:分别|均|都|各自|共同|同一|both|all)", re.IGNORECASE)
_SHARED_SOURCE_ACTION_RE = re.compile(r"(?:查询|查找|导出|生成|报告|分析|总结|比较|对比|计算)")


def validate_shared_constraint_scope(
    candidate: UnderstandingCandidateV2, effective_query: str
) -> None:
    """Validate source/targets from frozen text, not model-authored values."""

    requirements = (*candidate.goal_candidates, *candidate.unmapped_requirements)
    scopes: list[tuple[int, int]] = []
    for shared in candidate.shared_constraints:
        source, scope = shared.source_span, shared.scope_span
        for span in (source, scope):
            if (
                span.end > len(effective_query)
                or hashlib.sha256(
                    effective_query[span.start : span.end].encode("utf-8")
                ).hexdigest()
                != span.text_sha256
            ):
                raise MultiGoalUnderstandingError("SHARED_CONDITION_SPAN_MISMATCH")
        source_text = effective_query[source.start : source.end]
        if (
            source.start < scope.start
            or source.end > scope.end
            or source.end - source.start > 128
            or not _SHARED_TIME_MARKER_RE.search(source_text)
            or _SHARED_SOURCE_ACTION_RE.search(source_text)
        ):
            raise MultiGoalUnderstandingError("SHARED_CONDITION_SCOPE_AMBIGUOUS")
        contained: list[str] = []
        for requirement in requirements:
            span = requirement.requirement_span
            if source.start < span.end and span.start < source.end:
                raise MultiGoalUnderstandingError("SHARED_CONDITION_SCOPE_AMBIGUOUS")
            overlaps_scope = scope.start < span.end and span.start < scope.end
            inside_scope = scope.start <= span.start and span.end <= scope.end
            if overlaps_scope and not inside_scope:
                raise MultiGoalUnderstandingError("SHARED_CONDITION_SCOPE_AMBIGUOUS")
            if inside_scope:
                if isinstance(requirement, UnmappedRequirementV1):
                    raise MultiGoalUnderstandingError("SHARED_CONDITION_SCOPE_AMBIGUOUS")
                contained.append(requirement.candidate_id)
        if tuple(contained) != shared.target_candidate_ids:
            raise MultiGoalUnderstandingError("SHARED_CONDITION_TARGET_MISMATCH")
        if any(left < scope.end and scope.start < right for left, right in scopes):
            raise MultiGoalUnderstandingError("SHARED_CONDITION_SCOPE_AMBIGUOUS")
        scopes.append((scope.start, scope.end))


def _safe_validation_location(location: tuple[str | int, ...]) -> str:
    """Retain declared schema paths without logging model-authored field names."""

    model: type[BaseModel] | None = UnderstandingCandidateV2
    path: list[str] = []
    for part in location:
        if isinstance(part, int) and path:
            path[-1] += "[*]"
            continue
        if model is None or part not in model.model_fields:
            return ".".join((*path, "<extra>")) if path else "candidate"
        path.append(part)
        annotations = [model.model_fields[part].annotation]
        model = None
        while annotations:
            annotation = annotations.pop()
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                model = annotation
                break
            annotations.extend(get_args(annotation))
    return ".".join(path) or "candidate"


def parse_understanding_candidate_v2(raw: str, *, effective_query: str) -> UnderstandingCandidateV2:
    """Validate one complete v2 candidate without turning it into authority."""

    response = str(raw or "")
    if not response or len(response) > _MAX_UNDERSTANDING_RESPONSE_CHARS:
        raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID")
    try:
        payload = json.loads(response)
    except (TypeError, ValueError) as exc:
        raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID") from exc
    if not isinstance(payload, dict):
        raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID")
    goals = payload.get("goal_candidates")
    unmapped = payload.get("unmapped_requirements")
    if isinstance(goals, list) and isinstance(unmapped, list) and len(goals) + len(unmapped) > 32:
        raise MultiGoalUnderstandingError("TOO_MANY_REQUIREMENTS")
    try:
        candidate = UnderstandingCandidateV2.model_validate(payload)
    except ValidationError as exc:
        # Only fixed schema fields and error types; never model values or exception text.
        issues = sorted(
            {
                _safe_validation_location(error["loc"]) + ":" + error["type"]
                for error in exc.errors(
                    include_input=False, include_context=False, include_url=False
                )
            }
        )
        logging.getLogger(__name__).warning("multi-goal candidate schema invalid: %s", issues)
        raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID") from exc
    except (TypeError, ValueError) as exc:
        raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID") from exc
    if candidate.confidence < MIN_SEMANTIC_CONFIDENCE or any(
        goal.confidence < MIN_SEMANTIC_CONFIDENCE for goal in candidate.goal_candidates
    ):
        raise MultiGoalUnderstandingError("SEMANTIC_UNCERTAIN")

    def verified_hash(span: RequirementSpanV1) -> str:
        if span.end > len(effective_query):
            raise MultiGoalUnderstandingError("REQUIREMENT_SPAN_MISMATCH")
        expected = hashlib.sha256(
            effective_query[span.start : span.end].encode("utf-8")
        ).hexdigest()
        if span.text_sha256 is not None and span.text_sha256 != expected:
            raise MultiGoalUnderstandingError("REQUIREMENT_SPAN_MISMATCH")
        return expected

    normalized = candidate.model_dump()
    for index, goal in enumerate(candidate.goal_candidates):
        target = normalized["goal_candidates"][index]
        target["requirement_span"]["text_sha256"] = verified_hash(goal.requirement_span)
        question = effective_query[goal.requirement_span.start : goal.requirement_span.end]
        if (
            goal.goal_type == "knowledge.question_answer"
            and goal.output_intent in {"answer", "summary"}
            and is_subject_overview(question, tuple(s.label for s in goal.subject_mentions))
        ):
            target["overview_points"] = tuple(dict.fromkeys(goal.overview_points)) or (
                "主体定位",
                "主要内容",
            )
        else:
            target.pop("overview_points", None)
        for field, values in (
            ("subject_mentions", goal.subject_mentions),
            ("per_goal_constraints", goal.per_goal_constraints),
        ):
            for child_index, value in enumerate(values):
                if value.span is not None:
                    target[field][child_index]["span"]["text_sha256"] = verified_hash(value.span)
                if field == "subject_mentions":
                    # Canonical positions come from a unique literal, not model character counting.
                    local = effective_query[goal.requirement_span.start : goal.requirement_span.end]
                    offset = local.find(value.label)
                    if offset >= 0 and local.find(value.label, offset + 1) < 0:
                        start = goal.requirement_span.start + offset
                        span = RequirementSpanV1(start=start, end=start + len(value.label))
                        target[field][child_index]["span"] = span.model_dump() | {
                            "text_sha256": verified_hash(span)
                        }
        if goal.goal_type == "knowledge.question_answer" and goal.output_intent in {
            "answer",
            "list",
            "summary",
            "comparison",
        }:
            from app.domain.query_routing.intent_taxonomy import (
                document_field_lookup,
                document_point_difference,
                historical_market_lookup,
            )

            from app.domain.context.requested_fields import specification_lookup

            filenames = []
            if goal.output_intent in {"summary", "comparison"}:
                filenames = list(_EXPLICIT_FULLTEXT_FILENAME.finditer(question))
            if goal.document_answer_purpose == "document_content":
                titles = list(QUOTED_DOCUMENT_TITLE.finditer(question))
                single_lookup = (
                    goal.output_intent in {"comparison", "answer"}
                    and len(candidate.goal_candidates) == 1
                    and not candidate.unmapped_requirements
                    and not goal.depends_on_candidate_ids
                    and not candidate.shared_constraints
                )
                if (
                    goal.output_intent in {"answer", "list"}
                    and len(titles) == 1
                    and len(candidate.goal_candidates) == 1
                    and not candidate.unmapped_requirements
                    and not goal.depends_on_candidate_ids
                    and not candidate.shared_constraints
                    and specification_lookup(question)
                ):
                    # The sheet and model are row selectors inside the single named workbook.
                    filenames = titles
                paired_fields = (
                    single_lookup and len(titles) == 2 and document_field_lookup(question)
                )
                historical = historical_market_lookup(question) if single_lookup else None
                if (
                    (len(titles) == 1 and FILENAME_SUFFIX_HINT.search(question))
                    or (len(titles) == 2 and SERIES_TITLE_PAIR.match(question))
                    or paired_fields
                ):
                    filenames = titles
                if paired_fields or (
                    len(filenames) == 2 and document_point_difference(question) is not None
                ):
                    target["output_intent"] = "answer"
                if historical:
                    title, year, base, _ = historical
                    # Reported years stay in the verified question. Only that exact comparison
                    # is a content selector, never a request for effective documents in a period.
                    for constraint in goal.per_goal_constraints:
                        value = constraint.value_candidate.strip()
                        if constraint.kind == "time":
                            supported = value in {str(year), str(base), f"{year}年", f"{base}年"}
                        elif constraint.kind == "comparison_basis":
                            supported = value in question or value in {
                                "同比",
                                f"{year}年与{base}年",
                            }
                        else:
                            supported = False
                        if not supported:
                            raise MultiGoalUnderstandingError("SEMANTIC_UNCERTAIN")
                    target["output_intent"] = "answer"
                    target["per_goal_constraints"] = []
                    filenames = [re.search(f"({re.escape(title)})", question)]
            if filenames:
                mentions = {}
                for match in filenames:
                    label = match.group(1)
                    start = goal.requirement_span.start + match.start(1)
                    span = RequirementSpanV1(start=start, end=start + len(label))
                    mentions.setdefault(
                        label,
                        {
                            "subject_id": f"document-{len(mentions) + 1}",
                            "label": label,
                            "span": span.model_dump() | {"text_sha256": verified_hash(span)},
                            "needs_identity_confirmation": False,
                        },
                    )
                target["subject_mentions"] = list(mentions.values())
    for index, item in enumerate(candidate.unmapped_requirements):
        normalized["unmapped_requirements"][index]["requirement_span"]["text_sha256"] = (
            verified_hash(item.requirement_span)
        )
    for index, item in enumerate(candidate.shared_constraints):
        for field in ("source_span", "scope_span"):
            normalized["shared_constraints"][index][field]["text_sha256"] = verified_hash(
                getattr(item, field)
            )
    candidate = UnderstandingCandidateV2.model_validate(normalized)
    validate_shared_constraint_scope(candidate, effective_query)
    covered = [False] * len(effective_query)
    for span in (
        *(
            item.requirement_span
            for item in (*candidate.goal_candidates, *candidate.unmapped_requirements)
        ),
        *(item.source_span for item in candidate.shared_constraints),
    ):
        covered[span.start : span.end] = [True] * (span.end - span.start)
    uncovered = [
        index for index, char in enumerate(effective_query) if char.isalnum() and not covered[index]
    ]
    if uncovered:
        logging.getLogger(__name__).warning(
            "multi-goal candidate coverage incomplete: missing_count=%d first_positions=%s spans=%s",
            len(uncovered),
            uncovered[:16],
            [
                (item.requirement_span.start, item.requirement_span.end)
                for item in (*candidate.goal_candidates, *candidate.unmapped_requirements)
            ],
        )
        raise MultiGoalUnderstandingError("REQUIREMENT_COVERAGE_INCOMPLETE")
    return candidate


def retain_unregistered_requirements(
    candidate: UnderstandingCandidateV2, *, registered_goal_types: frozenset[str]
) -> UnderstandingCandidateV2:
    """Keep an understood unknown task without creating a formal Goal."""

    registered: list[GoalUnderstandingCandidateV2] = []
    unmapped = list(candidate.unmapped_requirements)
    for goal in candidate.goal_candidates:
        if goal.goal_type in registered_goal_types:
            registered.append(goal)
        else:
            unmapped.append(
                UnmappedRequirementV1(
                    candidate_id=goal.candidate_id,
                    ordinal=goal.ordinal,
                    requirement_span=goal.requirement_span,
                    safe_reason_code="UNREGISTERED_GOAL",
                    depends_on_candidate_ids=goal.depends_on_candidate_ids,
                )
            )
    return UnderstandingCandidateV2.model_validate(
        candidate.model_dump() | {"goal_candidates": registered, "unmapped_requirements": unmapped}
    )
