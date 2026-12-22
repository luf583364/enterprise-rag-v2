"""Server-approved, per-goal LF query semantics. No execution authority."""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256, resolved_slot_ref
from app.domain.query_routing.lf_metric_intent import (
    LF_METRIC_IDS,
    analytical_metric_status,
    select_lf_metric_intent,
)
from app.domain.query_routing.query_envelope import ContractModel

ANALYSIS_GOALS = frozenset({"business.descriptive_analysis", "business.comparison"})
ANALYSIS_VERSION = "analysis-binding.v1"
SALES_AMOUNT = "sales_amount_total"
REVIEW_MONTHS = 3


class AnalysisPeriodV1(ContractModel):
    start: date
    end_exclusive: date

    @model_validator(mode="after")
    def _whole_months(self):
        if self.start.day != 1 or self.end_exclusive.day != 1 or self.start >= self.end_exclusive:
            raise ValueError("LF_ANALYTICS_PERIOD_INVALID")
        return self

    @classmethod
    def from_range(cls, period):
        if period.end == date.max:
            raise ValueError("LF_ANALYTICS_PERIOD_INVALID")
        return cls(start=period.start, end_exclusive=period.end + timedelta(days=1))

    @property
    def bounds(self):
        return self.start, self.end_exclusive

    @property
    def directive_scope(self):
        return f"{self.start}/{self.end_exclusive - timedelta(days=1)}"

    @property
    def time_ref(self):
        return resolved_slot_ref("time_scope", self.directive_scope.replace("/", ":"))


AnalysisFollowup = Literal[
    "replace_month",
    "replace_year_month",
    "previous_month",
    "next_month",
    "previous_quarter",
    "next_quarter",
    "prior_year_comparison",
    "replace_threshold",
]


class AnalysisAnchorV1(ContractModel):
    """Previous completed monthly conditions. No values, grants or execution authority."""

    schema_version: Literal["analysis-anchor.v1"] = "analysis-anchor.v1"
    metric_id: str
    primary_period: AnalysisPeriodV1
    presentation: Literal["standard", "brief", "monthly_only"]
    threshold_only: Literal[True] | None = Field(default=None, exclude_if=lambda v: v is None)
    request_id: str
    issued_at: datetime
    scope_hash: str

    def digest(self, envelope):
        return canonical_sha256(
            {
                "conditions": self.model_dump(mode="json", exclude={"scope_hash"}),
                "actor": envelope.actor_context.model_dump(mode="json"),
                "session": envelope.conversation_context.conversation_session_id,
                "workspace": envelope.workspace_preference,
                "resources": envelope.requested_resources.model_dump(mode="json"),
                "runtime": envelope.runtime_snapshot.model_dump(mode="json"),
                "timezone": envelope.query_input.timezone,
            }
        )

    @classmethod
    def capture(cls, envelope, handoff, outcome):
        goals = handoff.route.goals
        if (
            outcome != "ready"
            or len(goals) != 1
            or handoff.route.disposition != "proceed"
            or handoff.envelope != envelope
            or handoff.grant.workspace != "business"
            or handoff.grant.scope_outcome != "full"
            or handoff.grant.request_id != envelope.request_context.request_id
            or envelope.requested_resources.selection_mode != "auto"
        ):
            return None
        goal = goals[0]
        binding = goal.analysis_binding
        answer = goal.analysis_answer
        if (
            not binding
            or binding.comparison_period
            or answer
            and answer.operation not in {"total", "threshold"}
        ):
            return None
        binding.verify_goal(goal)
        anchor = cls(
            metric_id=binding.metric_id,
            primary_period=binding.primary_period,
            threshold_only=True if answer and answer.operation == "threshold" else None,
            presentation=answer.presentation if answer else "standard",
            request_id=envelope.request_context.request_id,
            issued_at=envelope.request_context.received_at,
            scope_hash="",
        )
        return anchor.model_copy(update={"scope_hash": anchor.digest(envelope)})

    def current(self, envelope, ttl_seconds):
        return (
            self.metric_id in LF_METRIC_IDS
            and self.issued_at.tzinfo is not None
            and self.request_id != envelope.request_context.request_id
            and timedelta(0)
            <= envelope.request_context.received_at - self.issued_at
            < timedelta(seconds=ttl_seconds)
            and self.scope_hash == self.digest(envelope)
        )

    def has_threshold_operand(self, text: str) -> bool:
        if not self.threshold_only:
            return False
        literals = list(_LIMIT.finditer(text))
        return len(literals) == 1 and literals[0]["unit"] in _LIMIT_UNITS.get(self.metric_id, ())


