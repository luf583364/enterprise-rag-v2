"""Bounded write tools over fake HTTP, plus the existing API/auth contract."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest
import yaml

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session

from app.core.config import FeatureFlags, Settings
from app.mcp_readonly import create_server
from app.tests._configuration_surface_fixtures import environment_surfaces, local_application_config

_PREFIX = "/api/admin/knowledge-base-operations"
_ID = "a" * 32
_DATE = "2026-10-12T00:00:00Z"
_DOC = {
    "document_id": "doc-1",
    "revision_id": "rev-1",
    "revision_number": 1,
    "display_name": "source.txt",
    "media_type": "text/plain",
    "byte_size": 5,
    "content_hash": hashlib.sha256(b"hello").hexdigest(),
    "enabled": True,
    "status": "active",
    "created_at": _DATE,
}
_CATALOG = {
    "kb_id": "kb-1",
    "content_version_id": "content-1",
    "active_release_id": "release-1",
    "document_count": 1,
    "documents": [_DOC],
}
_TOOLS = {
    "upload_document": {"source_path": "source.txt"},
    "rename_document": {"document_id": "doc-1", "new_name": "renamed.txt"},
    "set_document_enabled": {"document_id": "doc-1", "enabled": False},
    "reprocess_document": {"document_id": "doc-1"},
}
_CHANGE_TYPES = {
    "upload_document": "add_document",
    "rename_document": "rename_document",
    "set_document_enabled": "set_document_enabled",
    "reprocess_document": "replace_document",
}


@pytest.fixture
def writable(monkeypatch, tmp_path):
    for name in (
        "MCP_READONLY_V1",
        "MCP_DOCUMENT_OPERATIONS_V1",
        "TABLE_FACTS",
        "KNOWLEDGE_BASE_RELEASE_PIPELINE",
        "UI",
    ):
        monkeypatch.setenv("FF_V2_" + name, "true")
    (tmp_path / "source.txt").write_bytes(b"hello")
    return Settings(
        _env_file=None,
        api_key="test-key",
        mcp_readonly_api_key="test-read-key",
        mcp_upload_root=tmp_path,
    )


def _job(tool):
    return {
        "kb_id": "kb-1",
        "change_job_id": "job-1",
        "target_document_id": "doc-1",
        "status": "succeeded",
        "change_type": _CHANGE_TYPES[tool],
        "attempt_count": 1,
        "max_attempts": 3,
        "result_content_version_id": "content-2",
        "created_at": _DATE,
        "updated_at": _DATE,
    }


def _ack(tool):
    if tool in {"upload_document", "rename_document"}:
        return {
            "job_id": "job-1",
            "kb_id": "kb-1",
            "file_id": "doc-1",
            "file_name": "source.txt" if tool == "upload_document" else "renamed.txt",
            "content_hash": _DOC["content_hash"],
            "content_type": "text/plain",
            "status": "pending_activation",
            "change_job_id": "job-1",
            "content_version_id": "content-2",
            "idempotency_key": _ID,
        }
    return {
        "ok": True,
        "fields": {
            "change_job_id": "job-1",
            "content_version_id": "content-2",
            "status": "succeeded",
        },
    }


async def _call(settings, handler, tool, arguments=None):
    server = create_server(settings, transport=httpx.MockTransport(handler))
    async with create_connected_server_and_client_session(server) as client:
        return await client.call_tool(
            tool, {"kb_id": "kb-1", "operation_id": _ID, **_TOOLS[tool], **(arguments or {})}
        )


@pytest.mark.anyio
@pytest.mark.parametrize("tool", _TOOLS)
async def test_four_writes_use_fixed_api_idempotency_and_verified_job(writable, tool):
    seen = []

    def handler(request):
        seen.append(request)
        assert request.headers["X-API-Key"] == (
            "test-read-key" if request.method == "GET" else "test-key"
        )
        assert request.url.host == "127.0.0.1"
        if request.method == "GET":
            return httpx.Response(
                200, json=_CATALOG if request.url.path.endswith("/documents") else _job(tool)
            )
        assert request.headers["Idempotency-Key"] == _ID
        if tool == "upload_document":
            assert request.url.path == "/api/knowledge-bases/kb-1/documents"
            assert b'filename="source.txt"' in request.read() and b"hello" in request.read()
            assert str(writable.mcp_upload_root).encode() not in request.read()
        elif tool == "rename_document":
            assert (
                request.method == "PATCH"
                and request.url.path == "/api/knowledge-bases/kb-1/files/doc-1"
            )
            assert json.loads(request.read()) == {"file_name": "renamed.txt"}
        else:
            suffix = "enable" if tool == "set_document_enabled" else "reprocess"
            assert request.url.path == "/api/admin/files/doc-1/" + suffix
            assert request.url.params["kb_id"] == "kb-1"
            if tool == "set_document_enabled":
                assert request.url.params["enabled"] == "false"
        return httpx.Response(200, json=_ack(tool))

    result = await _call(writable, handler, tool)
    assert not result.isError
    assert result.structuredContent["job"]["change_type"] == _CHANGE_TYPES[tool]
    assert result.structuredContent["activation_performed"] is False
    assert result.structuredContent["operation_id"] == _ID
    assert [request.method for request in seen] == [
        "GET",
        "PATCH" if tool == "rename_document" else "POST",
        "GET",
    ]


@pytest.mark.anyio
async def test_default_off_discovery_and_enabled_annotations(writable, monkeypatch):
    server = create_server(writable)
    async with create_connected_server_and_client_session(server) as client:
        tools = (await client.list_tools()).tools
        assert len(tools) == 8
        for tool in tools:
            if tool.name in _TOOLS:
                assert tool.annotations.readOnlyHint is False
                assert tool.annotations.idempotentHint is True
                assert tool.outputSchema
    monkeypatch.setenv("FF_V2_MCP_DOCUMENT_OPERATIONS_V1", "false")
    assert len(await create_server(writable).list_tools()) == 4


@pytest.mark.anyio
@pytest.mark.parametrize(
    "flag",
    ["MCP_DOCUMENT_OPERATIONS_V1", "MCP_READONLY_V1", "UI", "KNOWLEDGE_BASE_RELEASE_PIPELINE"],
)
async def test_runtime_disabled_never_sends_write(writable, monkeypatch, flag):
    server = create_server(
        writable, transport=httpx.MockTransport(lambda _: pytest.fail("HTTP sent"))
    )
    monkeypatch.setenv("FF_V2_" + flag, "false")
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool(
            "reprocess_document", {"kb_id": "kb-1", "document_id": "doc-1", "operation_id": _ID}
        )
    assert result.isError


@pytest.mark.anyio
@pytest.mark.parametrize("code", [401, 403, 404, 503])
async def test_preflight_failure_never_reads_file_or_writes(writable, code, monkeypatch):
    monkeypatch.setattr(
        "app.mcp_document_operations._upload_source", lambda *_: pytest.fail("file read")
    )
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(code, text="secret backend detail test-key")

    result = await _call(writable, handler, "upload_document")
    assert result.isError and len(seen) == 1 and seen[0].method == "GET"
    assert "test-key" not in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments", [{"operation_id": "bad"}, {"kb_id": "../other"}, {"document_id": "../doc"}]
)
async def test_invalid_arguments_never_write(writable, arguments):
    result = await _call(writable, lambda _: pytest.fail("HTTP sent"), "rename_document", arguments)
    assert result.isError


@pytest.mark.anyio
async def test_wrong_kb_or_missing_document_never_write(writable):
    for catalog in [
        {**_CATALOG, "kb_id": "other"},
        {**_CATALOG, "documents": [], "document_count": 0},
    ]:
        result = await _call(
            writable, lambda _: httpx.Response(200, json=catalog), "rename_document"
        )
        assert result.isError


@pytest.mark.anyio
@pytest.mark.parametrize("path", ["../secret.txt", ".env", "folder", "missing.txt", "bad.exe"])
async def test_upload_path_and_format_boundary(writable, path):
    root = writable.mcp_upload_root
    (root / ".env").write_text("secret", encoding="utf8")
    (root / "bad.exe").write_bytes(b"secret")
    (root / "folder").mkdir()
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=_CATALOG)

    result = await _call(writable, handler, "upload_document", {"source_path": path})
    assert result.isError and [request.method for request in seen] == ["GET"]
    assert "secret" not in result.model_dump_json()


def test_symlink_escape_is_blocked(writable):
    from app.mcp_document_operations import _upload_source
    from mcp.server.fastmcp.exceptions import ToolError

    target = writable.mcp_upload_root.parent / "outside.txt"
    target.write_bytes(b"outside")
    link = writable.mcp_upload_root / "linked.txt"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("host does not permit symlink creation")
    with pytest.raises(ToolError, match="SCOPE_DENIED"):
        _upload_source(writable, str(link))


@pytest.mark.anyio
async def test_upload_size_is_bounded(writable, monkeypatch):
    monkeypatch.setattr("app.mcp_document_operations.MAX_UPLOAD_BYTES", 2)
    # The shared validator remains authoritative; force its same limit in this test.
    monkeypatch.setattr("app.api.upload_security.MAX_UPLOAD_BYTES", 2)
    result = await _call(writable, lambda _: httpx.Response(200, json=_CATALOG), "upload_document")
    assert result.isError and "UPLOAD_TOO_LARGE" in result.model_dump_json()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "redirect",
        "invalid_json",
        "wrong_kb",
        "wrong_key",
        "wrong_name",
        "wrong_job_scope",
        "status_unavailable",
    ],
)
async def test_after_write_failure_is_unconfirmed_and_never_retried(writable, failure):
    writes = []

    def handler(request):
        if request.url.path.endswith("/documents"):
            return httpx.Response(200, json=_CATALOG)
        if request.method == "PATCH":
            writes.append(request)
            if failure == "timeout":
                raise httpx.ReadTimeout("secret test-key", request=request)
            if failure == "redirect":
                return httpx.Response(307, headers={"Location": "https://outside.invalid/"})
            if failure == "invalid_json":
                return httpx.Response(200, text="secret")
            ack = _ack("rename_document")
            if failure in {"wrong_kb", "wrong_key", "wrong_name"}:
                ack[
                    {
                        "wrong_kb": "kb_id",
                        "wrong_key": "idempotency_key",
                        "wrong_name": "file_name",
                    }[failure]
                ] = "other"
            return httpx.Response(200, json=ack)
        if failure == "status_unavailable":
            return httpx.Response(503, text="secret")
        job = _job("rename_document")
        if failure == "wrong_job_scope":
            job["target_document_id"] = "other"
        return httpx.Response(200, json=job)

    result = await _call(writable, handler, "rename_document")
    assert result.isError and "MCP_OPERATION_UNCONFIRMED" in result.model_dump_json()
    assert _ID in result.model_dump_json()
    assert "secret" not in result.model_dump_json() and "test-key" not in result.model_dump_json()
    assert len(writes) == 1


def test_configuration_default_off_and_mirrors(monkeypatch):
    name = "FF_V2_MCP_DOCUMENT_OPERATIONS_V1"
    monkeypatch.delenv(name, raising=False)
    assert FeatureFlags(_env_file=None).mcp_document_operations_v1 is False
    root = Path(__file__).resolve().parents[4]
    assert local_application_config(root)["feature_flags"]["mcp_document_operations_v1"] is True
    example = yaml.safe_load((root / "apps/api/config/application.example.yaml").read_text("utf8"))
    assert example["feature_flags"]["mcp_document_operations_v1"] is False
    for path in environment_surfaces(root):
        lines = path.read_text("utf8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(name + "="))
        assert lines[index] == name + ("=false" if path.name == ".env.example" else "=true")
        assert all(token in lines[index - 1] for token in ("依赖", "数据", "关闭"))


@pytest.mark.anyio
async def test_upload_real_api_auth_and_idempotent_replay(writable, monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from fastapi import FastAPI

    from app.api.auth import get_identity_service
    from app.api.documents import router as documents_router
    from app.api.knowledge_base_releases import (
        router as operations_router,
        get_knowledge_base_operations_service,
    )
    from app.application.bootstrap.container import get_container
    from app.application.access.effective_capability_service import AuthorizationContext
    from app.application.knowledge_base.knowledge_base_operations_service import (
        KnowledgeBaseDocumentCatalog,
    )
    from app.core.config import get_settings
    from app.domain.identity.models import UserStatus
    from app.domain.knowledge_base.change_jobs import AddDocumentChange, KnowledgeBaseChangeJob
    from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry

    registry = InMemoryKnowledgeRegistry()
    registry.create("kb-1", "Knowledge", owner_actor_id="legacy-api-key")
    jobs = {}
    calls = []

    class Changes:
        def add_document(self, kb_id, *, idempotency_key, content, display_name, media_type):
            assert kb_id == "kb-1" and content == b"hello" and media_type == "text/plain"
            if idempotency_key not in jobs:
                calls.append(idempotency_key)
                now = datetime.now(UTC)
                jobs[idempotency_key] = KnowledgeBaseChangeJob(
                    change_job_id="job-1",
                    kb_id=kb_id,
                    idempotency_key=idempotency_key,
                    status="succeeded",
                    change=AddDocumentChange(
                        document_id="doc-1",
                        revision_id="rev-1",
                        content_hash=_DOC["content_hash"],
                        display_name=display_name,
                    ),
                    attempt_count=1,
                    max_attempts=3,
                    result_content_version_id="content-2",
                    created_at=now,
                    updated_at=now,
                    started_at=now,
                    completed_at=now,
                )
            return jobs[idempotency_key]

    class Operations:
        def get_document_catalog(self, kb_id, *, actor_id, role):
            assert kb_id == "kb-1" and actor_id == "legacy-api-key"
            assert role.has_capability("knowledge.kb.manage")
            return KnowledgeBaseDocumentCatalog.model_validate(_CATALOG)

        def get_change_job(self, kb_id, change_job_id, *, actor_id, role):
            assert kb_id == "kb-1" and change_job_id == "job-1"
            assert actor_id == "legacy-api-key" and role.has_capability("knowledge.kb.manage")
            return jobs[_ID]

    container = SimpleNamespace(
        kb_registry=registry,
        knowledge_base_release_pipeline_enabled=True,
        knowledge_base_change_service=Changes(),
    )
    app = FastAPI()
    app.include_router(documents_router)
    app.include_router(operations_router)
    app.dependency_overrides[get_settings] = lambda: writable
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_knowledge_base_operations_service] = lambda: Operations()
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authenticate=lambda _: None,
        authorization=SimpleNamespace(
            resolve=lambda principal: AuthorizationContext(
                actor_id=principal.user_id,
                actor_username=principal.username,
                user_status=UserStatus.ACTIVE,
                role_keys=("admin",),
                capability_keys=frozenset({"knowledge.kb.manage", "system.platform.manage"}),
                authorization_revision=1,
            )
        ),
    )
    transport = httpx.ASGITransport(app=app)
    server = create_server(writable, transport=transport)
    args = {"kb_id": "kb-1", "source_path": "source.txt", "operation_id": _ID}
    async with create_connected_server_and_client_session(server) as client:
        first = await client.call_tool("upload_document", args)
        replay = await client.call_tool("upload_document", args)
        assert not first.isError and not replay.isError
        assert first.structuredContent == replay.structuredContent
        assert first.structuredContent["activation_performed"] is False
    assert calls == [_ID]
    bad = create_server(
        Settings(
            _env_file=None,
            api_key="wrong-key",
            mcp_readonly_api_key="wrong-read-key",
            mcp_upload_root=writable.mcp_upload_root,
        ),
        transport=transport,
    )
    async with create_connected_server_and_client_session(bad) as client:
        result = await client.call_tool("upload_document", args)
        assert result.isError and "HTTP 401" in result.model_dump_json()
    assert calls == [_ID]
    monkeypatch.setenv("FF_V2_MCP_DOCUMENT_OPERATIONS_V1", "false")
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        result = await client.post(
            "/api/knowledge-bases/kb-1/documents",
            headers={
                "X-API-Key": "test-key",
                "Idempotency-Key": _ID,
            },
            files={"file": ("source.txt", b"hello", "text/plain")},
        )
    assert result.status_code == 200 and calls == [_ID]
