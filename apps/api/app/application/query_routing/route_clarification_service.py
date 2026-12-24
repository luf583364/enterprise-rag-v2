"""Bounded clarification lifecycle for immutable RoutePlan revisions."""

from __future__ import annotations

import re
import secrets
from app.domain.query_routing.analysis_proposal import proposal_question
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol, TypeVar, cast

from pydantic import BaseModel, ConfigDict, ValidationError

from app.domain.agent_run.models import ContextPacket
from app.domain.context.query_plan import (
    ATTACHMENT_SELECTION,
    ATTACHMENT_MONTH_RECALCULATION,
    CROSS_SESSION_ATTACHMENT,
)
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.analytics.time_model import TimeRange
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import (
    GoalSlotRoutingContextV1,
    GoalSlotRoutingContextV2,
    OriginalGoalContextStore,
    OriginalGoalRoutingContextV1,
)
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.continuation_context import (
    GoalContinuationContextV1,
    current_continuation_packet,
)
from app.domain.db.slots import extract_slots
from app.domain.observability.sink import observe_stage
from app.domain.query_routing.route_plan_validator import RoutePlanValidationError
from app.domain.query_routing.pending_state import (
    PendingGoalStateV1,
    PendingUnmappedRequirementV1,
    PendingRouteResume,
    PendingRouteState,
    PendingRouteStateV2,
    PendingRouteStateV3,
    PendingRouteStateV4,
    PendingRouteStateV5,
    PendingDocumentIdentityDigestV1,
    PendingDocumentSubjectStateV1,
    PendingRouteStateStore,
    PendingRouteStateUnavailable,
    hash_resume_token,
    hash_authorized_document_id,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.pending_task import (
    PendingTaskGoalV1,
    PendingTaskSummaryV1,
    PendingTaskViewV1,
)
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRef, RoutePlanV3, ScopeIntent
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.query_routing.pending_state import PendingRouteStateV6
from app.domain.query_routing.subject_continuation import (
    SubjectRoutingContextV1,
    SubjectSelectionProofV1,
)
from app.domain.query_routing.route_plan import SubjectChoiceViewV1
from app.domain.query_routing.route_plan import ClarificationRequest

from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentReplyPreflightV1,
    GoalDocumentRevalidationV1,
    GoalDocumentSubjectRevalidationV1,
    GoalDocumentSubjectReplyPreflightV1,
    GoalDocumentSubjectFinalAuthorizationV1,
    MultiGoalAuthorizationUnavailable,
    MultiGoalDocumentClarificationRequired,
    MultiGoalDocumentClarificationRequiredV2,
    MultiGoalDocumentSubjectClarificationRequiredV1,
    needs_goal_document_binding,
)

_TIME_SIGNAL = re.compile(
    r"(?:20\d{2}|19\d{2})\s*年|\d{4}[-/.]\d{1,2}|(?:本|上|下)?(?:年|季|季度|月|周)|至今|最近"
)
_COMPARISON_SIGNAL = re.compile(r"同比|环比|对比|比较|相比|较上|基准")
_REPORT_SCOPE_SIGNAL = re.compile(
    r"(?:销售|sales).*(?:日报|周报|月报|daily\s*report|weekly\s*report|monthly\s*report)"
    r"|(?:日报|周报|月报|daily\s*report|weekly\s*report|monthly\s*report).*(?:销售|sales)",
    re.IGNORECASE,
)

_CLARIFICATION_PRIORITY = (
    "analysis_restatement",
    "complete_period",
    "objective",
    "semantic_understanding",
    "goal_type",
    "registered_goal",
    "business_identifier",
    "order_identifier",
    "entity",
    "timezone",
    "time_scope",
    "time_range",
    "comparison_basis",
    "threshold",
    "report_scope",
)
_SAFE_QUESTIONS = {
    "analysis_restatement": "请重新提出完整的查询要求，说明指标、统计范围和期间。要看变化时请写明主期和基期，也可以取消任务。",
    ATTACHMENT_SELECTION: "请在当前会话上传或选择附件，并连同原问题一起发送。本次未查询其他来源。",
    "attachment_order_scope": (
        "这份附件要统计期间内的全部订单，还是只统计符合某些条件的订单？"
        "请保留附件，重新发送完整问题。若统计全部，请将“全部订单”单独写一行，再写月份、销售额和需要的比较。"
        "若只统计一部分，请在问题中写清筛选条件。"
    ),
    ATTACHMENT_MONTH_RECALCULATION: "请明确本次新附件要重算的年月、指标和金额单位。",
    CROSS_SESSION_ATTACHMENT: "无法读取其他会话的临时附件。请在当前会话重新上传需要核对的文件。",
    "version_basis": "当前资料缺少可核验的版本依据，请补充明确版本及其有效性依据；不会按上传时间推断最新版本。",
    "objective": "请明确这次希望完成的任务。",
    "semantic_understanding": "请明确这次希望完成的任务。",
    "goal_type": "请明确这次希望完成的任务。",
    "registered_goal": "请明确这次希望完成的任务。",
    "business_identifier": "请补充完整的业务标识。",
    "order_identifier": "请补充完整的业务标识。",
    "entity": "请明确需要分析的对象。",
    "timezone": "请明确时间范围所采用的时区。",
    "complete_period": "请完整重述要统计的起止年月，不能只补一个月。尚未查询。",
    "time_scope": "请补充需要分析的时间范围。",
    "time_range": "请补充需要分析的时间范围。",
    "comparison_basis": "请补充需要采用的比较基准。",
    "threshold": "目标值是多少？请注明单位，并说明刚好等于目标时是否算达标。",
    "report_scope": "请明确报告需要覆盖的范围。",
}
_GENERIC_SAFE_QUESTION = "请补充完成本次请求所需的关键信息。"


def analytics_metric_question(
    time_scope: TimeRange | None, baseline: TimeRange | None = None
) -> str:
    question = (
        "未匹配到可查询的统计口径，本次未查询数据。请确认要分析的具体业务指标。"
        "若已说明口径，可联系管理员核对查询规则。"
    )
    if time_scope is None:
        return question
    if baseline:
        return (
            f"已记下主期 {time_scope.start} 至 {time_scope.end}，"
            f"基期 {baseline.start} 至 {baseline.end}。{question}"
        )
    return f"已记下时间范围 {time_scope.start} 至 {time_scope.end}。{question}"


_DocumentStateT = TypeVar("_DocumentStateT", bound=PendingRouteStateV3)


@contextmanager
def _observe_clarification(step: str) -> Iterator[None]:
    """Keep failure location and category, never exception text, values or locals."""
    with observe_stage("routing.clarification", step=step) as attributes:
        try:
            yield
        except Exception as exc:
            attributes["error_type"] = type(exc).__name__
            attributes["reason_code"] = (
                exc.code
                if isinstance(exc, RoutePlanValidationError)
                else "CLARIFICATION_PENDING_UNAVAILABLE"
                if isinstance(exc, PendingRouteStateUnavailable)
                else "CLARIFICATION_AUTHORIZATION_UNAVAILABLE"
                if isinstance(exc, MultiGoalAuthorizationUnavailable)
                else "CLARIFICATION_CONTRACT_INVALID"
                if isinstance(exc, ValidationError)
                else "CLARIFICATION_INTERNAL_ERROR"
            )
            traceback = exc.__traceback__
            while traceback is not None:
                frame = traceback.tb_frame
                module = frame.f_globals.get("__name__", "")
                if module.startswith("app."):
                    attributes["error_site"] = f"{module}.{frame.f_code.co_name}"
                    attributes["error_line"] = traceback.tb_lineno
                traceback = traceback.tb_next
            raise


@dataclass(frozen=True, slots=True)
class ClarificationFocus:
    """The single policy-selected blocker exposed for this revision."""

    requirement: str
    safe_question: str


def clarification_focus(missing_requirements: tuple[str, ...]) -> ClarificationFocus:
    """Select one blocker without consuming query or model-authored wording."""

    normalized = tuple(
        dict.fromkeys(
            value.strip()
            for value in missing_requirements
            if isinstance(value, str) and value.strip()
        )
    )
    if not normalized:
        raise ValueError("clarification requires at least one missing requirement")
    available = set(normalized)
    requirement = next(
        (item for item in _CLARIFICATION_PRIORITY if item in available),
        sorted(available)[0],
    )
    return ClarificationFocus(
        requirement=requirement,
        safe_question=_SAFE_QUESTIONS.get(requirement, _GENERIC_SAFE_QUESTION),
    )


def document_identity_question(state: PendingRouteStateV3 | PendingRouteStateV4) -> str:
    """One deterministic, source-name-free question for the pinned Goal."""

    if type(state) is PendingRouteStateV4:
        state = PendingRouteStateV4.model_validate(state.model_dump(mode="json"))
    elif type(state) is PendingRouteStateV3:
        state = PendingRouteStateV3.model_validate(state.model_dump(mode="json"))
    else:
        raise ValueError("unsupported document clarification state version")
    target = next(
        item for item in state.goal_states if item.goal_id == state.clarification_target_goal_id
    )
    return (
        "请告诉我要使用的文档完整名称。"
        if len(state.goal_states) == 1
        else f"请明确第 {target.ordinal} 项所指的文档完整名称。"
    )


def slot_clarification_target(state: PendingRouteStateV2) -> PendingGoalStateV1:
    return next(item for item in state.goal_states if item.status == "needs_clarification")


def goal_slot_question(
    state: PendingRouteStateV2,
    *,
    time_reply: str | None = None,
    resolved: ResolvedGoalsV1 | None = None,
) -> str:
    if resolved and resolved.review_followup:
        if resolved.review_followup == "explain" and state.missing_requirements == (
            "comparison_basis",
        ):
            return (
                "先不查询。按同一指标分别计算主期和基期的值，主期减去基期得到差额。"
                "如需变化率，基期为正时用差额除以基期，再换算为百分比。"
                "要继续请说明用哪个期间作比较基期，也可以取消。"
            )
        return {
            "explain": "先不查询。确认月份和指标后，按订单日期逐月汇总有效订单的人民币销售额，再比较各月差额和变化率。基数为零时不计算变化率。销售额不能说明利润或销量。要继续请说清年月和指标，也可以取消。",
            "unsupported_metric": "已撤回金额条件。当前没有可核准的销售吨数口径，不能用实际出库量替代。未查询数据。请明确其他已获授权的指标，或取消。",
            "year": "请提供完整的起止年月和指标，避免把月份套入错误的年份。尚未查询。",
            "explicit": "请明确要查询的起止年月和已获授权的指标。尚未查询。",
        }[resolved.review_followup]
    if state.metric_choice_hash:
        if (
            not resolved
            or not resolved.metric_choice
            or state.metric_choice_hash != canonical_sha256(resolved.metric_choice)
        ):
            raise ValueError("LF_METRIC_CHOICE_MISMATCH")
        return resolved.metric_choice.question
    if state.proposal_binding_hash and resolved is not None:
        proposal = resolved.analysis_proposal
        if (
            not proposal
            or proposal.binding_hash != state.proposal_binding_hash
            or len(state.goal_states) != 1
        ):
            raise ValueError("LF_ANALYTICS_PROPOSAL_MISMATCH")
        return proposal_question(proposal)
    target = slot_clarification_target(state)
    focus = clarification_focus(target.missing_requirements)
    prefix = f"第 {target.ordinal} 项：" if len(state.goal_states) > 1 else ""
    if (
        target.analysis_version
        and "year" in target.missing_requirements
        and focus.requirement in {"year", "time_scope", "time_range"}
    ):
        return f"{prefix}请确认所指期间是哪一年。"
    if focus.requirement == "objective" and target.goal_type in {
        "business.descriptive_analysis",
        "business.comparison",
    }:
        goal = (
            next(
                (
                    local
                    for local in resolved.goal_resolutions
                    if local.candidate_id == target.candidate_id
                ),
                None,
            )
            if resolved
            else None
        )
        if resolved and target.analysis_version and goal and not goal.metric_id:
            original = next(
                g
                for g in resolved.candidate.goal_candidates
                if g.candidate_id == target.candidate_id
            )
            if any(
                c.kind == "metric" and c.value_candidate in {"sales_order_count", "shipment_count"}
                for c in original.per_goal_constraints
            ):
                return prefix + "请确认要统计哪种单据。"
        return prefix + analytics_metric_question(
            goal.time_scope if goal else None, goal.comparison_period if goal else None
        )
    if focus.requirement in {"time_scope", "time_range"}:
        date_basis = (
            "将按订单/销售日期筛选。" if target.goal_type == "business.order.lookup" else ""
        )
        if resolved and target.analysis_version:
            from app.domain.analytics.time_model import analysis_year_label, contains_unscoped_month

            original = next(
                g
                for g in resolved.candidate.goal_candidates
                if g.candidate_id == target.candidate_id
            )
            period_text = original.standalone_query
            year = analysis_year_label(period_text)
            if year and "comparison_basis" not in target.missing_requirements:
                return f"{prefix}请确认{year}需要统计哪一个月或哪几个月。"
            if contains_unscoped_month(period_text) or (
                time_reply and contains_unscoped_month(time_reply)
            ):
                return f"{prefix}请确认所指月份的年份，或提供完整的起止年月。"
        if time_reply is not None:
            from app.domain.analytics.time_model import incomplete_month_expression

            if incomplete_month_expression(time_reply) is not None:
                return f"{prefix}已收到月份，还需要确认年份。请补充年份或完整年月。{date_basis}"
        if target.goal_type == "business.order.lookup":
            return f"{prefix}想查询哪个时间范围？请提供完整年月或起止日期，将按订单/销售日期筛选。"
    if target.goal_type == "business.order.lookup" and focus.requirement == "business_identifier":
        return (
            f"{prefix}这类查询仅支持完整 RD 订单号，请补充后继续。"
            "牌号、运单号和司机姓名不能替代订单号。"
        )
    return f"{prefix}{focus.safe_question}"


