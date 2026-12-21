"""Single-goal metric alternatives held by the existing encrypted pending context."""

import re
from typing import Literal

from pydantic import Field, model_validator

from app.domain.analytics.time_model import contains_calendar_condition
from app.domain.query_routing.analysis_binding import AnalysisPeriodV1, unchanged_monthly_measure
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.lf_metric_intent import (
    OPTION_POSITION,
    changes_metric_choice_scope,
    named_metrics,
)
from app.domain.query_routing.query_envelope import ContractModel


# Veto only explicit contradictions. Never infer a choice from these words.
_CONFLICT = re.compile(
    r"不|别|勿|排除|除外|都要|全部|同时|分别|以及|或者|筛选|仅限|只算|分组|超过|[<>≤≥=]"
)


class MetricSelectionV1(ContractModel):
    """Source quotes only. An ordinal is local to the displayed question."""

    position: str | None = None
    name: str | None = None


class MetricChoiceV1(ContractModel):
    schema_version: Literal["metric-choice.v1"] = "metric-choice.v1"
    goal_id: str
    period: AnalysisPeriodV1
    options: tuple[tuple[str, str], ...] = Field(min_length=2, max_length=16)

    @model_validator(mode="after")
    def _approved(self):
        if (
            len(set(self.ids)) != len(self.options)
            or any(named_metrics(label) != ((label, key),) for label, key in self.options)
            or (self.period.end_exclusive - self.period.start).days > 31
        ):
            raise ValueError("LF_METRIC_CHOICE_INVALID")
        return self

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(key for _, key in self.options)

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(label for label, _ in self.options)

    @property
    def question(self) -> str:
        month = self.period.start
        menu = "，".join(f"{n}. {label}" for n, label in enumerate(self.labels, 1))
        return f"{month.year}年{month.month}月要查哪一项？{menu}。请回复序号或指标名称。"

    def resolve(self, query: str, selection: MetricSelectionV1 | None) -> str | None:
        """Cross-check all references against the original order, including omitted conflicts."""
        if (
            not selection
            or contains_calendar_condition(query)
            or _CONFLICT.search(query)
            or changes_metric_choice_scope(query)
        ):
            return None
        position, name = selection.position, selection.name
        if any(
            not quote.strip() or query.count(quote) != 1
            for quote in (position, name)
            if quote is not None
        ):
            return None
        matches = list(OPTION_POSITION.finditer(query))
        chosen = None
        if position:
            if len(matches) == 1:
                match = matches[0]
                number = match[1] or match[2]
                if number not in position or position.strip() not in {
                    number,
                    match[0],
                    match[0] + "项",
                    match[0] + "个",
                    match[0] + "号",
                }:
                    return None
                remainder = query[: match.start()] + query[match.end() :]
            elif not matches and query.strip(" 。！!？?") == position:
                number, remainder = position, ""
            else:
                return None
            digits = "一二三四五六七八九"
            if len(number) == 1 and number in digits:
                index = digits.index(number) + 1
            elif number.isdecimal() and len(number) <= 2:
                index = int(number)
            else:
                return None
            if not 1 <= index <= len(self.options) or re.search(r"\d", remainder):
                return None
            chosen = self.ids[index - 1]
        elif matches or re.search(r"\d", query):
            return None
        mentions = named_metrics(query)
        if name:
            exact = named_metrics(name)
            if exact:
                if len(exact) != 1 or exact[0][0] != name:
                    return None
                key = exact[0][1]
            else:
                # A short label can corroborate a verified ordinal, never choose alone.
                keys = [key for label, key in self.options if name in label]
                if not chosen or len(name) < 2 or len(keys) != 1:
                    return None
                key = keys[0]
            if key not in self.ids or chosen and key != chosen:
                return None
            chosen = key
        if mentions and (not name or any(key != chosen for _, key in mentions)):
            return None
        if not chosen or not unchanged_monthly_measure(query, chosen):
            return None
        # An omitted reference to a different option must not turn a contradiction into consent.
        # Use distinguishing fragments of this menu only, never an alias catalogue for routing.
        selected = self.labels[self.ids.index(chosen)]
        if position and not name:
            for label in self.labels:
                if any(
                    label[i : i + 2] not in selected and label[i : i + 2] in query
                    for i in range(len(label) - 1)
                ):
                    return None
        return chosen


def metric_choice_ref(state) -> str | None:
    if not state.metric_choice_hash:
        return None
    return canonical_sha256(
        {
            "version": "metric-choice-display.v1",
            "pending": state.state_hash,
            "options": state.metric_choice_hash,
        }
    )
