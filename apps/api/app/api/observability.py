"""P4-A observability read APIs.

Mutation auth lands in P4-B; the promote route is feature-gated here and keeps a
TODO where the API-key dependency will be attached.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_api_key
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.observability.badcase import IsolationBlocked

_REPO_ROOT = Path(__file__).resolve().parents[4]
_FROZEN_EVAL = _REPO_ROOT / "tests" / "evaluation" / "regression_cases_v2.jsonl"

router = APIRouter(
    prefix="/api/observability",
    tags=["observability"],
    dependencies=[Depends(require_flag("observability"))],
)


@router.get("/queries")
def list_queries(
    limit: int = Query(default=100, ge=1, le=1000),
    since: str | None = None,
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    sink = container.observability_sink
    if not hasattr(sink, "read_queries"):
        return []
    return [
        record.model_dump(mode="json") for record in sink.read_queries(limit=limit, since=since)
    ]


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=1, le=1000),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    sink = container.observability_sink
    if not hasattr(sink, "read_audit"):
        return []
    return [record.model_dump(mode="json") for record in sink.read_audit(limit=limit)]


@router.get("/badcases")
def list_badcases(
    status_filter: Literal["pending", "promoted"] | None = Query(default=None, alias="status"),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    return [
        record.model_dump(mode="json")
        for record in container.badcase_store.list(status=status_filter)
    ]


# --- P2 skeletons (docs/decisions/p0_p4_alignment_plan.md) --------------------
# Contract owner: Claude; implementation: Codex. 501 until the P2 gate flips.


def _p2_not_implemented(item: str) -> HTTPException:
    return HTTPException(
        status_code=501,
        detail={"code": "not_implemented", "phase": item, "message": f"{item} pending (plan doc)"},
    )


@router.get("/queries/{request_id}")
def query_detail(request_id: str, container: Container = Depends(get_container)) -> dict[str, Any]:
    """P2-1: full trace detail for one request — the QueryLogRecord plus any
    audit rows sharing the request_id. 404 when the id is not in the sink
    window. (Span-level events stay out of scope until the sink records them;
    do not fabricate spans from aggregates — the frontend already derives its
    display timeline client-side.)"""
    raise _p2_not_implemented("P2-1")


@router.get("/bad-candidates")
def bad_candidates(
    limit: int = Query(default=50, ge=1, le=500),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    """P2-2: auto-screen recent queries for bad-case candidates (V1 semantics):
    refused==True, or zero retrieval hits on doc/hybrid routes, or
    latency_ms > 5000. Returns QueryLogRecord dicts + a `candidate_reason`
    field. Read-only — capture into the store stays a human action."""
    raise _p2_not_implemented("P2-2")


@router.get("/router-report")
def router_report(container: Container = Depends(get_container)) -> dict[str, Any]:
    """P2-3: route distribution + refusal rate + per-route p50/p95 over the
    sink window, grouped by day. Pure aggregation of read_queries."""
    raise _p2_not_implemented("P2-3")


@router.post("/badcases/{case_id}/reject", dependencies=[Depends(require_api_key)])
def reject_badcase(case_id: str, container: Container = Depends(get_container)) -> dict[str, Any]:
    """P2-4: mark a pending case rejected (terminal). Requires extending
    BadCaseRecord.status with "rejected" — a contract change: update the
    domain model + web types/observability.ts + mock + this route + gate test
    together (iron law #4)."""
    raise _p2_not_implemented("P2-4")


@router.post("/badcases/{case_id}/promote", dependencies=[Depends(require_api_key)])
def promote_badcase(case_id: str, container: Container = Depends(get_container)) -> dict[str, Any]:
    try:
        promoted = container.badcase_store.promote(
            case_id, frozen_eval_texts=_load_frozen_eval_inputs()
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="badcase not found"
        ) from exc
    except IsolationBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "isolation_overlap",
                "message": exc.reason,
                "score": exc.score,
            },
        ) from exc
    return promoted.model_dump(mode="json")


def _load_frozen_eval_inputs() -> list[str]:
    if not _FROZEN_EVAL.exists():
        return []
    inputs: list[str] = []
    for line in _FROZEN_EVAL.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        value = payload.get("input")
        if isinstance(value, str):
            inputs.append(value)
    return inputs
