"""P3-1: offline experiment runner (plan doc §P3-1) + real IR metrics.

Two evaluation tracks per run:

1. Behavioral (frozen regression_cases_v2.jsonl): each case drives a FRESH,
   throwaway Container() + chat_service.run_chat_stream — never the
   request-scoped container's services, never the live observability sink
   (forced to NullSink regardless of FF_V2_OBSERVABILITY). Produces Route Acc,
   P95, Citation, Unsupported. Iron law #5 (offline never pollutes serving
   logs / never mutates live state) unchanged.

2. Retrieval IR (retrieval_cases_v1.jsonl, relevance-annotated by file_name):
   READ-ONLY retrieval against the live container's planner — the explicit
   "run against a specific KB's real content" capability the P3 report
   deferred, now owner-requested. Under the default memory backend this is
   the only place the uploaded corpus exists, so a throwaway Container would
   see zero files by construction. Retrieval writes nothing (no sink, no
   store mutation); `req.top_k` and `req.reranker` are threaded for real —
   the run genuinely retrieves with the requested depth and reranker, so
   different configs produce different Recall@5/10, MRR, nDCG@10.

Metrics honesty (updated from the 2026-07-03 ratified 0.0-placeholder ruling):
IR fields are now computed from real relevance judgments when the annotated
dataset exists and a live container is provided; they fall back to 0.0 (and
the summary says so) when either is absent — still never fabricated.
`router_mode` remains a display label: there is exactly one deterministic
router today, no second mode to switch to.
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

from dataclasses import dataclass, field

from app.application import chat_service
from app.application.container import Container
from app.application.db_service import DbService
from app.application.retrieval_service import RetrievalService
from app.core.app_config import get_app_config
from app.domain.evaluation.ir_metrics import doc_recall_at_k, mrr, ndcg_at_k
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
RETRIEVAL_DATASET_PATH = _REPO_ROOT / "tests" / "evaluation" / "retrieval_cases_v1.jsonl"
RETRIEVAL_DATASET_ID = "retrieval-v1-files"
BASELINE_ID = "baseline-v2-current"
_HIT_SENSITIVE_ROUTES = {"doc", "hybrid"}
_NO_RERANK_VALUES = {"", "none", "noop", "disabled"}


def load_frozen_cases() -> list[dict[str, Any]]:
    return _load_jsonl(FROZEN_DATASET_PATH)


def load_retrieval_cases() -> list[dict[str, Any]]:
    return _load_jsonl(RETRIEVAL_DATASET_PATH)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    cases: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def list_datasets() -> list[DatasetInfo]:
    datasets: list[DatasetInfo] = []
    frozen = load_frozen_cases()
    if frozen:
        datasets.append(
            DatasetInfo(
                dataset_id=FROZEN_DATASET_ID,
                name="Frozen V2 behavior set",
                kind="frozen_eval",
                size=len(frozen),
                created_at=_file_created_at(FROZEN_DATASET_PATH),
                summary="regression_cases_v2.jsonl — routing/context/SSE 行为回归集。",
            )
        )
    retrieval = load_retrieval_cases()
    if retrieval:
        datasets.append(
            DatasetInfo(
                dataset_id=RETRIEVAL_DATASET_ID,
                name="Retrieval IR set (3-file corpus)",
                kind="frozen_eval",
                size=len(retrieval),
                created_at=_file_created_at(RETRIEVAL_DATASET_PATH),
                summary="retrieval_cases_v1.jsonl — 基于真实 3 文件语料的相关性标注检索集。",
            )
        )
    return datasets


def _file_created_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


class ExperimentService:
    def __init__(self, store: Any) -> None:
        self._store = store

    def options(self, kb_registry: Any) -> ModelExperimentOptions:
        try:
            kbs = list(kb_registry.list())
        except Exception:
            kbs = []
        dataset_options = [
            DatasetOption(
                id=FROZEN_DATASET_ID,
                name="Frozen V2 behavior set",
                size=len(load_frozen_cases()),
                summary="regression_cases_v2.jsonl — routing/context/SSE 行为回归集。",
            )
        ]
        retrieval_cases = load_retrieval_cases()
        if retrieval_cases:
            dataset_options.append(
                DatasetOption(
                    id=RETRIEVAL_DATASET_ID,
                    name="Retrieval IR set (3-file corpus)",
                    size=len(retrieval_cases),
                    summary="retrieval_cases_v1.jsonl — 相关性标注检索集，驱动 Recall/MRR/nDCG 真值。",
                )
            )
        return ModelExperimentOptions(
            datasets=dataset_options,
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

    def run(self, req: ModelExperimentRunRequest, *, live: Any | None = None) -> ExperimentRun:
        cases = load_frozen_cases()
        offline = _offline_container()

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

        ir = _run_retrieval_eval(req, live)
        failures = failures + ir.failures

        candidate = ExperimentCandidate(
            id=f"cand-{uuid.uuid4().hex[:8]}",
            name=f"top_k={req.top_k} · {ir.reranker_label}",
            summary=(
                f"router_mode={req.router_mode}, top_k={req.top_k}, "
                f"reranker={ir.reranker_label}; {ir.summary}"
            ),
            status="completed",
            route_acc=route_acc,
            recall5=ir.recall5,
            recall10=ir.recall10,
            mrr=ir.mrr,
            ndcg=ir.ndcg,
            citation=citation_rate,
            unsupported=unsupported_rate,
            p95=p95,
        )
        run = ExperimentRun(
            id=f"exp-{uuid.uuid4().hex[:10]}",
            name=f"{req.router_mode} · top_k={req.top_k} · {ir.reranker_label}",
            dataset_id=req.dataset_id,
            dataset="Frozen V2 behavior set + Retrieval IR set",
            baseline_id=req.baseline_id,
            index_id=req.index_id,
            status="completed",
            created_at=_now_iso(),
            summary=(f"{len(cases)} 条行为用例 route_acc={route_acc:.3f}；{ir.summary}"),
            candidates=[candidate],
            failures=failures[:5],
        )
        self._store.add(run)
        return run


def _offline_container() -> Container:
    """Iron law #5: the behavioral track must never write live observability.

    Swapping `observability_sink` alone is NOT enough — Container.__init__ has
    already handed the real sink AND the outbox to DbService, so behavioral db
    cases were leaking audit rows into the live audit.jsonl/outbox through that
    captured reference (caught by the 2026-07-07 full-system smoke run). The
    db_service is rebuilt here with dead-end observability so every audit path
    inside the offline run terminates in a NullSink and no outbox.
    """
    offline = Container()
    offline.observability_sink = NullSink()  # query log / spans / evidence
    offline.db_service = DbService(
        offline.sql_executor,
        catalog=offline.query_catalog,
        default_role=get_app_config().governed_query.default_role,
        observability_sink=NullSink(),
        release_id=None,
        outbox=None,
    )
    return offline


@dataclass
class _IrResult:
    recall5: float = 0.0
    recall10: float = 0.0
    mrr: float = 0.0
    ndcg: float = 0.0
    reranker_label: str = "none"
    summary: str = "IR: 未评估（无标注数据集或无 live 语料）"
    failures: list[FailureSample] = field(default_factory=list)


def _run_retrieval_eval(req: ModelExperimentRunRequest, live: Any | None) -> _IrResult:
    """Read-only IR evaluation against the live container's retrieval stack.

    Never mutates live state and never touches any sink — `retrieve()` is a
    pure read over the vector store. `live=None` (e.g. legacy callers/tests)
    degrades to zeros with an honest summary, not fabricated numbers.
    """
    cases = load_retrieval_cases()
    planner = getattr(live, "retrieval_planner", None) if live is not None else None
    if not cases or planner is None:
        return _IrResult()

    reranker, reranker_label = _resolve_reranker(req.reranker, live)
    service = RetrievalService(planner, reranker=reranker)
    file_names = _file_name_index(live)
    kb_ids = _live_kb_ids(live)
    top_k = max(1, int(req.top_k))

    recalls5: list[float] = []
    recalls10: list[float] = []
    mrrs: list[float] = []
    ndcgs: list[float] = []
    retrieve_ms: list[float] = []
    failures: list[FailureSample] = []

    for case in cases:
        kb_id = _resolve_kb(case, req, kb_ids)
        relevant = [str(name) for name in case.get("relevant_files", [])]
        start = time.monotonic()
        pack = service.retrieve(str(case.get("query") or ""), kb_id, top_k=top_k)
        retrieve_ms.append((time.monotonic() - start) * 1000)
        ranked = [file_names.get(item.file_id) or item.file_name or "" for item in pack.items]
        recalls5.append(doc_recall_at_k(ranked, relevant, 5))
        recalls10.append(doc_recall_at_k(ranked, relevant, 10))
        mrrs.append(mrr(ranked, relevant))
        ndcgs.append(ndcg_at_k(ranked, relevant, 10))
        if recalls10[-1] == 0.0:
            failures.append(
                FailureSample(
                    id=f"ir-{case.get('id', uuid.uuid4().hex[:6])}",
                    query=str(case.get("query") or ""),
                    reason="retrieval_miss",
                    expected=f"files={relevant}",
                    actual=f"top files={_unique_head(ranked, 3)}",
                    evidence=[],
                )
            )

    avg_ms = sum(retrieve_ms) / len(retrieve_ms) if retrieve_ms else 0.0
    return _IrResult(
        recall5=_avg(recalls5),
        recall10=_avg(recalls10),
        mrr=_avg(mrrs),
        ndcg=_avg(ndcgs),
        reranker_label=reranker_label,
        summary=(
            f"IR: {len(cases)} 条标注用例，recall@5={_avg(recalls5):.3f}，"
            f"recall@10={_avg(recalls10):.3f}，mrr={_avg(mrrs):.3f}，"
            f"ndcg@10={_avg(ndcgs):.3f}，avg_retrieve={avg_ms:.0f}ms"
        ),
        failures=failures,
    )


def _resolve_reranker(requested: str, live: Any) -> tuple[Any, str]:
    """Map the form's reranker choice onto the container's real reranker.

    "none"/"noop"/"disabled" → no reranking; anything else asks for the
    configured cross-encoder — when it isn't available the run proceeds
    without reranking and the label says so (visible, not silent)."""
    choice = str(requested or "").strip().lower()
    if choice in _NO_RERANK_VALUES:
        return None, "none"
    reranker = getattr(live, "reranker", None)
    if reranker is None:
        return None, f"{choice}(unavailable→none)"
    return reranker, "bge-reranker-v2-m3"


def _file_name_index(live: Any) -> dict[str, str]:
    jobs = getattr(live, "jobs", None)
    if jobs is None:
        return {}
    try:
        return {job.file_id: job.file_name for job in jobs.values()}
    except Exception:
        return {}


def _live_kb_ids(live: Any) -> set[str]:
    registry = getattr(live, "kb_registry", None)
    if registry is None:
        return set()
    try:
        return {kb.kb_id for kb in registry.list()}
    except Exception:
        return set()


def _resolve_kb(case: dict[str, Any], req: ModelExperimentRunRequest, kb_ids: set[str]) -> str:
    """Case-level kb_id wins; if it doesn't exist in this deployment but the
    form's index choice does, follow the form (keeps the dataset portable
    across re-created KBs)."""
    case_kb = str(case.get("kb_id") or "")
    if case_kb and (not kb_ids or case_kb in kb_ids):
        return case_kb
    if req.index_id and req.index_id in kb_ids:
        return req.index_id
    return case_kb or req.index_id


def _unique_head(names: list[str], limit: int) -> list[str]:
    seen: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.append(name)
        if len(seen) >= limit:
            break
    return seen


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
