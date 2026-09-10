"""Commands and projections for governed standard-report definitions."""

from pydantic import BaseModel, ConfigDict, Field

from app.domain.reporting.definition_v1 import (
    ReportGranularityV1,
    StandardReportDefinitionRefV1,
    StandardReportDefinitionV1,
)
from app.domain.reporting.request_plan_v1 import ReportFamilyIdV1


class _Dto(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReportDefinitionDraftRequest(_Dto):
    display_name: str = Field(min_length=1, max_length=256)
    report_family_id: ReportFamilyIdV1
    granularity: ReportGranularityV1
    locale: str = "zh-CN"
    timezone: str = "Asia/Shanghai"
    currency: str = "CNY"


class ReportDefinitionRevisionRequest(_Dto):
    expected_revision: int = Field(ge=1)


class ReportDefinitionListResponse(_Dto):
    items: tuple[StandardReportDefinitionV1, ...]


class PublishedReportDefinitionOption(_Dto):
    definition_ref: StandardReportDefinitionRefV1
    display_name: str
    report_family_id: ReportFamilyIdV1
    granularity: ReportGranularityV1
    template_id: str
    template_version: str
    locale: str
    timezone: str
    currency: str


class PublishedReportDefinitionListResponse(_Dto):
    items: tuple[PublishedReportDefinitionOption, ...]


__all__ = [
    "ReportDefinitionDraftRequest",
    "ReportDefinitionListResponse",
    "ReportDefinitionRevisionRequest",
    "PublishedReportDefinitionListResponse",
    "PublishedReportDefinitionOption",
]
