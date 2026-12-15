"""Four document mutations; API owns authorization, idempotency and versions."""

from __future__ import annotations

import asyncio
import hashlib
import mimetypes
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app.api.upload_security import MAX_UPLOAD_BYTES, UploadRejected, validate_upload
from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseDocumentCatalog,
)
from app.core.config import Settings
from app.schemas.admin import ActionResult
from app.schemas.documents import DocumentWriteResponse, RenameFileRequest
from app.schemas.knowledge_base_releases import KnowledgeBaseChangeJobResponse
from app.schemas.mcp_readonly import KbId, JobId, OperationId, McpDocumentOperationV1

_ROOT = Path(__file__).resolve().parents[3]
_OPERATIONS = "/api/admin/knowledge-base-operations"
_WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def _upload_source(settings: Settings, source_path: str) -> tuple[str, bytes, str]:
    try:
        root = settings.mcp_upload_root
        root = (root if root.is_absolute() else _ROOT / root).resolve(strict=True)
        source = (root / source_path).resolve(strict=True)
        if not source.is_relative_to(root) or not source.is_file():
            raise ToolError("MCP_UPLOAD_SCOPE_DENIED")
        with source.open("rb") as stream:
            content = stream.read(MAX_UPLOAD_BYTES + 1)
        mime = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        validation = validate_upload(source.name, mime, content)
        return validation.file_name, content, validation.content_type
    except (OSError, ValueError):
        raise ToolError("MCP_UPLOAD_SOURCE_UNAVAILABLE") from None
    except UploadRejected as exc:
        raise ToolError(f"MCP_UPLOAD_REJECTED: {exc.code}") from None


