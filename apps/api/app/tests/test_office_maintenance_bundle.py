"""Source inclusion and immutable-bundle checks, without any deployment or runtime copy."""

import importlib.util
import json
import hashlib
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "office_maintenance_bundle",
    Path(__file__).resolve().parents[4] / "scripts/release/office_maintenance_bundle.py",
)
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


def test_source_projection_includes_new_code_but_excludes_runtime_and_secrets(
    tmp_path, monkeypatch
):
    names = [
        "apps/api/app/new.py",
        "apps/api/pyproject.toml",
        "apps/web/package-lock.json",
        "apps/api/.oa-work/application.db",
        ".env",
        ".env.example",
        "apps/api/config/application.local.yaml",
        "apps/web/.env.production",
        "apps/api/config/connection.local.yaml",
        "apps/web/node_modules/private.js",
    ]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("example", encoding="utf-8")
    monkeypatch.setattr(
        bundle.subprocess, "check_output", lambda *a, **kw: ("\0".join(names) + "\0").encode()
    )
    assert bundle.source_paths(tmp_path) == sorted(
        [
            "apps/api/app/new.py",
            "apps/api/pyproject.toml",
            "apps/web/package-lock.json",
            ".env.example",
        ]
    )


def test_bundle_and_runtime_mutation_are_rejected(tmp_path):
    source = tmp_path / "candidate/source/app.py"
    source.parent.mkdir(parents=True)
    source.write_text("original", encoding="utf-8")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    lib = runtime / "library.py"
    lib.write_text("library", encoding="utf-8")
    runtime_files = {"library.py": bundle.digest(lib)}
    pin = hashlib.sha256(json.dumps(runtime_files, sort_keys=True).encode()).hexdigest()
    (runtime / "runtime-manifest.json").write_text(
        json.dumps({"runtime_sha256": pin, "files": runtime_files}), encoding="utf-8"
    )
    files = {"app.py": bundle.digest(source)}
    (source.parents[1] / "manifest.json").write_text(
        json.dumps(
            {
                "runtime_directory": str(runtime),
                "runtime_sha256": pin,
                "files": files,
                "source_sha256": hashlib.sha256(
                    json.dumps(files, sort_keys=True).encode()
                ).hexdigest(),
            }
        ),
        encoding="utf-8",
    )
    assert bundle.verify(source.parents[1])["runtime_sha256"] == pin
    extra = source.parent / "unlisted.py"
    extra.write_text("unlisted code", encoding="utf-8")
    with pytest.raises(ValueError, match="source file set changed"):
        bundle.verify(source.parents[1])
    extra.unlink()
    lib.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="runtime changed"):
        bundle.verify(source.parents[1])
    source.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="bundle source changed"):
        bundle.verify(source.parents[1])


def test_bundle_refuses_workspace_or_existing_output(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="must stay under"):
        bundle.assert_destination(tmp_path / "apps")
    destination = tmp_path / "artifacts/r2-release/existing"
    destination.mkdir(parents=True)
    with pytest.raises(ValueError, match="overwrite"):
        bundle.assert_destination(destination)


def test_unstable_concurrent_copy_cannot_start(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"source_drift_during_copy": ["routing.py"]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="unstable source snapshot"):
        bundle.verify(tmp_path)


@pytest.mark.parametrize("images", [(), ("latest",)])
def test_bundle_requires_fixed_office_runtime_before_creating_output(tmp_path, images):
    destination = tmp_path / "never-created"
    with pytest.raises(ValueError, match="nonempty exact image IDs"):
        bundle.build(destination, tmp_path, label="test", office_images=images)
    assert not destination.exists()
