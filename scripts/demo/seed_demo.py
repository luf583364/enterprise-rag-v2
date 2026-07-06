"""Demo-data seeder — fixes the 2026-07-06 experiment-platform validation as
the standing showcase dataset.

Two idempotent steps (both by default, or pick one):

1. corpus  — against a RUNNING API (default http://127.0.0.1:5100): create KB
   `pdf` and upload the 3-file carbon-fiber corpus with the exact UTF-8 names
   the relevance annotations (tests/evaluation/retrieval_cases_v1.jsonl) are
   keyed on. Files already present (by name) are skipped, so re-running never
   duplicates. File bytes are read from --corpus-dir (default
   .tmp/experiment_baseline/, originals live in C:/Users/19161/Desktop/碳纤维/).

2. runs    — insert the frozen matrix results (experiment_runs_2026-07-06.json,
   8 runs: top_k 5/10/30 × reranker none/bge-reranker-v2-m3, 2 repeats each)
   straight into the configured experiment store. These are REAL recorded runs
   (produced live on 2026-07-06), fixed as showcase data — not fabrications.
   Requires PERSISTENCE_BACKEND=sqlite; refuses under memory because the rows
   would die with this script's process. Existing run ids are skipped.

Usage (from repo root, api venv):
    apps/api/.venv/Scripts/python.exe scripts/demo/seed_demo.py [corpus|runs]
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = _REPO_ROOT / "apps" / "api"
RUNS_FIXTURE = Path(__file__).parent / "experiment_runs_2026-07-06.json"
DEFAULT_CORPUS_DIR = _REPO_ROOT / ".tmp" / "experiment_baseline"
BASE = "http://127.0.0.1:5100"
KB_ID = "pdf"

CORPUS_FILES = [
    ("report.pdf", "2503282024年全球碳纤维复合材料市场报告.pdf", "application/pdf"),
    (
        "report.docx",
        "2503282024年全球碳纤维复合材料市场报告.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    (
        "benchmark.xlsx",
        "AAA碳纤维性能对标.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
]


def _ensure_api_import_path() -> None:
    if str(API_ROOT) not in sys.path:
        sys.path.insert(0, str(API_ROOT))


def _api_key() -> str:
    _ensure_api_import_path()
    from app.core.config import get_settings

    return get_settings().api_key


def _api(path: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 600):
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"X-API-Key": _api_key(), **(headers or {})},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _multipart(fields: dict, file_name: str, content: bytes, content_type: str):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    header = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{file_name}"\r\nContent-Type: {content_type}\r\n\r\n'
    ).encode("utf-8")
    parts.append(header + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def seed_corpus(corpus_dir: Path) -> None:
    if not corpus_dir.exists():
        raise SystemExit(
            f"corpus dir missing: {corpus_dir}\n"
            "copy the 3 originals from C:/Users/19161/Desktop/碳纤维/ "
            "(2503282024年全球碳纤维复合材料市场报告.pdf/.docx + AAA碳纤维性能对标.xlsx) "
            "as report.pdf / report.docx / benchmark.xlsx"
        )
    try:
        _api("/api/admin/kb", json.dumps({"kb_id": KB_ID, "name": "测试"}).encode(), {"Content-Type": "application/json"})
        print(f"kb {KB_ID}: created")
    except urllib.error.HTTPError as exc:
        print(f"kb {KB_ID}: HTTP {exc.code} (already exists is fine)")

    present = {f["filename"] for f in _api(f"/api/admin/kb/{KB_ID}/files")}
    for local, remote_name, ctype in CORPUS_FILES:
        if remote_name in present:
            print(f"{remote_name}: already present, skipped")
            continue
        payload, content_type = _multipart(
            {"async_mode": "false"}, remote_name, (corpus_dir / local).read_bytes(), ctype
        )
        t0 = time.time()
        job = _api(f"/api/knowledge-bases/{KB_ID}/documents", payload, {"Content-Type": content_type})
        print(f"{remote_name}: {job['status']} ({time.time() - t0:.0f}s)")

    stored = {f["filename"] for f in _api(f"/api/admin/kb/{KB_ID}/files")}
    expected = {name for _, name, _ in CORPUS_FILES}
    if not expected <= stored:
        raise SystemExit(f"corpus incomplete: missing {expected - stored}")
    print("corpus ok: annotation file names all present")


def seed_runs() -> None:
    _ensure_api_import_path()
    from app.core.config import get_settings
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.experiment_store import SqliteExperimentStore
    from app.schemas.console import ExperimentRun

    settings = get_settings()
    if settings.persistence_backend != "sqlite":
        raise SystemExit(
            "PERSISTENCE_BACKEND is not sqlite — seeded runs would vanish with this "
            "process. Set PERSISTENCE_BACKEND=sqlite in the root .env first."
        )
    engine = make_engine(settings.database_url)
    init_db(engine)
    store = SqliteExperimentStore(make_session_factory(engine))

    records = json.loads(RUNS_FIXTURE.read_text(encoding="utf-8"))
    inserted = skipped = 0
    for record in records:
        run = ExperimentRun.model_validate(record)
        if store.get(run.id) is not None:
            skipped += 1
            continue
        store.add(run)
        inserted += 1
    print(f"runs: {inserted} inserted, {skipped} already present ({settings.database_url})")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    corpus_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_CORPUS_DIR
    if step in ("all", "corpus"):
        seed_corpus(corpus_dir)
    if step in ("all", "runs"):
        seed_runs()
