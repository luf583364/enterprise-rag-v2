"""Inspect an explicit run directory or materialize exact runs for offline rollback."""

import argparse
from collections import Counter
import json
from pathlib import Path

from app.infrastructure.storage.bounded_agent_runs import AgentRunStore


def existing_directory(value):
    path = Path(value).resolve()
    if not path.is_dir():
        raise argparse.ArgumentTypeError("an explicit existing run directory is required")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=existing_directory)
    parser.add_argument("--materialize-run-id", action="append", default=[])
    parser.add_argument(
        "--offline",
        action="store_true",
        help="confirm all writers using this directory are stopped",
    )
    args = parser.parse_args(argv)
    if bool(args.materialize_run_id) != args.offline:
        parser.error("materialization requires exact run IDs and --offline together")
    store = AgentRunStore(args.root)
    if args.materialize_run_id:
        # Validate every target before writing any; no implicit all-runs mutation.
        for run_id in args.materialize_run_id:
            store.read(run_id)
        result = []
        for run_id in args.materialize_run_id:
            state = store.materialize(run_id)
            result.append(
                {
                    "run_id": run_id,
                    "event_count": len(state["events"]),
                    "layout": "legacy-state-json",
                }
            )
        print(json.dumps({"materialized": result}))
        return 0
    statuses, layouts = Counter(), Counter()
    event_count = disk_bytes = runs = 0
    oldest = None
    for manifest in args.root.glob("*/state.json"):
        stored = json.loads(manifest.read_text(encoding="utf-8"))
        if "storage_version" in stored:
            state, journal = store._unpack(stored)
            layouts[stored["storage_version"]] += 1
            event_count += journal["count"]
        else:
            state = stored
            layouts["legacy-state-json"] += 1
            event_count += len(state["events"])
        runs += 1
        statuses[state["status"]] += 1
        oldest = state["created_at"] if oldest is None else min(oldest, state["created_at"])
        disk_bytes += sum(
            path.stat().st_size for path in manifest.parent.iterdir() if path.is_file()
        )
    print(
        json.dumps(
            {
                "runs": runs,
                "events": event_count,
                "disk_bytes": disk_bytes,
                "statuses": statuses,
                "layouts": layouts,
                "oldest_created_at": oldest,
                "retention_policy": "not configured; no deletion performed",
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
