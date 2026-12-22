"""Evidence-bound explanatory prose, separate from exact analytic facts."""

import re
from decimal import Decimal, ROUND_HALF_UP
from app.domain.analytics.monthly_summary import PREFIX
from typing import Literal

from pydantic import Field, StrictBool, model_validator, model_serializer

from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.agent_run.claims import ClaimScopeV2, VerifiedClaimV2
from app.domain.tokens.estimator import estimate_tokens

_TOKEN = re.compile(r"\{\{(n\d+)\}\}")
_NUMBER = re.compile(r"[+-]?\d[\d,.]*(?:%|年|月)?")
DEGRADED_MESSAGES = {
    "EXPLANATION_TIMEOUT": "解读生成超时，以下保留已核验的数据摘要。",
    "EXPLANATION_UNAVAILABLE": "解读服务暂不可用，以下保留已核验的数据摘要。",
    "EXPLANATION_UNVERIFIED": "补充解读未通过证据核验，以下保留已核验的数据摘要。",
    "EXPLANATION_EGRESS_DENIED": "当前数据不允许发送给所选模型，以下仅展示本地计算并核验的数据摘要。",
}


def explanation_facts(snapshot: VerifiedAnalysisSnapshotV3) -> dict[str, str]:
    summary = monthly_delivery_narrative(snapshot)
    if summary is None:
        return {}
    texts = [*summary.split("\n\n"), *(claim.text for claim in snapshot.verified_claims)]
    return {f"f{index}": text for index, text in enumerate(dict.fromkeys(texts))}


def number_tokens(facts: dict[str, str]) -> dict[str, str]:
    values = dict.fromkeys(
        match.group() for text in facts.values() for match in _NUMBER.finditer(text)
    )
    return {f"n{index}": value for index, value in enumerate(values)}


class ExplanationParagraphV1(ContractModel):
    kind: Literal["fact", "interpretation", "recommendation", "limitation"]
    text: str = Field(min_length=1, max_length=1000)
    fact_ids: tuple[str, ...] = Field(min_length=1, max_length=32)


class ExplanationCandidateV1(ContractModel):
    paragraphs: tuple[ExplanationParagraphV1, ...] = Field(min_length=1, max_length=5)

    def render(self, facts: dict[str, str]) -> str:
        tokens = number_tokens(facts)
        rendered = []
        for paragraph in self.paragraphs:
            if (
                len(set(paragraph.fact_ids)) != len(paragraph.fact_ids)
                or not set(paragraph.fact_ids) <= facts.keys()
            ):
                raise ValueError("explanation references unknown or duplicate facts")
            keys = _TOKEN.findall(paragraph.text)
            remaining = _TOKEN.sub("", paragraph.text)
            # Numbers must be immutable evidence tokens, never model arithmetic.
            if re.search(r"\d|[{}<>]|https?://|!\[", remaining):
                raise ValueError("explanation contains unbound numbers or markup")
            supporting = {
                match.group()
                for fact_id in paragraph.fact_ids
                for match in _NUMBER.finditer(facts[fact_id])
            }
            if any(key not in tokens or tokens[key] not in supporting for key in keys):
                raise ValueError("numeric token is outside paragraph evidence")
            text = _TOKEN.sub(lambda match: tokens[match[1]], paragraph.text)
            if paragraph.kind == "recommendation":
                text = "建议：" + text
            rendered.append(text)
        return "\n\n".join(rendered)


class ExplanationVerdictV1(ContractModel):
    candidate_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    supported: tuple[StrictBool, ...] = Field(min_length=1, max_length=5)
    reason_codes: tuple[
        Literal[
            "SUPPORTED",
            "WRONG_NUMBER",
            "WRONG_PERIOD",
            "WRONG_UNIT",
            "UNSUPPORTED_FACT",
            "UNGROUNDED_CAUSE",
            "IRRELEVANT_QUESTION",
            "MISCLASSIFIED",
            "OTHER",
        ],
        ...,
    ] = Field(default=(), max_length=5)

    @model_serializer(mode="wrap")
    def _preserve_old_verdict(self, handler):
        payload = handler(self)
        if not self.reason_codes:
            payload.pop("reason_codes", None)
        return payload

    @model_validator(mode="after")
    def _reason_matches_verdict(self):
        if self.reason_codes and (
            len(self.reason_codes) != len(self.supported)
            or any(
                value != (reason == "SUPPORTED")
                for value, reason in zip(self.supported, self.reason_codes)
            )
        ):
            raise ValueError("semantic reason count or support mismatch")
        return self


