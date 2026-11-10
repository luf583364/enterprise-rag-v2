"""Inspect or request collection of one exact knowledge-base Release."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url

from app.application.knowledge_base.knowledge_base_retention_service import (
    KnowledgeBaseGcExecutionV1,
    KnowledgeBaseGcPlanV1,
    KnowledgeBaseRetentionError,
    KnowledgeBaseRetentionService,
)
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_retention_store import (
    SqliteKnowledgeBaseRetentionStore,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        required=True,
        type=_existing_sqlite_url,
        help="explicit SQLite URL; no application default is consulted",
    )
    parser.add_argument("--kb-id", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument(
        "--request-retention-hours",
        type=_positive_hours,
        default=24,
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="request collection; this build refuses unless a server collector is wired",
    )
    parser.add_argument("--expected-plan-hash")
    parser.add_argument("--actor-id")
    parser.add_argument("--reason")
    return parser


def _existing_sqlite_url(value: str) -> str:
    try:
        parsed = make_url(value)
    except Exception as exc:
        raise argparse.ArgumentTypeError("database URL is invalid") from exc
    if parsed.get_backend_name() != "sqlite" or not parsed.database:
        raise argparse.ArgumentTypeError("an explicit SQLite database URL is required")
    if parsed.database != ":memory:" and not Path(parsed.database).is_file():
        raise argparse.ArgumentTypeError("the explicit SQLite database file does not exist")
    return value


def _positive_hours(value: str) -> int:
    try:
        hours = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("request retention hours must be an integer") from exc
    if not 24 <= hours <= 87_600:
        raise argparse.ArgumentTypeError("request retention hours must be between 24 and 87600")
    return hours


def _service(database_url: str, *, request_retention_hours: int) -> KnowledgeBaseRetentionService:
    # No init_db(): a typo must never create/upgrade a database as a side effect
    # of a retention inspection.
    sessions = make_session_factory(make_engine(database_url))
    return KnowledgeBaseRetentionService(
        SqliteKnowledgeBaseRetentionStore(sessions),
        request_retention_window=timedelta(hours=request_retention_hours),
        collector=None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.execute:
        missing = [
            flag
            for flag, value in (
                ("--expected-plan-hash", args.expected_plan_hash),
                ("--actor-id", args.actor_id),
                ("--reason", args.reason),
            )
            if not value
        ]
        if missing:
            parser.error("--execute requires " + ", ".join(missing))
    elif any((args.expected_plan_hash, args.actor_id, args.reason)):
        parser.error("execute-only arguments require --execute")
    try:
        service = _service(
            args.database_url,
            request_retention_hours=args.request_retention_hours,
        )
        if not args.execute:
            plan = service.inspect(kb_id=args.kb_id, release_id=args.release_id)
            print(json.dumps(_dry_run_payload(plan), ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        result = service.execute(
            kb_id=args.kb_id,
            release_id=args.release_id,
            expected_plan_hash=args.expected_plan_hash,
            actor_id=args.actor_id,
            reason=args.reason,
        )
        print(json.dumps(_execution_payload(result), ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if result.outcome in {"collector_acknowledged", "already_acknowledged"} else 2
    except KnowledgeBaseRetentionError as exc:
        print(json.dumps({"error": exc.code}, sort_keys=True), file=sys.stderr)
        return 2
    except Exception:
        print(json.dumps({"error": "KNOWLEDGE_BASE_GC_OPERATION_FAILED"}), file=sys.stderr)
        return 2


def _dry_run_payload(plan: KnowledgeBaseGcPlanV1) -> dict[str, Any]:
    return {
        "schema_version": "knowledge-base-gc-cli-result.v1",
        "mode": "dry_run",
        "eligible": plan.eligible,
        "plan_hash": plan.plan_hash,
        "physical_deletion_performed": False,
        "plan": plan.model_dump(mode="json"),
    }


def _execution_payload(result: KnowledgeBaseGcExecutionV1) -> dict[str, Any]:
    return {
        "schema_version": "knowledge-base-gc-cli-result.v1",
        "mode": "execute",
        "outcome": result.outcome,
        "audit_recorded": result.audit_recorded,
        "physical_deletion_performed": result.physical_deletion_performed,
        "plan_hash": result.plan.plan_hash,
        "plan": result.plan.model_dump(mode="json"),
    }


if __name__ == "__main__":
    raise SystemExit(main())
