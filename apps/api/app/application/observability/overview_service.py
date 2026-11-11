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

import math
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from app.domain.ingestion.models import IngestionStatus
from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.schemas.console import (
    KpiItem,
    OverviewKbHealth,
    OverviewPayload,
    OverviewRouteShare,
    OverviewTrendPoint,
)

_ROUTE_LABELS = {
    "doc": "文档检索",
    "db": "数据库查询",
    "hybrid": "混合路由",
    "clarify": "澄清追问",
    "chat": "普通对话",
    "historical": "历史会话补录",
}


class OverviewService:
    def __init__(
        self,
        sink: Any,
        badcase_store: Any,
        kb_registry: Any,
        job_store: Any,
        vector_store: Any,
        kb_runtime_service: Any | None = None,
    ) -> None:
        self._sink = sink
        self._badcases = badcase_store
        self._kbs = kb_registry
        self._jobs = job_store
        self._vectors = vector_store
        self._kb_runtime = kb_runtime_service

    def build(self) -> OverviewPayload:
        queries = _read_queries(self._sink)
        audit = _read_audit(self._sink)
        today = datetime.now().date()
        yesterday = today - timedelta(days=1)
        trend_days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]

        today_queries = _records_on(queries, today)
        yesterday_queries = _records_on(queries, yesterday)
        today_audit = _audit_on(audit, today)
        yesterday_audit = _audit_on(audit, yesterday)
        pending_bad_cases = _pending_bad_cases(self._badcases)

        return OverviewPayload(
            metrics=[
                _count_metric(
                    "requests",
                    "今日请求",
                    len(today_queries),
                    len(yesterday_queries),
                    tone="blue",
                    icon="activity",
                ),
                _success_metric(today_queries, yesterday_queries),
                _p95_metric(today_queries, yesterday_queries),
                _count_metric(
                    "badcase",
                    "待处理 Bad Case",
                    len(pending_bad_cases),
                    0,
                    tone="warning",
                    icon="flag",
                    compare=False,
                ),
                _count_metric(
                    "denied",
                    "今日拒绝",
                    _denied_count(today_audit),
                    _denied_count(yesterday_audit),
                    tone="danger",
                    icon="shield-alert",
                ),
            ],
            trend=[_trend_point(queries, day) for day in trend_days],
            route_share=_route_share(_records_between(queries, trend_days[0], trend_days[-1])),
            anomalies=_anomalies(queries),
            pending_bad_cases=pending_bad_cases[:10],
            kb_health=_kb_health(
                self._kbs,
                self._jobs,
                self._vectors,
                runtime_service=self._kb_runtime,
            ),
        )


def _read_queries(sink: Any) -> list[QueryLogRecord]:
    reader = getattr(sink, "read_queries", None)
    if reader is None:
        return []
    try:
        return list(reader(limit=2000))
    except Exception:
        return []


def _read_audit(sink: Any) -> list[AuditRecord]:
    reader = getattr(sink, "read_audit", None)
    if reader is None:
        return []
    try:
        return list(reader(limit=2000))
    except Exception:
        return []


def _pending_bad_cases(store: Any) -> list[Any]:
    try:
        return list(store.list(status="pending"))
    except Exception:
        return []


def _record_date(ts: str) -> date | None:
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
    return parsed.date()


def _records_on(records: list[QueryLogRecord], target: date) -> list[QueryLogRecord]:
    return [record for record in records if _record_date(record.ts) == target]


def _audit_on(records: list[AuditRecord], target: date) -> list[AuditRecord]:
    return [record for record in records if _record_date(record.ts) == target]


def _records_between(records: list[QueryLogRecord], start: date, end: date) -> list[QueryLogRecord]:
    return [
        record
        for record in records
        if (record_date := _record_date(record.ts)) is not None and start <= record_date <= end
    ]


def _count_metric(
    metric_id: str,
    label: str,
    current: int,
    previous: int,
    *,
    tone: str,
    icon: str,
    compare: bool = True,
) -> KpiItem:
    return KpiItem(
        id=metric_id,
        label=label,
        value=str(current),
        delta=_delta(current, previous) if compare else "—",
        delta_up=current >= previous,
        tone=tone,
        icon=icon,
    )


