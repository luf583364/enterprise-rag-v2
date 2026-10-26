"""New R3 frozen-bundle startup proof; only synthetic snapshot data and isolated ports."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time

import httpx

sys.dont_write_bytecode = True

def rehearse(bundle: Path, state: Path, port: int, report: Path):
    root = Path('E:/TraeWorkStation/enterprise-rag-v2')
    allowed = root / "artifacts/r2-release"
    bundle, state = bundle.resolve(), state.resolve()
    if port not in range(5251, 5299) or not state.is_relative_to(allowed) or state.exists():
        raise ValueError("fresh isolated synthetic state and port required")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    source_state = allowed / "target-final-state"
    if json.loads((source_state / "synthetic-only.json").read_text())["synthetic_only"] is not True:
        raise ValueError("known existing synthetic snapshot required")
    state.mkdir()
    cache_prefix = state / "empty-pycache"
    cache_prefix.mkdir()
    assert not list(cache_prefix.iterdir())
    for name in ("attachments", "office"):
        shutil.copytree(source_state / name, state / name)
    original = sqlite3.connect(f"file:{(source_state/'application.db').as_posix()}?mode=ro", uri=True)
    copy = sqlite3.connect(state / "application.db")
    original.backup(copy)
    original.close()
    count = copy.execute("SELECT count(*) FROM managed_skill_runs").fetchone()[0]
    catalog_reader = copy.execute("SELECT user_id FROM users WHERE username='synthetic-admin'").fetchone()[0]
    copy.close()
    # The old synthetic snapshot predates model access roles; grant read only in this fresh copy.
    sys.path.insert(0, str(bundle / 'source/apps/api'))
    from app.infrastructure.persistence.db import make_engine, make_session_factory
    from app.infrastructure.persistence.role_store import RoleStore
    from app.domain.authorization.roles import RoleType
    engine = make_engine('sqlite:///' + (state / 'application.db').as_posix())
    roles = RoleStore(make_session_factory(engine))
    role = roles.create_role(key='synthetic_catalog_reader', name='Synthetic catalog reader', description='Isolated maintenance fixture', role_type=RoleType.CUSTOM, protected=False, actor_user_id=catalog_reader, reason='Synthetic catalog read-only verification')
    role, _ = roles.replace_role_capabilities(role_id=role.role_id, capability_keys=['model_access.read'], expected_version=role.version, actor_user_id=catalog_reader, reason='Synthetic catalog read-only verification')
    roles.assign_role(user_id=catalog_reader, role_id=role.role_id, valid_from=None, valid_until=None, expected_role_version=role.version, actor_user_id=catalog_reader, reason='Synthetic catalog read-only verification')
    engine.dispose()
    (state / "synthetic-only.json").write_text(json.dumps({"synthetic_only": True,
        "source": str(source_state), "snapshot": "sqlite_backup"}), encoding="utf-8")
    runtime = Path(manifest["runtime_directory"]) / "venv/Scripts/python.exe"
    command = [str(runtime), "-B", "-X", "pycache_prefix=" + str(cache_prefix), str(bundle / "source/scripts/release/office_bundle_boot.py"),
        "--bundle", str(bundle), "--state", str(state), "--port", str(port),
        "--env-reference", manifest["secret_environment_reference"],
        "--config-reference", manifest["secret_application_config_reference"],
        "--stop-file", str(state / "r3-stop.request")]
    stdout = (report.parent / (report.stem + ".stdout.txt")).open("wb")
    stderr = (report.parent / (report.stem + ".stderr.txt")).open("wb")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    process = subprocess.Popen(command, cwd=root, stdout=stdout, stderr=stderr, env=env,
        creationflags=subprocess.CREATE_NO_WINDOW)
    result = {"synthetic_only": True, "shared_operations": 0, "model_calls": 0,
        "new_agent_runs": 0, "browser_flows": 0, "bundle": str(bundle),
        "package_manifest_sha256": hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest(),
        "source_sha256": manifest["source_sha256"], "profile_sha256": manifest["profiles"]["target"]["profile_sha256"],
        "port": port, "launcher_pid": process.pid, "http": [], "readiness_connect_failures": 0,
        "new_empty_cache_read_prefix": str(cache_prefix), "cache_prefix_preflight_empty": True}
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as client:
            # Whole frozen runtime/resource hashing precedes startup on this Windows disk.
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("isolated bundle exited before ready")
                try:
                    ready = client.get("/readyz")
                    result["http"].append({"path": "/readyz", "phase": "startup_poll", "status": ready.status_code})
                    if ready.status_code == 200:
                        break
                except httpx.ConnectError:
                    result["readiness_connect_failures"] += 1
                time.sleep(2)
            else:
                raise TimeoutError("isolated startup readiness not reached")
            for path in ("/healthz", "/readyz", "/openapi.json"):
                response = client.get(path)
                result["http"].append({"path": path, "status": response.status_code})
                response.raise_for_status()
                if path == "/openapi.json":
                    schemas = response.json()["components"]["schemas"]
                    result["history_dto"] = {name: "office_skill_run" in value.get("properties", {})
                        for name, value in schemas.items() if name.startswith("MessageStructuredResult")}
                    assert all(result["history_dto"].values())
            catalog_login = client.post('/api/auth/login', json={'username':'synthetic-admin','password':'Synthetic-office-2026!'})
            catalog_login.raise_for_status()
            catalog_response = client.get('/api/model-access/v1/catalog', params={'provider_key':'deepseek'})
            result['http'].append({'path':'/api/model-access/v1/catalog?provider_key=deepseek','status':catalog_response.status_code})
            catalog_response.raise_for_status()
            catalog = catalog_response.json()
            result['catalog'] = catalog
            if manifest['label'] in {'model-capability-defaults-target', 'cross-provider-selection-target', 'cross-provider-selection-rollback'}:
                pro = next(e for e in catalog['entries'] if e['model_id']=='deepseek-v4-pro')
                assert pro['metadata']['context_tokens']==1048576 and pro['metadata']['vision'] is False
                assert pro['model_kind']=='chat' and pro['metadata_source_ref']
            else:
                assert not catalog['entries'], 'model-only rollback must restore old empty builtin directory'
            client.post('/api/auth/logout', json={}).raise_for_status()
            login = client.post("/api/auth/login", json={"username": "synthetic-employee", "password": "Synthetic-office-2026!"})
            result["http"].append({"path": "/api/auth/login", "status": login.status_code})
            login.raise_for_status()
            session = "session-9af12be9-b555-4b8e-848a-efc08a1daad1"
            history = client.get(f"/api/sessions/{session}/messages")
            result["http"].append({"path": "owned_synthetic_history", "status": history.status_code})
            history.raise_for_status()
            encoded = json.dumps(history.json())
            result["office_history_present"] = "a71bef1e-c594-4231-bbbb-8b8747d2690a" in encoded
            assert result["office_history_present"]
        (state / "r3-stop.request").write_text("normal own shutdown", encoding="utf-8")
        result["exit_code"] = process.wait(timeout=60)
        assert result["exit_code"] == 0
        with socket.socket() as probe:
            result["port_released"] = probe.connect_ex(("127.0.0.1", port)) != 0
        assert result["port_released"]
        database = sqlite3.connect(f"file:{(state/'application.db').as_posix()}?mode=ro", uri=True)
        result["agent_run_count_unchanged"] = database.execute("SELECT count(*) FROM managed_skill_runs").fetchone()[0] == count
        has_revision = database.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='alembic_version'").fetchone()[0]
        result["revision"] = database.execute("SELECT version_num FROM alembic_version").fetchall() if has_revision else None
        result["synthetic_schema_version_proof"] = "alembic_version" if has_revision else "unversioned_fixture_not_shared_schema_attestation"
        database.close()
        assert result["agent_run_count_unchanged"]
        stdout.flush()
        startup = (report.parent / (report.stem + '.stdout.txt')).read_text(encoding='utf-8')
        assert manifest['source_sha256'] in startup
        result['frozen_source_loaded'] = True
        result["cache_prefix_post_exit_empty"] = not any(cache_prefix.iterdir())
        assert result["cache_prefix_post_exit_empty"]
        result["status"] = "startup_history_shutdown_passed"
    except Exception as error:
        result["status"] = "failed"
        result["error_type"] = type(error).__name__
        result["error"] = str(error)
        if process.poll() is None:
            (state / "r3-stop.request").write_text("normal own cleanup after failure", encoding="utf-8")
            try:
                result["cleanup_exit_code"] = process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                result["cleanup"] = "pending_owned_process_not_force_stopped"
    finally:
        stdout.close()
        stderr.close()
        report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    rehearse(args.bundle, args.state, args.port, args.report)
