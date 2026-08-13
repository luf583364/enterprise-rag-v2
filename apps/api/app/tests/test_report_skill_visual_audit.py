from __future__ import annotations

from scripts.report_skill_visual_audit import render_audit_bundle


def test_visual_audit_bundle_exposes_three_truthful_offline_states(tmp_path):
    manifest = render_audit_bundle(tmp_path, include_pdf=False, include_xlsx=False)

    assert manifest["status"] == "PASS"
    assert manifest["external_network"] is False
    assert manifest["runtime_integration"] is True
    assert [item["scenario"] for item in manifest["scenarios"]] == [
        "01-complete",
        "02-limited",
        "03-chart-degraded",
    ]

    complete = (tmp_path / "01-complete.html").read_text(encoding="utf-8")
    limited = (tmp_path / "02-limited.html").read_text(encoding="utf-8")
    degraded = (tmp_path / "03-chart-degraded.html").read_text(encoding="utf-8")

    for document in (complete, limited, degraded):
        assert "<!doctype html>" in document.lower()
        assert "合成审计" in document
        assert "<script" not in document.lower()
        assert "http://" not in document
        assert "https://" not in document
        assert all(line == line.rstrip() for line in document.splitlines())

    assert "data:image/svg+xml;base64," in complete
    assert "7 月退货率" not in limited
    assert "退货率快照截至 2026-07-31 仍不完整" in limited
    assert "data:image/svg+xml;base64," not in degraded
    assert "月度收入趋势采用数据表呈现，以保留各期数值并保障阅读准确性" in degraded
    assert "月度经营指标" in degraded