class AnalyticsExplanationV1(ContractModel):
    schema_version: Literal["analytics-explanation.v1"] = "analytics-explanation.v1"
    snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["verified", "partially_verified", "degraded"]
    candidate: ExplanationCandidateV1 | None = None
    verification: ExplanationVerdictV1 | None = None
    reason_code: Literal[
        "EXPLANATION_VERIFIED",
        "EXPLANATION_TIMEOUT",
        "EXPLANATION_UNAVAILABLE",
        "EXPLANATION_UNVERIFIED",
        "EXPLANATION_EGRESS_DENIED",
        "EXPLANATION_PARTIAL",
    ]

    @model_validator(mode="after")
    def _closed_verdict(self):
        if self.outcome in {"verified", "partially_verified"}:
            if (
                self.candidate is None
                or self.verification is None
                or self.verification.candidate_hash != canonical_sha256(self.candidate)
                or len(self.verification.supported) != len(self.candidate.paragraphs)
                or not any(self.verification.supported)
                or (self.outcome == "verified") != all(self.verification.supported)
                or self.reason_code
                != ("EXPLANATION_VERIFIED" if self.outcome == "verified" else "EXPLANATION_PARTIAL")
            ):
                raise ValueError("explanation requires a complete matching verification")
        elif (
            self.candidate is not None
            or self.verification is not None
            or self.reason_code not in DEGRADED_MESSAGES
        ):
            raise ValueError("degraded explanation cannot carry unverified prose")
        return self

    def render(self, snapshot: VerifiedAnalysisSnapshotV3) -> str:
        if self.snapshot_hash != snapshot.content_hash:
            raise ValueError("explanation snapshot mismatch")
        facts = explanation_facts(snapshot)
        if not facts:
            raise ValueError("explanation requires verified monthly calculations")
        if self.outcome in {"verified", "partially_verified"}:
            accepted = ExplanationCandidateV1(
                paragraphs=tuple(
                    paragraph
                    for paragraph, supported in zip(
                        self.candidate.paragraphs, self.verification.supported
                    )
                    if supported
                )
            )
            body = accepted.render(facts)
            if self.outcome == "partially_verified":
                body += "\n\n部分补充解读未通过证据核验，已移除；原始数据保留在本次结果中。"
            return body
        return DEGRADED_MESSAGES[self.reason_code] + "\n\n" + monthly_delivery_narrative(snapshot)


def output_narrative(output) -> str | None:
    snapshot = output.verified_snapshot
    if snapshot is None:
        return None
    if output.explanation is not None:
        return output.explanation.render(snapshot)
    return monthly_delivery_narrative(snapshot)


def analysis_finding_claims(snapshot, explanation=None) -> tuple[VerifiedClaimV2, ...]:
    """Reuse the existing verified explanation, with stable factual premises."""
    result = list(calculation_finding_claims(snapshot))
    if explanation is None or explanation.outcome == "degraded":
        return tuple(result)
    explanation.render(snapshot)
    facts = explanation_facts(snapshot)
    claims = snapshot.verified_claims
    budget = snapshot.analysis_input.budget
    tokens = sum(estimate_tokens(item.text) for item in (*claims, *result))
    for index, (paragraph, supported) in enumerate(
        zip(
            explanation.candidate.paragraphs,
            explanation.verification.supported,
            strict=True,
        )
    ):
        if not supported or paragraph.kind == "limitation":
            continue
        referenced_texts = {facts[key] for key in paragraph.fact_ids}
        premises = tuple(item for item in claims if item.text in referenced_texts)
        # Monthly summary premises span the verified monthly observations, not a new source.
        if any(text not in {item.text for item in claims} for text in referenced_texts):
            premises = claims
        if not premises:
            continue
        evidence_ids = {ref.evidence_id for item in premises for ref in item.evidence_refs}
        refs = tuple(item for item in snapshot.evidence_refs if item.evidence_id in evidence_ids)
        text = ExplanationCandidateV1(paragraphs=(paragraph,)).render(facts)
        if (
            len(claims) + len(result) >= budget.max_claims
            or tokens + estimate_tokens(text) > budget.max_output_tokens
        ):
            break
        tokens += estimate_tokens(text)
        result.append(
            VerifiedClaimV2(
                claim_id="analysis-explanation:"
                + canonical_sha256(
                    {
                        "snapshot": snapshot.content_hash,
                        "candidate": explanation.verification.candidate_hash,
                        "paragraph": index,
                        "text": text,
                    }
                )[:24],
                statement_kind="recommendation"
                if paragraph.kind == "recommendation"
                else "inference",
                text=text,
                scope=ClaimScopeV2(
                    subject_refs=snapshot.analysis_input.directive.subject_refs,
                    period_start=min(
                        item.scope.period_start
                        for item in premises
                        if item.scope.period_start is not None
                    ),
                    period_end=max(
                        item.scope.period_end
                        for item in premises
                        if item.scope.period_end is not None
                    ),
                    data_as_of=snapshot.data_as_of,
                ),
                evidence_refs=refs,
                premise_claim_ids=tuple(item.claim_id for item in premises),
                verification_reason_code="ANALYSIS_GOVERNED_EXPLANATION_VERIFIED",
            )
        )
    return tuple(result)


