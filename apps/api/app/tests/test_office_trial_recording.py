"""Real trial/diagnostic HTTP routes and five-layer task; synthetic adjacent I/O only."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import managed_skills, operations, office_trial_runtime as trial
from app.api.auth import optional_principal, get_identity_service
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.access.network_source_service import NetworkSourceService
from app.application.observability.operation_snapshot_service import OperationSnapshotService
from app.core.config import Settings, get_settings
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.tests.test_office_skill_chat import rig as rig, actor


def trial_client(rig, tmp_path, monkeypatch, *, required=True, broken=False):
    settings = Settings(_env_file=None, server_session_memory_mode="primary")
    for flag in (
        "network_modes_v1",
        "model_access_v1",
        "server_session_memory",
        "shared_context_tool",
        "conversation_memory_actions",
        "ui",
        "observability",
    ):
        monkeypatch.setenv("FF_V2_" + flag.upper(), "true")
    monkeypatch.setenv("FF_V2_OPERATION_RECORDING_REQUIRED_V1", str(required).lower())

    class Broken(JsonlSink):
        def record_query(self, record):
            raise OSError("synthetic persistence failure")

    sink = (Broken if broken else JsonlSink)(tmp_path / "logs", durable=required)
    rig.container.observability_sink = sink
    rig.container.operation_snapshot_service = OperationSnapshotService(
        query_reader=sink, span_reader=sink
    )
    current = actor(rig, "admin")
    frozen = rig.container.runtime_snapshot_provider.freeze()

    def resolve(current, auth, snapshot, **values):
        return ResolvedNetworkContextV1(
            schema_version="resolved-network-context.v1",
            request_id=values["request_id"],
            trace_id=values["trace_id"],
            actor_id=current.actor_id,
            auth_session_id=auth,
            workspace_id=settings.canonical_organization_id,
            conversation_session_id=values["session_id"],
            network_binding_revision=1,
            answer_method="cloud",
            recipient_set_hash="a" * 64,
            release_id=frozen.release_id,
            data_profile_version=frozen.data_profile_version,
            source_binding_version=frozen.source_binding_version,
            model_access_release_id="model-test",
            authorization_revision=current.authorization_revision,
            network_policy_revision=1,
        )

    network = SimpleNamespace(
        store=SimpleNamespace(
            get_owned_bindings=lambda *a, **k: {
                "chat-admin": SimpleNamespace(answer_method="cloud", revision=1)
            }
        ),
        _identity=lambda *a: (actor(rig, "admin"), None),
        resolve_context=resolve,
    )
    monkeypatch.setattr(trial, "network_control_service", lambda *a, **k: network)
    monkeypatch.setattr(trial, "network_runtime", lambda *a: frozen)

    def models(container, settings, envelope, prepared, network, sessions):
        sources = ChatModelSources(
            envelope.network_context,
            prepared,
            NetworkSourceService(
                None,
                None,
                container.temporary_attachment_scope_resolver,
                current_actor=rig.identity.authorization.resolve_actor,
                readable_kb_ids=lambda _: (),
                document_readable=lambda *_: False,
                original_scope_contains=lambda *_: True,
                current_destination_bindings=lambda: (),
            ),
            require_owned=lambda: sessions.current_revision(prepared.request.session_id),
        )
        runtime = SimpleNamespace(
            context=envelope.network_context,
            resolve=lambda *_: SimpleNamespace(
                office_binding_metadata=lambda: {
                    "model": "synthetic",
                    "context_tokens": 32768,
                    "max_output_tokens": 4096,
                }
            ),
        )
        return runtime, sources

    monkeypatch.setattr(trial, "prepare_chat_models", models)
    app = FastAPI()
    app.include_router(managed_skills.router)
    app.include_router(managed_skills.chat_router)
    app.include_router(operations.router)
    app.dependency_overrides[managed_skills.get_container] = lambda: rig.container
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[optional_principal] = lambda: rig.principals["admin"]
    app.dependency_overrides[get_identity_service] = lambda: rig.identity
    return TestClient(app), sink, current


@pytest.mark.parametrize("required", [True, False])
def test_real_trial_entry_links_receipt_background_and_snapshot(
    rig, tmp_path, monkeypatch, required
):
    client, sink, current = trial_client(rig, tmp_path, monkeypatch, required=required)
    version = rig.catalog.register_official(current, "meeting_minutes")
    rig.catalog.check(current, version.skill_pin, expected_revision=1)
    with client:
        response = client.post(
            "/api/admin/managed-skills/trial",
            json={
                "skillPin": version.skill_pin.model_dump(mode="json"),
                "sessionId": "chat-admin",
                "message": "会议决定：本周完成验收。",
                "idempotencyKey": "recording-trial",
                "outputFormats": ["docx"],
            },
        )
        assert response.status_code == 200, response.text
        run = response.json()
        rid = run["trace_id"]
        client.portal.call(rig.runs.wait, run["run_id"])
        final = client.get(
            f"/api/chat/managed-skills/runs/{run['run_id']}", params={"sessionId": "chat-admin"}
        )
        assert final.status_code == 200, final.text
        assert final.json()["status"] == "succeeded", final.text
        snapshot = client.get("/api/admin/operations/requests/" + rid)
        assert snapshot.status_code == 200, snapshot.text
        stages = {s["layer"]: s for s in snapshot.json()["stages"]}
        assert all(
            stages[s]["status"] == "succeeded"
            for s in ("execution", "evidence", "analysis", "delivery")
        )
        assert all(
            stages[s]["artifact_refs"] for s in ("execution", "evidence", "analysis", "delivery")
        )
        q = sink.read_query(request_id=rid)
        assert q.actor_id == current.actor_id and q.session_id == "chat-admin"
        assert "REQUEST_OUTCOME_PENDING" not in q.reason_codes
        assert "OFFICE_TASK_ACCEPTED" in q.reason_codes
        receipt = next(s for s in sink.read_spans(rid) if s.name == "chat.delivery_transport")
        assert receipt.attributes["office_run_id"] == run["run_id"]
        assert json.loads(receipt.attributes["operation_stage"])["status"] == "limited"
        (tmp_path / "trial-evidence.json").write_text(
            json.dumps(
                {
                    "kind": "isolated_http_real_trial_and_snapshot_synthetic_executor",
                    "model_calls": 0,
                    "source_hashes": {
                        name: sha256(
                            (Path(__file__).resolve().parents[1] / name).read_bytes()
                        ).hexdigest()
                        for name in (
                            "api/office_trial_runtime.py",
                            "application/observability/query_log_stream.py",
                            "application/observability/operation_span_projection.py",
                            "application/orchestration/current_five_layer_runtime.py",
                        )
                    },
                    "request_id": rid,
                    "run_id": run["run_id"],
                    "actor_id": q.actor_id,
                    "session_id": q.session_id,
                    "final_status": final.json()["status"],
                    "artifacts": final.json()["artifacts"],
                    "snapshot": snapshot.json(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf8",
        )


def test_trial_registration_failure_stops_before_task(rig, tmp_path, monkeypatch):
    client, sink, current = trial_client(rig, tmp_path, monkeypatch, broken=True)
    version = rig.catalog.register_official(current, "meeting_minutes")
    rig.catalog.check(current, version.skill_pin, expected_revision=1)
    with client:
        response = client.post(
            "/api/admin/managed-skills/trial",
            json={
                "skillPin": version.skill_pin.model_dump(mode="json"),
                "sessionId": "chat-admin",
                "message": "synthetic",
                "idempotencyKey": "broken",
                "outputFormats": ["docx"],
            },
        )
        assert response.status_code == 503, response.text
        assert response.json()["detail"]["code"] == "diagnostic_persistence_unavailable"
        assert rig.operations.calls == 0 and not rig.catalog.store.list_runs()


def test_trial_without_real_owned_session_never_invents_context(rig, tmp_path, monkeypatch):
    client, sink, current = trial_client(rig, tmp_path, monkeypatch)
    version = rig.catalog.register_official(current, "meeting_minutes")
    rig.catalog.check(current, version.skill_pin, expected_revision=1)
    with client:
        response = client.post(
            "/api/admin/managed-skills/trial",
            json={
                "skillPin": version.skill_pin.model_dump(mode="json"),
                "sessionId": "missing-session",
                "message": "synthetic",
                "idempotencyKey": "no-session",
                "outputFormats": ["docx"],
            },
        )
        assert response.status_code != 200
        assert rig.operations.calls == 0 and not rig.catalog.store.list_runs()
        assert not sink.read_queries()


def test_trial_admission_failure_retains_known_failure(rig, tmp_path, monkeypatch):
    from app.application.access.network_policy_service import NetworkPolicyError

    client, sink, current = trial_client(rig, tmp_path, monkeypatch)
    version = rig.catalog.register_official(current, "meeting_minutes")
    rig.catalog.check(current, version.skill_pin, expected_revision=1)

    def deny(*a):
        raise NetworkPolicyError("source_not_readable", 403)

    monkeypatch.setattr(trial, "prepare_chat_models", deny)
    with client:
        response = client.post(
            "/api/admin/managed-skills/trial",
            json={
                "skillPin": version.skill_pin.model_dump(mode="json"),
                "sessionId": "chat-admin",
                "message": "synthetic",
                "idempotencyKey": "denied",
                "outputFormats": ["docx"],
            },
        )
        assert response.status_code == 403, response.text
        q = sink.read_queries()[0]
        assert "REQUEST_OUTCOME_PENDING" not in q.reason_codes
        assert "source_not_readable" in q.reason_codes
        assert rig.operations.calls == 0