def register_document_operations(
    server: FastMCP,
    settings: Settings,
    request: Callable[..., Awaitable[Any]],
    encode_id: Callable[[str], str],
) -> None:
    async def authorize(kb_id: str, document_id: str | None = None) -> None:
        flags = settings.flags
        if not flags.mcp_document_operations_v1:
            raise ToolError("MCP_WRITES_DISABLED")
        if not flags.ui:
            raise ToolError("MCP_PREREQUISITE_MISSING: UI management API required")
        if document_id is not None:
            encode_id(document_id)
        catalog = await request(
            "document_write_preflight",
            f"{_OPERATIONS}/kb/{encode_id(kb_id)}/documents",
            KnowledgeBaseDocumentCatalog,
            scope_matches=lambda item: item.kb_id == kb_id,
        )
        if document_id is not None:
            if not any(item.document_id == document_id for item in catalog.documents):
                raise ToolError("MCP_DOCUMENT_NOT_IN_CATALOG")

    async def execute(
        operation: Literal[
            "upload_document", "rename_document", "set_document_enabled", "reprocess_document"
        ],
        kb_id: str,
        operation_id: str,
        path: str,
        contract: type[DocumentWriteResponse] | type[ActionResult],
        change_type: str,
        document_id: str | None = None,
        **kwargs: Any,
    ) -> McpDocumentOperationV1:
        job_id: str | None = None
        try:
            async with asyncio.timeout(150):
                ack = await request(operation, path, contract, operation_id=operation_id, **kwargs)
                if isinstance(ack, DocumentWriteResponse):
                    if (
                        ack.kb_id != kb_id
                        or ack.idempotency_key != operation_id
                        or not ack.change_job_id
                        or ack.job_id != ack.change_job_id
                        or not ack.file_id
                        or (document_id is not None and ack.file_id != document_id)
                    ):
                        raise ToolError("MCP_SCOPE_MISMATCH")
                    if (
                        operation == "upload_document"
                        and ack.content_hash
                        != hashlib.sha256(kwargs["files"]["file"][1]).hexdigest()
                    ):
                        raise ToolError("MCP_SCOPE_MISMATCH")
                    expected_name = (
                        kwargs["files"]["file"][0]
                        if operation == "upload_document"
                        else kwargs["json"]["file_name"]
                    )
                    if ack.file_name != expected_name:
                        raise ToolError("MCP_SCOPE_MISMATCH")
                    document_id, job_id, content_version = (
                        ack.file_id,
                        ack.change_job_id,
                        ack.content_version_id,
                    )
                else:
                    job_id = ack.fields.get("change_job_id")
                    content_version = ack.fields.get("content_version_id") or None
                    if not job_id or ack.fields.get("status") not in {
                        "queued",
                        "running",
                        "succeeded",
                        "failed",
                        "cancelled",
                    }:
                        raise ToolError("MCP_INVALID_RESPONSE")
                job = await request(
                    "document_write_status",
                    f"{_OPERATIONS}/jobs/{encode_id(kb_id)}/{encode_id(job_id)}",
                    KnowledgeBaseChangeJobResponse,
                    scope_matches=lambda item: (
                        item.kb_id == kb_id
                        and item.change_job_id == job_id
                        and item.target_document_id == document_id
                        and item.change_type == change_type
                        and (
                            content_version is None
                            or item.result_content_version_id == content_version
                        )
                        and (
                            item.status != "succeeded" or item.result_content_version_id is not None
                        )
                    ),
                )
                return McpDocumentOperationV1(
                    operation=operation, operation_id=operation_id, job=job
                )
        except (ToolError, TimeoutError):
            raise ToolError(
                f"MCP_OPERATION_UNCONFIRMED: operation_id={operation_id}; "
                "do not assume failure or activation; retry only with the same ID and parameters"
            ) from None

    @server.tool(annotations=_WRITE)
    async def upload_document(
        kb_id: KbId,
        source_path: Annotated[str, Field(min_length=1, max_length=4096)],
        operation_id: OperationId,
    ) -> McpDocumentOperationV1:
        """Upload a user-selected file under MCP_UPLOAD_ROOT. Creates a candidate, never publishes.

        Keep operation_id and the identical file/parameters for any retry after an uncertain result.
        """
        await authorize(kb_id)
        try:
            async with asyncio.timeout(30):
                file = await asyncio.to_thread(_upload_source, settings, source_path)
        except TimeoutError:
            raise ToolError("MCP_UPLOAD_SOURCE_TIMEOUT: no write request was sent") from None
        return await execute(
            "upload_document",
            kb_id,
            operation_id,
            f"/api/knowledge-bases/{encode_id(kb_id)}/documents",
            DocumentWriteResponse,
            "add_document",
            method="POST",
            files={"file": file},
        )

    @server.tool(annotations=_WRITE)
    async def rename_document(
        kb_id: KbId,
        document_id: JobId,
        new_name: Annotated[str, Field(min_length=1, max_length=512)],
        operation_id: OperationId,
    ) -> McpDocumentOperationV1:
        """Submit a KB-scoped document rename; publication is a separate operation."""
        body = RenameFileRequest(file_name=new_name)
        await authorize(kb_id, document_id)
        return await execute(
            "rename_document",
            kb_id,
            operation_id,
            f"/api/knowledge-bases/{encode_id(kb_id)}/files/{encode_id(document_id)}",
            DocumentWriteResponse,
            "rename_document",
            document_id,
            method="PATCH",
            json=body.model_dump(),
        )

    @server.tool(annotations=_WRITE)
    async def set_document_enabled(
        kb_id: KbId,
        document_id: JobId,
        enabled: bool,
        operation_id: OperationId,
    ) -> McpDocumentOperationV1:
        """Submit enable/disable for one catalog document. Does not activate or delete it."""
        await authorize(kb_id, document_id)
        return await execute(
            "set_document_enabled",
            kb_id,
            operation_id,
            f"/api/admin/files/{encode_id(document_id)}/enable",
            ActionResult,
            "set_document_enabled",
            document_id,
            method="POST",
            params={"kb_id": kb_id, "enabled": str(enabled).lower()},
        )

    @server.tool(annotations=_WRITE)
    async def reprocess_document(
        kb_id: KbId,
        document_id: JobId,
        operation_id: OperationId,
    ) -> McpDocumentOperationV1:
        """Reprocess an existing catalog document using the API's versioned replacement path.

        This does not claim worker leases or retry arbitrary ChangeJobs, and never activates a release.
        """
        await authorize(kb_id, document_id)
        return await execute(
            "reprocess_document",
            kb_id,
            operation_id,
            f"/api/admin/files/{encode_id(document_id)}/reprocess",
            ActionResult,
            "replace_document",
            document_id,
            method="POST",
            params={"kb_id": kb_id},
        )
