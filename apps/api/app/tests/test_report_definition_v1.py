from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.reporting.definition_v1 import (
    REPORT_TEMPLATE_V1_SCHEMA_VERSION,
    StandardReportDefinitionRefV1,
    StandardReportDefinitionV1,
)
from app.domain.reporting.request_plan_v1 import REPORT_PROFILE_V1_SCHEMA_VERSION

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def _ref(artifact_id: str, schema: str, revision: int = 1) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash="a" * 64,
    )


def _definition(status: str = "published", **updates: object) -> StandardReportDefinitionV1:
    values = {
        "definition_id": "sales-standard",
        "organization_id": "org-1",
        "display_name": "销售经营日报",
        "report_family_id": "sales_standard_v1",
        "report_profile_ref": _ref("profile:sales", REPORT_PROFILE_V1_SCHEMA_VERSION),
        "template_ref": _ref("template:sales", REPORT_TEMPLATE_V1_SCHEMA_VERSION),
        "status": status,
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "currency": "CNY",
        "created_by_actor_id": "owner-1",
        "created_at": NOW,
        "published_at": NOW if status in {"published", "retired"} else None,
        "retired_at": NOW if status == "retired" else None,
    }
    values.update(updates)
    return StandardReportDefinitionV1(**values)


@pytest.mark.parametrize(
    ("status", "schedulable"),
    [("draft", False), ("published", True), ("retired", False)],
)
def test_only_published_definition_is_schedulable(status: str, schedulable: bool) -> None:
    assert _definition(status).is_schedulable is schedulable


def test_definition_pins_exact_profile_and_template_versions() -> None:
    definition = _definition()

    assert definition.report_profile_ref.revision == 1
    assert definition.template_ref.revision == 1
    assert definition.to_ref().artifact_hash == definition.to_ref().artifact_hash

    with pytest.raises(ValidationError, match="report template"):
        _definition(template_ref=_ref("template:sales", "wrong.v1"))


def test_definition_revisions_are_immutable_and_linear() -> None:
    first = _definition()
    second = _definition(
        revision=2,
        supersedes=StandardReportDefinitionRefV1.model_validate(first.to_ref().model_dump()),
    )

    assert second.supersedes == first.to_ref()
    with pytest.raises(ValidationError, match="immediate predecessor"):
        _definition(revision=3, supersedes=first.to_ref())
    with pytest.raises(ValidationError):
        first.display_name = "changed"
