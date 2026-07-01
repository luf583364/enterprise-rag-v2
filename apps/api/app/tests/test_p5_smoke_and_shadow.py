from pathlib import Path
import sys

ROOT = Path(__file__).parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.application.shadow_compare import (  # noqa: E402
    ShadowSample,
    compare,
    write_markdown_report,
)

import scripts.maintenance.smoke_test as smoke_test  # noqa: E402


def test_smoke_test_checks_health_chat_sse_and_citation_safety(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_json(method: str, url: str, payload=None, timeout: float = 10.0):
        del payload, timeout
        calls.append((method, url))
        if url.endswith("/healthz"):
            return {"status": "ok"}
        return {
            "answer": "ok",
            "route": "chat",
            "request_id": "r1",
            "citations": [
                {
                    "citation_id": "c1",
                    "source_type": "chunk",
                    "file_id": "f1",
                    "file_name": "doc.pdf",
                    "page": 1,
                    "table_id": None,
                    "score": 0.9,
                    "source_span": "page:1",
                    "preview_text": "safe",
                }
            ],
        }

    def fake_sse(url: str, payload, timeout: float = 10.0):
        del url, payload, timeout
        return [
            {"type": "start", "request_id": "r1", "session_id": "s1"},
            {"type": "answer_delta", "content": "first"},
            {"type": "citations", "items": []},
            {"type": "done", "request_id": "r1", "latency_ms": 1},
        ]

    monkeypatch.setattr(smoke_test, "_request_json", fake_json)
    monkeypatch.setattr(smoke_test, "_request_sse", fake_sse)

    smoke_test.run_smoke_test("http://example.test", message="hello")

    assert calls == [
        ("GET", "http://example.test/healthz"),
        ("POST", "http://example.test/api/chat"),
    ]


def test_smoke_test_rejects_path_leaking_citations(monkeypatch):
    def fake_json(method: str, url: str, payload=None, timeout: float = 10.0):
        del method, payload, timeout
        if url.endswith("/healthz"):
            return {"status": "ok"}
        return {"answer": "ok", "request_id": "r1", "citations": []}

    monkeypatch.setattr(smoke_test, "_request_json", fake_json)
    monkeypatch.setattr(
        smoke_test,
        "_request_sse",
        lambda *args, **kwargs: [
            {"type": "start", "request_id": "r1", "session_id": "s1"},
            {"type": "answer_delta", "content": "first"},
            {
                "type": "citations",
                "items": [
                    {
                        "citation_id": "c1",
                        "source_type": "chunk",
                        "preview_text": r"E:\secret\raw.pdf",
                    }
                ],
            },
            {"type": "done", "request_id": "r1", "latency_ms": 1},
        ],
    )

    try:
        smoke_test.run_smoke_test("http://example.test")
    except AssertionError as exc:
        assert "path-like citation leak" in str(exc)
    else:  # pragma: no cover - assertion required
        raise AssertionError("expected smoke test to reject path leak")


def test_shadow_report_writer_persists_summary_and_regressions(tmp_path: Path):
    good = compare(
        ShadowSample(request_id="r1", query="q1", route="doc", citation_count=2, latency_ms=50),
        ShadowSample(request_id="r1", query="q1", route="doc", citation_count=2, latency_ms=70),
    )
    bad = compare(
        ShadowSample(request_id="r2", query="q2", route="chat", citation_count=0, latency_ms=80),
        ShadowSample(request_id="r2", query="q2", route="doc", citation_count=1, latency_ms=60),
    )

    target = tmp_path / "v1_v2_comparison.md"
    write_markdown_report([good, bad], target)

    text = target.read_text(encoding="utf-8")
    assert "| total requests | 2 |" in text
    assert "| regressed | 1 (gate: 0) |" in text
    assert "r2" in text
