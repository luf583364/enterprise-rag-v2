"""Run only an isolated synthetic maintenance rehearsal from a frozen source bundle."""
from __future__ import annotations

import argparse
import base64
import json
import hashlib
import os
import secrets
import sys
import threading
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--env-reference", type=Path, required=True)
    parser.add_argument("--config-reference", type=Path, required=True)
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    state = args.state.resolve(strict=True)
    if args.port < 5231 or args.port > 5299:
        raise ValueError("rehearsal ports are restricted to 5231..5299")
    if not state.is_relative_to(bundle.parent):
        raise ValueError("rehearsal state must stay beside the isolated maintenance bundle")
    database = state / "application.db"
    marker = state / "synthetic-only.json"
    if (not database.is_file() or not database.resolve().is_relative_to(state) or not marker.is_file()
            or json.loads(marker.read_text(encoding="utf-8")).get("synthetic_only") is not True):
        raise ValueError("explicit synthetic SQLite snapshot marker required")
    source = bundle / "source"
    from office_maintenance_bundle import verify
    manifest = verify(bundle)
    if (args.env_reference.resolve() != Path(manifest["secret_environment_reference"]).resolve()
            or args.config_reference.resolve() != Path(manifest["secret_application_config_reference"]).resolve()):
        raise ValueError("controlled configuration reference differs from reviewed bundle")
    profile = manifest["profiles"]["rollback" if args.rollback else "target"]
    sys.path.insert(0, str(source / "apps/api"))
    from dotenv import dotenv_values

    os.environ.update({k: v for k, v in dotenv_values(args.env_reference).items() if v is not None})
    for key, expected in manifest.get("configuration_whitelist", {}).items():
        if os.environ.get(key) != expected:
            raise ValueError(f"reviewed configuration changed: {key}")
    os.environ.update(DATABASE_URL=f"sqlite:///{database.as_posix()}",
        API_HOST="127.0.0.1", API_PORT=str(args.port),
        V2_CONFIG_FILE=str(args.config_reference.resolve(strict=True)),
        OFFICE_ARTIFACT_ROOT=str(state / "office"),
        OBSERVABILITY_LOG_DIR=str(state / "logs"),
        MCP_UPLOAD_ROOT=str(state / "raw_documents"),
        FOREIGN_TRADE_DATA_ROOT=str(state / "foreign_trade"),
        RELEASE_MANIFEST_DIR=str(state / "releases"),
        AUTH_COOKIE_SECURE="false", PYTHONDONTWRITEBYTECODE="1",
        CORS_ORIGINS=f"http://127.0.0.1:{args.port+1}",
        OFFICE_AGENT_IMAGE=profile["office_agent_image"],
        ROUTE_CONTINUATION_ENCRYPTION_KEY=base64.b64encode(secrets.token_bytes(32)).decode())
    os.environ.update(profile["overrides"])
    resources = Path(manifest["resources_directory"]) if manifest.get("resources_directory") else None
    from app.core.config import get_settings
    from app.core.app_config import get_app_config
    from app.infrastructure.storage import file_store, chat_attachment_providers

    get_settings.cache_clear()
    file_store._DEFAULT_ROOT = state / "raw_documents"
    chat_attachment_providers.DEFAULT_ROOT = state / "attachments"
    config = get_app_config()
    if "application_configuration_sha256" in manifest:
        from app.core.config_autofill import sanitize_for_commit
        projection = sanitize_for_commit(config.model_dump(exclude={"databases", "llm"}))
        if hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest() != manifest["application_configuration_sha256"]:
            raise ValueError("reviewed nonsecret application configuration changed")
    if resources is not None:
        os.environ["LOCAL_EMBEDDING_PATH"] = str(resources / "embedding")
        config.embedding["sentence_transformer"]["model_name"] = str(resources / "embedding")
        config.retrieval["reranker"]["model_path"] = str(resources / "reranker")
        config.intent["svm_model_path"] = str(resources / "intent/intent_svm_model.pkl")
    config.analytics["database_path"] = str(state / "business-empty.db")
    config.embedding["require_provider"] = False
    config.databases.clear()
    settings = get_settings()
    if Path(settings.database_url.removeprefix("sqlite:///")) != database:
        raise RuntimeError("rehearsal database isolation failed")
    print(json.dumps({"event": "maintenance_rehearsal_boot", "source_sha256": manifest["source_sha256"],
        "runtime_sha256": manifest["runtime_sha256"], "resources_sha256": manifest.get("resources_sha256"),
        "profile_sha256": manifest.get("profiles", {}).get("rollback" if args.rollback else "target", {}).get("profile_sha256"),
        "office_agent_image": settings.office_agent_image,
        "rollback_candidate": args.rollback, "port": args.port, "synthetic_database": str(database),
        "copy_flag": settings.flags.office_workbook_copy_v1,
        "meeting_flag": settings.flags.office_structured_meeting_v1}), flush=True)
    import uvicorn
    from app.main import create_app

    print(json.dumps({"event": "maintenance_module_loaded", "main_module": sys.modules["app.main"].__file__,
        "source_sha256": manifest["source_sha256"]}), flush=True)

    server = uvicorn.Server(uvicorn.Config(create_app(start_background_workers=True),
        host="127.0.0.1", port=args.port))
    if args.stop_file:
        stop_file = args.stop_file.resolve()
        if not stop_file.is_relative_to(state) or stop_file.exists():
            raise ValueError("fresh rehearsal stop-file must be inside its synthetic state")

        def stop_when_requested():
            while not server.should_exit:
                if stop_file.exists():
                    server.should_exit = True
                    return
                time.sleep(.2)
        threading.Thread(target=stop_when_requested, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
