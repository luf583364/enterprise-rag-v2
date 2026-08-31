from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]


def _module():
    script = REPO_ROOT / "scripts" / "maintenance" / "knowledge_base_vector_hygiene.py"
    spec = importlib.util.spec_from_file_location("knowledge_base_vector_hygiene", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_vector_hygiene_defaults_to_dry_run_and_requires_explicit_kb_scope() -> None:
    module = _module()
    parser = module.build_parser()

    arguments = parser.parse_args(["--kb-id", "kb-a", "--environment", "local"])

    assert arguments.apply is False
    assert arguments.kb_ids == ["kb-a"]
    assert "--confirm-kb-id" in parser.format_help()
    assert "--allow-production" in parser.format_help()


def test_vector_hygiene_only_selects_unreferenced_exactly_owned_rows() -> None:
    module = _module()
    inventory = module.VectorOwnershipInventory(
        protected_collections=frozenset({("kb-a", "active-v1")}),
        owned_documents=frozenset({("kb-a", "current-doc")}),
        content_versions=frozenset({("kb-a", "content-v1")}),
    )
    rows = [
        _row(collection="active-v1", record_id="protected-collection", file_id="old"),
        _row(collection="staging", record_id="protected-document", file_id="current-doc"),
        _row(
            collection="staging",
            record_id="protected-version",
            file_id="old",
            content_version_id="content-v1",
        ),
        _row(collection="staging", record_id="orphan", file_id="removed-doc"),
        _row(
            collection="staging",
            record_id="metadata-conflict",
            file_id="removed-doc",
            metadata_kb_id="kb-b",
        ),
    ]

    candidates = module.classify_vector_rows(rows, inventory)

    assert [candidate.record_id for candidate in candidates] == ["orphan"]
    assert candidates[0].kb_id == "kb-a"
    assert candidates[0].document_id == "removed-doc"


def _row(
    *,
    collection: str,
    record_id: str,
    file_id: str,
    content_version_id: str | None = None,
    metadata_kb_id: str = "kb-a",
) -> dict[str, object]:
    metadata: dict[str, object] = {
        "kb_id": metadata_kb_id,
        "file_id": file_id,
    }
    if content_version_id is not None:
        metadata["content_version_id"] = content_version_id
    return {
        "collection": collection,
        "kb_id": "kb-a",
        "record_id": record_id,
        "file_id": file_id,
        "metadata_json": metadata,
    }
