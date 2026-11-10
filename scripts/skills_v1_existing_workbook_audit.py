"""Recheck the saved single-source sample from real bytes, without model calls."""
import json
from hashlib import sha256
from pathlib import Path

from openpyxl import load_workbook


def audit(evidence: Path):
    report = json.loads(evidence.read_text(encoding="utf-8"))
    workspace = Path(report["validation_workspace"])
    plan = report["workbook_plans"]["employee"]
    snapshot_file, = (workspace / "office/.inputs_r").rglob(report["employee"]["input_ref"])
    snapshot_bytes = snapshot_file.read_bytes()
    assert sha256(snapshot_bytes).hexdigest() == report["employee"]["input_ref"]
    snapshot = json.loads(snapshot_bytes)["snapshot"]
    source_hashes = {s["source_id"]: s["content_sha256"] for s in snapshot["invocation"]["sources"]}
    checks = next(item["workbook_inspection"] for item in report["unverified_candidate_checks"]
                  if item["run_id"] == report["employee"]["run_id"])
    inputs = []
    baseline_values = None
    for index, selection in enumerate(plan["inputs"], 1):
        original = workspace / "attachments" / selection["source_id"] / "original.xlsx"
        data = original.read_bytes()
        assert sha256(data).hexdigest() == source_hashes[selection["source_id"]]
        book = load_workbook(original, data_only=False)
        try:
            sheet = book[selection["sheet"]]
            raw_rows = list(sheet.iter_rows(min_row=selection["header_row"] + 1, values_only=True))
            selected = list(sheet.iter_rows(min_row=selection["first_row"], max_row=selection["last_row"],
                min_col=selection["first_column"], max_col=selection["last_column"], values_only=True))
            inputs.append({"source_id": selection["source_id"], "role": selection["role"],
                "sheet": sheet.title, "original_data_rows": sum(any(v is not None for v in r) for r in raw_rows),
                "selected_data_rows": len(selected), "sha256": sha256(data).hexdigest()})
            if selection["role"] == "baseline":
                baseline_values = selected
        finally:
            book.close()
    output = evidence.parent / "result.xlsx"
    assert sha256(output.read_bytes()).hexdigest() == report["outputs"]["xlsx"]["sha256"]
    book = load_workbook(output, data_only=False)
    try:
        rows = list(book[checks["tables"][0]["sheet"]].iter_rows(min_row=2, values_only=True))
        assert [r[:len(baseline_values[0])] for r in rows] == baseline_values
        assert len(rows) == checks["output_rows"] == len(baseline_values)
    finally:
        book.close()
    def affected(codes):
        return len({(r["source_id"], r["sheet"], r["row_number"])
                    for issue in checks["issues"] if issue["code"] in codes and issue["side"] == "base"
                    for r in issue["rows"]})
    changed_rows = {(c["baseline"]["source_id"], c["baseline"]["row_number"]) for c in checks["changes"]}
    result = {"evidence": str(evidence), "model_calls": 0, "inputs": inputs,
        "input_rows_semantics": "sum of all selected input records, excluding headers",
        "input_rows": sum(i["selected_data_rows"] for i in inputs), "output_rows": len(rows),
        "matched_baseline_rows": len({m["baseline"]["row_number"] for m in checks["matches"]}),
        "unmatched_baseline_rows": affected({"unmatched_key"}),
        "conflicting_baseline_rows": affected({"source_conflict", "existing_column_preserved", "type_mismatch", "key_type_mismatch"}),
        "invalid_baseline_key_rows": affected({"empty_key", "invalid_key_type"}),
        "changed_rows": len(changed_rows), "changed_cells": len(checks["changes"]),
        "originals_match_frozen_input_hashes": True, "baseline_rows_and_order_preserved": True}
    assert (result["input_rows"], result["output_rows"], result["changed_rows"], result["changed_cells"]) == (5, 3, 2, 2)
    assert [i["code"] for i in checks["issues"]] == ["unmatched_key"]
    return result


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    evidence = root / "docs/reports/skills-v1-synthetic/phase1-20261023-table-agent-v2/verification.json"
    result = audit(evidence)
    destination = root / "docs/reports/skills-v1-synthetic/phase2-table-counts.json"
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=True))
