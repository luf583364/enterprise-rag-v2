from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pytest
from types import SimpleNamespace

from app.api.authorization_audit import (
    AuthorizationAuditMiddleware,
    mark_authorization_denied,
    stream_authorization_audit,
)
from app.application.observability.outbox_worker import drain_startup
from app.application.orchestration.bounded_agent_online import response
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory


def test_audit_uses_server_request_id_and_fails_closed_on_audit_loss():
    app = FastAPI()
    app.add_middleware(AuthorizationAuditMiddleware)
    captured = []

    class Sink:
        def record_audit(self, audit):
            captured.append(audit)
            if audit.reason == "history_denied":
                raise OSError("fixture sink failure")

    app.state.authorization_audit_sink = Sink()

    @app.get("/api/private/{name}")
    def forbidden(name: str):
        raise HTTPException(403, detail="forbidden")

    @app.get("/api/history")
    def history(request: Request):
        mark_authorization_denied(request, "history_denied")
        return [{"content": "public portion"}]

    with TestClient(app) as client:
        response = client.get("/api/private/private-name", headers={"X-Request-ID": "untrusted"})
        assert response.status_code == 403
        assert response.headers["X-Request-ID"] == captured[0].request_id != "untrusted"
        assert captured[0].query_id == "GET /api/private/{name}"
        assert "private-name" not in captured[0].model_dump_json()
        response = client.get("/api/history")
        assert response.status_code == 503
        assert response.headers["X-Request-ID"] == captured[1].request_id
        assert "public portion" not in response.text


@pytest.mark.parametrize("stream", [False, True])
def test_authorization_denial_retains_same_request_when_audit_file_is_unavailable(tmp_path, stream):
    engine = make_engine(f"sqlite:///{(tmp_path / 'audit.sqlite').as_posix()}")
    init_db(engine)
    outbox = SqliteOutboxStore(make_session_factory(engine))
    directory = tmp_path / "audit"
    sink = JsonlSink(directory)
    path = directory / "audit.jsonl"
    path.mkdir()  # The JSONL sink cannot open a directory as an append file.
    container = SimpleNamespace(
        observability_sink=sink, outbox=outbox, release_id="release-fixture"
    )
    app = FastAPI()
    app.add_middleware(AuthorizationAuditMiddleware)
    app.state.authorization_audit_sink = sink
    app.state.authorization_audit_outbox = outbox

    @app.get("/api/private")
    def forbidden(request: Request):
        if not stream:
            raise HTTPException(403, detail="forbidden")

        state = {
            "events": [
                {"type": "start", "request_id": "original-chat"},
                {"type": "answer_delta", "content": "private result"},
            ]
        }

        def authorize(snapshot=None):
            if snapshot is not None:
                raise PermissionError("revoked before result")
            return state

        return response(
            None, "synthetic", authorize, **stream_authorization_audit(request, container, "owner")
        )

    try:
        with TestClient(app) as client:
            receipt = client.get("/api/private")
        assert receipt.status_code == (200 if stream else 403)
        assert "private result" not in receipt.text
        if stream:
            assert "agent_scope_changed" in receipt.text and "event: done" not in receipt.text
        request_id = receipt.headers["X-Request-ID"]
        (retained,) = outbox.pending()
        assert retained["kind"] == "audit" and retained["attempts"] == 1
        assert (
            retained["payload"]["request_id"] == request_id
            and retained["payload"]["outcome"] == "denied"
        )
        path.rmdir()
        drain_startup(outbox, sink)
        assert not outbox.pending()
        (record,) = sink.read_request_audit(request_id)
        assert record.reason == ("agent_scope_changed" if stream else "forbidden")
        drain_startup(outbox, sink)
        assert sink.read_request_audit(request_id) == [record]
    finally:
        engine.dispose()