def document_subject_question_v5(state: PendingRouteStateV5) -> str:
    target = next(
        item
        for item in state.document_subject_states
        if item.subject_id == state.clarification_target_subject_id
        and item.goal_id == state.clarification_target_goal_id
    )
    document = "要阅读的文件"
    if sum(item.goal_id == target.goal_id for item in state.document_subject_states) > 1:
        document = f"第 {target.subject_ordinal} 份文件"
    if len(state.goal_states) > 1:
        ordinal = next(item.ordinal for item in state.goal_states if item.goal_id == target.goal_id)
        document = f"第 {ordinal} 项中{document}"
    return f"我还没能确认{document}。请从知识库复制它的完整文件名，保留原有后缀（如 .pdf）。"


class IssuedPendingRouteState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: PendingRouteState
    resume_token: str


@dataclass(frozen=True, slots=True)
class MultiGoalClarificationTransition:
    """Fresh authorization plus state metadata; not an execution permission."""

    goal_states: tuple[PendingGoalStateV1, ...]
    grant: AuthorizedScopeGrantV3
    pending: IssuedPendingRouteState | None
    document_decision: (
        GoalDocumentAuthorizationDecisionV1 | GoalDocumentAuthorizationDecisionV2 | None
    ) = None
    subject_selection: SubjectSelectionProofV1 | None = None


@dataclass(frozen=True, slots=True)
class SubjectReplyResolution:
    state: PendingRouteStateV6
    context: SubjectRoutingContextV1
    action: Literal["selected", "clarify", "new_question"]
    labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DocumentContinuationTransitionV1:
    """Exactly one CAS successor or one validated, non-dispatched route plan."""

    pending: IssuedPendingRouteState | None = None
    route_plan: RoutePlanV4 | RoutePlanV5 | None = None

    def __post_init__(self) -> None:
        if (self.pending is None) == (self.route_plan is None):
            raise ValueError("continuation must have exactly one result")


class ContinuationRouteObserver(Protocol):
    def __call__(
        self,
        plan: RoutePlanV3 | RoutePlanV4,
        original: OriginalGoalRoutingContextV1,
        decision: GoalDocumentAuthorizationDecisionV1,
        previous: PendingRouteStateV4,
        slot_transition: MultiGoalClarificationTransition | None = None,
    ) -> None: ...


class ContinuationRouteComposer(Protocol):
    def compose_v3(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        resolved: ResolvedGoalsV1,
        grant: AuthorizedScopeGrantV3,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        document_decision: GoalDocumentAuthorizationDecisionV1 | None = None,
        pending: IssuedPendingRouteState | None = None,
        previous_pending_state: PendingRouteStateV2 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
    ) -> RoutePlanV3: ...

    def compose_continuation_v4(
        self,
        *,
        state: PendingRouteStateV4,
        original: OriginalGoalRoutingContextV1,
        current_envelope: QueryEnvelope,
        document_decision: GoalDocumentAuthorizationDecisionV1,
        goal_registry: GoalRegistry,
    ) -> RoutePlanV4: ...

    def compose_continuation_v5(
        self,
        *,
        state: PendingRouteStateV5,
        original: OriginalGoalRoutingContextV1,
        current_envelope: QueryEnvelope,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1,
        goal_registry: GoalRegistry,
    ) -> RoutePlanV5: ...


