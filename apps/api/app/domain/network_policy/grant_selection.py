"""Read-only choices; selecting metadata never grants source authority."""

from typing import Literal

from pydantic import Field

from app.domain.model_access.contracts import ModelAccessDTO, ObjectId
from app.domain.network_policy.contracts import NetworkRecipientV1, SourceVersionRefV1


class EgressSourceChoiceV1(ModelAccessDTO):
    source_kind: Literal["document", "attachment"]
    source_id: ObjectId
    display_name: str = Field(min_length=1, max_length=512)
    scope_id: ObjectId
    scope_display_name: str = Field(min_length=1, max_length=512)
    status: Literal["published", "uploaded", "ready"]


class EgressSourceChoicePageV1(ModelAccessDTO):
    schema_version: Literal["network-grant-selection.v1"] = "network-grant-selection.v1"
    items: tuple[EgressSourceChoiceV1, ...] = Field(max_length=100)
    next_cursor: ObjectId | None = None


class EgressSourceVersionV1(ModelAccessDTO):
    schema_version: Literal["network-grant-selection.v1"] = "network-grant-selection.v1"
    source: SourceVersionRefV1


class EgressRecipientChoicesV1(ModelAccessDTO):
    schema_version: Literal["network-grant-selection.v1"] = "network-grant-selection.v1"
    model_access_release_id: ObjectId
    items: tuple[NetworkRecipientV1, ...] = Field(max_length=100)