def output_narrative_sections(
    output,
    *,
    concise: bool = False,
    comparison_lead: bool = False,
) -> tuple[tuple[str, str], ...]:
    """Select typed, already verified paragraphs; never classify prose in the UI."""
    snapshot = output.verified_snapshot
    if snapshot is None:
        return ()
    comparison_lead = (
        comparison_lead and snapshot.analysis_input.directive.period_comparison == "calendar_halves"
    )
    baseline = monthly_delivery_sections(snapshot, concise=concise, comparison_lead=comparison_lead)
    if not baseline or concise:
        return baseline
    explanation = output.explanation
    grouped: dict[str, list[str]] = {}
    if explanation is not None and explanation.outcome in {"verified", "partially_verified"}:
        # Revalidate the original snapshot binding and complete verdict before selecting paragraphs.
        explanation.render(snapshot)
        grouped[baseline[0][0]] = [baseline[0][1]]
        facts = explanation_facts(snapshot)
        labels = {
            "fact": "核心发现",
            "interpretation": "趋势解读",
            "recommendation": "建议行动",
            "limitation": "业务提醒",
        }
        for paragraph, supported in zip(
            explanation.candidate.paragraphs, explanation.verification.supported, strict=True
        ):
            if supported:
                text = ExplanationCandidateV1(paragraphs=(paragraph,)).render(facts)
                grouped.setdefault(labels[paragraph.kind], []).append(text)
        if explanation.outcome == "partially_verified":
            grouped.setdefault("业务提醒", []).append(
                "部分补充解读未通过证据核验，已移除；原始数据保留在本次结果中。"
            )
    else:
        for label, text in baseline:
            grouped.setdefault(label, []).append(text)
        if explanation is not None:
            explanation.render(snapshot)
            grouped.setdefault("业务提醒", []).append(DEGRADED_MESSAGES[explanation.reason_code])
    # The comparison already includes the causality caveat. Preserve any actual
    # limitations and verification warnings above, even on a short data series.
    if not comparison_lead:
        grouped.setdefault("业务提醒", []).append("仅凭这组月度汇总，还不能判断变化的业务原因。")
    # Keep the explanation fact/token catalogue unchanged for sealed historical replies.
    if output.findings and not comparison_lead:
        grouped["月度走势说明"] = [text for label, text in baseline if label == "核心发现"]
    calculations = {item.formula_id: item for item in snapshot.calculations}
    supplementary = []
    for key, description in (
        ("peak_vs_mean", "最高月份相对本期月均值的偏离率"),
        ("low_vs_mean", "最低月份相对本期月均值的偏离率"),
        ("peak_share", "最高月份占本期合计的比例"),
        ("latest_change", "末月相对上月的变化率"),
    ):
        item = calculations.get(PREFIX + key)
        if item is not None:
            supplementary.append(f"{description}为 {_display_calculation(item)}。")
    if supplementary and snapshot.analysis_input.directive.period_comparison != "calendar_halves":
        supplementary.append(
            "变化率与偏离率均按各自基准计算，不代表同比；基数为负时不作增长或下降解读。"
        )
        grouped["补充指标说明"] = supplementary
    quarters = [
        item for item in snapshot.calculations if item.formula_id.startswith(PREFIX + "quarter.")
    ]
    if quarters and snapshot.analysis_input.directive.period_comparison != "calendar_halves":
        texts = []
        previous = None
        for quarter in quarters:
            period = quarter.formula_id.rsplit(".", 1)[1]
            text = f"{period} 合计 {_display_calculation(quarter)}"
            rate = calculations.get(PREFIX + "quarter_change." + period)
            if previous is not None:
                previous_period = previous.formula_id.rsplit(".", 1)[1]
                if previous.result_decimal > 0 and rate is not None:
                    direction = (
                        "增加"
                        if rate.result_decimal > 0
                        else "减少"
                        if rate.result_decimal < 0
                        else "持平"
                    )
                    text += f"，较 {previous_period} {direction}"
                    if rate.result_decimal:
                        text += f" {_display_calculation(rate, absolute_percent=True)}"
                elif previous.result_decimal <= 0:
                    text += f"；{previous_period} 的基数为零或负数，不作增长率解读"
            texts.append(text + "。")
            previous = quarter
        texts.append("这里只比较所选范围内的完整季度，不代表同比，也不能据此判断业务原因。")
        grouped["季度对照说明"] = texts
    return tuple((label, "\n\n".join(texts)) for label, texts in grouped.items() if texts)