class RouteClarificationService:
    """Create, resume and close actor-owned clarification state.

    The service never calls an LLM, retriever, database or tool.  It only
    decides whether the current top-level ContextPacket can resume a pending
    chain and maintains safe persistence metadata.
    """

    def __init__(
        self,
        store: PendingRouteStateStore,
        *,
        max_attempts: int = 3,
        ttl_seconds: int = 600,
        token_factory: Callable[[], str] | None = None,
        state_id_factory: Callable[[], str] | None = None,
    ) -> None:
        if max_attempts < 1 or max_attempts > 5:
            raise ValueError("pending route max_attempts must be between 1 and 5")
        if ttl_seconds < 30:
            raise ValueError("pending route ttl_seconds must be at least 30")
        self._store = store
        self._max_attempts = max_attempts
        self._ttl_seconds = ttl_seconds
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._state_id_factory = state_id_factory or (lambda: f"pending:{secrets.token_hex(16)}")

    def open_subject(
        self, context: SubjectRoutingContextV1, *, now: datetime
    ) -> ClarificationRequest:
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("encrypted subject context unavailable")
        original, proof = context.original, context.evidence
        envelope = original.query_envelope
        goals = []
        blocked = set()
        for item in _resolved_goal_states(
            original.resolved_goals, original.goal_ids, original.requirement_ids
        ):
            missing = (
                ("subject_identity",)
                if item.goal_id == proof.goal_id
                else item.missing_requirements
            )
            status = (
                "needs_clarification"
                if missing
                else "blocked"
                if blocked.intersection(item.depends_on_goal_ids)
                else "ready"
            )
            if status != "ready":
                blocked.add(item.goal_id)
            goals.append(
                item.model_copy(update={"status": status, "missing_requirements": missing})
            )
        token = self._token_factory()
        state = PendingRouteStateV6(
            pending_state_id=self._state_id_factory(),
            actor_id=proof.actor_id,
            conversation_session_id=proof.session_id,
            original_request_id=proof.request_id,
            original_trace_id=envelope.request_context.trace_id,
            current_request_id=proof.request_id,
            current_trace_id=envelope.request_context.trace_id,
            route_plan_id=context.route.route_plan_id,
            route_plan_revision=1,
            missing_requirements=_missing_union(tuple(goals)),
            scope_intent=context.route.scope.scope_intent,
            attempt=1,
            max_attempts=self._max_attempts,
            resume_token_hash=hash_resume_token(token),
            created_at=now,
            expires_at=min(proof.expires_at, now + timedelta(seconds=self._ttl_seconds)),
            query_envelope_hash=canonical_sha256(envelope),
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            actor_role=envelope.actor_context.role,
            authorization_revision=envelope.actor_context.authorization_revision,
            authorization_grant_hash=context.ceiling.grant_hash,
            goal_states=tuple(goals),
            goal_registry_version=context.ceiling.goal_registry_version,
            unmapped_requirements=_unmapped_requirement_refs(original.resolved_goals),
            subject_context_hash=canonical_sha256(context),
            subject_proof_hash=proof.proof_hash,
            clarification_target_goal_id=proof.goal_id,
            clarification_target_subject_id=proof.subject_id,
            **{
                name: getattr(envelope.runtime_snapshot, name)
                for name in (
                    "release_id",
                    "configuration_version",
                    "capability_registry_version",
                    "standard_business_model_version",
                    "source_binding_version",
                    "data_profile_version",
                )
            },
        )
        self._store.create_with_original_context(state, context)
        return self._subject_question(state, context, token)

    @staticmethod
    def _subject_question(
        state: PendingRouteStateV6, context: SubjectRoutingContextV1, token: str
    ) -> ClarificationRequest:
        proof = context.evidence
        view = SubjectChoiceViewV1(
            question="你指的是哪个主体？请选择，或补充完整公司名称。"
            if proof.sources
            else "请补充完整公司或主体名称，以继续原来的查询。",
            options=tuple(s.option for s in proof.sources),
            all_option_id="all" if len(proof.sources) > 1 else None,
        )
        return ClarificationRequest(
            clarification_id=state.pending_state_id,
            pending_route_state_ref=state.pending_state_id,
            missing_requirements=state.missing_requirements,
            safe_question=view.question,
            attempt=state.attempt,
            max_attempts=state.max_attempts,
            expires_at=state.expires_at,
            resume_token=token,
            subject_choice=view,
        )

    def subject_context(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume,
        registry: Callable[[], GoalRegistry],
        now: datetime,
        enabled: bool,
    ) -> tuple[PendingRouteStateV6, SubjectRoutingContextV1] | None:
        """Read and validate the existing intent before ordinary history selection."""
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingRouteStateV6:
            return None
        if state.pending_state_id != continuation.pending_route_state_id or not state.token_matches(
            continuation.resume_token
        ):
            raise PendingRouteStateUnavailable("subject choice expired or unavailable")
        if not enabled:
            raise PendingRouteStateUnavailable("SUBJECT_CLARIFICATION_DISABLED")
        _require_goal_resume_context(state, envelope, registry())
        context = self._store.read_original_context_for_resume(state, now=now)
        if not isinstance(context, SubjectRoutingContextV1):
            raise PendingRouteStateUnavailable("subject context unavailable")
        old_network = getattr(context.original.query_envelope, "network_context", None)
        new_network = getattr(envelope, "network_context", None)
        if (
            (old_network is None) != (new_network is None)
            or old_network
            and (
                old_network.model_dump(exclude={"request_id", "trace_id"})
                != new_network.model_dump(exclude={"request_id", "trace_id"})
            )
        ):
            raise PendingRouteStateUnavailable("subject network binding changed")
        return state, context

    def select_subject(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        continuation: PendingRouteResume,
        registry: Callable[[], GoalRegistry],
        now: datetime,
        enabled: bool,
    ) -> SubjectReplyResolution | None:
        pending = self.subject_context(
            envelope=envelope,
            continuation=continuation,
            registry=registry,
            now=now,
            enabled=enabled,
        )
        if pending is None:
            return None
        state, context = pending
        labels = {s.option.option_id: s.option.label for s in context.evidence.sources}
        reply = envelope.query_input.raw_query.strip()
        option = continuation.selected_option_id
        if option == "all" or option is None and reply in {"都看一下", "分别回答"}:
            if len(labels) < 2:
                raise PendingRouteStateUnavailable("multiple verified choices unavailable")
            selected = tuple(labels.values())
        elif option is not None:
            if option not in labels:
                raise PendingRouteStateUnavailable("unknown subject option")
            selected = (labels[option],)
        elif reply in labels.values() or (
            packet.query_plan.conversation_action in {"clarify", "continue_topic"}
            and re.fullmatch(r"[^\n？?。!！]{2,240}(?:有限公司|有限责任公司|集团公司)", reply)
        ):
            selected = (reply,)
        else:
            if (
                packet.query_plan.conversation_action in {"clarify", "continue_topic"}
                or packet.query_plan.relation_type == "ambiguous"
            ):
                return SubjectReplyResolution(state, context, "clarify")
            # A different question is routed independently; it never inherits this intent.
            self.consume_subject(state, now=now)
            return SubjectReplyResolution(state, context, "new_question")
        return SubjectReplyResolution(state, context, "selected", selected)

    def repeat_subject(
        self, resolution: SubjectReplyResolution, *, envelope: QueryEnvelope, now: datetime
    ) -> ClarificationRequest:
        state = resolution.state
        if state.attempt >= state.max_attempts:
            self.consume_subject(state, now=now)
            raise PendingRouteStateUnavailable("SUBJECT_CLARIFICATION_ATTEMPTS_EXHAUSTED")
        token = self._token_factory()
        successor = PendingRouteStateV6.model_validate(
            state.model_copy(
                update={
                    "pending_state_id": self._state_id_factory(),
                    "previous_pending_state_id": state.pending_state_id,
                    "route_plan_revision": state.route_plan_revision + 1,
                    "attempt": state.attempt + 1,
                    "resume_token_hash": hash_resume_token(token),
                    "current_request_id": envelope.request_context.request_id,
                    "current_trace_id": envelope.request_context.trace_id,
                }
            ).model_dump()
        )
        self._store.supersede(state, successor, expected_state_hash=state.state_hash)
        return self._subject_question(successor, resolution.context, token)

    def consume_subject(self, state: PendingRouteStateV6, *, now: datetime):
        self._store.mark_terminal(
            state, status="closed", expected_state_hash=state.state_hash, closed_at=now
        )

    def open_shipment_after_attachment(
        self, envelope, selection, manifest, view_hash, plan_id, *, now
    ):
        from app.domain.query_routing.pending_state import PendingAttachmentShipmentV7

        token = self._token_factory()
        state = PendingAttachmentShipmentV7(
            pending_state_id=self._state_id_factory(),
            actor_id=envelope.actor_context.actor_id,
            conversation_session_id=envelope.conversation_context.conversation_session_id,
            original_request_id=envelope.request_context.request_id,
            original_trace_id=envelope.request_context.trace_id,
            route_plan_id=plan_id,
            route_plan_revision=1,
            unresolved_goal_types=("business.order_shipments",),
            missing_requirements=("business_identifier",),
            attempt=1,
            max_attempts=self._max_attempts,
            root_query_hash=selection.original_query_hash,
            attachment_requirement_id=selection.attachment_requirement_id,
            shipment_requirement_id=selection.shipment_requirement_id,
            attachment_manifest_hash=manifest,
            attachment_delivery_hash=view_hash,
            runtime_snapshot_hash=canonical_sha256(envelope.runtime_snapshot),
            authorization_revision=envelope.actor_context.authorization_revision,
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="explicit_user_selection",
            ),
            created_at=now,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
            resume_token_hash=hash_resume_token(token),
        )
        self._store.create(state)
        return ClarificationRequest(
            clarification_id=f"clarify:{state.pending_state_id}",
            pending_route_state_ref=state.pending_state_id,
            missing_requirements=state.missing_requirements,
            safe_question="请补充要查运单的销售订单号（RD 开头）。",
            attempt=1,
            max_attempts=state.max_attempts,
            expires_at=state.expires_at,
            resume_token=token,
        )

    def shipment_continuation(self, envelope, continuation, *, now):
        from app.domain.query_routing.pending_state import PendingAttachmentShipmentV7

        state = self._store.get_for_resume(
            pending_state_id=continuation.pending_route_state_id,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingAttachmentShipmentV7:
            return None
        if (
            not state.token_matches(continuation.resume_token)
            or continuation.selected_option_id is not None
            or state.runtime_snapshot_hash != canonical_sha256(envelope.runtime_snapshot)
            or state.authorization_revision != envelope.actor_context.authorization_revision
        ):
            raise PendingRouteStateUnavailable("MIXED_TASK_CONTINUATION_CHANGED")
        return state

    def consume_shipment_continuation(self, state, now):
        self._store.mark_terminal(
            state, status="closed", expected_state_hash=state.state_hash, closed_at=now
        )

    def repeat_shipment(self, state, envelope, now):
        if state.attempt >= state.max_attempts:
            self.consume_shipment_continuation(state, now)
            raise PendingRouteStateUnavailable("MIXED_TASK_ATTEMPTS_EXHAUSTED")
        token = self._token_factory()
        successor = type(state).model_validate(
            state.model_copy(
                update={
                    "pending_state_id": self._state_id_factory(),
                    "previous_pending_state_id": state.pending_state_id,
                    "route_plan_revision": state.route_plan_revision + 1,
                    "attempt": state.attempt + 1,
                    "resume_token_hash": hash_resume_token(token),
                    "current_request_id": envelope.request_context.request_id,
                    "current_trace_id": envelope.request_context.trace_id,
                }
            ).model_dump()
        )
        self._store.supersede(state, successor, expected_state_hash=state.state_hash)
        return ClarificationRequest(
            clarification_id="clarify:" + successor.pending_state_id,
            pending_route_state_ref=successor.pending_state_id,
            missing_requirements=successor.missing_requirements,
            safe_question="请只补充 RD 开头的销售订单号。",
            attempt=successor.attempt,
            max_attempts=successor.max_attempts,
            expires_at=successor.expires_at,
            resume_token=token,
        )

    def open(
        self,
        *,
        envelope: QueryEnvelope,
        route_plan_id: str,
        route_plan_revision: int,
        unresolved_goal_types: tuple[str, ...],
        resolved_slot_refs: tuple[str, ...],
        missing_requirements: tuple[str, ...],
        scope_intent: ScopeIntent,
        grant_ref: AuthorizedScopeGrantRef | None,
        now: datetime,
    ) -> IssuedPendingRouteState:
        token = self._token_factory()
        state = PendingRouteState(
            pending_state_id=self._state_id_factory(),
            actor_id=envelope.actor_context.actor_id,
            conversation_session_id=envelope.conversation_context.conversation_session_id,
            original_request_id=envelope.request_context.request_id,
            original_trace_id=envelope.request_context.trace_id,
            route_plan_id=route_plan_id,
            route_plan_revision=route_plan_revision,
            current_request_id=envelope.request_context.request_id,
            current_trace_id=envelope.request_context.trace_id,
            unresolved_goal_types=tuple(sorted(set(unresolved_goal_types))),
            resolved_slot_refs=tuple(sorted(set(resolved_slot_refs))),
            missing_requirements=tuple(sorted(set(missing_requirements))),
            scope_intent=scope_intent,
            authorized_scope_grant_ref=grant_ref,
            attempt=1,
            max_attempts=self._max_attempts,
            resume_token_hash=hash_resume_token(token),
            created_at=now,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
        )
        self._store.create(state)
        return IssuedPendingRouteState(state=state, resume_token=token)

    @_observe_clarification("slots.open")
    def open_goals(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        route_plan_id: str,
        scope_intent: ScopeIntent,
        grant_id: str,
        now: datetime,
        capture_original_context: bool = False,
        validate_transition: Callable[[MultiGoalClarificationTransition], None] | None = None,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        document_available: Callable[[str, str], bool] | None = None,
    ) -> MultiGoalClarificationTransition:
        """Open an instance-bound clarification using the existing store."""

        candidates = resolved.candidate.goal_candidates
        candidate_ids = {item.candidate_id for item in candidates}
        if set(goal_ids) != candidate_ids or set(requirement_ids) != candidate_ids:
            raise ValueError("goal and requirement mappings must cover every candidate")
        goal_states = _resolved_goal_states(resolved, goal_ids, requirement_ids)
        if not any(item.missing_requirements for item in goal_states):
            raise ValueError("multi-goal clarification requires a missing requirement")
        if scope_intent.requested_resource_refs != envelope.requested_resources:
            raise PendingRouteStateUnavailable("pending scope does not match request")
        grant, document_decision = _fresh_goal_grant(
            authorization,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            now=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )
        if grant.scope_outcome != "full":
            raise PendingRouteStateUnavailable("authorization unavailable")
        token = self._token_factory()
        state = PendingRouteStateV2(
            pending_state_id=self._state_id_factory(),
            actor_id=envelope.actor_context.actor_id,
            conversation_session_id=envelope.conversation_context.conversation_session_id,
            original_request_id=envelope.request_context.request_id,
            original_trace_id=envelope.request_context.trace_id,
            route_plan_id=route_plan_id,
            route_plan_revision=1,
            current_request_id=envelope.request_context.request_id,
            current_trace_id=envelope.request_context.trace_id,
            missing_requirements=_missing_union(goal_states),
            scope_intent=scope_intent,
            attempt=1,
            max_attempts=self._max_attempts,
            resume_token_hash=hash_resume_token(token),
            created_at=now,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
            query_envelope_hash=canonical_sha256(envelope),
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            actor_role=envelope.actor_context.role,
            release_id=envelope.runtime_snapshot.release_id,
            configuration_version=envelope.runtime_snapshot.configuration_version,
            goal_registry_version=goal_registry.registry_version,
            capability_registry_version=envelope.runtime_snapshot.capability_registry_version,
            standard_business_model_version=(
                envelope.runtime_snapshot.standard_business_model_version
            ),
            source_binding_version=envelope.runtime_snapshot.source_binding_version,
            data_profile_version=envelope.runtime_snapshot.data_profile_version,
            authorization_revision=envelope.actor_context.authorization_revision,
            authorization_grant_hash=grant.grant_hash,
            goal_states=goal_states,
            metric_choice_hash=canonical_sha256(resolved.metric_choice)
            if resolved.metric_choice
            else None,
            proposal_binding_hash=resolved.analysis_proposal.binding_hash
            if resolved.analysis_proposal
            else None,
            unmapped_requirements=_unmapped_requirement_refs(resolved),
        )
        if capture_original_context:
            if not isinstance(self._store, OriginalGoalContextStore):
                raise PendingRouteStateUnavailable("trusted slot context store unavailable")
            with _observe_clarification("slots.capture_original"):
                source = OriginalGoalRoutingContextV1.capture(
                    envelope=envelope,
                    packet=packet,
                    resolved=resolved,
                    goal_ids=goal_ids,
                    requirement_ids=requirement_ids,
                )
            state = state.model_copy(
                update={
                    "expires_at": min(
                        filter(
                            None,
                            (
                                state.expires_at,
                                grant.expires_at,
                                grant.authorization_revalidate_at,
                            ),
                        )
                    )
                }
            )
        transition = MultiGoalClarificationTransition(
            goal_states=goal_states,
            grant=grant,
            pending=IssuedPendingRouteState(state=state, resume_token=token),
            document_decision=document_decision,
        )
        if validate_transition is not None:
            with _observe_clarification("slots.validate_plan"):
                validate_transition(transition)
        if capture_original_context:
            with _observe_clarification("slots.persist"):
                self._store.create_with_original_context(
                    state,
                    GoalSlotRoutingContextV1(
                        original=source,
                        current=source,
                        scope_ceiling=grant.goal_grants,
                    ),
                )
        else:
            with _observe_clarification("slots.persist"):
                self._store.create(state)
        return transition

    def open_document_identity_goals(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        route_plan_id: str,
        scope_intent: ScopeIntent,
        grant_id: str,
        now: datetime,
    ) -> IssuedPendingRouteState:
        """Preserve the existing v3 document-gap path without migration."""

        return self._open_document_identity_goals(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            authorization=authorization,
            snapshot_service=snapshot_service,
            document_available=document_available,
            route_plan_id=route_plan_id,
            scope_intent=scope_intent,
            grant_id=grant_id,
            now=now,
            state_version=3,
        )

    @_observe_clarification("documents.open")
    def open_document_identity_goals_v4(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        route_plan_id: str,
        scope_intent: ScopeIntent,
        grant_id: str,
        now: datetime,
        capture_original_context: bool = False,
    ) -> IssuedPendingRouteState:
        """Opt in to a sealed, non-executable v4 state; no live-path switch."""

        return self._open_document_identity_goals(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            authorization=authorization,
            snapshot_service=snapshot_service,
            document_available=document_available,
            route_plan_id=route_plan_id,
            scope_intent=scope_intent,
            grant_id=grant_id,
            now=now,
            state_version=4,
            capture_original_context=capture_original_context,
        )

    @_observe_clarification("document_subjects.open")
    def open_document_subjects_v5(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        route_plan_id: str,
        scope_intent: ScopeIntent,
        grant_id: str,
        now: datetime,
    ) -> IssuedPendingRouteState:
        """Open only a sealed internal V5 gap; never issue an execution Grant."""

        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        candidate_ids = {item.candidate_id for item in resolved.candidate.goal_candidates}
        if (
            set(goal_ids) != candidate_ids
            or set(requirement_ids) != candidate_ids
            or scope_intent.requested_resource_refs != envelope.requested_resources
        ):
            raise PendingRouteStateUnavailable("pending scope does not match request")
        try:
            decision = authorization.authorize_goal_document_subject_clarification_v1(
                envelope=envelope,
                packet=packet,
                resolved=resolved,
                goal_ids=goal_ids,
                requirement_ids=requirement_ids,
                goal_registry=goal_registry,
                grant_id=grant_id,
                issued_at=now,
                snapshot_service=snapshot_service,
                document_available=document_available,
            )
        except MultiGoalDocumentSubjectClarificationRequiredV1 as exc:
            proof = exc.proof
        else:
            if decision.grant.scope_outcome != "full":
                raise PendingRouteStateUnavailable("authorization unavailable")
            raise PendingRouteStateUnavailable("document subjects already resolved")
        if (
            proof.request_id != envelope.request_context.request_id
            or proof.trace_id != envelope.request_context.trace_id
            or proof.actor_id != envelope.actor_context.actor_id
            or proof.conversation_session_id
            != envelope.conversation_context.conversation_session_id
            or proof.query_envelope_hash != canonical_sha256(envelope)
            or proof.release_id != envelope.runtime_snapshot.release_id
            or proof.request_upper_grant_ref.authorization_revision
            != envelope.actor_context.authorization_revision
            or tuple(goal_ids[item] for item in proof.unresolved_candidate_ids)
            != proof.unresolved_goal_ids
        ):
            raise PendingRouteStateUnavailable("document subject proof mismatch")
        expires_at = min(
            now + timedelta(seconds=self._ttl_seconds),
            proof.request_upper_grant_ref.expires_at,
            proof.request_upper_grant_ref.authorization_revalidate_at
            or proof.request_upper_grant_ref.expires_at,
        )
        if expires_at <= now:
            raise PendingRouteStateUnavailable("document subject proof expired")
        unresolved = set(proof.unresolved_candidate_ids)
        augmented = ResolvedGoalsV1(
            candidate=resolved.candidate,
            goal_resolutions=tuple(
                item.model_copy(
                    update={
                        "missing_requirements": tuple(
                            sorted(
                                set(item.missing_requirements)
                                | (
                                    {"document_identity"}
                                    if item.candidate_id in unresolved
                                    else set()
                                )
                            )
                        )
                    }
                )
                for item in resolved.goal_resolutions
            ),
        )
        goal_states = _resolved_goal_states(augmented, goal_ids, requirement_ids)
        target_subject = next(
            item for item in proof.document_subject_states if item.confirmed_identity is None
        )
        token = self._token_factory()
        try:
            state = PendingRouteStateV5(
                pending_state_id=self._state_id_factory(),
                actor_id=envelope.actor_context.actor_id,
                conversation_session_id=envelope.conversation_context.conversation_session_id,
                original_request_id=envelope.request_context.request_id,
                original_trace_id=envelope.request_context.trace_id,
                route_plan_id=route_plan_id,
                route_plan_revision=1,
                current_request_id=envelope.request_context.request_id,
                current_trace_id=envelope.request_context.trace_id,
                missing_requirements=_missing_union(goal_states),
                scope_intent=scope_intent,
                attempt=1,
                max_attempts=16,
                resume_token_hash=hash_resume_token(token),
                created_at=now,
                expires_at=expires_at,
                query_envelope_hash=canonical_sha256(envelope),
                auth_session_id=envelope.actor_context.auth_session_id,
                identity_version=envelope.actor_context.identity_version,
                actor_role=envelope.actor_context.role,
                release_id=envelope.runtime_snapshot.release_id,
                configuration_version=envelope.runtime_snapshot.configuration_version,
                goal_registry_version=goal_registry.registry_version,
                capability_registry_version=envelope.runtime_snapshot.capability_registry_version,
                standard_business_model_version=(
                    envelope.runtime_snapshot.standard_business_model_version
                ),
                source_binding_version=envelope.runtime_snapshot.source_binding_version,
                data_profile_version=envelope.runtime_snapshot.data_profile_version,
                authorization_revision=envelope.actor_context.authorization_revision,
                authorization_grant_hash=None,
                authorization_ceiling_grant_ref=proof.request_upper_grant_ref,
                authorization_scope_seal=proof.authorization_scope_seal,
                document_identity_proof_hash=proof.proof_hash,
                knowledge_snapshot_hash=proof.knowledge_snapshot_hash,
                clarification_target_goal_id=target_subject.goal_id,
                clarification_target_requirement_id=target_subject.requirement_id,
                clarification_target_subject_id=target_subject.subject_id,
                goal_states=goal_states,
                unmapped_requirements=_unmapped_requirement_refs(augmented),
                document_subject_states=proof.document_subject_states,
            )
        except ValidationError as exc:
            raise PendingRouteStateUnavailable("document subject state unavailable") from exc
        context = OriginalGoalRoutingContextV1.capture(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
        )
        self._store.create_with_original_context(state, context)
        return IssuedPendingRouteState(state=state, resume_token=token)

    def _open_document_identity_goals(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        route_plan_id: str,
        scope_intent: ScopeIntent,
        grant_id: str,
        now: datetime,
        state_version: Literal[3, 4],
        capture_original_context: bool = False,
    ) -> IssuedPendingRouteState:
        """Use one authorization and one state-building path for both versions."""

        if capture_original_context and (
            state_version != 4 or not isinstance(self._store, OriginalGoalContextStore)
        ):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")

        candidates = resolved.candidate.goal_candidates
        candidate_ids = {item.candidate_id for item in candidates}
        if set(goal_ids) != candidate_ids or set(requirement_ids) != candidate_ids:
            raise ValueError("goal and requirement mappings must cover every candidate")
        if scope_intent.requested_resource_refs != envelope.requested_resources:
            raise PendingRouteStateUnavailable("pending scope does not match request")
        if state_version == 4:
            try:
                decision = authorization.authorize_goal_document_clarification_v2(
                    envelope=envelope,
                    packet=packet,
                    resolved=resolved,
                    goal_ids=goal_ids,
                    requirement_ids=requirement_ids,
                    goal_registry=goal_registry,
                    grant_id=grant_id,
                    issued_at=now,
                    snapshot_service=snapshot_service,
                    document_available=document_available,
                )
            except MultiGoalDocumentClarificationRequiredV2 as exc:
                proof = exc.proof
            else:
                if decision.grant.scope_outcome != "full":
                    raise PendingRouteStateUnavailable("authorization unavailable")
                raise PendingRouteStateUnavailable("document identity already resolved")
        else:
            try:
                decision = authorization.authorize_goal_document_instances(
                    envelope=envelope,
                    packet=packet,
                    resolved=resolved,
                    goal_ids=goal_ids,
                    goal_registry=goal_registry,
                    grant_id=grant_id,
                    issued_at=now,
                    snapshot_service=snapshot_service,
                    document_available=document_available,
                )
            except MultiGoalDocumentClarificationRequired as exc:
                proof = exc.proof
            else:
                if decision.grant.scope_outcome != "full":
                    raise PendingRouteStateUnavailable("authorization unavailable")
                raise PendingRouteStateUnavailable("document identity already resolved")
        if (
            proof.request_id != envelope.request_context.request_id
            or proof.trace_id != envelope.request_context.trace_id
            or proof.actor_id != envelope.actor_context.actor_id
            or proof.conversation_session_id
            != envelope.conversation_context.conversation_session_id
            or proof.query_envelope_hash != canonical_sha256(envelope)
            or proof.release_id != envelope.runtime_snapshot.release_id
            or proof.request_upper_grant_ref.authorization_revision
            != envelope.actor_context.authorization_revision
            or not set(proof.unresolved_candidate_ids).issubset(candidate_ids)
            or tuple(goal_ids[item] for item in proof.unresolved_candidate_ids)
            != proof.unresolved_goal_ids
        ):
            raise PendingRouteStateUnavailable("document clarification proof mismatch")
        expires_at = min(
            now + timedelta(seconds=self._ttl_seconds),
            proof.request_upper_grant_ref.expires_at,
            proof.request_upper_grant_ref.authorization_revalidate_at
            or proof.request_upper_grant_ref.expires_at,
        )
        if expires_at <= now:
            raise PendingRouteStateUnavailable("document clarification proof expired")
        unresolved = set(proof.unresolved_candidate_ids)
        augmented = ResolvedGoalsV1(
            candidate=resolved.candidate,
            goal_resolutions=tuple(
                item.model_copy(
                    update={
                        "missing_requirements": tuple(
                            sorted(
                                set(item.missing_requirements)
                                | (
                                    {"document_identity"}
                                    if item.candidate_id in unresolved
                                    else set()
                                )
                            )
                        )
                    }
                )
                for item in resolved.goal_resolutions
            ),
        )
        goal_states = _resolved_goal_states(augmented, goal_ids, requirement_ids)
        target = next(item for item in goal_states if item.candidate_id in unresolved)
        token = self._token_factory()
        state_type = PendingRouteStateV4 if state_version == 4 else PendingRouteStateV3
        v4_fields = (
            {
                "authorization_scope_seal": proof.authorization_scope_seal,
                "confirmed_document_identities": proof.confirmed_document_identities,
            }
            if state_version == 4
            else {}
        )
        state = state_type(
            pending_state_id=self._state_id_factory(),
            actor_id=envelope.actor_context.actor_id,
            conversation_session_id=envelope.conversation_context.conversation_session_id,
            original_request_id=envelope.request_context.request_id,
            original_trace_id=envelope.request_context.trace_id,
            route_plan_id=route_plan_id,
            route_plan_revision=1,
            current_request_id=envelope.request_context.request_id,
            current_trace_id=envelope.request_context.trace_id,
            missing_requirements=_missing_union(goal_states),
            scope_intent=scope_intent,
            attempt=1,
            max_attempts=self._max_attempts,
            resume_token_hash=hash_resume_token(token),
            created_at=now,
            expires_at=expires_at,
            query_envelope_hash=canonical_sha256(envelope),
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            actor_role=envelope.actor_context.role,
            release_id=envelope.runtime_snapshot.release_id,
            configuration_version=envelope.runtime_snapshot.configuration_version,
            goal_registry_version=goal_registry.registry_version,
            capability_registry_version=envelope.runtime_snapshot.capability_registry_version,
            standard_business_model_version=(
                envelope.runtime_snapshot.standard_business_model_version
            ),
            source_binding_version=envelope.runtime_snapshot.source_binding_version,
            data_profile_version=envelope.runtime_snapshot.data_profile_version,
            authorization_revision=envelope.actor_context.authorization_revision,
            authorization_grant_hash=None,
            authorization_ceiling_grant_ref=proof.request_upper_grant_ref,
            document_identity_proof_hash=proof.proof_hash,
            knowledge_snapshot_hash=proof.knowledge_snapshot_hash,
            clarification_target_goal_id=target.goal_id,
            clarification_target_requirement_id=target.requirement_id,
            goal_states=goal_states,
            unmapped_requirements=_unmapped_requirement_refs(augmented),
            **v4_fields,
        )
        if capture_original_context:
            assert isinstance(self._store, OriginalGoalContextStore)
            assert type(state) is PendingRouteStateV4
            context = OriginalGoalRoutingContextV1.capture(
                envelope=envelope,
                packet=packet,
                resolved=resolved,
                goal_ids=goal_ids,
                requirement_ids=requirement_ids,
            )
            self._store.create_with_original_context(state, context)
        else:
            self._store.create(state)
        return IssuedPendingRouteState(state=state, resume_token=token)

    def _pending_for_recovery(
        self, *, envelope: QueryEnvelope, goal_registry: GoalRegistry, now: datetime
    ) -> PendingRouteStateV2 | None:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if state is None:
            return None
        from app.domain.query_routing.pending_state import PendingAttachmentShipmentV7

        if type(state) is PendingAttachmentShipmentV7:
            guard = getattr(self, "shipment_pending_access", None)
            if (
                not guard
                or state.authorization_revision != envelope.actor_context.authorization_revision
                or canonical_sha256(envelope.runtime_snapshot) != state.runtime_snapshot_hash
            ):
                raise PendingRouteStateUnavailable("mixed task scope changed")
            try:
                guard(envelope, state)
            except (PermissionError, ValueError, RuntimeError) as exc:
                raise PendingRouteStateUnavailable("mixed task unavailable") from exc
            return state
        if not isinstance(state, PendingRouteStateV2):
            raise PendingRouteStateUnavailable("legacy pending state cannot be recovered")
        # Recovery reads the server-owned scope; it grants no execution or new resources.
        pinned = envelope.model_copy(
            update={"requested_resources": state.scope_intent.requested_resource_refs}
        )
        _require_goal_resume_context(state, pinned, goal_registry)
        return state

    @staticmethod
    def _recovery_question(state: PendingRouteStateV2) -> str:
        from app.domain.query_routing.pending_state import PendingAttachmentShipmentV7

        if type(state) is PendingAttachmentShipmentV7:
            return "请补充要查运单的销售订单号（RD 开头）。"
        if type(state) is PendingRouteStateV6:
            return "请继续确认查询主体，或补充主体的完整名称。"
        if type(state) is PendingRouteStateV5:
            return document_subject_question_v5(state)
        if isinstance(state, PendingRouteStateV3):
            return document_identity_question(state)
        if state.metric_choice_hash:
            # Recovery proves session ownership, not display of the original menu.
            return "请重新查看可选指标后再选择，或直接提出完整的新问题。"
        return goal_slot_question(state)

    def pending_task(
        self, *, envelope: QueryEnvelope, goal_registry: GoalRegistry, now: datetime
    ) -> PendingTaskViewV1:
        try:
            state = self._pending_for_recovery(
                envelope=envelope, goal_registry=goal_registry, now=now
            )
        except PendingRouteStateUnavailable:
            return PendingTaskViewV1(status="unavailable")
        if state is None:
            return PendingTaskViewV1(status="none")
        return PendingTaskViewV1(
            status="awaiting_input",
            task=PendingTaskSummaryV1(
                pending_route_state_id=state.pending_state_id,
                revision=state.state_hash,
                goals=(
                    PendingTaskGoalV1(
                        ordinal=2,
                        goal_type="business.order_shipments",
                        missing_requirements=("business_identifier",),
                    ),
                )
                if state.schema_version == "pending-route-state.v7"
                else tuple(
                    PendingTaskGoalV1(
                        ordinal=g.ordinal,
                        goal_type=g.goal_type,
                        missing_requirements=g.missing_requirements,
                    )
                    for g in state.goal_states
                    if g.status == "needs_clarification"
                ),
                question=self._recovery_question(state),
                expires_at=state.expires_at,
                attempt=state.attempt,
                max_attempts=state.max_attempts,
            ),
        )

    def recover_pending_task(
        self,
        *,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        pending_state_id: str,
        expected_revision: str,
        now: datetime,
    ) -> ClarificationRequest:
        state = self._pending_for_recovery(envelope=envelope, goal_registry=goal_registry, now=now)
        if (
            state is None
            or state.pending_state_id != pending_state_id
            or state.state_hash != expected_revision
        ):
            raise PendingRouteStateUnavailable("pending state changed")
        subject = None
        if type(state) is PendingRouteStateV6:
            # Interactive identity was checked before this audited operational read.
            subject = self._store.read_original_context_for_resume(state, now=now)
            if not isinstance(subject, SubjectRoutingContextV1):
                raise PendingRouteStateUnavailable("subject context unavailable")
        token = self._token_factory()
        rotated = self._store.rotate_resume_token(
            state,
            expected_state_hash=expected_revision,
            new_token_hash=hash_resume_token(token),
            now=now,
        )
        if subject is not None:
            return self._subject_question(rotated, subject, token)
        return ClarificationRequest(
            clarification_id=rotated.pending_state_id,
            pending_route_state_ref=rotated.pending_state_id,
            missing_requirements=rotated.missing_requirements,
            safe_question=self._recovery_question(rotated),
            attempt=rotated.attempt,
            max_attempts=rotated.max_attempts,
            expires_at=rotated.expires_at,
            resume_token=token,
        )

    def resume_goals_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        now: datetime,
    ) -> PendingRouteStateV2:
        """Read only. The returned state is never a substitute for reauthorization."""

        state = self._store.get_for_resume(
            pending_state_id=pending_state_id,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingRouteStateV2 or not state.token_matches(resume_token):
            raise PendingRouteStateUnavailable("pending state unavailable")
        _require_goal_resume_context(state, envelope, goal_registry)
        return state

    def resume_document_identity_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        now: datetime,
    ) -> PendingRouteStateV3:
        """Preserve the v3-only read path without migrating old state."""

        return self._resume_document_identity_state(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=envelope,
            goal_registry=goal_registry,
            now=now,
            state_type=PendingRouteStateV3,
        )

    def resume_document_identity_v4_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        now: datetime,
    ) -> PendingRouteStateV4:
        """Read one sealed v4 state; no ACL lookup, reply handling or CAS."""

        return self._resume_document_identity_state(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=envelope,
            goal_registry=goal_registry,
            now=now,
            state_type=PendingRouteStateV4,
        )

    def resume_document_subjects_v5_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        now: datetime,
    ) -> PendingRouteStateV5:
        """Exact-version V5 token read; this does not reauthorize or advance."""

        return self._resume_document_identity_state(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=envelope,
            goal_registry=goal_registry,
            now=now,
            state_type=PendingRouteStateV5,
        )

    def preflight_document_subjects_v5_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> GoalDocumentSubjectRevalidationV1:
        """Token-first audited read and fresh non-executable V5 source recheck."""

        state = self.resume_document_subjects_v5_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if current_envelope.request_context.request_id in {
            state.original_request_id,
            state.current_request_id,
        }:
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        return authorization.revalidate_goal_document_subject_state_v5(
            state=state,
            envelope=original.query_envelope,
            packet=original.packet,
            resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )

    def preflight_document_subject_reply_v5_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> GoalDocumentSubjectReplyPreflightV1:
        """Match only the pinned V5 subject after audited original-context recovery."""

        state = self.resume_document_subjects_v5_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if current_envelope.request_context.request_id in {
            state.original_request_id,
            state.current_request_id,
        }:
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        result = authorization.authorize_goal_document_subject_continuation_v1(
            state=state,
            current_envelope=current_envelope,
            original_envelope=original.query_envelope,
            original_packet=original.packet,
            original_resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )
        if not isinstance(result, GoalDocumentSubjectReplyPreflightV1):
            raise PendingRouteStateUnavailable("pending subject reply unavailable")
        return result

    def advance_document_subjects_v5_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> IssuedPendingRouteState:
        """CAS one verified V5 reply only when another document still needs asking."""

        state = self.resume_document_subjects_v5_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if (
            state.attempt >= state.max_attempts
            or now < state.created_at
            or current_envelope.request_context.request_id
            in {
                state.original_request_id,
                state.current_request_id,
            }
        ):
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        proof = self.preflight_document_subject_reply_v5_from_store(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            current_envelope=current_envelope,
            goal_registry=goal_registry,
            authorization=authorization,
            snapshot_service=snapshot_service,
            document_available=document_available,
            grant_id=grant_id,
            now=now,
        )
        binding = proof.match.binding
        if (
            proof.pending_state_hash != state.state_hash
            or proof.current_request_id != current_envelope.request_context.request_id
            or proof.current_query_envelope_hash != canonical_sha256(current_envelope)
            or binding is None
        ):
            raise PendingRouteStateUnavailable("pending subject reply unresolved")
        subjects = tuple(
            PendingDocumentSubjectStateV1.model_validate(
                item.model_copy(
                    update={
                        "confirmed_identity": PendingDocumentIdentityDigestV1(
                            goal_id=item.goal_id,
                            requirement_id=item.requirement_id,
                            candidate_id=item.candidate_id,
                            kb_id_sha256=hash_authorized_document_id("kb_id", binding.kb_id),
                            document_id_sha256=hash_authorized_document_id(
                                "document_id",
                                binding.document_id,
                            ),
                            release_id_sha256=hash_authorized_document_id(
                                "release_id",
                                binding.release_id,
                            ),
                            revision_id_sha256=hash_authorized_document_id(
                                "revision_id",
                                binding.revision_id,
                            ),
                            content_hash=binding.content_hash,
                            matched_name_sha256=binding.matched_name_sha256,
                        ),
                        "reply_source_request_id": proof.current_request_id,
                        "reply_source_envelope_hash": proof.current_query_envelope_hash,
                        "reply_source_query_hash": proof.reply_query_hash,
                    }
                    if item.subject_id == proof.target_subject_id
                    and item.goal_id == proof.target_goal_id
                    else {}
                ).model_dump(mode="json")
            )
            for item in state.document_subject_states
        )
        next_target = next((item for item in subjects if item.confirmed_identity is None), None)
        if next_target is None:
            # Final transition must also issue an instance Grant and validate RoutePlan.
            raise PendingRouteStateUnavailable("final document continuation unavailable")
        updated: list[PendingGoalStateV1] = []
        by_id: dict[str, PendingGoalStateV1] = {}
        for item in state.goal_states:
            missing = tuple(
                value
                for value in item.missing_requirements
                if value != "document_identity"
                or any(
                    subject.goal_id == item.goal_id and subject.confirmed_identity is None
                    for subject in subjects
                )
            )
            status = (
                "needs_clarification"
                if missing
                else "blocked"
                if any(
                    by_id[dependency].status != "ready" for dependency in item.depends_on_goal_ids
                )
                else "ready"
            )
            updated_item = PendingGoalStateV1.model_validate(
                item.model_copy(
                    update={
                        "missing_requirements": missing,
                        "status": status,
                    }
                ).model_dump(mode="json")
            )
            updated.append(updated_item)
            by_id[updated_item.goal_id] = updated_item
        token = self._token_factory()
        if hash_resume_token(token) == state.resume_token_hash:
            raise PendingRouteStateUnavailable("pending subject token did not rotate")
        successor = PendingRouteStateV5.model_validate(
            state.model_copy(
                update={
                    "pending_state_id": self._state_id_factory(),
                    "previous_pending_state_id": state.pending_state_id,
                    "current_request_id": current_envelope.request_context.request_id,
                    "current_trace_id": current_envelope.request_context.trace_id,
                    "route_plan_revision": state.route_plan_revision + 1,
                    "attempt": state.attempt + 1,
                    "resume_token_hash": hash_resume_token(token),
                    "created_at": now,
                    "goal_states": tuple(updated),
                    "missing_requirements": _missing_union(tuple(updated)),
                    "clarification_target_goal_id": next_target.goal_id,
                    "clarification_target_requirement_id": next_target.requirement_id,
                    "clarification_target_subject_id": next_target.subject_id,
                    "document_subject_states": subjects,
                    "knowledge_snapshot_hash": proof.knowledge_snapshot_hash,
                }
            ).model_dump(mode="json")
        )
        self._store.supersede(state, successor, expected_state_hash=state.state_hash)
        return IssuedPendingRouteState(state=successor, resume_token=token)

    def complete_document_subjects_v5_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        route_composer: ContinuationRouteComposer,
        now: datetime,
        on_complete: Callable[
            [
                RoutePlanV5,
                OriginalGoalRoutingContextV1,
                GoalDocumentSubjectFinalAuthorizationV1,
                PendingRouteStateV5,
            ],
            None,
        ]
        | None = None,
        defer_execution_cleanup: bool = False,
    ) -> DocumentContinuationTransitionV1:
        """Close only after fresh final authorization, RoutePlan and handoff succeed."""

        state = self.resume_document_subjects_v5_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if (
            sum(item.confirmed_identity is None for item in state.document_subject_states) != 1
            or now < state.created_at
            or current_envelope.request_context.request_id
            in {
                state.original_request_id,
                state.current_request_id,
            }
        ):
            raise PendingRouteStateUnavailable("final document continuation unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        result = authorization.authorize_goal_document_subject_continuation_v1(
            state=state,
            current_envelope=current_envelope,
            original_envelope=original.query_envelope,
            original_packet=original.packet,
            original_resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
            finalize=True,
        )
        if not isinstance(result, GoalDocumentSubjectFinalAuthorizationV1):
            raise PendingRouteStateUnavailable("final document authorization unavailable")
        plan = route_composer.compose_continuation_v5(
            state=state,
            original=original,
            current_envelope=current_envelope,
            final_authorization=result,
            goal_registry=goal_registry,
        )
        if on_complete is not None:
            on_complete(plan, original, result, state)
        self._store.mark_terminal(
            state,
            status="closed",
            expected_state_hash=state.state_hash,
            closed_at=now,
            **({"preserve_execution_results": True} if defer_execution_cleanup else {}),
        )
        return DocumentContinuationTransitionV1(route_plan=plan)

    def preflight_document_identity_v4_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        original_envelope: QueryEnvelope,
        original_packet: ContextPacket,
        original_resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> GoalDocumentRevalidationV1:
        """Bind the current token to one stored state and recheck original context.

        The caller must obtain the original context from a trusted server source;
        this internal method does not load replay or make the result executable.
        """

        state = self.resume_document_identity_v4_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if current_envelope.request_context.request_id == state.original_request_id:
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        return authorization.revalidate_goal_document_state_v4(
            state=state,
            envelope=original_envelope,
            packet=original_packet,
            resolved=original_resolved,
            goal_ids=goal_ids,
            requirement_ids=requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )

    def preflight_document_identity_v4_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> GoalDocumentRevalidationV1:
        """Resume one V4 state and load its original source only after token checks."""

        state = self.resume_document_identity_v4_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if current_envelope.request_context.request_id == state.original_request_id:
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        return authorization.revalidate_goal_document_state_v4(
            state=state,
            envelope=original.query_envelope,
            packet=original.packet,
            resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
        )

    def preflight_document_identity_reply_v4_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        grant_id: str,
        now: datetime,
    ) -> GoalDocumentReplyPreflightV1:
        """Verify one current reply against the pinned Goal, without CAS or Grant."""

        state = self.resume_document_identity_v4_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if current_envelope.request_context.request_id in {
            state.original_request_id,
            state.current_request_id,
        }:
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        target = next(
            (
                item
                for item in original.identities
                if item.goal_id == state.clarification_target_goal_id
                and item.requirement_id == state.clarification_target_requirement_id
            ),
            None,
        )
        if target is None:
            raise PendingRouteStateUnavailable("pending goal identity unavailable")
        return authorization.preflight_goal_document_reply_v4(
            state=state,
            envelope=original.query_envelope,
            packet=original.packet,
            resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
            target_candidate_id=target.candidate_id,
            reply_text=current_envelope.query_input.raw_query,
        )

    def advance_document_identity_v4_from_store(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        current_envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService,
        document_available: Callable[[str, str], bool],
        route_composer: ContinuationRouteComposer,
        grant_id: str,
        now: datetime,
        on_complete: ContinuationRouteObserver | None = None,
        defer_execution_cleanup: bool = False,
    ) -> DocumentContinuationTransitionV1:
        """CAS one document reply; final result is a validated internal v4 plan.

        This is an explicit internal seam, not a chat dispatch or Execution
        permission. Every round rechecks the original ceiling and all stored
        identities under current ACL/Release before changing the state.
        """

        state = self.resume_document_identity_v4_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=current_envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if (
            current_envelope.request_context.request_id
            in {
                state.original_request_id,
                state.current_request_id,
            }
            or now < state.created_at
            or state.attempt >= state.max_attempts
        ):
            raise PendingRouteStateUnavailable("pending follow-up request unavailable")
        if not isinstance(self._store, OriginalGoalContextStore):
            raise PendingRouteStateUnavailable("trusted original context store unavailable")
        original = self._store.read_original_context_for_resume(state, now=now)
        target = next(
            (
                item
                for item in state.goal_states
                if item.goal_id == state.clarification_target_goal_id
            ),
            None,
        )
        if target is None:
            raise PendingRouteStateUnavailable("pending goal identity unavailable")
        result = authorization.authorize_goal_document_continuation_v1(
            state=state,
            current_envelope=current_envelope,
            original_envelope=original.query_envelope,
            original_packet=original.packet,
            original_resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            requirement_ids=original.requirement_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
            target_candidate_id=target.candidate_id,
        )
        match = (
            result.reply_match
            if isinstance(result, GoalDocumentAuthorizationDecisionV1)
            else result.match
        )
        if match is None or match.candidate_id != target.candidate_id:
            raise PendingRouteStateUnavailable("pending goal identity unavailable")
        if isinstance(result, GoalDocumentAuthorizationDecisionV1):
            if any(item.missing_requirements for item in original.resolved_goals.goal_resolutions):
                return self._document_to_slot_clarification(
                    state=state,
                    original=original,
                    current_envelope=current_envelope,
                    decision=result,
                    goal_registry=goal_registry,
                    route_composer=route_composer,
                    now=now,
                    on_complete=on_complete,
                )
            plan = route_composer.compose_continuation_v4(
                state=state,
                original=original,
                current_envelope=current_envelope,
                document_decision=result,
                goal_registry=goal_registry,
            )
            if on_complete is not None:
                on_complete(plan, original, result, state)
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
                **({"preserve_execution_results": True} if defer_execution_cleanup else {}),
            )
            return DocumentContinuationTransitionV1(route_plan=plan)

        binding = match.binding
        updated: list[PendingGoalStateV1] = []
        by_id: dict[str, PendingGoalStateV1] = {}
        for item in state.goal_states:
            missing = tuple(
                value
                for value in item.missing_requirements
                if not (
                    binding is not None
                    and item.goal_id == target.goal_id
                    and value == "document_identity"
                )
            )
            status = (
                "needs_clarification"
                if missing
                else "blocked"
                if any(
                    by_id[dependency].status != "ready" for dependency in item.depends_on_goal_ids
                )
                else "ready"
            )
            next_item = PendingGoalStateV1.model_validate(
                item.model_copy(
                    update={
                        "missing_requirements": missing,
                        "status": status,
                    }
                ).model_dump(mode="json")
            )
            updated.append(next_item)
            by_id[next_item.goal_id] = next_item
        next_target = next(
            (item for item in updated if "document_identity" in item.missing_requirements),
            None,
        )
        if next_target is None:
            # A non-document blocker needs a separate, reviewed continuation
            # contract. Never mark this chain complete or lose that requirement.
            raise PendingRouteStateUnavailable("pending non-document clarification unavailable")
        confirmed = list(state.confirmed_document_identities)
        if binding is not None:
            confirmed.append(
                PendingDocumentIdentityDigestV1(
                    goal_id=target.goal_id,
                    requirement_id=target.requirement_id,
                    candidate_id=target.candidate_id,
                    kb_id_sha256=hash_authorized_document_id("kb_id", binding.kb_id),
                    document_id_sha256=hash_authorized_document_id(
                        "document_id",
                        binding.document_id,
                    ),
                    release_id_sha256=hash_authorized_document_id(
                        "release_id",
                        binding.release_id,
                    ),
                    revision_id_sha256=hash_authorized_document_id(
                        "revision_id",
                        binding.revision_id,
                    ),
                    content_hash=binding.content_hash,
                    matched_name_sha256=binding.matched_name_sha256,
                )
            )
        confirmed.sort(
            key=lambda item: next(goal.ordinal for goal in updated if goal.goal_id == item.goal_id)
        )
        token = self._token_factory()
        successor = PendingRouteStateV4.model_validate(
            state.model_copy(
                update={
                    "pending_state_id": self._state_id_factory(),
                    "previous_pending_state_id": state.pending_state_id,
                    "current_request_id": current_envelope.request_context.request_id,
                    "current_trace_id": current_envelope.request_context.trace_id,
                    "route_plan_revision": state.route_plan_revision + 1,
                    "attempt": state.attempt + 1,
                    "resume_token_hash": hash_resume_token(token),
                    "created_at": now,
                    "goal_states": tuple(updated),
                    "missing_requirements": _missing_union(tuple(updated)),
                    "clarification_target_goal_id": next_target.goal_id,
                    "clarification_target_requirement_id": next_target.requirement_id,
                    "confirmed_document_identities": tuple(confirmed),
                    "knowledge_snapshot_hash": result.knowledge_snapshot_hash,
                }
            ).model_dump(mode="json")
        )
        self._store.supersede(state, successor, expected_state_hash=state.state_hash)
        return DocumentContinuationTransitionV1(
            pending=IssuedPendingRouteState(state=successor, resume_token=token),
        )

    def _document_to_slot_clarification(
        self,
        *,
        state: PendingRouteStateV4,
        original: OriginalGoalRoutingContextV1,
        current_envelope: QueryEnvelope,
        decision: GoalDocumentAuthorizationDecisionV1,
        goal_registry: GoalRegistry,
        route_composer: ContinuationRouteComposer,
        now: datetime,
        on_complete: ContinuationRouteObserver | None = None,
    ) -> DocumentContinuationTransitionV1:
        """Atomically move resolved documents into the existing ordinary slot flow."""
        context = GoalContinuationContextV1.bind(
            state=state,
            original=original,
            current=current_envelope,
            current_grant_hash=decision.grant.grant_hash,
        )
        packet = current_continuation_packet(context, original=original, current=current_envelope)
        goals = _resolved_goal_states(
            original.resolved_goals, original.goal_ids, original.requirement_ids
        )
        token = self._token_factory()
        successor = PendingRouteStateV2.model_validate(
            {
                **{key: getattr(state, key) for key in PendingRouteStateV2.model_fields},
                "schema_version": "pending-route-state.v2",
                "pending_state_id": self._state_id_factory(),
                "previous_pending_state_id": state.pending_state_id,
                "current_request_id": current_envelope.request_context.request_id,
                "current_trace_id": current_envelope.request_context.trace_id,
                "query_envelope_hash": canonical_sha256(current_envelope),
                "route_plan_revision": state.route_plan_revision + 1,
                "attempt": state.attempt + 1,
                "created_at": now,
                "resume_token_hash": hash_resume_token(token),
                "authorization_grant_hash": decision.grant.grant_hash,
                "goal_states": goals,
                "missing_requirements": _missing_union(goals),
            }
        )
        pending = IssuedPendingRouteState(state=successor, resume_token=token)
        transition = MultiGoalClarificationTransition(
            goal_states=goals,
            grant=decision.grant,
            pending=pending,
            document_decision=decision,
        )
        route = route_composer.compose_v3(
            packet=packet,
            envelope=current_envelope,
            resolved=original.resolved_goals,
            grant=decision.grant,
            goal_ids=original.goal_ids,
            goal_registry=goal_registry,
            document_decision=decision,
            pending=pending,
            previous_pending_state=state,
            transition=transition,
        )
        by_goal = {item.goal_id: item for item in original.identities}
        source = GoalSlotRoutingContextV2(
            original=original,
            current=OriginalGoalRoutingContextV1.capture(
                envelope=current_envelope,
                packet=packet,
                resolved=original.resolved_goals,
                goal_ids=original.goal_ids,
                requirement_ids=original.requirement_ids,
            ),
            scope_ceiling=decision.grant.goal_grants,
            document_origin_state_hash=state.state_hash,
            authorization_scope_seal=state.authorization_scope_seal,
            confirmed_document_identities=tuple(
                PendingDocumentIdentityDigestV1(
                    goal_id=item.goal_id,
                    requirement_id=by_goal[item.goal_id].requirement_id,
                    candidate_id=item.binding.candidate_id,
                    kb_id_sha256=hash_authorized_document_id("kb_id", item.binding.kb_id),
                    document_id_sha256=hash_authorized_document_id(
                        "document_id", item.binding.document_id
                    ),
                    release_id_sha256=hash_authorized_document_id(
                        "release_id", item.binding.release_id
                    ),
                    revision_id_sha256=hash_authorized_document_id(
                        "revision_id", item.binding.revision_id
                    ),
                    content_hash=item.binding.content_hash,
                    matched_name_sha256=item.binding.matched_name_sha256,
                )
                for item in decision.document_bindings
            ),
        )
        if on_complete is not None:
            on_complete(route, original, decision, state, transition)
        self._store.supersede_with_original_context(
            state,
            successor,
            expected_state_hash=state.state_hash,
            context=source,
        )
        return DocumentContinuationTransitionV1(pending=pending)

    def _resume_document_identity_state(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        goal_registry: GoalRegistry,
        now: datetime,
        state_type: type[_DocumentStateT],
    ) -> _DocumentStateT:
        """One exact-version read and original request-boundary check."""

        state = self._store.get_for_resume(
            pending_state_id=pending_state_id,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not state_type or not state.token_matches(resume_token):
            raise PendingRouteStateUnavailable("pending state unavailable")
        _require_goal_resume_context(state, envelope, goal_registry)
        ceiling = state.authorization_ceiling_grant_ref
        if now >= ceiling.expires_at or (
            ceiling.authorization_revalidate_at is not None
            and now >= ceiling.authorization_revalidate_at
        ):
            raise PendingRouteStateUnavailable("pending state unavailable")
        return cast(_DocumentStateT, state)

    @_observe_clarification("slots.advance")
    def advance_goals(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        affected_goal_ids: frozenset[str],
        goal_registry: GoalRegistry,
        authorization: AuthorizedScopeService,
        grant_id: str,
        now: datetime,
        trusted_source: GoalSlotRoutingContextV1 | None = None,
        validate_transition: Callable[[MultiGoalClarificationTransition], None] | None = None,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        document_available: Callable[[str, str], bool] | None = None,
        defer_execution_cleanup: bool = False,
    ) -> MultiGoalClarificationTransition:
        """Re-resolve and reauthorize all instances; change only target/dependents."""

        state = self.resume_goals_with_token(
            pending_state_id=pending_state_id,
            resume_token=resume_token,
            envelope=envelope,
            goal_registry=goal_registry,
            now=now,
        )
        if state.attempt >= state.max_attempts:
            if trusted_source is not None:
                self._store.mark_terminal(
                    state,
                    status="closed",
                    expected_state_hash=state.state_hash,
                    closed_at=now,
                )
            raise PendingRouteStateUnavailable("clarification attempts exhausted")
        if trusted_source is not None:
            verified_source = self.slot_context_for_resume(state, now=now)
            if verified_source != trusted_source or (
                affected_goal_ids != frozenset({slot_clarification_target(state).goal_id})
                or state.current_request_id == envelope.request_context.request_id
            ):
                raise PendingRouteStateUnavailable("slot source or target changed")
        old_by_candidate = {item.candidate_id: item for item in state.goal_states}
        if [item.candidate_id for item in state.goal_states] != [
            item.candidate_id for item in resolved.candidate.goal_candidates
        ]:
            raise PendingRouteStateUnavailable("pending goal instances changed")
        if state.unmapped_requirements != _unmapped_requirement_refs(resolved):
            raise PendingRouteStateUnavailable("unmapped requirements changed")
        for candidate, old in zip(resolved.candidate.goal_candidates, state.goal_states):
            if candidate.goal_type != old.goal_type or candidate.ordinal != old.ordinal:
                raise PendingRouteStateUnavailable("pending goal type changed")
            expected_dependencies = tuple(
                sorted(
                    old_by_candidate[dep].goal_id
                    for dep in candidate.depends_on_candidate_ids
                    if dep in old_by_candidate
                )
            )
            if len(expected_dependencies) != len(candidate.depends_on_candidate_ids) or (
                expected_dependencies != old.depends_on_goal_ids
            ):
                raise PendingRouteStateUnavailable("pending goal dependencies changed")
        eligible = {
            item.goal_id for item in state.goal_states if item.status == "needs_clarification"
        }
        if not affected_goal_ids or not affected_goal_ids.issubset(eligible):
            raise PendingRouteStateUnavailable("clarification target unavailable")
        impacted = set(affected_goal_ids)
        for item in state.goal_states:
            if set(item.depends_on_goal_ids) & impacted:
                impacted.add(item.goal_id)
        goal_ids = {item.candidate_id: item.goal_id for item in state.goal_states}
        requirement_ids = {item.candidate_id: item.requirement_id for item in state.goal_states}
        current = _resolved_goal_states(resolved, goal_ids, requirement_ids)
        for old, new in zip(state.goal_states, current):
            if old.goal_id not in impacted and old != new:
                raise PendingRouteStateUnavailable("unaffected goal changed")
        grant, document_decision = _fresh_goal_grant(
            authorization,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            now=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
            confirmed_context=trusted_source
            if isinstance(trusted_source, GoalSlotRoutingContextV2)
            else None,
        )
        if grant.scope_outcome != "full":
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
            )
            raise PendingRouteStateUnavailable("authorization unavailable")
        source_successor = None
        if trusted_source is not None:
            _require_goal_scope_ceiling(trusted_source, grant)
            source_successor = type(trusted_source).model_validate(
                trusted_source.model_copy(
                    update={
                        "current": OriginalGoalRoutingContextV1.capture(
                            envelope=envelope,
                            packet=packet,
                            resolved=resolved,
                            goal_ids=goal_ids,
                            requirement_ids=requirement_ids,
                        ),
                    }
                ).model_dump(mode="json")
            )
        missing = _missing_union(current)
        if not missing:
            transition = MultiGoalClarificationTransition(
                goal_states=current,
                grant=grant,
                pending=None,
                document_decision=document_decision,
            )
            if validate_transition is not None:
                validate_transition(transition)
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
                **({"preserve_execution_results": True} if defer_execution_cleanup else {}),
            )
            return transition
        token = self._token_factory()
        successor = PendingRouteStateV2.model_validate(
            state.model_copy(
                update={
                    "pending_state_id": self._state_id_factory(),
                    "previous_pending_state_id": state.pending_state_id,
                    "current_request_id": envelope.request_context.request_id,
                    "current_trace_id": envelope.request_context.trace_id,
                    "route_plan_revision": state.route_plan_revision + 1,
                    "attempt": state.attempt + 1,
                    "missing_requirements": missing,
                    "resume_token_hash": hash_resume_token(token),
                    "created_at": now,
                    "query_envelope_hash": canonical_sha256(envelope),
                    "authorization_grant_hash": grant.grant_hash,
                    "goal_states": current,
                    "proposal_binding_hash": None,
                }
            ).model_dump(mode="json")
        )
        transition = MultiGoalClarificationTransition(
            goal_states=current,
            grant=grant,
            pending=IssuedPendingRouteState(state=successor, resume_token=token),
            document_decision=document_decision,
        )
        if validate_transition is not None:
            validate_transition(transition)
        if source_successor is not None:
            self._store.supersede_with_original_context(
                state,
                successor,
                expected_state_hash=state.state_hash,
                context=source_successor,
            )
        else:
            self._store.supersede(state, successor, expected_state_hash=state.state_hash)
        return transition

    def slot_context_for_resume(
        self,
        state: PendingRouteStateV2,
        *,
        now: datetime,
    ) -> GoalSlotRoutingContextV1:
        if type(state) is not PendingRouteStateV2 or not isinstance(
            self._store, OriginalGoalContextStore
        ):
            raise PendingRouteStateUnavailable("trusted slot context store unavailable")
        source = self._store.read_original_context_for_resume(state, now=now)
        if not isinstance(source, GoalSlotRoutingContextV1):
            raise PendingRouteStateUnavailable("trusted slot context version unavailable")
        return source

    def select_slot_continuation(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume,
        now: datetime,
    ) -> PendingRouteStateV2 | None:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingRouteStateV2:
            return None
        if state.pending_state_id != continuation.pending_route_state_id or not state.token_matches(
            continuation.resume_token
        ):
            raise PendingRouteStateUnavailable("pending state unavailable")
        return state

    def pending_for_packet(
        self,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        continuation: PendingRouteResume | None,
        now: datetime,
        replace_multi_goal_pending: bool = False,
    ) -> PendingRouteState | None:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if state is None:
            if continuation is not None:
                raise PendingRouteStateUnavailable("pending state unavailable")
            return None
        if continuation is None and (
            type(state) in {PendingRouteStateV4, PendingRouteStateV5, PendingRouteStateV6}
            or state.schema_version == "pending-route-state.v7"
            or (replace_multi_goal_pending and type(state) is PendingRouteStateV2)
        ):
            # Rollback may disable the new entry while a V4 chain is open.
            # A fresh question closes it and proceeds through the old path.
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
            )
            return None
        _require_legacy_state(state)
        if continuation is None:
            reason = (
                "CONTINUATION_CREDENTIAL_MISSING"
                if _is_clarification_response(packet, state.missing_requirements)
                else "NEW_QUESTION_REPLACED_PENDING"
            )
            self.close(state, reason=reason, now=now)
            return None
        resumed = self.resume_with_token(
            pending_state_id=continuation.pending_route_state_id,
            resume_token=continuation.resume_token,
            envelope=envelope,
            now=now,
        )
        if resumed.pending_state_id != state.pending_state_id:
            raise PendingRouteStateUnavailable("pending state unavailable")
        if _is_clarification_response(packet, resumed.missing_requirements):
            return resumed
        self.close(resumed, reason="NEW_QUESTION_REPLACED_PENDING", now=now)
        return None

    def select_document_subjects_v5_continuation(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume | None,
        now: datetime,
    ) -> bool:
        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingRouteStateV5:
            return False
        if continuation is None:
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
            )
            return False
        if continuation.pending_route_state_id != state.pending_state_id:
            raise PendingRouteStateUnavailable("pending state unavailable")
        return True

    def select_document_identity_v4_continuation(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume | None,
        now: datetime,
    ) -> bool:
        """Select the existing V4 chain before legacy pending logic runs."""

        state = self._store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if type(state) is not PendingRouteStateV4:
            return False
        if continuation is None:
            self._store.mark_terminal(
                state,
                status="closed",
                expected_state_hash=state.state_hash,
                closed_at=now,
            )
            return False
        if continuation.pending_route_state_id != state.pending_state_id:
            raise PendingRouteStateUnavailable("pending state unavailable")
        return True

    def resume_with_token(
        self,
        *,
        pending_state_id: str,
        resume_token: str,
        envelope: QueryEnvelope,
        now: datetime,
    ) -> PendingRouteState:
        state = self._store.get_for_resume(
            pending_state_id=pending_state_id,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=now,
        )
        if not state.token_matches(resume_token):
            raise PendingRouteStateUnavailable("pending state unavailable")
        _require_legacy_state(state)
        return state

    def advance(
        self,
        state: PendingRouteState,
        *,
        envelope: QueryEnvelope,
        now: datetime,
        route_plan_revision: int,
        missing_requirements: tuple[str, ...],
        resolved_slot_refs: tuple[str, ...],
        scope_intent: ScopeIntent,
        grant_ref: AuthorizedScopeGrantRef | None,
    ) -> IssuedPendingRouteState:
        _require_legacy_state(state)
        if state.attempt >= state.max_attempts:
            raise PendingRouteStateUnavailable("clarification attempts exhausted")
        if route_plan_revision != state.route_plan_revision + 1:
            raise ValueError("successor route_plan_revision must increment by one")
        if (
            state.actor_id != envelope.actor_context.actor_id
            or state.conversation_session_id
            != envelope.conversation_context.conversation_session_id
        ):
            raise PendingRouteStateUnavailable("pending state unavailable")
        token = self._token_factory()
        successor_id = self._state_id_factory()
        if successor_id == state.pending_state_id:
            raise ValueError("successor pending_state_id must be unique")
        candidate = state.model_copy(
            update={
                "pending_state_id": successor_id,
                "previous_pending_state_id": state.pending_state_id,
                "current_request_id": envelope.request_context.request_id,
                "current_trace_id": envelope.request_context.trace_id,
                "route_plan_revision": route_plan_revision,
                "attempt": state.attempt + 1,
                "missing_requirements": tuple(sorted(set(missing_requirements))),
                "resolved_slot_refs": tuple(sorted(set(resolved_slot_refs))),
                "scope_intent": scope_intent,
                "authorized_scope_grant_ref": grant_ref,
                "resume_token_hash": hash_resume_token(token),
                "status": "open",
                "close_reason": None,
                "created_at": now,
            }
        )
        # model_copy(update=...) is intentionally followed by full validation:
        # Pydantic does not validate update values on its own, while a stored
        # revision must satisfy the same contract as a newly issued snapshot.
        updated = PendingRouteState.model_validate(candidate.model_dump(mode="json"))
        self._store.supersede(
            state,
            updated,
            expected_state_hash=state.state_hash,
        )
        return IssuedPendingRouteState(state=updated, resume_token=token)

    def close(
        self,
        state: PendingRouteState,
        *,
        reason: str,
        now: datetime | None = None,
    ) -> PendingRouteState:
        _require_legacy_state(state)
        closed = PendingRouteState.model_validate(
            state.model_copy(update={"status": "closed", "close_reason": reason}).model_dump(
                mode="json"
            )
        )
        self._store.mark_terminal(
            state,
            status="closed",
            expected_state_hash=state.state_hash,
            closed_at=now or datetime.now(state.created_at.tzinfo),
        )
        return closed

    def terminate_goals(self, state: PendingRouteStateV2, *, now: datetime) -> None:
        state = PendingRouteStateV2.model_validate(state.model_dump(mode="json"))
        self._store.mark_terminal(
            state, status="closed", expected_state_hash=state.state_hash, closed_at=now
        )