def _success_metric(today: list[QueryLogRecord], yesterday: list[QueryLogRecord]) -> KpiItem:
    today = [record for record in today if _has_runtime_outcome(record)]
    yesterday = [record for record in yesterday if _has_runtime_outcome(record)]
    current = _success_rate(today)
    previous = _success_rate(yesterday)
    return KpiItem(
        id="success",
        label="成功率",
        value=f"{current:.1f}%" if today else "—",
        delta="—" if not yesterday else f"{current - previous:+.1f}%",
        delta_up=current >= previous,
        tone="success",
        icon="check-circle",
    )


def _p95_metric(today: list[QueryLogRecord], yesterday: list[QueryLogRecord]) -> KpiItem:
    today = [record for record in today if _has_runtime_outcome(record)]
    yesterday = [record for record in yesterday if _has_runtime_outcome(record)]
    current = _p95([record.latency_ms for record in today])
    previous = _p95([record.latency_ms for record in yesterday])
    return KpiItem(
        id="p95",
        label="P95 延迟",
        value=f"{current / 1000:.1f}s" if today else "—",
        delta="—" if not yesterday else f"{(current - previous) / 1000:+.1f}s",
        delta_up=current <= previous or not yesterday,
        tone="purple",
        icon="timer",
    )


def _has_runtime_outcome(record: QueryLogRecord) -> bool:
    return (
        record.record_source == "runtime" and "REQUEST_OUTCOME_PENDING" not in record.reason_codes
    )


def _success_rate(records: list[QueryLogRecord]) -> float:
    if not records:
        return 0.0
    success = sum(1 for record in records if not record.refused)
    return success / len(records) * 100


def _trend_point(queries: list[QueryLogRecord], day: date) -> OverviewTrendPoint:
    day_records = _records_on(queries, day)
    latencies = [record.latency_ms for record in day_records if _has_runtime_outcome(record)]
    return OverviewTrendPoint(
        date=day.isoformat(),
        requests=len(day_records),
        p95=_p95(latencies),
        avg=_avg(latencies),
    )


def _p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(math.ceil(len(ordered) * 0.95) - 1, 0)
    return int(ordered[index])


def _avg(values: list[int]) -> int:
    if not values:
        return 0
    return int(round(sum(values) / len(values)))


def _delta(current: int, previous: int) -> str:
    if previous == 0:
        return "—"
    return f"{current - previous:+d}"


def _denied_count(records: list[AuditRecord]) -> int:
    return sum(1 for record in records if record.outcome == "denied")


def _route_share(records: list[QueryLogRecord]) -> list[OverviewRouteShare]:
    counts = Counter(record.route or "chat" for record in records)
    total = sum(counts.values())
    if total == 0:
        return []
    percentages = _integer_percentages(counts)
    return [
        OverviewRouteShare(
            route=route,
            label=_ROUTE_LABELS.get(route, route),
            value=percentages[route],
        )
        for route in _ROUTE_LABELS
        if percentages.get(route, 0) > 0
    ]


def _integer_percentages(counts: Counter[str]) -> dict[str, int]:
    total = sum(counts.values())
    raw = {key: value / total * 100 for key, value in counts.items()}
    floored = {key: math.floor(value) for key, value in raw.items()}
    remaining = 100 - sum(floored.values())
    remainders = sorted(raw, key=lambda key: raw[key] - floored[key], reverse=True)
    for key in remainders[:remaining]:
        floored[key] += 1
    return floored


def _anomalies(records: list[QueryLogRecord]) -> list[QueryLogRecord]:
    anomalies = [record for record in records if record.refused or record.latency_ms > 2000]
    anomalies.sort(key=lambda record: record.ts, reverse=True)
    return anomalies[:10]


