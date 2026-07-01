"""P5 shadow-mode sample capture + V1/V2 comparison report.

Usage:
- Capture V1 baseline by checking out/running `v1-baseline`, then:
  `python scripts/maintenance/shadow_compare.py capture --source v1 --base-url http://...`
- Capture V2 mirrored/frozen requests without serving users:
  `python scripts/maintenance/shadow_compare.py capture --source v2 --base-url http://...`
- Compare:
  `python scripts/maintenance/shadow_compare.py compare --v1-samples ... --v2-samples ...`

The live shadow deployment should mirror requests to V2 out-of-band; this script
only records samples and writes the release gate report.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any
from urllib import request
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
API_PATH = ROOT / "apps" / "api"
if str(API_PATH) not in sys.path:
    sys.path.insert(0, str(API_PATH))

from app.application.shadow_compare import (  # noqa: E402
    ShadowSample,
    compare,
    write_markdown_report,
)

DEFAULT_CASES = ROOT / "tests" / "evaluation" / "regression_cases_v2.jsonl"
DEFAULT_REPORT = ROOT / "docs" / "release" / "v1_v2_comparison.md"


def capture_samples(
    *,
    source: str,
    base_url: str,
    cases_path: Path,
    out_path: Path,
    limit: int | None = None,
    timeout: float = 20.0,
) -> None:
    samples: list[ShadowSample] = []
    for index, case in enumerate(_load_cases(cases_path), start=1):
        if limit is not None and len(samples) >= limit:
            break
        payload = {
            "message": case["input"],
            "session_id": f"shadow-{source}-{case['id']}",
            "history": case.get("context", []),
            "stream": False,
        }
        started = time.monotonic()
        body = _post_json(f"{base_url.rstrip('/')}/api/chat", payload, timeout=timeout)
        latency_ms = int((time.monotonic() - started) * 1000)
        samples.append(
            _sample_from_response(case, body, source=source, index=index, latency_ms=latency_ms)
        )
    _write_jsonl(out_path, samples)


def compare_samples(v1_samples: Path, v2_samples: Path, out_path: Path) -> None:
    v1_by_id = {sample.request_id: sample for sample in _read_samples(v1_samples)}
    comparisons = [compare(v2, v1_by_id.get(v2.request_id)) for v2 in _read_samples(v2_samples)]
    write_markdown_report(comparisons, out_path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser("capture", help="capture ShadowSample JSONL from an endpoint")
    capture.add_argument("--source", choices=["v1", "v2"], required=True)
    capture.add_argument("--base-url", required=True)
    capture.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    capture.add_argument("--out", type=Path, required=True)
    capture.add_argument("--limit", type=int, default=None)
    capture.add_argument("--timeout", type=float, default=20.0)

    cmp = sub.add_parser("compare", help="compare V1/V2 ShadowSample JSONL")
    cmp.add_argument("--v1-samples", type=Path, required=True)
    cmp.add_argument("--v2-samples", type=Path, required=True)
    cmp.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "capture":
        capture_samples(
            source=args.source,
            base_url=args.base_url,
            cases_path=args.cases,
            out_path=args.out,
            limit=args.limit,
            timeout=args.timeout,
        )
        print(f"shadow_compare: wrote {args.out}")
    elif args.command == "compare":
        compare_samples(args.v1_samples, args.v2_samples, args.out)
        print(f"shadow_compare: wrote {args.out}")


def _load_cases(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def _post_json(url: str, payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"POST {url} failed: {exc.code} {body}") from exc


def _sample_from_response(
    case: dict[str, Any],
    body: dict[str, Any],
    *,
    source: str,
    index: int,
    latency_ms: int,
) -> ShadowSample:
    citations = body.get("citations") or body.get("sources") or []
    answer = str(body.get("answer") or body.get("message") or "")
    del index
    return ShadowSample(
        request_id=str(case["id"]),
        session_id=f"shadow-{source}-{case['id']}",
        query=str(case["input"]),
        route=str(body.get("route") or body.get("query_type") or ""),
        citation_count=len(citations) if isinstance(citations, list) else 0,
        latency_ms=latency_ms,
        refused=not bool(answer.strip()),
    )


def _write_jsonl(path: Path, samples: list[ShadowSample]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(sample.model_dump_json() for sample in samples)
    path.write_text(f"{text}\n" if text else "", encoding="utf-8")


def _read_samples(path: Path) -> list[ShadowSample]:
    return [
        ShadowSample.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


if __name__ == "__main__":
    main()