class AnalysisAnswerV1(ContractModel):
    """Restricts analysis and display, never the data source or requested rows."""

    operation: Literal["total", "monthly_mean", "threshold"]
    presentation: Literal["standard", "monthly_only", "brief"]
    operator: Literal["ge", "gt", "le", "lt"] | None = None
    threshold: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _shape(self):
        if self.operation == "threshold":
            if (self.operator is None) != (self.threshold is None) or self.threshold == "":
                raise ValueError("LF_THRESHOLD_REQUIRED")
        elif self.operator is not None or self.threshold is not None:
            raise ValueError("LF_THRESHOLD_UNEXPECTED")
        if self.presentation == "monthly_only" and self.operation != "total":
            raise ValueError("LF_ANSWER_CONFLICT")
        return self

    @property
    def needs_threshold(self) -> bool:
        return self.operation == "threshold" and self.threshold is None

    @property
    def threshold_ref(self) -> str:
        return resolved_slot_ref("threshold", self.model_dump_json())

    def verify_threshold_edit(self, query: str, metric_id: str) -> str:
        """Only a complete new predicate can reuse the previous measure and period."""
        if self.operation != "threshold" or self.needs_threshold:
            raise ValueError("LF_THRESHOLD_REQUIRED")
        self.limit(query, metric_id, require_operator=True)
        rest = query.replace(self.threshold, " ")
        if not unchanged_monthly_measure(rest, metric_id) or re.search(r"\d", rest):
            raise ValueError("LF_THRESHOLD_SCOPE_CONFLICT")
        return rest

    def _check_operator(self, query: str, *, required: bool) -> None:
        # The model interprets the predicate. Explicit inequalities and equality
        # boundaries in the user's text must agree with the proposed operator.
        signs = {match.lastgroup for match in _BOUNDARY.finditer(query)}
        inclusive = _INCLUSIVE.search(query)
        exclusive = _EXCLUSIVE.search(query)
        if (
            required
            and not signs
            and not (inclusive or exclusive)
            or signs
            and signs != {self.operator}
            or inclusive
            and self.operator not in {"ge", "le"}
            or exclusive
            and self.operator not in {"gt", "lt"}
        ):
            raise ValueError("LF_THRESHOLD_OPERATOR_CONFLICT")

    def _literal(self, query: str) -> re.Match[str] | None:
        matches = list(_LIMIT.finditer(query))
        return matches[0] if len(matches) == 1 and matches[0][0] == self.threshold else None

    def repeats_limit(self, candidate: str, source: str, start: int, end: int) -> bool:
        """The comparison span can omit the unit but must cover the original number."""
        literal = self._literal(source)
        return (
            literal is not None
            and start <= literal.start("value")
            and end >= literal.end("value")
            and self._literal(candidate) is not None
        )

    def limit(
        self,
        query: str,
        metric_id: str,
        *,
        reply_ref: str | None = None,
        require_operator: bool = False,
    ) -> Decimal:
        """Read the single original literal. A model-supplied numeric value is never used."""
        if reply_ref is not None:
            if not self.threshold or reply_ref != self.threshold_ref:
                raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
            query = self.threshold
        literal = self._literal(query)
        if literal is None:
            raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
        unit = literal["unit"]
        if unit not in _LIMIT_UNITS.get(metric_id, ()):
            raise ValueError("LF_THRESHOLD_UNIT_MISMATCH")
        if literal["currency"] and unit != "元":
            raise ValueError("LF_THRESHOLD_UNIT_MISMATCH")
        self._check_operator(query, required=require_operator)
        value = literal["value"].replace(",", "")
        if not value[0].isdigit():
            return _chinese_integer(value + literal["scale"])
        return Decimal(value) * {"万": 10000, "千": 1000, "亿": 100000000}.get(literal["scale"], 1)


def _chinese_integer(value: str) -> Decimal:
    """Read descending base-10000 groups without guessing omitted places."""
    if value == "零":
        return Decimal(0)
    groups = re.fullmatch(r"(?:([^亿万]+)亿)?(?:([^亿万]+)万)?([^亿万]+)?", value)
    if not groups:
        raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
    total, last_scale = 0, None
    for group, scale in zip(groups.groups(), (100000000, 10000, 1), strict=True):
        if not group:
            continue
        amount = _chinese_group(group.removeprefix("零")) * scale
        # Across a group boundary, a skipped decimal place also requires an explicit zero.
        if not amount or group.startswith("零") != (
            last_scale is not None and amount * 10 < last_scale
        ):
            raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
        total += amount
        last_scale = scale
    return Decimal(total)


def _chinese_group(value: str) -> int:
    value = value.replace("两", "二")
    if value.startswith("十"):
        value = "一" + value
    digits = "零一二三四五六七八九"
    total, last = 0, None
    while value:
        token = re.match(r"(零?)([一二三四五六七八九])([千百十]?)", value)
        if not token:
            raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
        place = {"千": 1000, "百": 100, "十": 10, "": 1}[token[3]]
        if (
            last is not None
            and place >= last
            or bool(token[1]) != (last is not None and place * 10 < last)
        ):
            raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
        last = place
        total += digits.index(token[2]) * place
        value = value[token.end() :]
    return total


