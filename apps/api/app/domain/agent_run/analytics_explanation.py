"""Evidence-bound explanatory prose, separate from exact analytic facts."""

import re
from typing import Literal

from pydantic import Field, StrictBool, model_validator, model_serializer

from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.monthly_delivery_narrative import monthly_delivery_narrative
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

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
