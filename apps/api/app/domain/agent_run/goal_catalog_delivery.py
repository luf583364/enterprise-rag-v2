"""Citation-free presentation of Evidence-backed catalog metadata."""

from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import stage_result


import re
from datetime import datetime
from html import escape
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_catalog_analysis import (
    GoalCatalogAnalysisBatchV1,
    GoalCatalogAnalysisEntryV1,
    GoalCatalogAnalysisBatchV2,
    GoalCatalogAnalysisEntryV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import AuthorizedScopeGrantRefV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


def _safe_markdown(value: str) -> str:
    clean = escape(" ".join(value.split()), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", clean)


def render_goal_catalog_entry(
    entry: GoalCatalogAnalysisEntryV1 | GoalCatalogAnalysisEntryV2,
    *,
    withheld: bool = False,
) -> str:
    lines = [f"### {entry.ordinal}. {_safe_markdown(entry.standalone_query)}"]
    if withheld:
        lines.append("- 目录主题证据不足，本次不交付目录条目。")
    elif entry.outcome == "empty":
        lines.append("- 当前授权发布目录中无文档。")
    elif entry.outcome in {"failed", "blocked"}:
        lines.append("- 目录执行未完成，本目标没有可交付的目录条目。")
    else:
        for document in entry.documents:
            lines.append(
                f"- {_safe_markdown(document.display_name)} "
                f"（发布 {_safe_markdown(document.release_id)}，"
                f"修订 {_safe_markdown(document.revision_id)}）"
            )
    return "\n".join(lines)


def _render_catalog(analysis: GoalCatalogAnalysisBatchV1 | GoalCatalogAnalysisBatchV2) -> str:
    withheld = any(item.outcome == "refused" for item in analysis.entries)
    return "\n\n".join(
        render_goal_catalog_entry(entry, withheld=withheld) for entry in analysis.entries
    )


def _catalog_outcome(analysis: GoalCatalogAnalysisBatchV1 | GoalCatalogAnalysisBatchV2) -> str:
    outcomes = {item.outcome for item in analysis.entries}
    if "refused" in outcomes:
        return "refused"
    if outcomes & {"failed", "blocked"}:
        return "partial" if outcomes & {"ready", "empty"} else "failed"
    return "ready"


class GoalCatalogDeliveryProjectionV1(ContractModel):
    schema_version: Literal["goal-catalog-delivery-projection.v1"] = (
        "goal-catalog-delivery-projection.v1"
    )
    request_id: ContractId
    actor_id: ContractId
    grant_ref: AuthorizedScopeGrantRefV3
    analysis: GoalCatalogAnalysisBatchV1
    outcome: Literal["ready", "refused"]
    text: str = Field(min_length=1, max_length=200_000)
    projected_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogDeliveryProjectionV1":
        payload = {"schema_version": "goal-catalog-delivery-projection.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        deadline = min(
            filter(
                None,
                (
                    self.grant_ref.expires_at,
                    self.grant_ref.authorization_revalidate_at,
                ),
            )
        )
        expected = _catalog_outcome(self.analysis)
        if (
            (self.request_id, self.actor_id, self.grant_ref.grant_hash)
            != (self.analysis.request_id, self.analysis.actor_id, self.analysis.grant_hash)
            or not self.analysis.analyzed_at <= self.projected_at < deadline
            or self.outcome != expected
            or self.text != _render_catalog(self.analysis)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("catalog Delivery is not closed")
        return self


class GoalCatalogDeliveryProjectionV2(GoalCatalogDeliveryProjectionV1):
    schema_version: Literal["goal-catalog-delivery-projection.v2"] = (
        "goal-catalog-delivery-projection.v2"
    )
    analysis: GoalCatalogAnalysisBatchV2
    outcome: Literal["ready", "partial", "failed", "refused"]

    @classmethod
    def build(cls, **values: object) -> "GoalCatalogDeliveryProjectionV2":
        payload = {"schema_version": "goal-catalog-delivery-projection.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))


@observe_result("delivery.goal_catalog", lambda result: stage_result("delivery", result.outcome))
def project_goal_catalog(
    analysis: GoalCatalogAnalysisBatchV1 | GoalCatalogAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    projected_at: datetime,
) -> GoalCatalogDeliveryProjectionV1 | GoalCatalogDeliveryProjectionV2:
    if type(analysis) not in {GoalCatalogAnalysisBatchV1, GoalCatalogAnalysisBatchV2}:
        raise ValueError("GOAL_CATALOG_DELIVERY_ANALYSIS_VERSION_UNSUPPORTED")
    analysis = type(analysis).model_validate(analysis.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        analysis.request_id != grant.request_id
        or analysis.actor_id != grant.actor_id
        or analysis.grant_hash != grant.grant_hash
        or projected_at.tzinfo is None
        or projected_at.utcoffset() is None
    ):
        raise ValueError("GOAL_CATALOG_DELIVERY_LINEAGE_MISMATCH")
    projection_type = (
        GoalCatalogDeliveryProjectionV2
        if type(analysis) is GoalCatalogAnalysisBatchV2
        else GoalCatalogDeliveryProjectionV1
    )
    return projection_type.build(
        request_id=grant.request_id,
        actor_id=grant.actor_id,
        grant_ref=grant.to_route_ref_v3(),
        analysis=analysis,
        outcome=_catalog_outcome(analysis),
        text=_render_catalog(analysis),
        projected_at=projected_at,
    )