_BOUNDARY = re.compile(
    r"(?P<ge>>=|≥|大于等于|不少于|不低于|不小于|至少)|(?P<le><=|≤|小于等于|不超过|不高于|不大于|至多)"
    r"|(?P<gt>>|大于|超过|高于)|(?P<lt><|小于|低于|少于)"
)
_INCLUSIVE = re.compile(r"(?<!不)含(?:等号|本数)|也算")
_EXCLUSIVE = re.compile(r"不含(?:等号|本数)|严格(?:大于|小于|超过|低于)")

_LIMIT_UNITS = {
    "sales_order_count": ("笔", "单"),
    "sales_amount_total": ("元",),
    "sales_actual_payable_total": ("元",),
    "delivery_quantity_total": ("吨",),
    "shipment_count": ("单", "笔"),
}
_LIMIT = re.compile(
    r"(?<![\d,.+\-负零一二两三四五六七八九十百千万亿点])(?P<currency>人民币\s*)?"
    r"(?P<value>(?:\d{1,3}(?:,\d{3}){1,5}|\d{1,18})(?:\.\d{1,6})?|[零一二两三四五六七八九十百千万亿]{1,26})"
    r"\s*(?P<scale>[千亿万]?)\s*(?P<unit>元|笔|单|吨)(?![/／])"
)


def unchanged_monthly_measure(text: str, metric_id: str) -> bool:
    """A calendar-only edit cannot add a limit, another metric or an ambiguous pair."""
    if _LIMIT.search(text):
        return False
    status = analytical_metric_status(text)
    if status is not None:
        return status == "unconfirmed"
    selected = select_lf_metric_intent(text)
    return bool(selected and selected.metric_id == metric_id)


class AnalysisBindingV1(ContractModel):
    metric_id: str
    primary_period: AnalysisPeriodV1
    comparison_period: AnalysisPeriodV1 | None = None
    comparison_direction: Literal["primary_minus_comparison"] | None = None
    granularity: Literal["month"]
    origin: Literal["explicit", "confirmed_proposal"]
    binding_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _approved(self):
        if self.metric_id not in LF_METRIC_IDS:
            raise ValueError("LF_ANALYTICS_METRIC_NOT_APPROVED")
        if self.origin == "confirmed_proposal":
            from app.domain.analytics.time_model import recent_complete_months

            if (
                self.metric_id != SALES_AMOUNT
                or self.comparison_period
                or self.primary_period.start
                != recent_complete_months(self.primary_period.end_exclusive, REVIEW_MONTHS).start
            ):
                raise ValueError("LF_ANALYTICS_PROPOSAL_INVALID")
        if self.primary_period == self.comparison_period:
            raise ValueError("LF_ANALYTICS_PERIOD_INVALID")
        if (self.comparison_period is None) != (self.comparison_direction is None):
            raise ValueError("LF_ANALYTICS_BINDING_INVALID")
        return self

    @staticmethod
    def digest(goal_id, requirement_id, values):
        return canonical_sha256(
            {
                "schema_version": ANALYSIS_VERSION,
                "goal_id": goal_id,
                "requirement_id": requirement_id,
                **values,
            }
        )

    @classmethod
    def from_resolved(cls, local, *, goal_id: str, requirement_id: str):
        if local.analysis_version is None or local.missing_requirements:
            return None
        if local.time_scope is None or local.conflicts:
            raise ValueError("LF_ANALYTICS_BINDING_MISSING")
        primary = AnalysisPeriodV1.from_range(local.time_scope)
        comparison = (
            AnalysisPeriodV1.from_range(local.comparison_period)
            if local.comparison_period
            else None
        )
        values = dict(
            metric_id=local.metric_id,
            primary_period=primary.model_dump(mode="json"),
            comparison_period=comparison.model_dump(mode="json") if comparison else None,
            comparison_direction=local.comparison_direction,
            granularity="month",
            origin="confirmed_proposal" if local.confirmed_proposal_hash else "explicit",
        )
        digest = cls.digest(goal_id, requirement_id, values)
        if local.confirmed_proposal_hash and local.confirmed_proposal_hash != digest:
            raise ValueError("LF_ANALYTICS_PROPOSAL_MISMATCH")
        return cls(**values, binding_hash=digest)

    def verify_goal(self, goal):
        values = self.model_dump(mode="json", exclude={"binding_hash"})
        if self.digest(goal.goal_id, goal.requirement_id, values) != self.binding_hash:
            raise ValueError("LF_ANALYTICS_BINDING_HASH_MISMATCH")
        for kind, ref in (
            ("metric", resolved_slot_ref("metric", self.metric_id)),
            ("time", self.primary_period.time_ref),
        ):
            refs = [r for r in goal.constraint_refs if r.kind == kind]
            if (
                len(refs) != 1
                or refs[0].origin_requirement_id != goal.requirement_id
                or refs[0].resolved_ref != ref
                or ref not in goal.resolved_slot_refs
            ):
                raise ValueError("LF_ANALYTICS_BINDING_REFERENCE_MISMATCH")
