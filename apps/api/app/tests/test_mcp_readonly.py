"""Protocol, failure and data-scope checks for the optional local MCP adapter."""

from pathlib import Path

import anyio
import httpx
import pytest
import yaml

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session

from app.core.config import FeatureFlags, Settings
from app.mcp_readonly import create_server
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
)

_PREFIX = "/api/admin/knowledge-base-operations"
_JOB = {
    "change_job_id": "job-1",
    "kb_id": "kb-1",
    "target_document_id": "doc-1",
    "status": "succeeded",
    "change_type": "add_document",
    "attempt_count": 1,
    "max_attempts": 3,
    "result_content_version_id": "content-1",
    "created_at": "2026-10-12T00:00:00Z",
    "updated_at": "2026-10-12T00:01:00Z",
}
_CATALOG = {
    "kb_id": "kb-1",
    "content_version_id": "content-1",
    "active_release_id": None,
    "document_count": 0,
    "documents": [],
}


@pytest.fixture
def enabled(monkeypatch):
    for name in ("MCP_READONLY_V1", "TABLE_FACTS", "KNOWLEDGE_BASE_RELEASE_PIPELINE"):
        monkeypatch.setenv(f"FF_V2_{name}", "true")
    return Settings(
        _env_file=None, api_key="management-key", mcp_readonly_api_key="test-key", api_port=5100
    )


async def _call(settings, handler, tool, arguments=None):
    server = create_server(settings, transport=httpx.MockTransport(handler))
    async with create_connected_server_and_client_session(server) as client:
        return await client.call_tool(tool, arguments or {})


@pytest.mark.anyio
async def test_protocol_discovery_and_all_tools_use_authenticated_get(enabled, caplog):
    seen = []

    def handler(request):
        seen.append(request)
        assert request.method == "GET"
        assert request.url.host == "127.0.0.1"
        assert request.headers["X-API-Key"] == "test-key"
        assert len(request.headers["X-Request-ID"]) == 32
        assert len(request.headers["X-Trace-ID"]) == 32
        payloads = {
            "/api/knowledge-bases": [
                {
                    "kb_id": "kb-1",
                    "name": "Knowledge",
                    "collection_name": "internal-index",
                    "owner_actor_id": "private-owner",
                }
            ],
            f"{_PREFIX}/kb/kb-1/documents": _CATALOG,
            f"{_PREFIX}/jobs": [_JOB],
            f"{_PREFIX}/jobs/kb-1/job-1": _JOB,
        }
        return httpx.Response(200, json=payloads[request.url.path])

    server = create_server(enabled, transport=httpx.MockTransport(handler))
    async with create_connected_server_and_client_session(server) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == {
            "list_knowledge_bases",
            "list_documents",
            "list_ingestion_jobs",
            "get_ingestion_status",
        }
        for tool in tools:
            assert tool.outputSchema
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.destructiveHint is False
            assert tool.annotations.openWorldHint is False
        bases = await client.call_tool("list_knowledge_bases", {})
        assert bases.structuredContent["knowledge_bases"][0]["kb_id"] == "kb-1"
        assert "internal-index" not in bases.model_dump_json()
        assert "private-owner" not in bases.model_dump_json()
        docs = await client.call_tool("list_documents", {"kb_id": "kb-1"})
        assert docs.structuredContent["active_release_id"] is None
        jobs = await client.call_tool(
            "list_ingestion_jobs", {"kb_id": "kb-1", "status": "succeeded", "limit": 2}
        )
        assert jobs.structuredContent["jobs"][0]["status"] == "succeeded"
        job = await client.call_tool(
            "get_ingestion_status", {"kb_id": "kb-1", "change_job_id": "job-1"}
        )
        assert job.structuredContent["result_content_version_id"] == "content-1"
        assert not any(result.isError for result in (bases, docs, jobs, job))
        write = await client.call_tool("delete_document", {"kb_id": "kb-1"})
        assert write.isError
    assert len(seen) == 4
    assert dict(seen[2].url.params) == {"kb_id": "kb-1", "limit": "2", "status": "succeeded"}
    assert "readonly_mcp operation=list_documents" in caplog.text
    assert "test-key" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "flag", ["MCP_READONLY_V1", "TABLE_FACTS", "KNOWLEDGE_BASE_RELEASE_PIPELINE"]
)
async def test_disabled_or_missing_prerequisite_never_calls_api(enabled, monkeypatch, flag):
    server = create_server(
        enabled, transport=httpx.MockTransport(lambda _: pytest.fail("HTTP sent"))
    )
    async with create_connected_server_and_client_session(server) as client:
        monkeypatch.setenv(f"FF_V2_{flag}", "false")
        result = await client.call_tool("list_knowledge_bases", {})
    assert result.isError
    assert (
        "MCP_DISABLED" in result.model_dump_json()
        if flag == "MCP_READONLY_V1"
        else ("MCP_PREREQUISITE_MISSING" in result.model_dump_json())
    )


