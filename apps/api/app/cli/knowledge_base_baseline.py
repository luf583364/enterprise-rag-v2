"""Validate or apply one explicitly reviewed legacy knowledge-base baseline plan."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.application.knowledge_base.knowledge_base_baseline_service import (
    KnowledgeBaseBaselineService,
)
from app.core.config import get_settings
from app.domain.knowledge_base.baseline import (
    BaselineImportPlanV1,
    KnowledgeBaseBaselineError,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_knowledge_base_baseline_source import (
    SqliteLegacyKnowledgeBaseBaselineSource,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.infrastructure.storage.file_store import FileStore

_PLAN_ENVELOPE_SCHEMA = "knowledge-base-baseline-plan-envelope.v1"
_MAX_PLAN_BYTES = 2 * 1024 * 1024
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="inspect one KB without writing")
    validate.add_argument("--kb-id", required=True)
    validate.add_argument("--output", type=Path)
    apply = commands.add_parser("apply", help="apply one exact reviewed plan")
    apply.add_argument("--plan", required=True, type=Path)
    apply.add_argument("--expected-plan-hash", required=True, type=_plan_hash)
    return parser


def _plan_hash(value: str) -> str:
    if _SHA256_RE.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("expected a lowercase SHA-256 plan hash")
    return value


def _plan_payload(plan: BaselineImportPlanV1) -> dict[str, Any]:
    return {
        "schema_version": _PLAN_ENVELOPE_SCHEMA,
        "plan_hash": plan.plan_hash,
        "plan": plan.model_dump(mode="json"),
    }


def _load_plan(path: Path) -> BaselineImportPlanV1:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_PLAN_BYTES:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except KnowledgeBaseBaselineError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID") from exc
    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "plan_hash",
        "plan",
    }:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID")
    if payload["schema_version"] != _PLAN_ENVELOPE_SCHEMA:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID")
    try:
        plan = BaselineImportPlanV1.model_validate(payload["plan"])
    except ValueError as exc:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID") from exc
    if payload["plan_hash"] != plan.plan_hash:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_CONFLICT")
    return plan


def _write_plan(path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(encoded)
        except FileExistsError:
            if not path.is_file() or path.read_text(encoding="utf-8") != encoded:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_CONFLICT")
    except KnowledgeBaseBaselineError:
        raise
    except (OSError, UnicodeError) as exc:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_PLAN_FILE_INVALID") from exc


def _service() -> KnowledgeBaseBaselineService:
    settings = get_settings()
    if settings.persistence_backend != "sqlite":
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SQLITE_REQUIRED")
    engine = make_engine(settings.database_url)
    init_db(engine)
    sessions = make_session_factory(engine)
    files = FileStore()
    return KnowledgeBaseBaselineService(
        source=SqliteLegacyKnowledgeBaseBaselineSource(sessions, files),
        blobs=files,
        store=SqliteKnowledgeBaseVersionStore(sessions),
        now=lambda: datetime.now(UTC),
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        service = _service()
        if args.command == "validate":
            plan = service.inspect(args.kb_id)
            payload = _plan_payload(plan)
            if args.output is not None:
                _write_plan(args.output, payload)
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        plan = _load_plan(args.plan)
        content = service.apply(plan, expected_plan_hash=args.expected_plan_hash)
        print(
            json.dumps(
                {
                    "schema_version": "knowledge-base-baseline-apply-result.v1",
                    "kb_id": content.kb_id,
                    "plan_hash": plan.plan_hash,
                    "content_version_id": content.content_version_id,
                    "document_count": len(content.manifest),
                    "status": content.status,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    except KnowledgeBaseBaselineError as exc:
        print(json.dumps({"error": exc.code}, sort_keys=True), file=sys.stderr)
        return 2
    except Exception:
        print(
            json.dumps({"error": "KNOWLEDGE_BASE_BASELINE_OPERATION_FAILED"}, sort_keys=True),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
