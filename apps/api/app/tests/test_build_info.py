import hashlib
import json
from pathlib import Path
import tomllib

import pytest
from fastapi.testclient import TestClient

import app
from app.application.bootstrap.container import get_container
from app.core import build_info
from app.domain.observability.models import utc_now_iso
from app.domain.observability.span import SpanRecord
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.main import create_app


def test_source_version_takes_precedence_over_stale_editable_metadata():
    path = Path(app.__file__).resolve().parent.parent / "pyproject.toml"
    assert app.__version__ == tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]


def test_opted_in_worker_captures_loaded_config_bound_db_and_trace(tmp_path, monkeypatch):
    identity_file = tmp_path / "identity.json"
    config_file = tmp_path / "effective.yaml"
    config_file.write_text('llm:\n  api_key: "startup_identity_secret_test"\n', encoding="utf-8")
    database_file = tmp_path / "app.db"
    monkeypatch.setenv("V2_RUNTIME_IDENTITY_FILE", str(identity_file))
    monkeypatch.setenv("V2_CONFIG_FILE", str(config_file))
    monkeypatch.setenv("PERSISTENCE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    monkeypatch.setenv("OBSERVABILITY_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("RELEASE_MANIFEST_DIR", str(tmp_path / "release"))
    monkeypatch.setattr(build_info, "_git_identity", lambda _: None)
    get_container.cache_clear()

    try:
        with TestClient(create_app()) as client:
            raw = identity_file.read_text(encoding="utf-8")
            assert "startup_identity_secret_test" not in raw
            identity = json.loads(raw)
            container = get_container()
            sink = container.observability_sink
            now = utc_now_iso()
            sink.record_span(
                SpanRecord(
                    trace_id="diagnostic-test",
                    name="runtime.identity.test",
                    start_ts=now,
                    end_ts=now,
                )
            )
            [span] = sink.read_request_spans("diagnostic-test")
            assert span.build_id == identity["build_id"]
            assert client.get("/health").json() == {"status": "ok", "version": app.__version__}
        assert (
            identity["process"]["creation_token"]
            == build_info.process_start(identity["process"]["pid"])[0]
        )
        assert identity["startup_feature_flags"]["FF_V2_OBSERVABILITY"] is True
        assert identity["database"]["process_binding_proven"] is True
        assert Path(identity["database"]["path"]) == database_file
        assert identity["database"]["migration_revisions"] is None
        assert (
            identity["yaml_files_loaded_sha256"][str(config_file.resolve())]
            == hashlib.sha256(config_file.read_bytes()).hexdigest()
        )
        assert identity["startup_loaded_app_modules"]["app.main"]["loaded_function_code_sha256"]
    finally:
        get_container.cache_clear()


def test_identity_preflight_refuses_overwriting_evidence(tmp_path, monkeypatch):
    existing = tmp_path / "identity.json"
    existing.write_text("prior evidence", encoding="utf-8")
    monkeypatch.setenv("V2_RUNTIME_IDENTITY_FILE", str(existing))
    with pytest.raises(FileExistsError):
        build_info.configured_identity_path()
    assert existing.read_text(encoding="utf-8") == "prior evidence"


def test_non_opted_in_spans_keep_the_previous_jsonl_shape(tmp_path):
    sink = JsonlSink(tmp_path)
    now = utc_now_iso()
    sink.record_span(
        SpanRecord(
            trace_id="legacy",
            name="chat.route",
            start_ts=now,
            end_ts=now,
            build_id="sha256:" + "a" * 64,
        )
    )
    assert "build_id" not in json.loads((tmp_path / "spans.jsonl").read_text(encoding="utf-8"))
    assert sink.read_request_spans("legacy")[0].build_id is None