def _require_legacy_state(state: PendingRouteState) -> None:
    if isinstance(state, PendingRouteStateV2) or state.schema_version == "pending-route-state.v7":
        raise PendingRouteStateUnavailable("multi-goal pending state requires v2 continuation")


def _require_goal_resume_context(
    state: PendingRouteStateV2,
    envelope: QueryEnvelope,
    goal_registry: GoalRegistry,
) -> None:
    if (
        state.auth_session_id != envelope.actor_context.auth_session_id
        or state.identity_version != envelope.actor_context.identity_version
        or state.actor_role != envelope.actor_context.role
        or state.authorization_revision != envelope.actor_context.authorization_revision
        or state.release_id != envelope.runtime_snapshot.release_id
        or state.configuration_version != envelope.runtime_snapshot.configuration_version
        or state.goal_registry_version != goal_registry.registry_version
        or state.capability_registry_version
        != envelope.runtime_snapshot.capability_registry_version
        or state.standard_business_model_version
        != envelope.runtime_snapshot.standard_business_model_version
        or state.source_binding_version != envelope.runtime_snapshot.source_binding_version
        or state.data_profile_version != envelope.runtime_snapshot.data_profile_version
        or state.scope_intent.requested_resource_refs != envelope.requested_resources
    ):
        raise PendingRouteStateUnavailable("pending state version or scope changed")


