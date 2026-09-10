from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


_SCRIPT = (
    Path(__file__).resolve().parents[4]
    / "scripts"
    / "reporting"
    / "verify_standard_sales_reports.py"
)
_SPEC = importlib.util.spec_from_file_location("verify_standard_sales_reports", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
verifier = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = verifier
_SPEC.loader.exec_module(verifier)


def test_reconciliation_cli_defaults_to_sales_and_accepts_logistics(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["verify_standard_sales_reports.py"])
    assert verifier._parse_args().family == "sales"

    monkeypatch.setattr(
        sys,
        "argv",
        ["verify_standard_sales_reports.py", "--family", "logistics"],
    )
    assert verifier._parse_args().family == "logistics"


def test_reconciliation_families_publish_exact_profile_and_binding_refs() -> None:
    logistics = verifier._FAMILIES["logistics"]
    sales = verifier._FAMILIES["sales"]

    assert logistics.query_ids == (
        "shipment_count_by_outbound_month",
        "delivery_quantity_total_by_outbound_month",
    )
    assert logistics.metric_ids == ("shipment_count", "delivery_quantity_total")
    assert logistics.profile_ref.artifact_hash
    assert logistics.binding_ref.artifact_hash
    assert sales.profile_ref.artifact_hash
    assert sales.binding_ref.artifact_hash