def _kb_health(
    kb_registry: Any,
    job_store: Any,
    vector_store: Any,
    *,
    runtime_service: Any | None = None,
) -> list[OverviewKbHealth]:
    if runtime_service is not None:
        try:
            snapshot = runtime_service.build()
            return [_overview_health_from_runtime(item) for item in snapshot.knowledge_bases]
        except Exception:
            pass

    try:
        kbs = kb_registry.list()
    except Exception:
        return []
    try:
        jobs = list(job_store.values())
    except Exception:
        jobs = []

    health: list[OverviewKbHealth] = []
    for kb in kbs:
        kb_jobs = [job for job in jobs if job.kb_id == kb.kb_id]
        vector_count = _vector_count(vector_store, kb.collection_name)
        health.append(
            OverviewKbHealth(
                kb_id=kb.kb_id,
                name=kb.name,
                status=_kb_status(kb_jobs, vector_count),
                file_count=len(kb_jobs),
                index_note=_index_note(kb_jobs),
                can_query=vector_count > 0 and not _has_failed_job(kb_jobs),
                reason=_fallback_reason(kb_jobs, vector_count),
                action_hint=_fallback_action_hint(kb_jobs, vector_count),
                active_chunk_count=vector_count,
                stored_chunk_count=vector_count,
                unique_chunk_count=vector_count,
                active_collection=kb.collection_name,
                registry_collection=kb.collection_name,
            )
        )
    return health


def _overview_health_from_runtime(item: Any) -> OverviewKbHealth:
    status = str(getattr(item, "health", "empty"))
    return OverviewKbHealth(
        kb_id=item.kb_id,
        name=item.name,
        status=status,
        file_count=item.file_count,
        index_note=item.health_note,
        can_query=status in {"ready", "partial_ready", "stale"},
        reason=_runtime_reason(status),
        action_hint=_runtime_action_hint(status),
        active_chunk_count=item.active_chunk_count,
        stored_chunk_count=item.stored_chunk_count,
        unique_chunk_count=item.unique_chunk_count,
        active_collection=item.active_collection,
        registry_collection=item.registry_collection,
        staging_collection=item.staging_collection,
    )


def _vector_count(vector_store: Any, collection_name: str) -> int:
    try:
        return int(vector_store.count(collection_name))
    except Exception:
        return 0


def _kb_status(jobs: list[Any], vector_count: int) -> str:
    if not jobs:
        return "empty"
    if _has_failed_job(jobs):
        return "needs_attention"
    if vector_count == 0:
        return "no_vectors"
    return "ready"


def _has_failed_job(jobs: list[Any]) -> bool:
    failed = {IngestionStatus.failed.value, IngestionStatus.needs_ocr.value}
    return any(_status_value(job) in failed for job in jobs)


def _runtime_reason(status: str) -> str:
    return {
        "ready": "活动索引可用，可以直接检索。",
        "partial_ready": "已有活动索引，但部分文件仍需处理或待激活。",
        "indexing": "仍有文件处于解析或向量化流程。",
        "staging_only": "向量已写入暂存集合，但尚未激活为查询索引。",
        "no_vectors": "当前知识库没有可用向量。",
        "index_unavailable": "向量存储或索引读取异常。",
        "stale": "活动索引早于最新文件变更，建议重建或激活新索引。",
        "needs_attention": "存在失败、需 OCR 或缺失切片的文件。",
        "empty": "知识库还没有文件。",
    }.get(status, "知识库索引状态未知。")


def _runtime_action_hint(status: str) -> str | None:
    return {
        "partial_ready": "检查失败文件；必要时重建并激活索引。",
        "indexing": "等待处理任务完成。",
        "staging_only": "执行索引激活或重建发布流程。",
        "no_vectors": "重新解析并向量化知识库文件。",
        "index_unavailable": "检查向量库连接、集合名称和索引版本。",
        "stale": "重建并激活最新索引。",
        "needs_attention": "处理失败文件、OCR 或缺失切片。",
        "empty": "上传文件后再查询。",
    }.get(status)


def _fallback_reason(jobs: list[Any], vector_count: int) -> str:
    return _runtime_reason(_kb_status(jobs, vector_count))


def _fallback_action_hint(jobs: list[Any], vector_count: int) -> str | None:
    return _runtime_action_hint(_kb_status(jobs, vector_count))


def _index_note(jobs: list[Any]) -> str:
    file_count = len(jobs)
    if file_count == 0:
        return "0 个文件 · 暂无索引"
    ready = {IngestionStatus.ready.value, IngestionStatus.indexed.value}
    ready_count = sum(1 for job in jobs if _status_value(job) in ready)
    if ready_count == file_count:
        return f"{file_count} 个文件 · 全部已索引"
    return f"{file_count} 个文件 · {ready_count} 个已索引"


def _status_value(job: Any) -> str:
    status = getattr(job, "status", "")
    return str(getattr(status, "value", status))