def _missing_union(goals: tuple[PendingGoalStateV1, ...]) -> tuple[str, ...]:
    return tuple(sorted({missing for goal in goals for missing in goal.missing_requirements}))


def _require_goal_scope_ceiling(
    source: GoalSlotRoutingContextV1,
    grant: AuthorizedScopeGrantV3,
) -> None:
    ceilings = {item.goal_id: item for item in source.scope_ceiling}
    if set(ceilings) != {item.goal_id for item in grant.goal_grants}:
        raise PendingRouteStateUnavailable("slot authorization Goal set changed")
    for current in grant.goal_grants:
        original = ceilings[current.goal_id]
        if (
            current.goal_type != original.goal_type
            or any(
                not set(getattr(current, name)).issubset(getattr(original, name))
                for name in (
                    "authorized_capability_ids",
                    "authorized_source_ids",
                    "authorized_entity_ids",
                    "knowledge_base_ids",
                    "document_ids",
                    "attachment_refs",
                )
            )
            or any(
                getattr(current, name) != getattr(original, name)
                for name in ("row_policy_refs", "field_policy_refs")
            )
        ):
            raise PendingRouteStateUnavailable("slot authorization broadened original scope")


def _resolved_goal_states(
    resolved: ResolvedGoalsV1,
    goal_ids: Mapping[str, str],
    requirement_ids: Mapping[str, str],
) -> tuple[PendingGoalStateV1, ...]:
    """Project one validated candidate per instance without merging goal types."""

    candidates = resolved.candidate.goal_candidates
    if set(goal_ids) != {item.candidate_id for item in candidates} or (
        set(requirement_ids) != set(goal_ids)
    ):
        raise ValueError("goal and requirement mappings must cover every candidate")
    if len(set(goal_ids.values())) != len(candidates) or (
        len(set(requirement_ids.values())) != len(candidates)
    ):
        raise ValueError("goal and requirement ids must be unique")
    by_candidate = {item.candidate_id: item for item in resolved.goal_resolutions}
    by_goal: dict[str, PendingGoalStateV1] = {}
    ordered: list[PendingGoalStateV1] = []
    for candidate in candidates:
        local = by_candidate[candidate.candidate_id]
        if any(dep not in goal_ids for dep in candidate.depends_on_candidate_ids):
            raise PendingRouteStateUnavailable("unmapped dependency cannot enter clarification")
        dependencies = tuple(sorted(goal_ids[dep] for dep in candidate.depends_on_candidate_ids))
        missing = tuple(sorted(set(local.missing_requirements)))
        status = (
            "needs_clarification"
            if missing
            else "blocked"
            if any(by_goal[dep].status != "ready" for dep in dependencies)
            else "ready"
        )
        item = PendingGoalStateV1(
            goal_id=goal_ids[candidate.candidate_id],
            requirement_id=requirement_ids[candidate.candidate_id],
            candidate_id=candidate.candidate_id,
            analysis_version=local.analysis_version,
            requirement_text_sha256=candidate.requirement_span.text_sha256,
            goal_type=candidate.goal_type,
            ordinal=candidate.ordinal,
            status=status,
            missing_requirements=missing,
            resolved_slot_refs=tuple(sorted(set(local.resolved_slot_refs))),
            inherited_constraint_origins=tuple(sorted(set(local.inherited_constraint_origins))),
            depends_on_goal_ids=dependencies,
        )
        ordered.append(item)
        by_goal[item.goal_id] = item
    return tuple(ordered)


