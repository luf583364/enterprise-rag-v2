"""P3-1: offline experiment runner (plan doc §P3-1).

Reads tests/evaluation/regression_cases_v2.jsonl and drives each case through
a FRESH, throwaway Container() + chat_service.run_chat_stream — never the
request-scoped container the route received via dependency injection, and
never the live observability sink (forced to NullSink here regardless of
FF_V2_OBSERVABILITY), so a run can never pollute live query/audit logs or
touch anything the route's injected container owns (iron law #5).

Metrics honesty: Route Acc, P95, Citation rate, and Unsupported rate are
computed from real pipeline output. Recall@5, Recall@10, MRR, and nDCG are
information-retrieval metrics that require per-query relevance judgments
(which chunk/fact ids are actually relevant to each query) — the frozen
dataset only has behavioral assertions (route, dialogue_act, ...), not that.
Fabricating plausible-looking numbers for them would be worse than not having
them, so they are populated as 0.0 placeholders here (ratified with the user
2026-07-03 — see docs/reports/p3_report.md). Real values need either an
extended dataset with relevance judgments or a different benchmark.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.application import chat_service
from app.application.container import Container
from app.domain.observability.sink import NullSink
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.console import (
    DatasetInfo,
    DatasetOption,
    ExperimentCandidate,
    ExperimentRun,
    FailureSample,
    IndexOption,
    ModelExperimentOptions,
    ModelExperimentRunRequest,
    ModelExperimentsPayload,
    NamedOption,
    TrendPoint,
)

_REPO_ROOT = Path(__file__).resolve().parents[4]
FROZEN_DATASET_PATH = _REPO_ROOT / "tests" / "evaluation" / "regression_cases_v2.jsonl"
FROZEN_DATASET_ID = "frozen-v2-behavior"
BASELINE_ID = "baseline-v2-current"
_HIT_SENSITIVE_ROUTES = {"doc", "hybrid"}


def load_frozen_cases() -> list[dict[str, Any]]:
    if not FROZEN_DATASET_PATH.exists():
        return []
    cases: list[dict[str, Any]] = []
    for line in FROZEN_DATASET_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def list_datasets() -> list[DatasetInfo]:
    cases = load_frozen_cases()
    if not cases:
        return []
    created_at = datetime.fromtimestamp(
        FROZEN_DATASET_PATH.stat().st_mtime, tz=timezone.utc
    ).isoformat()
    return [
        DatasetInfo(
            dataset_id=FROZEN_DATASET_ID,
            name="Frozen V2 behavior set",
            kind="frozen_eval",
            size=len(cases),
            created_at=created_at,
            summary="regression_cases_v2.jsonl — routing/context/SSE 行为回归集。",
        )
    ]


class ExperimentService:
    def __init__(self, store: Any) -> None:
        self._store = store

    def options(self, kb_registry: Any) -> ModelExperimentOptions:
        try:
            kbs = list(kb_registry.list())
        except Exception:
            kbs = []
        return ModelExperimentOptions(
            datasets=[
                DatasetOption(
                    id=FROZEN_DATASET_ID,
                    name="Frozen V2 behavior set",
                    size=len(load_frozen_cases()),
                    summary="regression_cases_v2.jsonl — routing/context/SSE 行为回归集。",
                )
            ],
            indexes=[
                IndexOption(
                    id=kb.kb_id,
                    name=kb.name,
                    status="active",
                    summary=f"knowledge base {kb.kb_id}",
                )
                for kb in kbs
            ],
            baselines=[
                NamedOption(
                    id=BASELINE_ID,
                    name="当前生产配置",
                    summary="线上 Container 的默认路由/检索配置，本次实验不会修改它。",
                )
            ],
        )

    def list_runs(self) -> list[ExperimentRun]:
        return self._store.list()

    def trend(self) -> list[TrendPoint]:
        by_day: dict[str, list[ExperimentRun]] = {}
        for run in self._store.list():
            by_day.setdefault(run.created_at[:10], []).append(run)
        points: list[TrendPoint] = []
        for day in sorted(by_day):
            candidates = [c for run in by_day[day] for c in run.candidates]
            if not candidates:
                continue
            points.append(
                TrendPoint(
                    date=day,
                    route_acc=_avg(c.route_acc for c in candidates),
                    recall5=_avg(c.recall5 for c in candidates),
                    p95=_avg(c.p95 for c in candidates),
                    unsupported=_avg(c.unsupported for c in candidates),
                )
            )
        return points

    def payload(self, kb_registry: Any) -> ModelExperimentsPayload:
        return ModelExperimentsPayload(
            options=self.options(kb_registry),
            experiments=self.list_runs(),
            trend=self.trend(),
        )

    def run(self, req: ModelExperimentRunRequest) -> ExperimentRun:
        cases = load_frozen_cases()
        offline = Container()
        offline.observability_sink = NullSink()  # never write to live query/audit logs

        latencies_ms: list[float] = []
        route_correct = 0
        route_total = 0
        cited = 0
        retrieval_total = 0
        failures: list[FailureSample] = []

        for case in cases:
            start = time.monotonic()
            events = asyncio.run(_run_case(case, offline))
            latencies_ms.append((time.monotonic() - start) * 1000)

            route_event = _first(events, "route")
            citations_event = _first(events, "citations")
            observed_route = route_event.get("route") if route_event else None
            expected_route = case.get("expect", {}).get("route")

            if expected_route:
                route_total += 1
                if observed_route == expected_route:
                    route_correct += 1
                else:
                    failures.append(
                        FailureSample(
                            id=f"fail-{case['id']}",
                            query=case["input"],
                            reason="route_miss",
                            expected=f"route={expected_route}",
                            actual=f"route={observed_route}",
                            evidence=[],
                        )
                    )

            if observed_route in _HIT_SENSITIVE_ROUTES:
                retrieval_total += 1
                if citations_event and citations_event.get("items"):
                    cited += 1

        route_acc = route_correct / route_total if route_total else 0.0
        citation_rate = cited / retrieval_total if retrieval_total else 0.0
        unsupported_rate = 1.0 - citation_rate if retrieval_total else 0.0
        p95 = _percentile(sorted(latencies_ms), 0.95)

        candidate = ExperimentCandidate(
            id=f"cand-{uuid.uuid4().hex[:8]}",
            name=req.baseline_id,
            summary=f"router_mode={req.router_mode}, top_k={req.top_k}, reranker={req.reranker}",
            status="completed",
            route_acc=route_acc,
            recall5=0.0,
            recall10=0.0,
            mrr=0.0,
            ndcg=0.0,
            citation=citation_rate,
            unsupported=unsupported_rate,
            p95=p95,
        )
        run = ExperimentRun(
            id=f"exp-{uuid.uuid4().hex[:10]}",
            name=f"{req.router_mode} · top_k={req.top_k}",
            dataset_id=req.dataset_id,
            dataset="Frozen V2 behavior set",
            baseline_id=req.baseline_id,
            index_id=req.index_id,
            status="completed",
            created_at=_now_iso(),
            summary=(
                f"{len(cases)} 条冻结用例；route_acc={route_acc:.3f}，"
                f"citation={citation_rate:.3f}，p95={p95:.0f}ms。"
            ),
            candidates=[candidate],
            failures=failures[:5],
        )
        self._store.add(run)
        return run


async def _run_case(case: dict[str, Any], container: Container) -> list[dict[str, Any]]:
    request = ChatRequest(
        message=case["input"],
        history=[ChatTurn(**turn) for turn in case.get("context", [])],
        stream=True,
    )
    return [
        event.model_dump(mode="json")
        async for event in chat_service.run_chat_stream(
            request,
            answer_service=container.answer_service,
            db_service=container.db_service,
            observability_sink=container.observability_sink,
            generator=container.generator,
        )
    ]


def _first(events: list[dict[str, Any]], event_type: str) -> dict[str, Any] | None:
    return next((event for event in events if event["type"] == event_type), None)


def _avg(values: Any) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(math.ceil(len(sorted_values) * fraction) - 1, 0)
    return round(sorted_values[index], 1)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
