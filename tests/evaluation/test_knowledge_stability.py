"""Offline checks for the automatic-selection repeat runner."""

from collections import Counter
from copy import deepcopy
import json
import sys

import httpx
import pytest

from scripts.evaluation import run_knowledge_stability as runner


def test_plan_does_not_start_api_or_require_account(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["stability", "--method", "cloud"])
    monkeypatch.setattr(runner, "verify_local_source", lambda _: pytest.fail("network attempted"))
    runner.main()
    runs = list(runner.schedule(5))
    assert len(runs) == 40
    assert Counter((mode, key) for mode, _, key in runs) == {
        (mode, key): 5 for mode in ("fresh", "continuous") for key in runner.QUESTIONS
    }
    continuous = [key for mode, _, key in runs if mode == "continuous"]
    assert any(left == right for left, right in zip(continuous, continuous[1:]))


@pytest.mark.parametrize("auto", [True, False])
def test_expected_library_does_not_force_scope_during_repetition(auto):
    sent = []

    def transport(request):
        if request.url.path.endswith("memory-capability"):
            return httpx.Response(200, json={"session_id": "s", "mode": "primary",
                                            "turn_state": "ready", "session_revision": 0})
        sent.append(json.loads(request.content))
        return httpx.Response(400, json={"detail": "STOP"})

    session = {"session_id": "s", "network_binding": {"revision": 1, "answer_method": "cloud"}}
    row = {"question": "请查询", "expected_kb_ids": ["example"], "attachment": None, "fresh_session": True}
    with httpx.Client(transport=httpx.MockTransport(transport), base_url="http://127.0.0.1") as client:
        with pytest.raises(runner.baseline.Blocked):
            runner.baseline.send(client, session, row, automatic_scope=auto)
    payload, = sent
    assert payload["message"] == row["question"] and row["expected_kb_ids"] == ["example"]
    if auto:
        assert "resource_ids" not in payload and "resource_scope_mode" not in payload
    else:
        assert payload["resource_ids"] == ["example"] and payload["resource_scope_mode"] == "scoped"


def test_comparison_ignores_opaque_ids_but_detects_values_units_and_source_swaps():
    def row(ref):
        return {
            "answer": "test",
            "history_citations": [{"citation_id": ref, "file_id": "f", "source_span": "row:1"},
                                  {"citation_id": "other", "file_id": "f", "source_span": "row:2"}],
            "answer_blocks": [{"kind": "data_table", "label": "values", "citation_ids": [ref, "other"],
                               "columns": [{"label": "field", "unit": "mm"}],
                               "rows": [{"cells": [{"formatted_value": "2", "citation_ids": [ref]}]}]}],
        }

    source = row("old")
    assert runner.signature(source) == runner.signature(row("new"))
    changed = deepcopy(source)
    changed["answer_blocks"][0]["columns"][0]["unit"] = "cm"
    assert runner.signature(source) != runner.signature(changed)
    for name, value in (("formatted_value", "3"), ("citation_ids", ["other"])):
        changed = deepcopy(source)
        changed["answer_blocks"][0]["rows"][0]["cells"][0][name] = value
        assert runner.signature(source) != runner.signature(changed)


def test_terminal_provider_rejection_is_counted_and_never_silently_retried(tmp_path, monkeypatch):
    sent = []
    sessions = iter(range(5))
    monkeypatch.setattr(runner, "verify_local_source", lambda port: {})
    monkeypatch.setattr(runner, "snapshot", lambda client: ({"PP": "release"}, 3))
    monkeypatch.setattr(runner.baseline, "model_preference", lambda *_: {})
    monkeypatch.setattr(runner.baseline, "new_session", lambda *_: {"session_id": str(next(sessions))})
    monkeypatch.setattr(runner.baseline, "check", lambda row: [])
    monkeypatch.setattr(runner.baseline, "history", lambda *_: {"content": "ok", "citations": []})

    def send(client, session, row, *, automatic_scope):
        assert automatic_scope
        sent.append((row["mode"], row["case_id"]))
        row.update(session_revision=len(sent), request_id=str(len(sent)))
        if len(sent) == 5:
            row.update(error="MODEL_PROVIDER_REJECTED", history_error="MODEL_PROVIDER_REJECTED",
                       task={"status": "failed"})
            raise runner.baseline.Blocked("terminal")
        row.update(answer="ok", answer_blocks=[{"kind": "summary", "citation_ids": []}],
                   history_citations=[], history_view_hash="view")

    monkeypatch.setattr(runner.baseline, "send", send)
    with pytest.raises(runner.baseline.Blocked, match="未完成"):
        runner.run(None, tmp_path, {k: {"query": k} for k in runner.QUESTIONS}, "cloud", 1, {})
    assert sent == [(mode, k) for mode, _, k in runner.schedule(1)]
    saved = list(map(json.loads, (tmp_path / "results.jsonl").read_text(encoding="utf-8").splitlines()))
    assert len(saved) == 8 and saved[4]["status"] == "运行异常"
    assert saved[5]["prior_request_id"] == "5"
