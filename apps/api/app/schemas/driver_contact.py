from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class DriverContactRequestV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shipment_number: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class DriverContactResponseV1(BaseModel):
    schema_version: Literal["driver-contact.v1"] = "driver-contact.v1"
    request_id: str
    shipment_number: str
    outcome: Literal["found", "not_found", "not_registered"]
    driver_name: str | None = None
    driver_phone: str | None = None
