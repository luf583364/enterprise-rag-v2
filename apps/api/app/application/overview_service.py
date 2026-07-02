"""Workbench overview aggregation (P0-3 skeleton).

Contract owner: Claude. Implementation: Codex.

Aggregation rules (mirror V1's observability summary semantics, adapted to
V2's QueryLogRecord fields — do not invent new statistics):

- Source: sink.read_queries(limit=2000). The JSONL sink is the only query
  source; if the sink is a NullSink (observability flag off), return an empty
  payload rather than raising — the route is still gated by FF_V2_UI.
- metrics (KpiItem list, ids fixed so the frontend can theme them):
    requests  — today's request count (ts date == today, local server date)
    success   — 1 - refused_rate over today's records, "98.2%" formatting
    p95       — p95 of latency_ms today, "1.9s" style (ms → s, 1 decimal)
    badcase   — badcase_store pending count
    denied    — audit outcome=="denied" count today (sink.read_audit)
  delta fields compare against yesterday's slice; when yesterday is empty use
  delta="—" and delta_up=True (frontend renders it muted).
- trend: last 7 calendar days, one OverviewTrendPoint per day (requests count
  + p95 of that day, 0/0 for empty days — chart needs a continuous axis).
- route_share: percentage by record.route over the trend window, mapped to
  labels: doc=文档检索, db=数据库查询, hybrid=混合路由, clarify=澄清追问,
  chat=普通对话. Percentages are integers summing to 100 (largest-remainder).
- anomalies: newest-first records where refused==True or latency_ms > 2000,
  capped at 10.
- pending_bad_cases: badcase_store.list(status="pending")[:10].
- kb_health: for each kb_registry.list() entry — file_count from the job
  store, status "healthy" when all jobs ready/indexed, "degraded" when any
  failed/needs_ocr, "stale" when the KB has zero vectors; index_note is a
  human line like "3 个文件 · 全部已索引".
"""

from __future__ import annotations

from typing import Any

from app.schemas.console import OverviewPayload


class OverviewService:
    def __init__(
        self,
        sink: Any,
        badcase_store: Any,
        kb_registry: Any,
        job_store: Any,
        vector_store: Any,
    ) -> None:
        self._sink = sink
        self._badcases = badcase_store
        self._kbs = kb_registry
        self._jobs = job_store
        self._vectors = vector_store

    def build(self) -> OverviewPayload:
        raise NotImplementedError("P0-3: Codex implements (rules in module docstring)")
