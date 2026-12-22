"""Internal, immutable material.lookup v1 contracts. No provider credentials or transport."""

from typing import Annotated, Literal, Protocol

from pydantic import Field

from app.domain.query_routing.query_envelope import ContractModel, QueryEnvelope

# pp1 dictionary. Only these six fields have comparable search intervals.
METRICS = {
    "mfr": ("熔指", "g/10min", "GB/T 3682-2000"),
    "haze": ("雾度", "%", "GB/T 2410-2008"),
    "yield": ("拉伸屈服应力", "MPa", "GB/T 1040.2-2006"),
    "flex": ("弯曲模量", "MPa", "GB/T 9341-2008"),
    "impact23": ("23℃缺口冲击强度", "kJ/m²", "GB/T 1043.1-2008"),
    "impactCold": ("-20℃缺口冲击强度", "kJ/m²", "GB/T 1043.1-2008"),
}
BASES = ("张家港", "宁波一期", "宁波二期", "茂名")
PROPERTIES = {key: (label, unit) for key, (label, unit, _) in METRICS.items()} | {
    "break": ("拉伸断裂应力", "MPa"),
    "strain": ("拉伸断裂标称应变", "%"),
    "yi": ("黄色指数", "—"),
    "impact": ("简支梁冲击强度（温度未列）", "kJ/m²"),
    "heat1": ("负荷热变形温度", "℃"),
    "heat2": ("负荷变形温度", "℃"),
    "heat3": ("热变形温度", "℃"),
    "eye8": ("鱼眼（0.8 mm）", "个/1520 cm²"),
    "eye4": ("鱼眼（0.4 mm）", "个/1520 cm²"),
    "iso": ("等规指数", "%"),
    "hard": ("洛氏硬度", "R"),
}
Key = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Number = Annotated[str, Field(pattern=r"^-?[0-9]+(\.[0-9]+)?$", max_length=32)]


class MaterialRange(ContractModel):
    key: Key
    unit: str
    min: Number | None = None
    max: Number | None = None
    open_min: bool | None = None
    open_max: bool | None = None


class MaterialFilters(ContractModel):
    grades: tuple[Key, ...] | None = None
    bases: tuple[str, ...] | None = None
    excluded_bases: tuple[str, ...] | None = None
    uses: tuple[str, ...] | None = None
    processes: tuple[str, ...] | None = None
    ranges: tuple[MaterialRange, ...] | None = None


class MaterialPlan(ContractModel):
    schema_version: Literal["material.lookup.v1"] = "material.lookup.v1"
    envelope_hash: Digest
    operation: Literal["search", "detail", "compare"]
    fields: tuple[Key, ...]
    filters: MaterialFilters
    grades: tuple[Key, ...] = ()
    target_bases: tuple[str | None, ...] = ()

    def readable_fields(self, granted: tuple[str, ...]) -> tuple[str, ...]:
        if self.fields == tuple(PROPERTIES):
            return tuple(k for k in self.fields if k in granted)
        return self.fields


def grade_variants(grade: str) -> tuple[str, ...]:
    if "-" in grade:
        return (grade,)
    return (grade, *("PP" + kind + "-" + grade for kind in "HRB"))


class CatalogVersion(ContractModel):
    release_id: Digest
    rules_version: Key


class MaterialSelection(CatalogVersion):
    operation: Literal["search", "detail", "compare"]
    fields: tuple[Key, ...]
    record_ids: tuple[Key, ...] | None = None
    filters: MaterialFilters | None = None
    limit: int | None = None


class Metric(ContractModel):
    key: Key
    op: Literal["=", "<", ">", "<=", ">="]
    value: Number
    unit: str
    method: str | None
    condition: str | None
    source_ref: Key


class MaterialRecord(ContractModel):
    record_id: Key
    grade: Key
    base: str
    uses: tuple[str, ...]
    source_ref: Key
    metrics: tuple[Metric, ...]


class MaterialSource(ContractModel):
    ref: Key
    document_version: Key
    page: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=128, pattern=r"^[^<>\x00-\x1f]+$")


class MaterialReceipt(CatalogVersion):
    request_id: str
    receipt_id: Key
    scope_ref: Digest
    selection: MaterialSelection
    status: Literal["ok", "empty"]
    total: int = Field(ge=0)
    next_cursor: str | None
    items: tuple[MaterialRecord, ...] = Field(max_length=100)
    sources: tuple[MaterialSource, ...] = Field(max_length=100)


class MaterialScope(ContractModel):
    scope_ref: Digest
    fields: tuple[Key, ...]
    bases: tuple[str, ...]
    resource_id: Key
    binding_hash: Digest


class MaterialResult(ContractModel):
    plan: MaterialPlan
    scope: MaterialScope
    request_id: str
    trace_id: str
    selection: MaterialSelection
    receipt: MaterialReceipt


class MaterialFailure(Exception):
    def __init__(self, code: str, stage: str = "execution"):
        self.code, self.stage = code, stage
        super().__init__(code)


class MaterialConnection(Protocol):
    scope: MaterialScope

    async def catalog(self, request_id: str, trace_id: str) -> CatalogVersion: ...

    async def query(
        self, selection: MaterialSelection, request_id: str, trace_id: str
    ) -> MaterialReceipt: ...


class MaterialAccess(Protocol):
    def bind(self, envelope: QueryEnvelope) -> MaterialConnection: ...
