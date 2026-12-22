"""Sales amount contract shared by the DHE client and the business-side service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.domain.query_routing.hashing import canonical_sha256

QUERY_ID = "sales_amount_total_by_month"
PATH = "/v1/sales/metrics/query"
REFRESH_PATH = "/v1/sales/publications/prepare"
ADAPTER_ID = "business-sales-provider"
PROVIDER_ERROR_MESSAGES = {
    "SALES_PROVIDER_ACCESS_DENIED": "业务数据服务拒绝了此次销售额查询，请核对账号的有效数据范围",
    "SALES_PROVIDER_SCOPE_UNSUPPORTED": "当前业务接口无法落实本次指标、粒度或数据范围",
    "SALES_PROVIDER_INVALID_CREDENTIAL": "业务接口认证未通过，请管理员核对服务证书和委托凭据",
    "SALES_PROVIDER_INVALID_REQUEST": "业务端拒绝了销售额接口参数，请管理员核对接口版本",
    "SALES_PROVIDER_DEFINITION_CHANGED": "业务端的指标定义已变化，请核对当前发布版本",
    "SALES_PROVIDER_DATA_VERSION_UNAVAILABLE": "指定的业务数据版本不可用，请核对销售快照版本",
    "SALES_PROVIDER_SNAPSHOT_NOT_READY": "业务端尚未发布可核验的销售额快照",
    "SALES_PROVIDER_MONTHS_UNAVAILABLE": "业务端尚未发布查询期间的全部月份，无法生成完整合计",
    "SALES_PROVIDER_PERIOD_OUTSIDE_COVERAGE": "查询期间超出业务端当前发布的销售额覆盖范围",
    "SALES_PROVIDER_SERVICE_UNAVAILABLE": "销售业务接口暂时无法访问，请管理员检查服务连接",
    "SALES_PROVIDER_QUERY_TIMEOUT": "销售业务接口未能在本次查询时限内返回结果",
    "SALES_PROVIDER_CONNECT_TIMEOUT": "连接销售业务接口超时",
    "SALES_PROVIDER_RESPONSE_TIMEOUT": "已连接销售业务接口，等待查询结果超时",
    "SALES_PROVIDER_INVALID_RECEIPT": "销售业务接口的回执未通过核验，本次没有交付销售额",
}
Month = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Money = Annotated[str, StringConstraints(pattern=r"^-?(0|[1-9][0-9]{0,37})(\.[0-9]{1,4})?$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SalesSelection(Contract):
    rule_id: Literal["sales_amount_total"]
    rule_version: Literal["1"]
    definition_hash: Digest
    source_id: Identifier
    binding_version: Identifier
    data_version: Digest
    period_start: date
    period_end_exclusive: date
    granularity: Literal["month"]

    @model_validator(mode="after")
    def complete_months(self):
        start, end = self.period_start, self.period_end_exclusive
        months = (end.year - start.year) * 12 + end.month - start.month
        if not 0 < months <= 120 or start.day != 1 or end.day != 1:
            raise ValueError("expected one to 120 complete months")
        return self

    def months(self) -> list[str]:
        current = self.period_start
        result = []
        while current < self.period_end_exclusive:
            result.append(current.strftime("%Y-%m"))
            current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
        return result


class SalesMonth(Contract):
    month: Month
    state: Literal["value", "empty"]
    value: Money | None = None

    @model_validator(mode="after")
    def validate_value(self):
        if (
            self.state == "value"
            and self.value is None
            or self.state == "empty"
            and "value" in self.model_fields_set
        ):
            raise ValueError("invalid monthly value")
        return self


class SalesReceipt(Contract):
    request_id: Identifier
    receipt_id: Identifier
    scope_ref: Digest
    selection: SalesSelection
    data_as_of: AwareDatetime
    unit: Literal["CNY"]
    months: tuple[SalesMonth, ...]

    @model_validator(mode="after")
    def validate_months(self):
        if [m.month for m in self.months] != self.selection.months():
            raise ValueError("receipt months do not match selection")
        return self


class SalesPublication(Contract):
    """One immutable whole-source Oracle publication, accessible only with its exact policy."""

    source_id: Identifier
    binding_version: Identifier
    definition_hash: Digest
    schema_fingerprint: Digest
    data_as_of: AwareDatetime
    months: tuple[SalesMonth, ...] = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def ordered_unique(self):
        dates = [m.month for m in self.months]
        if dates != sorted(set(dates)):
            raise ValueError("invalid publication months")
        return self


def sales_scope_ref(source, row_policies, field_policies, entities=()):
    return canonical_sha256(
        {
            "source_id": source,
            "row": sorted(row_policies),
            "field": sorted(field_policies),
            "entities": sorted(entities),
        }
    )


class SalesDelegation(Contract):
    iss: Literal["dhe"]
    aud: Literal["business-sales-provider"]
    sub: Identifier
    workspace: Literal["business", "hybrid"]
    request_id: Identifier
    trace_id: Identifier
    node_id: Identifier
    scope_ref: Digest
    authorization_revision: int = Field(ge=0)
    certificate_sha256: Digest
    selection: SalesSelection
    issued_at: AwareDatetime
    expires_at: AwareDatetime


class SalesRefreshDelegation(Contract):
    iss: Literal["dhe"]
    aud: Literal["business-sales-publication"]
    sub: Identifier
    request_id: Identifier
    certificate_sha256: Digest
    issued_at: AwareDatetime
    expires_at: AwareDatetime


class SalesPublicationVersion(Contract):
    data_version: Digest
    schema_fingerprint: Digest
    data_as_of: AwareDatetime
    source_id: Identifier
    binding_version: Identifier
    definition_hash: Digest
    refreshed_at: AwareDatetime
    request_id: Identifier


class SalesProviderError(RuntimeError):
    def __init__(self, code: str, *, status: int = 503, details: dict | None = None):
        super().__init__(code)
        self.code, self.status, self.details = code, status, details or {}
