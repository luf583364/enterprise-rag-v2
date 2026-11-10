"""Synthetic table/file validation only, not Agent or authorization acceptance."""
import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from openpyxl import Workbook, load_workbook
from app.domain.agent_run.budget import ExecutionCancellation
from app.infrastructure.office_dsh_executor import DshOfficeRuntime
from app.infrastructure.office_table_files import TableArea, read_csv_table, read_xlsx_table, write_table_candidate
from app.infrastructure.office_table_operations import SourceRow, Table, concat_tables, left_enrich, reconcile_tables


async def main(output: Path, image: str | None):
    output.mkdir(parents=True, exist_ok=True)
    report = {"synthetic_only": True, "model_calls": 0, "agent_acceptance": False,
              "verification_state": "unverified", "status": "running"}
    runtime = None
    try:
        book = Workbook()
        book.active.title = "Orders"
        for row in [("Order", "Amount"), ("001", 0), ("002", 20), ("001", 30), ("003", 40), ("", False)]:
            book.active.append(row)
        data = io.BytesIO()
        book.save(data)
        book.close()
        base_bytes = data.getvalue()
        source_bytes = b"ID,Customer,Amount\n001,Alice,0\n002,Bob,20\n002,Carol,21\n004,Dave,50\n"
        (output / "base.xlsx").write_bytes(base_bytes)
        (output / "source.csv").write_bytes(source_bytes)
        base = read_xlsx_table(base_bytes, source_ref="base.xlsx", sheet="Orders", area=TableArea(1, 2, 6, 1, 2))
        source = read_csv_table(source_bytes, source_ref="source.csv", area=TableArea(1, 2, 5, 1, 3))
        merged = concat_tables([base.table, source.table], mappings=[{}, {"ID": "Order"}])
        enriched = left_enrich(base.table, source.table, keys={"Order": "ID"}, mapping={"Customer": "Customer"})
        compared = reconcile_tables(base.table, source.table, keys={"Order": "ID"}, mapping={"Amount": "Amount"})
        assert len(merged.table.rows) == 9
        assert len(enriched.table.rows) == 5
        assert [r.values["Order"] for r in enriched.table.rows] == ["001", "002", "001", "003", None]
        assert [r.values["Customer"] for r in enriched.table.rows] == ["Alice", None, "Alice", None, None]
        assert len(enriched.matches) == 2
        issues = []
        for operation, result in (("enrich", enriched), ("reconcile", compared)):
            for issue_index, issue in enumerate(result.issues):
                for row in issue.rows:
                    issues.append(SourceRow({"Operation": operation, "Issue ID": issue_index,
                        "Related issue ID": issue.related_issue_index, "Issue": issue.code, "Side": issue.side,
                        "Fields": ", ".join(issue.fields), "Original values": json.dumps(row.values, ensure_ascii=False)},
                        row.source_ref, row.sheet, row.row_number))
        issue_table = Table(("Operation", "Issue ID", "Related issue ID", "Issue", "Side", "Fields", "Original values"), tuple(issues))
        change_rows = tuple(SourceRow({"Base file": c.base.source_ref, "Base sheet": c.base.sheet,
            "Base row": c.base.row_number, "Output field": c.target_field, "Source field": c.source_field,
            "Old value": c.old_value, "New value": c.new_value}, c.source.source_ref, c.source.sheet, c.source.row_number)
            for c in enriched.changes)
        changes = Table(("Base file", "Base sheet", "Base row", "Output field", "Source field", "Old value", "New value"), change_rows)
        result_bytes = write_table_candidate({"Enriched": enriched.table, "Merged": merged.table, "Issues": issue_table, "Cell changes": changes})
        (output / "result.xlsx").write_bytes(result_bytes)
        reopened = load_workbook(io.BytesIO(result_bytes))
        assert reopened["Enriched"]["A2"].value == "001"
        assert reopened["Enriched"]["B6"].value is False
        assert reopened["Merged"].max_row == 10
        reopened.close()
        report.update(input_hashes={"base.xlsx": sha256(base_bytes).hexdigest(), "source.csv": sha256(source_bytes).hexdigest()},
            result_sha256=sha256(result_bytes).hexdigest(), rows={"base": 5, "source": 4, "merged": 9, "enriched": 5},
            matched_base_rows=len(enriched.matches), unmatched_base_rows=1, conflict_base_rows=1, invalid_base_keys=1,
            issue_counts={"enrich": dict(Counter(i.code for i in enriched.issues)),
                          "reconcile": dict(Counter(i.code for i in compared.issues))},
            plan={"baseline": "base.xlsx/Orders", "source": "source.csv/CSV", "key": {"Order": "ID"},
                  "merge_mapping": {"ID": "Order"}, "enrich_mapping": {"Customer": "Customer"},
                  "compare_mapping": {"Amount": "Amount"}, "normalization": "none",
                  "csv_encoding": "utf-8-sig", "csv_delimiter": ",", "overwrite": False,
                  "formula_conversion": False, "output_mode": "new values-only workbook"},
            limitations=["CSV Amount remains text; no implicit numeric conversion", "Mode-B formula/style copy editing not implemented",
                         "No Office DTO/Evidence/Analysis/download integration", "Partial conflicts remain unresolved"])
        if image:
            runtime = DshOfficeRuntime(image, namespace="table-candidate-20261023")
            manifest = runtime.manifest()
            operations = runtime.operations(SimpleNamespace(resource_hashes=manifest["resource_hashes"]))
            pdf_result = await operations.convert(result_bytes, "xlsx", cancellation=ExecutionCancellation())
            assert pdf_result.source_sha256 == sha256(result_bytes).hexdigest()
            pdf_bytes = pdf_result.files[0].data
            (output / "result.pdf").write_bytes(pdf_bytes)
            with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf:
                assert len(pdf) >= 5
                text = "\n".join(page.get_text() for page in pdf)
                assert all(value in text for value in ("001", "Alice", "source_conflict", "source.csv"))
                report["pdf_pages"] = len(pdf)
                report["pdf_sha256"] = sha256(pdf_bytes).hexdigest()
                # Explicit local review artifact, not a service preview or silent fallback.
                pdf[0].get_pixmap().save(output / "pdf-review-page-1.png")
            if report["pdf_pages"] > 4:
                report["preview_status"] = "not_requested_over_existing_four_page_limit"
                report["limitations"].append("Service image preview limited to four pages; PDF reviewed separately")
                preview = None
            else:
                preview = await operations.render_images(result_bytes, "xlsx", cancellation=ExecutionCancellation())
            report["preview"] = []
            if preview:
                assert preview.source_sha256 == sha256(result_bytes).hexdigest()
            for index, item in enumerate(preview.files if preview else (), 1):
                path = output / f"preview-{index}.{item.format}"
                path.write_bytes(item.data)
                report["preview"].append({"file": path.name, "sha256": item.sha256, "missing_fonts": item.missing_fonts})
        assert (output / "base.xlsx").read_bytes() == base_bytes
        assert (output / "source.csv").read_bytes() == source_bytes
        report.update(status="passed_local_table_candidates_only", originals_unchanged=True)
    except Exception as exc:
        report.update(status="failed", error_type=type(exc).__name__, error=str(exc))
        raise
    finally:
        if runtime:
            remaining = subprocess.run(["docker", "ps", "-a", "--filter",
                f"label=enterprise-rag.office.derivative={runtime.namespace}", "--format", "{{.ID}}"],
                capture_output=True, text=True, check=True).stdout.strip()
            report["remaining_probe_containers"] = remaining.splitlines()
        (output / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: report.get(k) for k in ("status", "rows", "matched_base_rows", "remaining_probe_containers")}))
    assert not report.get("remaining_probe_containers")


if __name__ == "__main__":
    if sys.flags.optimize:
        raise SystemExit("Assertions must be enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image", help="Explicit existing pinned image for isolated preview; no model calls")
    args = parser.parse_args()
    asyncio.run(main(args.output, args.image))
