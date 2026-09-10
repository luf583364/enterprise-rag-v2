from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.governed_parameter_bindings import (
    GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION,
    GovernedDateParameterV1,
    GovernedDateTimeParameterV1,
    GovernedParameterBindingsV1,
    GovernedParameterSchemaArtifactV1,
    GovernedParameterSchemaRefV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveRefV2

NOW = datetime(2026, 8, 21, 12, tzinfo=UTC)


def _ref(artifact_id: str, schema: str, marker: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=marker * 64,
    )


def _schema(name: str, marker: str = "unused") -> GovernedParameterSchemaArtifactV1:
    del marker
    return GovernedParameterSchemaArtifactV1.create(
        query_id="analytics.sales_order.monthly_summary.v1",
        query_version="v1",
        parameter_name=name,
    )


def _runtime() -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="release-1",
        runtime_data_profile_refs=(_ref("profile:or-sales", "single-source-data-profile.v1", "d"),),
        capability_registry_version="capability-registry.v1",
        source_binding_versions=("or-order.v1",),
        policy_snapshot_version="policy-snapshot.v1",
    )


def _values() -> dict[str, object]:
    return {
        "binding_id": "parameter-bindings:p0-sales-monthly",
        "revision": 1,
        "query_id": "analytics.sales_order.monthly_summary.v1",
        "query_version": "v1",
        "parameter_schemas": (
            _schema("period_start", "a"),
            _schema("period_end_exclusive", "b"),
        ),
        "parameters": (
            GovernedDateParameterV1(
                parameter_name="period_start",
                value=date(2022, 6, 1),
            ),
            GovernedDateParameterV1(
                parameter_name="period_end_exclusive",
                value=date(2022, 7, 1),
            ),
        ),
        "analysis_directive_ref": AnalysisDirectiveRefV2(
            artifact_id="directive:p0-sales-monthly",
            revision=1,
            artifact_hash="e" * 64,
        ),
        "scope_grant_ref": ScopeGrantRef(
            grant_id="grant:p0-sales-monthly",
            grant_version="v1",
            grant_hash="f" * 64,
            scope_outcome="full",
            issued_at=NOW,
            expires_at=NOW + timedelta(minutes=5),
        ),
        "runtime_lineage_ref": _runtime(),
    }


def _binding(**updates: object) -> GovernedParameterBindingsV1:
    values = _values()
    values.update(updates)
    schemas = values.pop("parameter_schemas")
    return GovernedParameterBindingsV1.create(parameter_schemas=schemas, **values)


def test_artifact_is_deterministic_ordered_and_content_addressed() -> None:
    first = _binding()
    second = _binding(
        parameter_schemas=tuple(reversed(_values()["parameter_schemas"])),
        parameters=tuple(reversed(_values()["parameters"])),
    )

    assert first == second
    assert first.schema_version == GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION
    assert tuple(item.parameter_name for item in first.parameters) == (
        "period_end_exclusive",
        "period_start",
    )
    assert first.to_ref().artifact_hash == first.content_hash
    assert first.analysis_directive_ref == _values()["analysis_directive_ref"]
    assert first.scope_grant_ref == _values()["scope_grant_ref"]
    assert first.runtime_lineage_ref == _runtime()
    assert GovernedParameterBindingsV1.model_validate(first.model_dump(mode="json")) == first


@pytest.mark.parametrize(
    "parameters",
    (
        (GovernedDateParameterV1(parameter_name="period_start", value=date(2022, 6, 1)),),
        (
            GovernedDateParameterV1(parameter_name="period_start", value=date(2022, 6, 1)),
            GovernedDateParameterV1(parameter_name="period_end_exclusive", value=date(2022, 7, 1)),
            GovernedDateParameterV1(parameter_name="unexpected", value=date(2022, 8, 1)),
        ),
    ),
)
def test_missing_or_extra_parameters_fail_closed(
    parameters: tuple[GovernedDateParameterV1, ...],
) -> None:
    with pytest.raises(ValidationError, match="exactly match"):
        _binding(parameters=parameters)


@pytest.mark.parametrize("value", (1.5, 1, True, datetime(2022, 6, 1, tzinfo=UTC)))
def test_date_parameter_rejects_float_numeric_and_datetime(value: object) -> None:
    with pytest.raises(ValidationError, match="calendar date"):
        GovernedDateParameterV1(parameter_name="period_start", value=value)