def _display_calculation(item, *, absolute_percent=False) -> str:
    value = item.result_decimal
    if item.unit == "CNY":
        if abs(value) >= Decimal("100000000"):
            return f"{(value / Decimal('100000000')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,} 亿元"
        return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,} 元"
    if item.unit == "percent":
        value = abs(value) if absolute_percent else value
        return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}%"
    rendered = format(value, ",f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered + (" 单" if item.unit == "count" else "（源金额，币种未确认）")


def calculation_finding_claims(snapshot: VerifiedAnalysisSnapshotV3) -> tuple[VerifiedClaimV2, ...]:
    """Canonical calculation claims; no model text or changes to the fact snapshot."""
    evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    refs = {item.evidence_id: item for item in snapshot.evidence_refs}
    result = []
    budget = snapshot.analysis_input.budget
    tokens = sum(estimate_tokens(item.text) for item in snapshot.verified_claims)
    halves = snapshot.analysis_input.directive.period_comparison == "calendar_halves"
    for calculation in snapshot.calculations:
        key = calculation.formula_id
        if halves:
            label = {
                "calendar_half.baseline": "上半年合计（基准）",
                "calendar_half.current": "下半年合计",
                "calendar_half.difference": "下半年较上半年差额",
                "calendar_half.rate": "下半年较上半年变化率",
            }.get(key)
        else:
            label = {
                PREFIX + "peak": "最高月份",
                PREFIX + "low": "最低月份",
                PREFIX + "half_change": "所选期间前后阶段变化率",
            }.get(key)
            if key.startswith(PREFIX + "largest_decline."):
                label = key.rsplit(".", 1)[1] + "较上月变化率（本期可计算环比中的最大降幅）"
        if label is None:
            continue
        observations = tuple(
            evidence[item].candidate.content.observation for item in calculation.input_evidence_ids
        )
        if key in {PREFIX + "peak", PREFIX + "low"}:
            month = next(
                item.period_start
                for item in observations
                if item.value_decimal == calculation.result_decimal
            )
            label += f"（并列时列最早月份）：{month:%Y-%m}"
        text = f"{label}：{_display_calculation(calculation)}。"
        if key == PREFIX + "half_change" or halves:
            text += "这是所选期间内部比较，不代表同比。"
        if (
            len(snapshot.verified_claims) + len(result) >= budget.max_claims
            or tokens + estimate_tokens(text) > budget.max_output_tokens
        ):
            break
        tokens += estimate_tokens(text)
        result.append(
            VerifiedClaimV2(
                claim_id="analysis-finding:"
                + canonical_sha256(
                    {
                        "snapshot": snapshot.content_hash,
                        "calculation": calculation.calculation_id,
                        "text": text,
                    }
                )[:24],
                statement_kind="calculation",
                text=text,
                scope=ClaimScopeV2(
                    subject_refs=snapshot.analysis_input.directive.subject_refs,
                    period_start=min(item.period_start for item in observations),
                    period_end=max(item.period_end for item in observations),
                    data_as_of=snapshot.data_as_of,
                ),
                evidence_refs=tuple(refs[item] for item in calculation.input_evidence_ids),
                calculation_ref=calculation.calculation_id,
                verification_reason_code="ANALYSIS_CALCULATION_FINDING_VERIFIED",
            )
        )
    return tuple(result)


def monthly_delivery_sections(
    snapshot: VerifiedAnalysisSnapshotV3,
    *,
    concise: bool = False,
    comparison_lead: bool = False,
) -> tuple[tuple[str, str], ...]:
    calculations = {item.formula_id: item for item in snapshot.calculations}
    if PREFIX + "mean" not in calculations:
        return ()
    anchors = [item for item in snapshot.calculations if item.calculation_kind == "period_sum"]
    if len(anchors) != 1:
        return ()
    anchor = anchors[0]
    evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    observations = [
        evidence[key].candidate.content.observation for key in anchor.input_evidence_ids
    ]
    label = {
        "sales_amount_total": "销售额",
        "sales_actual_payable_total": "实际应付金额",
        "sales_order_count": "销售订单数",
    }.get(anchor.formula_id)
    if label is None:
        return ()

    def display(item) -> str:
        return _display_calculation(item, absolute_percent=True)

    def statistic(key):
        return calculations[PREFIX + key]

    def month_for(item):
        return next(
            f"{obs.period_start:%Y年%m月}"
            for obs in observations
            if obs.value_decimal == item.result_decimal
        )

    def change_text(item):
        return (
            ("增加 " if item.result_decimal > 0 else "减少 ") + display(item)
            if item.result_decimal
            else "持平"
        )

    start, end = observations[0].period_start, observations[-1].period_start
    period = f"{start:%Y年%m月}" if start == end else f"{start:%Y年%m月}至{end:%Y年%m月}"
    overview = f"{period}，当前已验证范围内的{label}合计为 {display(anchor)}"
    if len(observations) > 1 and not concise:
        overview += f"，月均 {display(statistic('mean'))}"
    paragraphs = [("一句话结论", overview + "。")]
    halves = snapshot.analysis_input.directive.period_comparison == "calendar_halves"
    if concise and not (comparison_lead and halves):
        return tuple(paragraphs)
    if halves:
        baseline, current = (
            calculations["calendar_half." + key] for key in ("baseline", "current")
        )
        difference = calculations["calendar_half.difference"]
        rate = calculations.get("calendar_half.rate")
        direction = (
            "增加"
            if difference.result_decimal > 0
            else "减少"
            if difference.result_decimal < 0
            else "持平"
        )
        totals = f"上半年合计 {display(baseline)}；下半年合计 {display(current)}。"
        comparison = (
            f"下半年较上半年{direction}，差额为 {display(difference)}。"
            + (
                f"以上半年为基准，变化率为 {'-' if rate.result_decimal < 0 else ''}{display(rate)}。"
                if rate is not None
                else "基准合计为零或负数，不提供增长率。"
            )
            + "这是同年期间比较，不代表同比，也不能证明业务原因。"
        )
        if comparison_lead:
            # Only the chat presentation changes. The default text also feeds
            # the frozen explanation fact catalogue and must stay byte-identical.
            return ((f"{start.year}年{label} · 上下半年对比", f"{totals}\n\n{comparison}"),)
        paragraphs.extend((("核心发现", totals), ("核心发现", comparison)))
        return tuple(paragraphs)
    peak, low = statistic("peak"), statistic("low")
    if len(observations) > 1:
        if peak.result_decimal == low.result_decimal:
            paragraphs.append(("核心发现", "各月数值相同，当前月度序列没有出现高低波动。"))
        else:

            def extreme(item, direction):
                tied = sum(obs.value_decimal == item.result_decimal for obs in observations) > 1
                return (
                    f"{month_for(item)}{'并列' if tied else ''}{direction}，为 {display(item)}"
                    + ("（并列月份中列出最早月份）" if tied else "")
                )

            paragraphs.append(
                ("核心发现", extreme(peak, "最高") + "；" + extreme(low, "最低") + "。")
            )
        half = calculations.get(PREFIX + "half_change")
        # A signed negative baseline reverses the ratio's directional meaning.
        if (
            half is not None
            and len(observations) % 2 == 0
            and peak.result_decimal != low.result_decimal
            and all(obs.value_decimal >= 0 for obs in observations)
        ):
            count = len(observations) // 2
            paragraphs.append(
                (
                    "核心发现",
                    f"分阶段看，后 {count} 个月合计较前 {count} 个月{change_text(half)}。"
                    "这是所选期间内部的比较，不代表同比增长。",
                )
            )
        declines = [
            item
            for key, item in calculations.items()
            if key.startswith(PREFIX + "largest_decline.")
        ]
        if declines:
            decline = declines[0]
            month = decline.formula_id.rsplit(".", 1)[1]
            paragraphs.append(
                (
                    "核心发现",
                    f"值得进一步关注的是 {month}：较上月{change_text(decline)}，"
                    "是本期可计算环比中降幅最大的月份。仅凭这组月度汇总，还不能判断变化的业务原因。",
                )
            )
    return tuple(paragraphs)


def monthly_delivery_narrative(snapshot: VerifiedAnalysisSnapshotV3) -> str | None:
    sections = monthly_delivery_sections(snapshot)
    return "\n\n".join(text for _, text in sections) if sections else None