@pytest.mark.anyio
@pytest.mark.parametrize("key", ["", "change_me"])
async def test_missing_credentials_fail_closed(enabled, key):
    result = await _call(
        Settings(_env_file=None, api_key=enabled.api_key, mcp_readonly_api_key=key),
        lambda _: pytest.fail("HTTP sent"),
        "list_knowledge_bases",
    )
    assert result.isError and "MCP_CREDENTIAL_MISSING" in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize("code", [301, 401, 403, 404, 409, 503])
async def test_api_errors_and_redirects_do_not_leak_or_retry(enabled, code):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            code,
            text="secret-path /internal/private test-key",
            headers={"Location": "https://external.invalid/"},
        )

    result = await _call(enabled, handler, "list_knowledge_bases")
    assert result.isError and f"HTTP {code}" in result.model_dump_json()
    assert "secret-path" not in result.model_dump_json()
    assert "test-key" not in result.model_dump_json()
    assert len(seen) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
async def test_network_failure_is_safe(enabled, error):
    def handler(request):
        raise error("test-key secret-url", request=request)

    result = await _call(enabled, handler, "list_knowledge_bases")
    assert result.isError
    assert "test-key" not in result.model_dump_json()
    assert "MCP_API_" in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize("payload", [{"secret": "test-key"}, "bad-json"])
async def test_invalid_response_is_safe(enabled, payload):
    result = await _call(
        enabled, lambda _: httpx.Response(200, json=payload), "list_knowledge_bases"
    )
    assert result.isError and "MCP_INVALID_RESPONSE" in result.model_dump_json()
    assert "test-key" not in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "args", "payload"),
    [
        ("list_documents", {"kb_id": "kb-1"}, {**_CATALOG, "kb_id": "kb-other"}),
        ("list_ingestion_jobs", {"kb_id": "kb-1"}, [{**_JOB, "kb_id": "kb-other"}]),
        ("list_ingestion_jobs", {"kb_id": "kb-1", "status": "failed"}, [_JOB]),
        ("list_ingestion_jobs", {"kb_id": "kb-1", "limit": 1}, [_JOB, _JOB]),
        (
            "get_ingestion_status",
            {"kb_id": "kb-1", "change_job_id": "job-1"},
            {**_JOB, "change_job_id": "other-job"},
        ),
    ],
)
async def test_scope_or_job_correspondence_fails_closed(enabled, tool, args, payload):
    result = await _call(enabled, lambda _: httpx.Response(200, json=payload), tool, args)
    assert result.isError and "MCP_SCOPE_MISMATCH" in result.model_dump_json()
    assert "kb-other" not in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments",
    [
        {"kb_id": "../other"},
        {"kb_id": ".."},
        {"kb_id": "x?admin=true"},
        {"kb_id": "%2f"},
        {"kb_id": "x\\other"},
        {"kb_id": ""},
        {"kb_id": "x" * 65},
    ],
)
async def test_ids_cannot_change_the_target_path(enabled, arguments):
    result = await _call(enabled, lambda _: pytest.fail("HTTP sent"), "list_documents", arguments)
    assert result.isError


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments",
    [
        {"kb_id": "kb-1", "limit": 0},
        {"kb_id": "kb-1", "limit": 101},
        {"kb_id": "kb-1", "status": "unknown"},
        {},
    ],
)
async def test_job_filters_are_bounded(enabled, arguments):
    result = await _call(
        enabled, lambda _: pytest.fail("HTTP sent"), "list_ingestion_jobs", arguments
    )
    assert result.isError


@pytest.mark.anyio
async def test_response_size_ceiling(enabled, monkeypatch):
    monkeypatch.setattr("app.mcp_readonly._MAX_RESPONSE_BYTES", 8)
    result = await _call(
        enabled, lambda _: httpx.Response(200, text="x" * 9), "list_knowledge_bases"
    )
    assert result.isError and "MCP_RESPONSE_TOO_LARGE" in result.model_dump_json()


