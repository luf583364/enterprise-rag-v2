from pathlib import Path
import runpy

import pytest


@pytest.fixture
def probe(tmp_path):
    root = Path(__file__).resolve().parents[4]
    namespace = runpy.run_path(str(root / "scripts/evaluation/verify_local_ocr.py"))
    namespace["output_directory"].__globals__["ROOT"] = tmp_path
    return namespace


def test_output_must_be_new_and_isolated(probe, tmp_path):
    allowed = tmp_path / ".tmp/verification"
    existing = allowed / "existing"
    existing.mkdir(parents=True)
    for path in (tmp_path / "data", allowed, existing, allowed / "../../data"):
        with pytest.raises(ValueError, match="new output directory"):
            probe["output_directory"](str(path))
    new = allowed / "new-run"
    assert probe["output_directory"](str(new)) == new
    assert not new.exists()


@pytest.mark.parametrize("event", ["socket.connect", "socket.getaddrinfo", "socket.sendto"])
def test_probe_blocks_network(probe, event):
    with pytest.raises(RuntimeError, match="network access"):
        probe["deny_network"](event, ())


def test_probe_allows_local_reads(probe, tmp_path):
    probe["deny_network"]("open", (str(tmp_path / "source.png"), "r", 0))
