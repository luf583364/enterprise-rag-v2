"""P3-2: retrieval analysis aggregation (plan doc §P3-2).

Two honest data sources, never fabricated:
- `config_results`/`top_configs`/part of `kpis`: every candidate from every
  stored experiment run (application/experiment_service.py) — these are
  literally the configs P3-1 evaluated, nothing invented.
- `funnel`/`clusters`/rest of `kpis`: the observability sink's real recent
  query window (same source as P2-3's router-report), read-only.

Recall@5/10, MRR, nDCG stay 0.0/"—" placeholders here too — see
experiment_service's module docstring for why (no relevance-judgment ground
truth exists yet). `/generate` only differs from the plain GET in that it
echoes the caller's filters back verbatim instead of the default set — it
never computes a config that wasn't actually evaluated.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from app.application.experiment_service import load_frozen_cases
from app.domain.observability.models import QueryLogRecord
from app.schemas.console import (
    FailureSample,
    FunnelStep,
    KpiItem,
    QueryCluster,
    RetrievalAnalysisPayload,
    RetrievalConfigResult,
    RetrievalFilters,
)

_HIT_SENSITIVE_ROUTES = {"doc", "hybrid"}

_DEFAULT_FILTERS = RetrievalFilters(
    dataset_id="frozen-v2-behavior",
    kb_id="",
    index_id="",
    strategy="hybrid",
    reranker="",
    model="",
    time_range="last-7d",
    cluster_id="all",
)

_NA_KPI_IDS = {
    "recall5": ("Recall@5", "gauge", "blue"),
    "recall10": ("Recall@10", "gauge", "success"),
    "mrr": ("MRR", "flask", "purple"),
    "ndcg": ("nDCG@10", "route", "warning"),
}


class RetrievalAnalysisService:
    def __init__(self, experiment_store: Any, observability_sink: Any) -> None:
        self._store = experiment_store
        self._sink = observability_sink

    def build(self) -> RetrievalAnalysisPayload:
        return self._payload(_DEFAULT_FILTERS)

    def generate(self, filters: RetrievalFilters) -> RetrievalAnalysisPayload:
        return self._payload(filters)

    def _payload(self, filters: RetrievalFilters) -> RetrievalAnalysisPayload:
        records = _read_queries(self._sink)
        config_results = _config_results(self._store)
        return RetrievalAnalysisPayload(
            filters=filters,
            kpis=_kpis(records, config_results),
            config_results=config_results,
            top_configs=sorted(config_results, key=lambda c: c.citation, reverse=True)[:3],
            clusters=_clusters(self._store),
            funnel=_funnel(records),
            failures=_latest_failures(self._store),
        )


def _read_queries(sink: Any) -> list[QueryLogRecord]:
    reader = getattr(sink, "read_queries", None)
    if reader is None:
        return []
    return list(reader(limit=2000))


def _config_results(store: Any) -> list[RetrievalConfigResult]:
    results: list[RetrievalConfigResult] = []
    for run in store.list():
        for candidate in run.candidates:
            results.append(
                RetrievalConfigResult(
                    id=candidate.id,
                    name=f"{run.name} / {candidate.name}",
                    description=candidate.summary,
                    recall5=candidate.recall5,
                    recall10=candidate.recall10,
                    mrr=candidate.mrr,
                    ndcg=candidate.ndcg,
                    citation=candidate.citation,
                    unsupported=candidate.unsupported,
                    p95=candidate.p95,
                )
            )
    return results


def _kpis(
    records: list[QueryLogRecord], config_results: list[RetrievalConfigResult]
) -> list[KpiItem]:
    kpis = [
        KpiItem(id=kpi_id, label=label, value="—", delta="—", delta_up=True, tone=tone, icon=icon)
        for kpi_id, (label, icon, tone) in _NA_KPI_IDS.items()
    ]
    citation_rate = _citation_rate(records)
    kpis.append(
        KpiItem(
            id="citation",
            label="Citation Correct",
            value=f"{citation_rate * 100:.1f}%" if records else "—",
            delta="—",
            delta_up=True,
            tone="success",
            icon="shield",
        )
    )
    p95 = _percentile(sorted(r.latency_ms for r in records), 0.95)
    kpis.append(
        KpiItem(
            id="p95",
            label="P95 Latency",
            value=f"{p95:.0f} ms" if records else "—",
            delta="—",
            delta_up=True,
            tone="blue",
            icon="box",
        )
    )
    return kpis


def _citation_rate(records: list[QueryLogRecord]) -> float:
    sensitive = [r for r in records if r.route in _HIT_SENSITIVE_ROUTES]
    if not sensitive:
        return 0.0
    hit = sum(1 for r in sensitive if r.table_fact_hits + r.vector_hits + r.rerank_hits > 0)
    return hit / len(sensitive)


def _funnel(records: list[QueryLogRecord]) -> list[FunnelStep]:
    if not records:
        return []
    total = records
    routed = [r for r in total if r.route != "clarify"]
    evidenced = [
        r
        for r in routed
        if r.route not in _HIT_SENSITIVE_ROUTES
        or r.table_fact_hits + r.vector_hits + r.rerank_hits > 0
    ]
    answered = [r for r in evidenced if not r.refused and r.answer_preview.strip()]
    stages = [
        ("Queries", total),
        ("Routed", routed),
        ("Evidenced", evidenced),
        ("Answered", answered),
    ]
    funnel: list[FunnelStep] = []
    previous = len(total)
    for name, subset in stages:
        count = len(subset)
        loss_rate = round((previous - count) / previous, 4) if previous else 0.0
        funnel.append(FunnelStep(name=name, count=count, loss_rate=loss_rate))
        previous = count
    return funnel


def _clusters(store: Any) -> list[QueryCluster]:
    cases = load_frozen_cases()
    by_group: dict[str, list[dict[str, Any]]] = {}
    for case in cases:
        by_group.setdefault(case["group"], []).append(case)

    failures = _latest_failures(store)
    failed_case_ids = {f.id.removeprefix("fail-") for f in failures if f.id.startswith("fail-")}
    failure_reasons = Counter(f.reason for f in failures)

    clusters: list[QueryCluster] = []
    for group, group_cases in sorted(by_group.items()):
        group_ids = {c["id"] for c in group_cases}
        failed_in_group = group_ids & failed_case_ids
        top_reason = (
            failure_reasons.most_common(1)[0][0] if failed_in_group and failure_reasons else "-"
        )
        clusters.append(
            QueryCluster(
                id=f"cluster-{group}",
                name=group,
                total=len(group_cases),
                fail_rate=round(len(failed_in_group) / len(group_cases), 4) if group_cases else 0.0,
                top_reason=top_reason,
            )
        )
    return clusters


def _latest_failures(store: Any) -> list[FailureSample]:
    runs = store.list()
    return list(runs[0].failures) if runs else []


def _percentile(sorted_values: list[int], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(math.ceil(len(sorted_values) * fraction) - 1, 0)
    return float(sorted_values[index])
