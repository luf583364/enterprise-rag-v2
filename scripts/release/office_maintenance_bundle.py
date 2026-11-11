"""Freeze a reviewable Office maintenance source/runtime bundle; never deploy it."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFIXES = ("apps/api/app/", "apps/api/alembic/", "apps/api/config/", "apps/web/",
            "apps/desktop/", "packages/", "scripts/", "tests/", "deploy/", ".agents/skills/",
            "docs/api/", "docs/decisions/", "docs/architecture/")
ROOT_FILES = {"AGENTS.md", "README.md", "CHANGELOG.md", "conftest.py", "docker-compose.yml",
              "start-dev.ps1", "start-desktop-dev.ps1", ".env.example", "skills-lock.json",
              ".gitattributes", ".gitignore"}
API_FILES = {"apps/api/pyproject.toml", "apps/api/alembic.ini"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_paths(root: Path) -> list[str]:
    raw = subprocess.check_output(["git", "ls-files", "-z", "-c", "-o", "--exclude-standard"], cwd=root)
    paths = set(raw.decode("utf-8").rstrip("\0").split("\0"))
    return sorted(p for p in paths if p and (p in ROOT_FILES or p in API_FILES or p.startswith(PREFIXES))
                  and "/node_modules/" not in p and "/dist/" not in p
                  and not any(part in {"__pycache__", ".pytest_cache", ".venv"} for part in Path(p).parts)
                  and not p.endswith((".pyc", ".db", ".log", ".env.local"))
                  and not (Path(p).name.startswith(".env") and Path(p).name != ".env.example")
                  and not Path(p).name.endswith(".local.yaml")
                  and Path(p).name not in {".env", "application.local.yaml"}
                  and (root / p).is_file())


def assert_destination(destination: Path) -> None:
    if not destination.resolve().is_relative_to((ROOT / "artifacts" / "r2-release").resolve()):
        raise ValueError("maintenance output must stay under artifacts/r2-release")
    if destination.exists():
        raise ValueError("refuse to overwrite an existing bundle")


def tree_manifest(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): digest(p) for p in sorted(root.rglob("*")) if p.is_file()}


def configuration_projection(reference: Path) -> dict:
    sys.path.insert(0, str(ROOT / "apps/api"))
    from app.core.app_config import load_app_config
    from app.core.config_autofill import sanitize_for_commit
    return sanitize_for_commit(load_app_config(reference).model_dump(exclude={"databases", "llm"}))


def profile_identity(manifest: dict, profile: dict) -> str:
    bound = {key: manifest.get(key) for key in ("source_sha256", "runtime_sha256", "resources_sha256",
        "office_image_references", "application_configuration_sha256", "working_tree_patch_sha256",
        "secret_environment_reference", "secret_application_config_reference")}
    bound.update(office_agent_image=profile["office_agent_image"],
                 environment={**manifest["configuration_whitelist"], **profile["overrides"]})
    return hashlib.sha256(json.dumps(bound, sort_keys=True).encode()).hexdigest()


def freeze_runtime(destination: Path) -> dict:
    destination.mkdir(parents=True)
    base = Path(sys.base_prefix)
    base_copy = destination / "python"
    base_copy.mkdir()
    for name in ("Lib", "DLLs", "tcl"):
        if (base / name).exists():
            shutil.copytree(base / name, base_copy / name,
                ignore=shutil.ignore_patterns("site-packages", "__pycache__", "*.pyc"))
    for item in base.iterdir():
        if item.is_file() and item.suffix.lower() in {".exe", ".dll", ".zip", ".pdb"}:
            shutil.copy2(item, base_copy / item.name)
    subprocess.run([str(base_copy / "python.exe"), "-m", "venv", "--without-pip", str(destination / "venv")], check=True)
    installed = Path(sys.prefix) / "Lib" / "site-packages"
    shutil.copytree(installed, destination / "venv/Lib/site-packages", dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "__editable__*"))
    lock = sorted({f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions()})
    (destination / "installed-requirements.lock").write_text("\n".join(lock) + "\n", encoding="utf-8")
    manifest = tree_manifest(destination)
    identity = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    result = {"runtime_sha256": identity, "python_version": sys.version,
              "files": manifest, "editable_project_loader_excluded": True}
    (destination / "runtime-manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def build(destination: Path, runtime: Path, *, label: str, resources: Path | None = None,
          office_images: tuple[str, ...] = (), target_office_image: str | None = None,
          rollback_office_image: str | None = None) -> dict:
    if not office_images or any(not re.fullmatch(r"sha256:[0-9a-f]{64}", image) for image in office_images):
        raise ValueError("Office runtime references must be nonempty exact image IDs")
    if target_office_image not in office_images or rollback_office_image not in office_images:
        raise ValueError("target and rollback defaults must name declared exact image IDs")
    assert_destination(destination)
    destination.mkdir(parents=True)
    source = destination / "source"
    source.mkdir()
    files = {}
    selected_paths = source_paths(ROOT)
    for name in selected_paths:
        original = ROOT / name
        if not original.resolve().is_relative_to(ROOT):
            raise ValueError("source link leaves workspace")
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, target)
        files[name] = digest(target)
    drift = [name for name, value in files.items() if not (ROOT / name).is_file() or digest(ROOT / name) != value]
    drift += sorted(set(source_paths(ROOT)) ^ set(selected_paths))
    patch_scope = [p.rstrip("/") for p in PREFIXES] + sorted(ROOT_FILES | API_FILES)
    (destination / "working-tree.patch").write_bytes(subprocess.check_output(
        ["git", "diff", "--binary", "HEAD", "--", *patch_scope], cwd=ROOT))
    runtime_record = json.loads((runtime / "runtime-manifest.json").read_text(encoding="utf-8"))
    result = {"schema_version": "office-maintenance-bundle.v1", "label": label,
              "created_at": datetime.now(UTC).isoformat(),
              "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "files": files, "source_drift_during_copy": drift,
              "runtime_directory": str(runtime.resolve()), "runtime_sha256": runtime_record["runtime_sha256"],
              "secret_environment_reference": str(ROOT / ".env"),
              "secret_application_config_reference": str(ROOT / "apps/api/config/application.local.yaml"),
              "shared_database_included": False, "source_is_complete_worktree_projection": True,
              "scope": "API and worker source/resources; web and desktop source/locks included; no shared cutover"}
    result.update(office_image_references=office_images, dsh_sdk_runtime="0.2.1rc2")
    if resources is not None:
        resource_record = json.loads((resources / "resource-manifest.json").read_text(encoding="utf-8"))
        result.update(resources_directory=str(resources.resolve()), resources_sha256=resource_record["resources_sha256"])
    result["source_sha256"] = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    result["working_tree_patch_sha256"] = digest(destination / "working-tree.patch")
    from dotenv import dotenv_values
    whitelist = {k: v for k, v in dotenv_values(ROOT / ".env").items() if k.startswith("FF_V2_") and v is not None}
    result["configuration_whitelist"] = whitelist
    projection = configuration_projection(ROOT / "apps/api/config/application.local.yaml")
    (destination / "configuration-nonsecret.json").write_text(json.dumps(projection, indent=2), encoding="utf-8")
    result["application_configuration_sha256"] = hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest()
    result["profiles"] = {}
    for profile, overrides in (("target", {}), ("rollback", {
            "FF_V2_OFFICE_WORKBOOK_COPY_V1": "false", "FF_V2_OFFICE_STRUCTURED_MEETING_V1": "false"})):
        image = target_office_image if profile == "target" else rollback_office_image
        record = {"overrides": overrides, "office_agent_image": image}
        result["profiles"][profile] = {**record, "profile_sha256": profile_identity(result, record)}
    (destination / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if drift:
        raise RuntimeError("source changed during snapshot; retained candidate is not final")
    return result


def verify(destination: Path) -> dict:
    result = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    if result.get("source_drift_during_copy"):
        raise ValueError("unstable source snapshot cannot be started")
    if hashlib.sha256(json.dumps(result["files"], sort_keys=True).encode()).hexdigest() != result["source_sha256"]:
        raise ValueError("source manifest identity changed")
    source_names = {p.relative_to(destination / "source").as_posix()
                    for p in (destination / "source").rglob("*") if p.is_file()}
    if source_names != set(result["files"]):
        raise ValueError("bundle source file set changed")
    if "working_tree_patch_sha256" in result and digest(destination / "working-tree.patch") != result["working_tree_patch_sha256"]:
        raise ValueError("working tree patch changed")
    for name, value in result["files"].items():
        if digest(destination / "source" / name) != value:
            raise ValueError(f"bundle source changed: {name}")
    if "application_configuration_sha256" in result:
        projection = json.loads((destination / "configuration-nonsecret.json").read_text(encoding="utf-8"))
        if hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest() != result["application_configuration_sha256"]:
            raise ValueError("application configuration projection changed")
        for profile in result["profiles"].values():
            if profile_identity(result, profile) != profile["profile_sha256"]:
                raise ValueError("configuration profile identity changed")
    runtime = Path(result["runtime_directory"])
    record = json.loads((runtime / "runtime-manifest.json").read_text(encoding="utf-8"))
    if record["runtime_sha256"] != result["runtime_sha256"]:
        raise ValueError("runtime identity changed")
    if hashlib.sha256(json.dumps(record["files"], sort_keys=True).encode()).hexdigest() != record["runtime_sha256"]:
        raise ValueError("runtime manifest identity changed")
    if {p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()} != set(record["files"]) | {"runtime-manifest.json"}:
        raise ValueError("runtime file set changed")
    for name, value in record["files"].items():
        if digest(runtime / name) != value:
            raise ValueError(f"runtime changed: {name}")
    if "resources_directory" in result:
        resources = Path(result["resources_directory"])
        record = json.loads((resources / "resource-manifest.json").read_text(encoding="utf-8"))
        identity = hashlib.sha256(json.dumps(record["files"], sort_keys=True).encode()).hexdigest()
        if identity != result["resources_sha256"] or identity != record["resources_sha256"]:
            raise ValueError("resource manifest identity changed")
        if {p.relative_to(resources).as_posix() for p in resources.rglob("*") if p.is_file()} != set(record["files"]) | {"resource-manifest.json"}:
            raise ValueError("runtime resource file set changed")
        for name, value in record["files"].items():
            if digest(resources / name) != value:
                raise ValueError(f"runtime resource changed: {name}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("runtime", "build", "verify"))
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--office-image", action="append", default=[])
    parser.add_argument("--target-office-image")
    parser.add_argument("--rollback-office-image")
    parser.add_argument("--label", default="candidate")
    args = parser.parse_args()
    if args.operation == "runtime":
        assert_destination(args.destination)
        result = freeze_runtime(args.destination)
    elif args.operation == "build":
        if args.runtime is None:
            parser.error("build requires --runtime")
        result = build(args.destination, args.runtime, label=args.label, resources=args.resources,
                       office_images=tuple(args.office_image), target_office_image=args.target_office_image,
                       rollback_office_image=args.rollback_office_image)
    else:
        result = verify(args.destination)
    print(json.dumps({key: value for key, value in result.items() if key not in {"files", "configuration_whitelist"}}))


if __name__ == "__main__":
    main()
