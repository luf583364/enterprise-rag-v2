"""Dry-run/apply repair for stale ingestion rows with active vector evidence."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.application.bootstrap.container import Container  # noqa: E402
from app.application.ingestion.ingestion_status_reconciliation import (  # noqa: E402
    reconcile_stale_ingestion_jobs,
)
from app.core.config import get_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile stale working ingestion jobs that already have active chunks."
    )
    parser.add_argument("--apply", action="store_true", help="persist repairs; default is dry-run")
    parser.add_argument(
        "--stale-minutes",
        type=int,
        default=10,
        help="minimum age of the unchanged working status",
    )
    args = parser.parse_args()
    if args.stale_minutes < 1:
        parser.error("--stale-minutes must be at least 1")

    settings = get_settings()
    if settings.persistence_backend != "sqlite":
        raise SystemExit("status reconciliation requires PERSISTENCE_BACKEND=sqlite")

    container = Container()
    repairs = reconcile_stale_ingestion_jobs(
        job_store=container.jobs,
        vector_store=container.vector_store,
        index_registry=container.index_registry,
        default_collection=container.collection,
        apply=args.apply,
        stale_after=timedelta(minutes=args.stale_minutes),
    )
    print(
        json.dumps(
            {
                "mode": "apply" if args.apply else "dry-run",
                "repair_count": len(repairs),
                "repairs": [repair.model_dump(mode="json") for repair in repairs],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
