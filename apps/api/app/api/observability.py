"""Capability-gated observability and bad-case APIs.

These global records intentionally require an interactive authenticated
session. The legacy deployment API key is not an actor identity and therefore
cannot read audit data or mutate bad cases.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.legacy_authorization_policy_adapter import LEGACY_AUTHORIZATION_POLICY
from app.application.observability.query_log_stream import answer_view_text
from app.core.flags import require_flag
from app.domain.context.session_store import SessionNotFound
from app.domain.observability.badcase import BadCaseNotPending, BadCaseRecord, IsolationBlocked
from app.domain.observability.message_feedback import FeedbackReviewPage, FeedbackValue
from app.domain.observability.badcase_review_link import BADCASE_REVIEW_METADATA_KEY
from app.domain.observability.models import (
    EVIDENCE_ANSWER_CONTRADICTION,
    AuditRecord,
    QueryLogRecord,
)
from app.domain.authorization.capabilities import (
    AUDIT_READ_CAPABILITY,
    BADCASE_MANAGE_CAPABILITY,
    BADCASE_READ_CAPABILITY,
)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_FROZEN_EVAL = _REPO_ROOT / "tests" / "evaluation" / "regression_cases_v2.jsonl"

# P2-2: candidate screening thresholds (V1 semantics — see plan doc).
_CANDIDATE_LATENCY_MS = 5000
_HIT_SENSITIVE_ROUTES = {"doc", "hybrid"}

router = APIRouter(
    prefix="/api/observability",
    tags=["observability"],
    dependencies=[Depends(require_flag("observability"))],
)

require_audit_read = require_session_capability(AUDIT_READ_CAPABILITY)
require_badcase_read = require_session_capability(BADCASE_READ_CAPABILITY)
require_badcase_manage = require_session_capability(BADCASE_MANAGE_CAPABILITY)


class BadCandidateCaptureRequest(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    target_module: str = Field(min_length=1, max_length=120)
    expected_answer: str = Field(default="", max_length=4000)
    note: str = Field(default="", max_length=4000)

    @field_validator("label", "target_module", "expected_answer", "note", mode="before")
    @classmethod
    def _strip_string(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()


class BadCaseReviewRequest(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    target_module: str | None = Field(default=None, max_length=120)
    expected_answer: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("label", "target_module", "expected_answer", "note", mode="before")
    @classmethod
    def _strip_optional_string(cls, value: Any) -> str | None:
        return None if value is None else str(value).strip()


@router.get("/queries")
def list_queries(
    limit: int = Query(default=100, ge=1, le=1000),
    since: str | None = None,
    actor_id: str | None = None,
    actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    sink = container.observability_sink
    if not hasattr(sink, "read_queries"):
        return []
    options = {"limit": limit, "since": since}
    if actor_id is not None:
        options["actor_id"] = actor_id
    records = list(sink.read_queries(**options))
    records.sort(key=lambda record: record.ts, reverse=True)
    return [_query_payload(record, actor=actor) for record in records]


@router.get("/query-actors")
def query_actors(
    _actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> list[dict[str, str | None]]:
    reader = getattr(container.observability_sink, "read_query_actors", None)
    return list(reader()) if reader is not None else []


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=1, le=1000),
    _actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    sink = container.observability_sink
    if not hasattr(sink, "read_audit"):
        return []
    return [record.model_dump(mode="json") for record in sink.read_audit(limit=limit)]


@router.get("/answer-feedback", dependencies=[Depends(require_flag("message_feedback_v1"))])
def feedback_reviews(response: Response, days: int = Query(7, ge=1, le=90),
                     value: FeedbackValue | None = None, offset: int = Query(0, ge=0),
                     limit: int = Query(20, ge=1, le=100),
                     actor: AuthorizationContext = Depends(require_badcase_manage),
                     container: Container = Depends(get_container)) -> FeedbackReviewPage:
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})
    reader = getattr(container.badcase_store, "feedback_reviews", None)
    if reader is None:
        raise HTTPException(503, detail="反馈存储暂不可用")
    return reader(days=days, value=value, offset=offset, limit=limit,
                  include_question=LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(actor))


@router.get("/badcases")
def list_badcases(
    status_filter: Literal["pending", "promoted"] | None = Query(default=None, alias="status"),
    _actor: AuthorizationContext = Depends(require_badcase_read),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    return [
        _badcase_payload(record) for record in container.badcase_store.list(status=status_filter)
    ]


# --- phase skeletons ----------------------------------------------------------
# Contract owner: Claude; implementation: Codex. 501 until the phase gate flips.


def _not_implemented(phase: str) -> HTTPException:
    return HTTPException(
        status_code=501,
        detail={
            "code": "not_implemented",
            "phase": phase,
            "message": f"{phase} pending (plan doc)",
        },
    )


@router.get("/queries/{request_id}")
def query_detail(
    request_id: str,
    actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """P2-1: full trace detail for one request — the QueryLogRecord plus any
    audit rows sharing the request_id. 404 when the id is absent from the sink.
    Persisted conversations require exact actor/session/request binding.
    (Span-level events stay out of scope until the sink records them;
    do not fabricate spans from aggregates — the frontend already derives its
    display timeline client-side.)"""
    reader = getattr(container.observability_sink, "read_query", None)
    query = (
        reader(request_id=request_id)
        if reader is not None
        else next(
            (
                record
                for record in _read_queries(container, limit=1000)
                if record.request_id == request_id
            ),
            None,
        )
    )
    if query is None:
        raise HTTPException(status_code=404, detail=f"unknown request_id: {request_id}")
    audit = [
        record for record in _read_audit(container, limit=1000) if record.request_id == request_id
    ]
    return {
        "query": _query_payload(query, actor=actor),
        "audit": [record.model_dump(mode="json") for record in audit],
        "conversation": _query_conversation(query, actor=actor, container=container),
    }


@router.get("/bad-candidates")
def bad_candidates(
    limit: int = Query(default=50, ge=1, le=500),
    actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    """P2-2: auto-screen recent queries for bad-case candidates (V1 semantics):
    refused==True, or zero retrieval hits on doc/hybrid routes, or
    latency_ms > 5000. Returns QueryLogRecord dicts + a `candidate_reason`
    field. Read-only — capture into the store stays a human action."""
    candidates: list[dict[str, Any]] = []
    for record in _read_queries(container, limit=1000):
        reason = _candidate_reason(record)
        if reason is None:
            continue
        payload = _query_payload(record, actor=actor)
        payload["candidate_reason"] = reason
        candidates.append(payload)
    return candidates[:limit]


@router.post("/bad-candidates/{request_id}/capture")
def capture_bad_candidate(
    request_id: str,
    payload: BadCandidateCaptureRequest,
    _actor: AuthorizationContext = Depends(require_badcase_manage),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    queries = _read_queries(container, limit=1000)
    record = next((item for item in queries if item.request_id == request_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown request_id: {request_id}")
    reason = _candidate_reason(record)
    if reason is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "not_candidate", "message": "request is not a bad-case candidate"},
        )
    existing = _find_captured_badcase(container.badcase_store, request_id)
    if existing is not None:
        return _badcase_payload(existing)
    captured = container.badcase_store.capture_pending(
        query=_badcase_query(record),
        label=payload.label,
        metadata=_capture_metadata(record, reason=reason, payload=payload),
    )
    return _badcase_payload(captured)


@router.get("/router-report")
def router_report(
    _actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """P2-3: route distribution + refusal rate + per-route p50/p95 over the
    sink window, grouped by day. Pure aggregation of read_queries."""
    records = _read_queries(container, limit=2000)
    return {
        "routes": _route_distribution(records),
        "days": _daily_breakdown(records),
    }


@router.post("/badcases/{case_id}/reject")
def reject_badcase(
    case_id: str,
    _actor: AuthorizationContext = Depends(require_badcase_manage),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """P2-4: mark a pending case rejected (terminal). No isolation check —
    rejecting never touches the frozen eval set."""
    try:
        rejected = container.badcase_store.reject(case_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="badcase not found"
        ) from exc
    except BadCaseNotPending as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "not_pending", "message": str(exc), "status": exc.current_status},
        ) from exc
    return _badcase_payload(rejected)


@router.patch("/badcases/{case_id}/review")
def update_badcase_review(
    case_id: str,
    payload: BadCaseReviewRequest,
    _actor: AuthorizationContext = Depends(require_badcase_manage),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        reviewed = container.badcase_store.update_review(
            case_id,
            label=payload.label,
            metadata=_review_metadata(payload),
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="badcase not found"
        ) from exc
    except BadCaseNotPending as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "not_pending", "message": str(exc), "status": exc.current_status},
        ) from exc
    return _badcase_payload(reviewed)


@router.post("/badcases/{case_id}/promote")
def promote_badcase(
    case_id: str,
    _actor: AuthorizationContext = Depends(require_badcase_manage),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        promoted = container.badcase_store.promote(
            case_id, frozen_eval_texts=_load_frozen_eval_inputs()
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="badcase not found"
        ) from exc
    except BadCaseNotPending as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "not_pending", "message": str(exc), "status": exc.current_status},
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
    return _badcase_payload(promoted)


def _badcase_payload(record: BadCaseRecord) -> dict[str, Any]:
    """Keep the legacy DTO stable without exposing governed reviewer state."""
    payload = record.model_dump(mode="json")
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        public_metadata = dict(metadata)
        public_metadata.pop(BADCASE_REVIEW_METADATA_KEY, None)
        payload["metadata"] = public_metadata
    return payload


# --- P7/P11 skeletons (docs/decisions/p7_p11_execution_plan.md) -----------------


@router.get("/evidence/{request_id}")
def evidence_detail(
    request_id: str,
    actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """P7-2: the persisted evidence pack for one request — what the model
    actually saw, with content_hash/result_hash. 404 unknown request_id.
    Access requires ``system.audit.read``; callers without that capability are
    rejected before this handler executes."""
    store = getattr(container, "evidence_store", None)
    if store is None:
        raise HTTPException(status_code=404, detail=f"unknown request_id: {request_id}")
    pack = store.get(request_id)
    if pack is None:
        raise HTTPException(status_code=404, detail=f"unknown request_id: {request_id}")
    return _evidence_payload(pack, actor=actor)


@router.get("/spans/{request_id}")
def spans_for_request(
    request_id: str,
    _actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> list[dict[str, Any]]:
    """P7-4: real execution-time spans for one request (trace_id ==
    request_id), start-ordered. Empty list when the request predates span
    recording; 404 is NOT used here (spans are optional enrichment, not the
    record of truth — that's the query log)."""
    sink = container.observability_sink
    reader = getattr(sink, "read_request_spans", None) or getattr(sink, "read_spans", None)
    if reader is None:
        return []
    records = {(record.trace_id, record.span_id): record for record in reader(request_id)}
    return [
        record.model_dump(mode="json", exclude={"build_id"} if record.build_id is None else None)
        for record in sorted(records.values(), key=lambda r: r.start_ts)
    ]


@router.get("/export-health")
def export_health(
    _actor: AuthorizationContext = Depends(require_audit_read),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """P11-2: adapter name, last delivery time, failure count, and whether
    the HMAC key is present (boolean only — NEVER echo key material)."""
    raise _not_implemented("P11-2")


def _read_queries(container: Container, *, limit: int) -> list[QueryLogRecord]:
    sink = container.observability_sink
    reader = getattr(sink, "read_queries", None)
    if reader is None:
        return []
    return sorted(reader(limit=limit), key=lambda record: record.ts, reverse=True)


def _read_audit(container: Container, *, limit: int) -> list[AuditRecord]:
    sink = container.observability_sink
    reader = getattr(sink, "read_audit", None)
    if reader is None:
        return []
    return list(reader(limit=limit))


def _query_conversation(
    record: QueryLogRecord,
    *,
    actor: AuthorizationContext,
    container: Container,
) -> dict[str, str] | None:
    """Resolve the exact persisted turn without weakening the owned-session port."""
    if not LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(actor):
        return None
    store = getattr(container, "session_message_store", None)
    if store is None or not record.actor_id or not record.session_id:
        return None
    try:
        messages = store.list_messages(
            session_id=record.session_id,
            actor_id=record.actor_id,
            limit=1000,
        )
    except SessionNotFound:
        return None
    scoped = [
        message
        for message in messages
        if message.session_id == record.session_id and message.actor_id == record.actor_id
    ]
    answers = [
        message
        for message in scoped
        if message.role == "assistant" and message.request_id == record.request_id
    ]
    if len(answers) != 1 or answers[0].ordinal is None:
        return None
    answer = answers[0]
    questions = [
        message
        for message in scoped
        if message.role == "user" and message.ordinal == answer.ordinal - 1
    ]
    if len(questions) != 1:
        return None
    answer_text = answer.content
    if not answer_text.strip():
        view = (answer.structured_result or {}).get("answer_view_model")
        if isinstance(view, dict):
            answer_text = answer_view_text(view)
    return {"question": questions[0].content, "answer": answer_text}


def _query_payload(
    record: QueryLogRecord,
    *,
    actor: AuthorizationContext,
) -> dict[str, Any]:
    payload = record.model_dump(mode="json")
    if actor is None or not LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(actor):
        payload["answer_preview"] = "[restricted]"
        payload["standalone_query"] = "[restricted]"
    return payload


def _evidence_payload(
    pack: dict[str, Any],
    *,
    actor: AuthorizationContext,
) -> dict[str, Any]:
    payload = dict(pack)
    payload["items"] = [dict(item) for item in pack.get("items", [])]
    if actor is not None and LEGACY_AUTHORIZATION_POLICY.can_read_restricted_observability(actor):
        return payload
    payload["standalone_query"] = "[restricted]"
    for item in payload["items"]:
        if "preview_text" in item:
            item["preview_text"] = "[restricted]"
    return payload


def _candidate_reason(record: QueryLogRecord) -> str | None:
    if EVIDENCE_ANSWER_CONTRADICTION in record.reason_codes:
        return "evidence_answer_conflict"
    if record.refused:
        return "refused"
    total_hits = record.table_fact_hits + record.vector_hits + record.rerank_hits
    if record.route in _HIT_SENSITIVE_ROUTES and total_hits == 0:
        return "no_hits"
    if record.latency_ms > _CANDIDATE_LATENCY_MS:
        return "slow"
    return None


def _find_captured_badcase(store: Any, request_id: str) -> Any | None:
    for record in store.list():
        if record.metadata.get("source_request_id") == request_id:
            return record
    return None


def _badcase_query(record: QueryLogRecord) -> str:
    return record.standalone_query.strip() or record.answer_preview.strip() or record.request_id


def _capture_metadata(
    record: QueryLogRecord,
    *,
    reason: str,
    payload: BadCandidateCaptureRequest,
) -> dict[str, Any]:
    metadata = {
        "source_request_id": record.request_id,
        "candidate_reason": reason,
        "route": record.route,
        "query_type": record.query_type,
        "kb_id": record.kb_id,
        "db_query_id": record.db_query_id,
        "latency_ms": record.latency_ms,
        "table_fact_hits": record.table_fact_hits,
        "vector_hits": record.vector_hits,
        "rerank_hits": record.rerank_hits,
        "refused": record.refused,
        "reason_codes": list(record.reason_codes),
        "answer_preview": record.answer_preview,
        "query_missing_from_log": not bool(record.standalone_query.strip()),
    }
    metadata.update(_review_metadata(payload))
    return metadata


def _review_metadata(payload: BadCandidateCaptureRequest | BadCaseReviewRequest) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if payload.target_module is not None:
        metadata["target_module"] = payload.target_module
    if payload.expected_answer is not None:
        metadata["expected_answer"] = payload.expected_answer
    if payload.note is not None:
        metadata["review_note"] = payload.note
    return metadata


def _route_distribution(records: list[QueryLogRecord]) -> list[dict[str, Any]]:
    by_route: dict[str, list[QueryLogRecord]] = {}
    for record in records:
        by_route.setdefault(record.route, []).append(record)
    total = len(records)
    result: list[dict[str, Any]] = []
    for route in sorted(by_route):
        items = by_route[route]
        latencies = sorted(item.latency_ms for item in items)
        refused_count = sum(1 for item in items if item.refused)
        result.append(
            {
                "route": route,
                "count": len(items),
                "share": round(len(items) / total, 4) if total else 0.0,
                "refusal_rate": round(refused_count / len(items), 4) if items else 0.0,
                "p50_ms": _percentile(latencies, 0.5),
                "p95_ms": _percentile(latencies, 0.95),
            }
        )
    return result


def _daily_breakdown(records: list[QueryLogRecord]) -> list[dict[str, Any]]:
    by_day: dict[str, list[QueryLogRecord]] = {}
    for record in records:
        by_day.setdefault(record.ts[:10], []).append(record)
    result: list[dict[str, Any]] = []
    for day in sorted(by_day):
        items = by_day[day]
        refused_count = sum(1 for item in items if item.refused)
        result.append(
            {
                "date": day,
                "count": len(items),
                "refusal_rate": round(refused_count / len(items), 4) if items else 0.0,
            }
        )
    return result


def _percentile(sorted_values: list[int], fraction: float) -> int:
    if not sorted_values:
        return 0
    index = max(math.ceil(len(sorted_values) * fraction) - 1, 0)
    return int(sorted_values[index])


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