def test_datetime_parameter_requires_an_exact_aware_instant_and_matching_schema() -> None:
    start = datetime(2025, 12, 15, 0, 0, tzinfo=UTC)
    end = datetime(2025, 12, 15, 12, 30, tzinfo=UTC)
    binding = _binding(
        parameter_schemas=(
            GovernedParameterSchemaArtifactV1.create(
                query_id="analytics.sales_order.monthly_summary.v1",
                query_version="v1",
                parameter_name="period_start",
                value_type="datetime",
            ),
            GovernedParameterSchemaArtifactV1.create(
                query_id="analytics.sales_order.monthly_summary.v1",
                query_version="v1",
                parameter_name="period_end_exclusive",
                value_type="datetime",
            ),
        ),
        parameters=(
            GovernedDateTimeParameterV1(parameter_name="period_start", value=start),
            GovernedDateTimeParameterV1(parameter_name="period_end_exclusive", value=end),
        ),
    )

    assert binding.parameters[1].value == start
    with pytest.raises(ValidationError, match="timezone-aware"):
        GovernedDateTimeParameterV1(
            parameter_name="period_start",
            value=datetime(2025, 12, 15),
        )


@pytest.mark.parametrize("field", ("sql", "table", "table_name", "column", "provider"))
def test_free_sql_physical_and_provider_fields_are_forbidden(field: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _binding(**{field: "SELECT TOTALAMOUNT FROM DISSUSER.OR_ORDER"})


def test_free_sql_and_physical_parameter_names_are_rejected() -> None:
    with pytest.raises((ValidationError, ValueError)):
        _binding(query_id="SELECT * FROM DISSUSER.OR_ORDER")
    with pytest.raises(ValidationError):
        GovernedDateParameterV1(parameter_name="TOTALAMOUNT", value=date(2022, 6, 1))


def test_parameter_schema_refs_are_typed() -> None:
    wrong_schema = GovernedParameterSchemaRefV1.model_construct(
        parameter_name="period_start",
        value_type="date",
        schema_ref=_ref("schema:wrong", "physical-column-schema.v1", "2"),
        required=True,
    )
    with pytest.raises(ValidationError, match="governed-parameter-schema"):
        GovernedParameterBindingsV1.model_validate(
            {
                **_binding().model_dump(),
                "parameter_schema_refs": (
                    wrong_schema,
                    _schema("period_end_exclusive").to_parameter_ref(),
                ),
            }
        )


def test_parameter_schema_artifacts_are_sealed_and_query_scoped() -> None:
    schema = _schema("period_start")
    assert schema.to_ref().artifact_hash == schema.content_hash
    assert schema.to_parameter_ref().schema_ref == schema.to_ref()

    tampered = schema.model_dump()
    tampered["query_version"] = "v999"
    with pytest.raises(ValidationError):
        GovernedParameterSchemaArtifactV1.model_validate(tampered)

    wrong_query = GovernedParameterSchemaArtifactV1.create(
        query_id="analytics.sales_order.other.v1",
        query_version="v1",
        parameter_name="period_start",
    )
    with pytest.raises(ValueError, match="query identity mismatch"):
        _binding(
            parameter_schemas=(wrong_query, _schema("period_end_exclusive")),
        )


def test_bindings_create_refuses_caller_supplied_schema_refs() -> None:
    values = _values()
    schemas = values.pop("parameter_schemas")
    with pytest.raises(ValueError, match="derive from resolved"):
        GovernedParameterBindingsV1.create(
            parameter_schemas=schemas,
            parameter_schema_refs=tuple(item.to_parameter_ref() for item in schemas),
            **values,
        )


def test_stored_hash_and_noncanonical_order_fail_closed() -> None:
    binding = _binding()
    tampered = binding.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        GovernedParameterBindingsV1.model_validate(tampered)

    unordered = binding.model_dump(mode="json")
    unordered["parameters"] = list(reversed(unordered["parameters"]))
    with pytest.raises(ValidationError, match="canonical name order"):
        GovernedParameterBindingsV1.model_validate(unordered)


def test_revision_requires_exact_prior_binding_ref() -> None:
    parent = _binding()
    child = _binding(revision=2, parent_binding_ref=parent.to_ref())
    assert child.revision == 2

    with pytest.raises(ValidationError, match="parent"):
        _binding(revision=2)
    with pytest.raises(ValidationError, match="prior revision"):
        _binding(
            revision=2,
            parent_binding_ref=_ref(
                "another-binding",
                GOVERNED_PARAMETER_BINDINGS_V1_SCHEMA_VERSION,
                "9",
            ),
        )
