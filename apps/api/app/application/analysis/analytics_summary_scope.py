"""Request-local, verified monthly projection for the governed model transport."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
import json

from app.domain.agent_run.analytics_explanation import (
    ExplanationCandidateV1,
    explanation_facts,
    number_tokens,
)
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.governed_analytics_query_spec import GovernedAnalyticsQuerySpecV2
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.db.catalog import LF_SALES_SOURCE_ID
from app.domain.network_policy.contracts import AnalyticsSummaryInputV1, SourceVersionRefV1
from app.domain.query_routing.hashing import canonical_sha256


@dataclass(frozen=True)
class AnalyticsSummaryScope:
    snapshot: VerifiedAnalysisSnapshotV3
    summary: AnalyticsSummaryInputV1


_scope: ContextVar[AnalyticsSummaryScope | None] = ContextVar("analytics_summary", default=None)


def current_analytics_summary() -> AnalyticsSummaryScope | None:
    return _scope.get()


@contextmanager
def analytics_summary_scope(snapshot: VerifiedAnalysisSnapshotV3, prompt: str):
    snapshot = VerifiedAnalysisSnapshotV3.model_validate(snapshot.model_dump())
    source = snapshot.analysis_input
    metrics = tuple(ref.metric_id for ref in source.directive.metric_refs)
    if (
        len(metrics) != 1
        or metrics[0] not in SALES_METRICS
        or tuple(ref.dimension_id for ref in source.directive.dimension_refs) != ("sales_month",)
        or any(
            not isinstance(spec, GovernedAnalyticsQuerySpecV2)
            or spec.source_id != LF_SALES_SOURCE_ID
            for spec in source.evidence.query_specs
        )
    ):
        raise ValueError("summary egress requires one governed monthly sales metric")
    facts = explanation_facts(snapshot)
    projection = {
        "question": source.directive.resolved_query,
        "facts": facts,
        "number_tokens": number_tokens(facts),
        "limitations": list(snapshot.limitations),
    }
    payload = json.loads(prompt.split("\n", 1)[1])
    if not facts or any(payload.get(key) != value for key, value in projection.items()):
        raise ValueError("summary prompt differs from its verified projection")
    extras = set(payload) - projection.keys()
    if extras:
        if extras != {"candidate", "candidate_hash", "rendered_text"}:
            raise ValueError("summary prompt contains undeclared data")
        candidate = ExplanationCandidateV1.model_validate(payload["candidate"])
        if payload["rendered_text"] != candidate.render(facts):
            raise ValueError("summary verification text differs from its candidate")
        if payload["candidate_hash"] != canonical_sha256(candidate):
            raise ValueError("summary verification candidate hash mismatch")
    summary = AnalyticsSummaryInputV1(
        source=SourceVersionRefV1(
            kind="analytics_summary",
            source_id="monthly:" + snapshot.content_hash[:32],
            version=snapshot.content_hash,
            content_hash=canonical_sha256(projection),
        ),
        snapshot_hash=snapshot.content_hash,
        scope_grant_hash=snapshot.scope_grant_ref.grant_hash,
        runtime_lineage_hash=snapshot.runtime_lineage_ref.lineage_hash,
        query_envelope_hash=snapshot.request_ref.query_envelope_hash,
        prompt_hash=sha256(prompt.encode()).hexdigest(),
        metric_ids=metrics,
        source_ids=(LF_SALES_SOURCE_ID,),
        authorized_until=snapshot.scope_grant_ref.expires_at,
    )
    token = _scope.set(AnalyticsSummaryScope(snapshot, summary))
    try:
        yield
    finally:
        _scope.reset(token)