@pytest.mark.anyio
async def test_total_request_deadline(enabled, monkeypatch):
    monkeypatch.setattr("app.mcp_readonly._TIMEOUT_SECONDS", 0.01)

    async def handler(request):
        await anyio.sleep(0.1)
        return httpx.Response(200, json=[])

    result = await _call(enabled, handler, "list_knowledge_bases")
    assert result.isError and "MCP_API_TIMEOUT" in result.model_dump_json()


@pytest.mark.anyio
async def test_client_cancellation_stops_the_api_read(enabled):
    from mcp import types

    started, cancelled = anyio.Event(), anyio.Event()
    request_ids = []

    async def handler(request):
        request_ids.append(server.get_context().request_context.request_id)
        started.set()
        try:
            await anyio.sleep_forever()
        finally:
            cancelled.set()

    server = create_server(enabled, transport=httpx.MockTransport(handler))
    async with create_connected_server_and_client_session(server) as client:
        async with anyio.create_task_group() as group:
            group.start_soon(client.call_tool, "list_knowledge_bases", {})
            with anyio.fail_after(2):
                await started.wait()
            await client.send_notification(
                types.ClientNotification(
                    types.CancelledNotification(
                        params=types.CancelledNotificationParams(requestId=request_ids[0])
                    )
                )
            )
            with anyio.fail_after(2):
                await cancelled.wait()
            group.cancel_scope.cancel()


def test_disabled_launcher_exits_without_protocol_output(enabled, monkeypatch, capsys):
    from app.mcp_readonly import main

    monkeypatch.setenv("FF_V2_MCP_READONLY_V1", "false")
    monkeypatch.setattr("app.mcp_readonly.get_settings", lambda: enabled)
    with pytest.raises(SystemExit, match="1"):
        main()
    captured = capsys.readouterr()
    assert captured.out == "" and "MCP_DISABLED" in captured.err
    assert "test-key" not in captured.err


@pytest.mark.anyio
async def test_adapter_preserves_real_api_authentication_and_flag_off_compatibility(
    enabled,
    monkeypatch,
):
    from types import SimpleNamespace

    from fastapi import FastAPI

    from app.api.auth import get_identity_service
    from app.api.knowledge_bases import router
    from app.application.bootstrap.container import get_container
    from app.application.access.effective_capability_service import AuthorizationContext
    from app.core.config import get_settings
    from app.domain.identity.models import UserStatus
    from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry

    registry = InMemoryKnowledgeRegistry()
    registry.create("kb-1", "Knowledge")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_settings] = lambda: enabled
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(kb_registry=registry)
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authenticate=lambda _: None,
        authorization=SimpleNamespace(
            resolve=lambda principal: AuthorizationContext(
                actor_id=principal.user_id,
                actor_username=principal.username,
                user_status=UserStatus.ACTIVE,
                role_keys=(),
                capability_keys=frozenset({"knowledge.kb.read", "system.platform.manage"}),
                authorization_revision=1,
            )
        ),
    )
    transport = httpx.ASGITransport(app=app)
    server = create_server(enabled, transport=transport)
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool("list_knowledge_bases", {})
        assert not result.isError and len(result.structuredContent["knowledge_bases"]) == 1
    bad = create_server(
        Settings(_env_file=None, mcp_readonly_api_key="wrong-key"), transport=transport
    )
    async with create_connected_server_and_client_session(bad) as client:
        result = await client.call_tool("list_knowledge_bases", {})
        assert result.isError and "HTTP 401" in result.model_dump_json()
    monkeypatch.setenv("FF_V2_MCP_READONLY_V1", "false")
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/knowledge-bases", headers={"X-API-Key": "management-key"})
    assert response.status_code == 200


def test_default_off_and_rollout_mirrors(monkeypatch):
    name = "FF_V2_MCP_READONLY_V1"
    monkeypatch.delenv(name)
    assert FeatureFlags(_env_file=None).mcp_readonly_v1 is False
    root = Path(__file__).resolve().parents[4]
    assert local_application_config(root)["feature_flags"]["mcp_readonly_v1"] is True
    example = yaml.safe_load((root / "apps/api/config/application.example.yaml").read_text("utf8"))
    assert example["feature_flags"]["mcp_readonly_v1"] is False
    for path in environment_surfaces(root):
        lines = path.read_text("utf8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(name + "="))
        assert lines[index] == name + ("=false" if path.name == ".env.example" else "=true")
        assert "依赖" in lines[index - 1] and "关闭" in lines[index - 1]
