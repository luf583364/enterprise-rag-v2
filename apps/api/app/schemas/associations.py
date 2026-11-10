"""Administrative relationship metadata; never includes business rows or SQL."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entity_registry.association_catalog import AssociationCapabilityContract
from app.domain.entity_registry.associations import (
    AssociationDefinition,
    AssociationDraft,
    DocumentEntityScope,
)


class AssociationInspection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: AssociationDraft
    publication: Literal["draft", "published", "changed"]
    active_definition: AssociationDefinition | None = None
    validation: Literal["valid", "invalid", "not_checked"]
    reason_codes: tuple[str, ...] = ()


class AssociationCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capabilities: tuple[AssociationCapabilityContract, ...]
    associations: tuple[AssociationInspection, ...]
    active_release_id: str | None
    limitations: tuple[str, ...] = (
        "合同校验通过不代表已完成业务查询验证；每次执行仍须单独检查数据权限。",
        "未列出的系统能力尚未接入，不能从资料描述推断实时业务状态。",
    )


class AssociationValidationResponse(BaseModel):
    valid: bool
    reason_codes: tuple[str, ...]


class DocumentAssociationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: DocumentEntityScope
    basis: str = Field(min_length=1, max_length=1000)
