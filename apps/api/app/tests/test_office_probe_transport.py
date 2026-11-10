"""Probe observation preserves transport outcomes and never records input secrets."""

import sys
import asyncio
from types import SimpleNamespace
from pathlib import Path
from threading import local

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))
from skills_v1_real_agent_probe import observe_transport, generation_diagnostic_request
from skills_v1_real_agent_probe import execute
from app.infrastructure import governed_http


@pytest.mark.parametrize(
    "values",
    [
        {"previous_image": None},
        {"previous_image": "latest"},
        {"previous_image": "sha256:" + "a" * 64},
        {"previous_image": "sha256:" + "b" * 64, "resume": {}},
        {"previous_image": "sha256:" + "b" * 64, "kind": "meeting_minutes"},
    ],
)
def test_candidate_trial_rejects_unpinned_or_nonfresh_experiment_before_setup(tmp_path, values):
    options = {"candidate_trial_only": True, "kind": "table_processing", **values}
    with pytest.raises(RuntimeError, match="probe_candidate_requires"):
        asyncio.run(
            execute(
                SimpleNamespace(office_agent_image="sha256:" + "a" * 64),
                None,
                None,
                None,
                tmp_path,
                **options,
            )
        )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("fails", [False, True])
def test_transport_observer_records_phase_without_retries_or_payloads(monkeypatch, fails):
    calls = []

    def connect(_):
        calls.append("connect")
        if fails:
            raise TimeoutError("private destination and credential")

    monkeypatch.setattr(governed_http._PinnedHTTPConnection, "connect", connect)
    monkeypatch.setattr(
        governed_http.http.client.HTTPResponse, "read1", lambda *args: b"private content"
    )
    active = local()
    active.observation = {"first_body_chunk_observed_at": None}
    observe_transport(monkeypatch, active)
    connection = governed_http._PinnedHTTPConnection("example.invalid", 443, "127.0.0.1", 1)
    if fails:
        with pytest.raises(TimeoutError, match="private destination"):
            connection.connect()
    else:
        connection.connect()
        assert governed_http.http.client.HTTPResponse.read1(None) == b"private content"
        assert active.observation["response_bytes_observed"] == 15
        assert active.observation["first_body_chunk_observed_at"]
    assert calls == ["connect"]
    item = active.observation["transport"][0]
    assert item["stage"] == "tcp_connect"
    assert item["status"] == ("failed" if fails else "returned")
    assert item["elapsed_seconds"] >= 0
    assert "private" not in str(active.observation)


def test_generation_diagnostic_changes_only_output_ceiling():
    from app.domain.model_access.tool_turn import ToolTurnRequestV1

    request = ToolTurnRequestV1(
        model="approved-model",
        tool_choice="none",
        messages=[
            {"role": "system", "content": "same instruction"},
            {"role": "user", "content": "same authorized material"},
        ],
    )
    limited = generation_diagnostic_request(request)
    assert limited.max_tokens == 1024 and request.max_tokens is None
    assert limited.model_dump(exclude={"max_tokens"}) == request.model_dump(exclude={"max_tokens"})
    with pytest.raises(RuntimeError, match="requires_first_plain_turn"):
        generation_diagnostic_request(request.model_copy(update={"tool_choice": "auto"}))
    with pytest.raises(RuntimeError, match="requires_first_plain_turn"):
        generation_diagnostic_request(limited)
