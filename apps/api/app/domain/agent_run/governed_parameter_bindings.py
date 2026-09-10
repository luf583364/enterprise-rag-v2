"""Self-verifying, provider-neutral parameter bindings for governed analytics.

The artifact binds logical parameter names to typed values only. It cannot
carry SQL, physical identifiers, provider settings, or connection details.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveRefV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION = "governed-parameter-bindings.v1"
GOVERNED_PARAMETER_SCHEMA_V1_SCHEMA_VERSION = "governed-parameter-schema.v1"

RegistryId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=256,
        pattern=r"^[a-z][a-z0-9._-]*$",
    ),
]
ParameterName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]


class GovernedParameterSchemaRefV1(ContractModel):
    """Exact schema artifact governing one logical parameter."""

    parameter_name: ParameterName
    value_type: Literal["date", "datetime"] = "date"
    schema_ref: VersionedArtifactRefV1
    required: Literal[True] = True

    @model_validator(mode="after")
    def _schema_ref_is_typed(self) -> "GovernedParameterSchemaRefV1":
        if self.schema_ref.artifact_schema_version != GOVERNED_PARAMETER_SCHEMA_V1_SCHEMA_VERSION:
            raise ValueError("parameter schema ref must identify governed-parameter-schema.v1")
        return self


class _GovernedParameterSchemaPayloadV1(ContractModel):
    schema_id: ContractId
    revision: int = Field(default=1, ge=1)
    query_id: RegistryId
    query_version: NonEmptyStr
    parameter_name: ParameterName
    value_type: Literal["date", "datetime"] = "date"
    required: Literal[True] = True

    @model_validator(mode="after")
    def _identity_is_deterministic(self) -> "_GovernedParameterSchemaPayloadV1":
        expected = f"parameter-schema:{self.query_id}:{self.query_version}:{self.parameter_name}"
        if self.schema_id != expected:
            raise ValueError("parameter schema ID must derive from query identity and name")
        return self


class GovernedParameterSchemaArtifactV1(_GovernedParameterSchemaPayloadV1):
    """Self-verifying schema for one required logical date parameter."""

    schema_version: Literal[GOVERNED_PARAMETER_SCHEMA_V1_SCHEMA_VERSION] = (
        GOVERNED_PARAMETER_SCHEMA_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(
        cls,
        *,
        query_id: str,
        query_version: str,
        parameter_name: str,
        value_type: Literal["date", "datetime"] = "date",
        revision: int = 1,
    ) -> "GovernedParameterSchemaArtifactV1":
        payload = _GovernedParameterSchemaPayloadV1(
            schema_id=f"parameter-schema:{query_id}:{query_version}:{parameter_name}",
            revision=revision,
            query_id=query_id,
            query_version=query_version,
            parameter_name=parameter_name,
            value_type=value_type,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedParameterSchemaArtifactV1":
        payload = _GovernedParameterSchemaPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed parameter schema content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.schema_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def to_parameter_ref(self) -> GovernedParameterSchemaRefV1:
        return GovernedParameterSchemaRefV1(
            parameter_name=self.parameter_name,
            value_type=self.value_type,
            schema_ref=self.to_ref(),
            required=self.required,
        )


class GovernedDateParameterV1(ContractModel):
    """One P0 date parameter; numeric timestamps and datetimes are forbidden."""

    parameter_name: ParameterName
    value_type: Literal["date"] = "date"
    value: date

    @field_validator("value", mode="before")
    @classmethod
    def _date_is_not_numeric_or_datetime(cls, value: object) -> object:
        if isinstance(value, (bool, int, float, datetime)):
            raise ValueError("governed date parameters require a calendar date")
        return value


class GovernedDateTimeParameterV1(ContractModel):
    """One exact instant retaining its explicit timezone offset."""

    parameter_name: ParameterName
    value_type: Literal["datetime"] = "datetime"
    value: datetime

    @field_validator("value")
    @classmethod
    def _datetime_is_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("governed datetime parameters must be timezone-aware")
        return value


GovernedTemporalParameterV1: TypeAlias = GovernedDateParameterV1 | GovernedDateTimeParameterV1


class _GovernedParameterBindingsPayloadV1(ContractModel):
    binding_id: ContractId
    revision: int = Field(default=1, ge=1)
    parent_binding_ref: VersionedArtifactRefV1 | None = None
    query_id: RegistryId
    query_version: NonEmptyStr
    parameter_schema_refs: tuple[GovernedParameterSchemaRefV1, ...] = Field(
        min_length=1,
        max_length=32,
    )
    parameters: tuple[GovernedTemporalParameterV1, ...] = Field(min_length=1, max_length=32)
    analysis_directive_ref: AnalysisDirectiveRefV2
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1

    @model_validator(mode="after")
    def _binding_closure_is_complete(self) -> "_GovernedParameterBindingsPayloadV1":
        if self.revision == 1:
            if self.parent_binding_ref is not None:
                raise ValueError("initial parameter bindings cannot carry a parent ref")
        else:
            parent = self.parent_binding_ref
            if parent is None:
                raise ValueError("revised parameter bindings require a parent ref")
            if (
                parent.artifact_id != self.binding_id
                or parent.artifact_schema_version != GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION
                or parent.revision != self.revision - 1
            ):
                raise ValueError("parameter bindings parent must identify the prior revision")

        schema_names = tuple(item.parameter_name for item in self.parameter_schema_refs)
        parameter_names = tuple(item.parameter_name for item in self.parameters)
        if schema_names != tuple(sorted(schema_names)):
            raise ValueError("parameter schema refs must use canonical name order")
        if parameter_names != tuple(sorted(parameter_names)):
            raise ValueError("parameters must use canonical name order")
        if len(schema_names) != len(set(schema_names)):
            raise ValueError("parameter schema refs must be unique by parameter name")
        if len(parameter_names) != len(set(parameter_names)):
            raise ValueError("parameters must be unique by parameter name")
        if len({item.schema_ref.artifact_id for item in self.parameter_schema_refs}) != len(
            self.parameter_schema_refs
        ):
            raise ValueError("parameter schema artifact refs must be unique")
        if schema_names != parameter_names:
            raise ValueError("parameters must exactly match the governed parameter schema")
        schemas = {item.parameter_name: item for item in self.parameter_schema_refs}
        if any(
            parameter.value_type != schemas[parameter.parameter_name].value_type
            for parameter in self.parameters
        ):
            raise ValueError("parameter value types must match the governed schema")
        return self


class GovernedParameterBindingsV1(_GovernedParameterBindingsPayloadV1):
    """Content-addressed parameter values bound to exact governance artifacts."""

    schema_version: Literal[GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION] = (
        GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(
        cls,
        *,
        parameter_schemas: Iterable[GovernedParameterSchemaArtifactV1],
        **values: object,
    ) -> "GovernedParameterBindingsV1":
        if "parameter_schema_refs" in values:
            raise ValueError("parameter schema refs must derive from resolved schema artifacts")
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        resolved_schemas = tuple(
            GovernedParameterSchemaArtifactV1.model_validate(
                item.model_dump(mode="json", round_trip=True)
            )
            for item in parameter_schemas
        )
        query_id = values.get("query_id")
        query_version = values.get("query_version")
        if any(
            item.query_id != query_id or item.query_version != query_version
            for item in resolved_schemas
        ):
            raise ValueError("parameter schema artifact query identity mismatch")
        schemas = tuple(item.to_parameter_ref() for item in resolved_schemas)
        parameters = tuple(values.get("parameters", ()))
        values["parameter_schema_refs"] = tuple(sorted(schemas, key=_parameter_name))
        values["parameters"] = tuple(sorted(parameters, key=_parameter_name))
        payload = _GovernedParameterBindingsPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "GovernedParameterBindingsV1":
        payload = _GovernedParameterBindingsPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("governed parameter bindings content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.binding_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def _parameter_name(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("parameter_name", ""))
    return str(getattr(value, "parameter_name", ""))


__all__ = [
    "GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION",
    "GOVERNED_PARAMETER_SCHEMA_V1_SCHEMA_VERSION",
    "GovernedDateParameterV1",
    "GovernedDateTimeParameterV1",
    "GovernedParameterBindingsV1",
    "GovernedParameterSchemaArtifactV1",
    "GovernedParameterSchemaRefV1",
    "GovernedTemporalParameterV1",
]
