"""Published rule metadata; connection details and SQL never cross this boundary."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.database_access import DatabaseQueryGrantResponse, UpsertDatabaseQueryGrantRequest


@dataclass(frozen=True, slots=True)
class DataQueryRuleDefinition:
    rule_id: str
    source_id: str
    display_name: str
    metric_id: str
    query_id: str
    rule_version: str = "1"
    definition_version_hash: str = ""
    source_version: str = ""
    data_as_of: str | None = None

    @property
    def definition_hash(self) -> str:
        return sha256(
            json.dumps(
                asdict(self), sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ).hexdigest()


class DataQueryRuleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: str
    source_id: str
    display_name: str
    metric_id: str
    rule_version: str
    definition_hash: str
    enabled: bool
    ready: bool
    source_ready: bool
    revision: int
    can_execute: bool
    reason_code: str
    source_version: str = ""
    data_as_of: str | None = None


class SetDataQueryRuleStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    expected_revision: int = Field(ge=0)
    definition_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=3, max_length=256)


class DataQueryRuleGrantResponse(DatabaseQueryGrantResponse):
    resource_type: Literal["DATA_QUERY_RULE"] = "DATA_QUERY_RULE"


class UpsertDataQueryRuleGrantRequest(UpsertDatabaseQueryGrantRequest):
    expected_revision: int = Field(ge=-1)
