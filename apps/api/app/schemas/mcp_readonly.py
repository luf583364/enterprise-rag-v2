"""Safe local MCP projections; document and ChangeJob DTOs remain API-owned."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from app.domain.query_routing.query_envelope import ContractModel
from app.schemas.knowledge_base_releases import KnowledgeBaseChangeJobResponse

KbId = Annotated[str, Field(min_length=1, max_length=64)]
JobId = Annotated[str, Field(min_length=1, max_length=256)]
OperationId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class McpKnowledgeBaseV1(ContractModel):
    kb_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    active_release_id: str | None = None
    emergency_disabled: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class McpKnowledgeBasesV1(ContractModel):
    schema_version: Literal["mcp-knowledge-bases.v1"] = "mcp-knowledge-bases.v1"
    knowledge_bases: tuple[McpKnowledgeBaseV1, ...]


class McpIngestionJobsV1(ContractModel):
    schema_version: Literal["mcp-ingestion-jobs.v1"] = "mcp-ingestion-jobs.v1"
    kb_id: str = Field(min_length=1, max_length=64)
    jobs: tuple[KnowledgeBaseChangeJobResponse, ...]


class McpDocumentOperationV1(ContractModel):
    schema_version: Literal["mcp-document-operation.v1"] = "mcp-document-operation.v1"
    operation: Literal[
        "upload_document", "rename_document", "set_document_enabled", "reprocess_document"
    ]
    operation_id: OperationId
    job: KnowledgeBaseChangeJobResponse
    # This call never invokes a publication/activation endpoint. Actual publication
    # may change independently; consumers must read the governed document catalog.
    activation_performed: Literal[False] = False