def _unmapped_requirement_refs(
    resolved: ResolvedGoalsV1,
) -> tuple[PendingUnmappedRequirementV1, ...]:
    return tuple(
        PendingUnmappedRequirementV1(
            candidate_id=item.candidate_id,
            ordinal=item.ordinal,
            requirement_text_sha256=item.requirement_span.text_sha256,
            safe_reason_code=item.safe_reason_code,
            depends_on_candidate_ids=item.depends_on_candidate_ids,
        )
        for item in resolved.candidate.unmapped_requirements
    )


def _fresh_goal_grant(
    authorization: AuthorizedScopeService,
    *,
    envelope: QueryEnvelope,
    packet: ContextPacket,
    resolved: ResolvedGoalsV1,
    goal_ids: Mapping[str, str],
    goal_registry: GoalRegistry,
    grant_id: str,
    now: datetime,
    snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
    document_available: Callable[[str, str], bool] | None = None,
    confirmed_context: GoalSlotRoutingContextV2 | None = None,
) -> tuple[AuthorizedScopeGrantV3, GoalDocumentAuthorizationDecisionV1 | None]:
    document_decision = None
    if needs_goal_document_binding(
        envelope, resolved, full_text_enabled=authorization.document_full_text_goal_enabled
    ):
        if snapshot_service is None or document_available is None:
            raise PendingRouteStateUnavailable("document binding prerequisites unavailable")
        document_decision = authorization.authorize_goal_document_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
            snapshot_service=snapshot_service,
            document_available=document_available,
            confirmed_context=confirmed_context,
        )
        grant = document_decision.grant
    else:
        grant = authorization.authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            grant_id=grant_id,
            issued_at=now,
        )
    if (
        grant.issued_at != now
        or grant.expires_at <= now
        or grant.authorization_revalidate_at is not None
        and grant.authorization_revalidate_at <= now
        or grant.request_id != envelope.request_context.request_id
        or grant.trace_id != envelope.request_context.trace_id
        or grant.actor_id != envelope.actor_context.actor_id
        or grant.role != envelope.actor_context.role
        or grant.authorization_revision != envelope.actor_context.authorization_revision
        or grant.query_envelope_hash != canonical_sha256(envelope)
        or grant.release_id != envelope.runtime_snapshot.release_id
        or grant.goal_registry_version != goal_registry.registry_version
        or grant.capability_registry_version
        != envelope.runtime_snapshot.capability_registry_version
        or grant.source_binding_version != envelope.runtime_snapshot.source_binding_version
        or grant.data_profile_version != envelope.runtime_snapshot.data_profile_version
    ):
        raise PendingRouteStateUnavailable("fresh authorization unavailable")
    return grant, document_decision


def _is_clarification_response(
    packet: ContextPacket,
    missing_requirements: tuple[str, ...],
) -> bool:
    plan = packet.query_plan
    if plan.conversation_action == "continue_topic" or packet.mode == "clarification":
        return True
    query = packet.effective_query.strip()
    if not query:
        return False
    current = clarification_focus(missing_requirements).requirement
    if current in {"timezone", "time_scope", "time_range"} and _TIME_SIGNAL.search(query):
        return True
    if current == "comparison_basis" and _COMPARISON_SIGNAL.search(query):
        return True
    if current == "report_scope" and _REPORT_SCOPE_SIGNAL.search(query):
        return True
    if current in {"business_identifier", "order_identifier"}:
        slots = extract_slots(query)
        if slots.order_number or slots.express_no or slots.brand_number:
            return True
    # Entity answers are not accepted from arbitrary non-empty text.  They
    # must have been linked by the top-level context rewrite, which yields a
    # continuation action above, or be resolved by QR-08 on the new request.
    return False
