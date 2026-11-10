"""Recover missing diagnostic records from completed, actor-owned server turns.

Dry-run is the default. Stop the API before --apply so the append-only diagnostic
file has one writer. The conversation database is always opened read-only; existing
log records are never rewritten. Unknown runtime measurements remain explicitly
marked unavailable and must not enter latency statistics.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.application.observability.query_log_stream import answer_view_text  # noqa: E402
from app.domain.agent_run.answer_view_model import AnswerViewModelV1  # noqa: E402
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2  # noqa: E402
from app.domain.observability.models import QueryLogRecord  # noqa: E402
from pydantic import ValidationError  # noqa: E402


def _answer_text(content: str, structured: str | None, request_id: str) -> str:
    if content.strip():
        return content
    try:
        payload = json.loads(structured or "null")
        if (
            not isinstance(payload, dict)
            or payload.get("version") != "message-structured-result.v2"
        ):
            return ""
        view = payload.get("answer_view_model")
        if not isinstance(view, dict) or view.get("request_id") != request_id:
            return ""
        model = {
            "answer-view-model.v1": AnswerViewModelV1,
            "answer-view-model.v2": AnswerViewModelV2,
        }.get(view.get("schema_version"))
        if model is None:
            return ""
        verified_view = model.model_validate(view)
        return answer_view_text(verified_view.model_dump(mode="json"))
    except (ValueError, ValidationError):
        return ""


def recovery_candidates(database: Path) -> tuple[list[QueryLogRecord], dict[str, int]]:
    """Only adjacent, complete server messages with consistent owners qualify."""
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        # Count across ALL assistant rows: a reused request ID is ambiguous even
        # if only one of its rows passes the completion/ownership checks below.
        request_counts = dict(
            db.execute(
                "SELECT request_id, COUNT(*) FROM chat_messages WHERE role='assistant' "
                "AND request_id IS NOT NULL GROUP BY request_id"
            ).fetchall()
        )
        rows = db.execute("""
            SELECT a.request_id, a.created_at, a.content AS answer,
                   a.structured_result_json, a.session_id, a.actor_id,
                   q.content AS question, u.username, u.display_name, u.department
            FROM chat_messages a
            JOIN chat_sessions s ON s.session_id=a.session_id
            JOIN chat_messages q ON q.session_id=a.session_id AND q.ordinal=a.ordinal-1
            LEFT JOIN users u ON u.user_id=a.actor_id
            WHERE a.role='assistant' AND q.role='user'
              AND a.delivery_status='complete' AND q.delivery_status='complete'
              AND a.actor_id=s.owner_actor_id AND q.actor_id=s.owner_actor_id
              AND a.actor_id IS NOT NULL AND a.actor_id!=''
              AND a.request_id IS NOT NULL AND a.request_id!=''
              AND (q.request_id IS NULL OR q.request_id=a.request_id)
            ORDER BY a.created_at, a.request_id
        """).fetchall()
    pair_counts = Counter(row["request_id"] for row in rows)
    skipped = {"ambiguous_pairs": 0, "empty_answers": 0}
    records = []
    for row in rows:
        request_id = row["request_id"]
        if request_counts[request_id] != 1 or pair_counts[request_id] != 1:
            skipped["ambiguous_pairs"] += 1
            continue
        answer = _answer_text(row["answer"], row["structured_result_json"], request_id)
        if not answer.strip():
            skipped["empty_answers"] += 1
            continue
        records.append(
            QueryLogRecord(
                request_id=request_id,
                ts=row["created_at"],
                session_id=row["session_id"],
                actor_id=row["actor_id"],
                actor_username=row["username"],
                actor_display_name=row["display_name"],
                actor_department=row["department"],
                record_source="session_history",
                route="historical",
                query_type="recovered_conversation",
                latency_ms=0,
                reason_codes=[
                    "RECOVERED_FROM_SESSION_HISTORY",
                    "RUNTIME_METRICS_UNAVAILABLE",
                ],
                standalone_query=row["question"],
                answer_preview=answer,
            )
        )
    return records, skipped


def recover(
    database: Path, log_file: Path, *, apply: bool = False
) -> dict[str, int | bool]:
    candidates, skipped = recovery_candidates(database)
    existing = log_file.read_bytes() if log_file.exists() else b""
    existing_ids = set()
    for line in existing.decode("utf-8").splitlines():
        if not line.strip():
            continue
        # Fail closed on malformed history instead of guessing which IDs exist.
        payload = json.loads(line)
        if not isinstance(payload, dict) or not isinstance(
            payload.get("request_id"), str
        ):
            raise ValueError("existing diagnostic log has an invalid record")
        existing_ids.add(payload["request_id"])
    missing = [record for record in candidates if record.request_id not in existing_ids]
    if apply and missing:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        # Verify the file did not change during the read-only planning phase.
        current = log_file.read_bytes() if log_file.exists() else b""
        if current != existing:
            raise RuntimeError("diagnostic log changed; stop the API and retry")
        suffix = b"\n" if existing and not existing.endswith(b"\n") else b""
        suffix += "".join(record.model_dump_json() + "\n" for record in missing).encode(
            "utf-8"
        )
        with log_file.open("ab") as output:
            output.write(suffix)
    return {
        "apply": apply,
        "eligible_pairs": len(candidates),
        "already_recorded": len(candidates) - len(missing),
        "missing_records": len(missing),
        "appended": len(missing) if apply else 0,
        **skipped,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=REPO_ROOT / "data" / "app.db")
    parser.add_argument(
        "--log-file",
        type=Path,
        default=REPO_ROOT / "logs" / "query_log" / "queries.jsonl",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="append missing records; stop the API first",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        summary = recover(args.database, args.log_file, apply=args.apply)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        # Never echo malformed rows, stored content or database values.
        raise SystemExit(
            f"Recovery aborted ({type(exc).__name__}); no database writes performed."
        ) from None
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
