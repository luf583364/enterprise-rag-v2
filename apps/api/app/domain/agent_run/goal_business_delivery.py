"""Deterministic Delivery of verified order records, with canonical DB citations."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_business_analysis import (
    GoalBusinessAnalysisBatchV1,
    GoalBusinessAnalysisEntryV1,
)
from app.domain.agent_run.goal_catalog_delivery import _safe_markdown
from app.domain.evidence.citation_mapper import CitationProjection
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRefV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


def render_goal_business_entry(
    entry: GoalBusinessAnalysisEntryV1, citation_numbers: dict[str, int] | None = None
) -> str:
    numbers = citation_numbers or {
        item.citation_id: index for index, item in enumerate(entry.citations, start=1)
    }
    lines = [f"### {entry.ordinal}. {_safe_markdown(entry.standalone_query)}"]
    if entry.outcome == "empty":
        lines.append("- 本次授权查询未返回订单记录。")
    else:
        lines += [
            "| "
            + " | ".join(_safe_markdown(column) for column in entry.payload.columns)
            + " | 来源 |",
            "| " + " | ".join("---" for _ in entry.payload.columns) + " | --- |",
        ]
        for row, citation in zip(entry.payload.records, entry.citations, strict=True):
            cells = [
                _safe_markdown(str(row.values[column]))
                if row.values[column] is not None
                else "未提供"
                for column in entry.payload.columns
            ]
            lines.append("| " + " | ".join(cells) + f" | 【{numbers[citation.citation_id]}】 |")
    if "DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN" in entry.limitation_codes:
        lines.append("- 数据源未提供更新时间，无法确认记录更新时间。")
    if "RESULT_TRUNCATED" in entry.limitation_codes:
        lines.append("- 查询结果受批准的行数上限限制。")
    return "\n".join(lines)


def _render_business(analysis: GoalBusinessAnalysisBatchV1) -> str:
    citations = tuple(citation for entry in analysis.entries for citation in entry.citations)
    numbers = {item.citation_id: index for index, item in enumerate(citations, start=1)}
    return "\n\n".join(render_goal_business_entry(entry, numbers) for entry in analysis.entries)


class GoalBusinessDeliveryProjectionV1(ContractModel):
    schema_version: Literal["goal-business-delivery-projection.v1"] = (
        "goal-business-delivery-projection.v1"
    )
    request_id: ContractId
    actor_id: ContractId
    grant_ref: AuthorizedScopeGrantRefV3
    analysis: GoalBusinessAnalysisBatchV1
    outcome: Literal["ready"] = "ready"
    text: str = Field(min_length=1, max_length=200_000)
    citations: tuple[CitationProjection, ...] = ()
    projected_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {
            "schema_version": cls.model_fields["schema_version"].default,
            "outcome": "ready",
            **values,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        deadline = min(
            filter(None, (self.grant_ref.expires_at, self.grant_ref.authorization_revalidate_at))
        )
        expected_citations = tuple(
            citation for entry in self.analysis.entries for citation in entry.citations
        )
        if (
            (self.request_id, self.actor_id, self.grant_ref.grant_hash)
            != (self.analysis.request_id, self.analysis.actor_id, self.analysis.grant_hash)
            or self.projected_at.tzinfo is None
            or self.projected_at.utcoffset() is None
            or not self.analysis.analyzed_at <= self.projected_at < deadline
            or self.citations != expected_citations
            or len({citation.citation_id for citation in self.citations}) != len(self.citations)
            or self.text != _render_business(self.analysis)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("business Delivery correspondence mismatch")
        return self


def project_goal_business(
    analysis: GoalBusinessAnalysisBatchV1, grant: AuthorizedScopeGrantV3, *, projected_at: datetime
):
    analysis = GoalBusinessAnalysisBatchV1.model_validate(analysis.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        analysis.request_id != grant.request_id
        or analysis.actor_id != grant.actor_id
        or analysis.grant_hash != grant.grant_hash
    ):
        raise ValueError("GOAL_BUSINESS_DELIVERY_LINEAGE_MISMATCH")
    return GoalBusinessDeliveryProjectionV1.build(
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        grant_ref=grant.to_route_ref_v3(),
        analysis=analysis,
        text=_render_business(analysis),
        citations=tuple(citation for entry in analysis.entries for citation in entry.citations),
        projected_at=projected_at,
    )
