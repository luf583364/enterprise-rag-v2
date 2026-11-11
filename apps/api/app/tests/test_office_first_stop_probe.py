"""The standalone transport rehearsal cannot be aimed at a shared server."""

import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "office_first_stop_probe",
    Path(__file__).resolve().parents[4] / "scripts/release/office_first_stop_probe.py",
)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


@pytest.mark.parametrize(
    "marker",
    [
        {"synthetic_only": False, "port": 5441, "pid": 24460},
        {"synthetic_only": True, "port": 5100, "pid": 24460},
        {"synthetic_only": True, "port": 5173, "pid": 10820},
    ],
)
def test_probe_refuses_shared_or_unmarked_control_before_using_windows_api(tmp_path, marker):
    (tmp_path / "owned-server.json").write_text(json.dumps(marker))
    with pytest.raises(ValueError, match="except this synthetic probe"):
        probe.signal_owned(tmp_path)


def test_probe_refuses_overwriting_evidence_or_shared_port(tmp_path, monkeypatch):
    monkeypatch.setattr(probe.sys, "platform", "win32")
    with pytest.raises(ValueError, match="fresh evidence"):
        probe.probe(tmp_path, 5441)
    with pytest.raises(ValueError, match="isolated ports"):
        probe.probe(tmp_path / "unused", 5100)
    assert not (tmp_path / "unused").exists()
