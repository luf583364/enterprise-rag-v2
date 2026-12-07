"""Offline preflight only. No model, database, service, credentials or expected input.

Run directly with Python. This intentionally has no --execute option: the existing
HTTP surface does not expose a governed fixed-candidate verification operation.
See semantic_focus46_runner.md for the reviewed integration boundary.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "semantic_coverage_focus46"
MANIFEST_SHA256 = "d9f74d42e6affbff40fbe924a340b8b22f9f501259055ec876a01fb68879b9d0"
HELDOUT_MANIFEST_SHA256 = "a7a9b2d0a279c77c94bf04be4e93d5dfb29fb87f4ccf0c419b402e117e779a40"


def load_inputs() -> tuple[dict, ...]:
    """Return fixed inputs only; never open or deserialize expected.json."""
    manifest_bytes = (FIXTURES / "manifest.json").read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Frozen manifest changed")
    manifest = json.loads(manifest_bytes)
    loaded = {}
    for name in ("inputs.json", "real46-source.json"):
        raw = (FIXTURES / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["assets"][name]["sha256"]:
            raise ValueError(f"Frozen input changed: {name}")
        loaded[name] = json.loads(raw)
    document = loaded["inputs.json"]
    actual = loaded["real46-source.json"]
    cases = []
    for case in document["cases"]:
        source = document["sources"][case["source"]]
        text = actual["source_text"] if "local_asset" in source else source["text"]
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest != manifest["source_text_sha256"][case["source"]]:
            raise ValueError("Frozen source text changed")
        content = actual["actual_claim"]["content"] if "candidate_asset" in case else case["candidate_text"]
        cases.append({
            "case_id": case["id"], "source_text": text,
            "source_text_sha256": digest, "candidate_content": content,
            "statement_kind": case["statement_kind"],
            "verification_date": case["verification_date"],
            "permission_class": case["permission_class"],
        })
    if len(cases) != 6 or len({case["case_id"] for case in cases}) != 6:
        raise ValueError("Expected exactly six unique fixed diagnostic inputs")
    return tuple(cases)


def load_heldout_inputs() -> tuple[dict, ...]:
    """Load two fixed synthetic tasks without reading their independent expected outcomes."""
    def checked_bytes(name, digest):
        raw = (FIXTURES / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Frozen heldout asset changed: {name}")
        return raw

    manifest = json.loads(checked_bytes("heldout48-manifest.json", HELDOUT_MANIFEST_SHA256))
    inputs = json.loads(checked_bytes("heldout48-inputs.json", manifest["inputs_sha256"]))
    checked_bytes("synthetic_inspection.docx", manifest["document_sha256"])
    source = json.loads((FIXTURES / "inputs.json").read_bytes())["sources"]["synthetic_inspection"]["text"]
    if hashlib.sha256(source.encode("utf-8")).hexdigest() != manifest["source_text_sha256"]:
        raise ValueError("Frozen heldout source text changed")
    cases = inputs["cases"]
    if (inputs["source"] != "synthetic_inspection" or len(cases) != 2
            or {case["id"] for case in cases} != {"H01_grounded_unknown", "H02_unsupported_premise_in_advice"}):
        raise ValueError("Require the two fixed synthetic heldout tasks")
    return tuple({
        "case_id": case["id"], "source_text": source,
        "source_text_sha256": manifest["source_text_sha256"],
        "document_sha256": manifest["document_sha256"],
        "candidate_content": case["candidate_text"],
        "statement_kind": case["statement_kind"], "verification_date": case["verification_date"],
        "permission_class": "synthetic_separate_permission",
    } for case in cases)


if __name__ == "__main__":
    cases = load_inputs()
    print(json.dumps({
        "status": "OFFLINE_INPUTS_VALIDATED_EXECUTION_NOT_CONNECTED",
        "manifest_sha256": MANIFEST_SHA256,
        "new_model_requests": 0,
        "cases": [{key: case[key] for key in (
            "case_id", "source_text_sha256", "statement_kind",
            "verification_date", "permission_class",
        )} for case in cases],
    }, ensure_ascii=False, indent=2))
