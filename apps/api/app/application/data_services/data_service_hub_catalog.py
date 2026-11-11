"""Bounded projections of existing management authorities, without execution access."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID
from app.domain.entity_registry.models import EntityRegistrySnapshot
from app.schemas.data_service_hub import (
    AuthorityRef,
    CatalogReadIssue,
    HubCatalog,
    MappingView,
    ResourceView,
    Section,
    ServiceView,
)

SOURCE_KEYS = {LF_SALES_SOURCE_ID: "sales", LF_LOGISTICS_SOURCE_ID: "logistics"}
NAMES = {
    "knowledge": "企业知识库",
    "sales": "销售数据库",
    "logistics": "物流数据库",
    "foreign_trade": "外贸离线快照",
}
UNVERIFIED = "配置与目录读取不证明连接或运行可用；尚未接入可解析的精确版本验证凭据。"


class CatalogSourceError(Exception):
    def __init__(self, status="unavailable", reason="CATALOG_DEPENDENCY_UNAVAILABLE"):
        self.status, self.reason = status, reason


@dataclass(frozen=True)
class CatalogPart:
    resources: tuple[ResourceView, ...] = ()
    services: tuple[ServiceView, ...] = ()
    mappings: tuple[MappingView, ...] = ()


def project_rules(rules) -> CatalogPart:
    rules = tuple(rules)
    if len(rules) > 1000:
        raise CatalogSourceError()
    services = tuple(
        ServiceView(
            resource_key=SOURCE_KEYS[item.source_id],
            display_name=item.display_name,
            kind="controlled_query",
            authority_ref=AuthorityRef(
                kind="query_rule",
                id=item.rule_id,
                version=item.rule_version,
                definition_hash=item.definition_hash,
            ),
            source_id=item.source_id,
            source_version=item.source_version or None,
            data_as_of=item.data_as_of,
            enabled=item.enabled,
            ready=item.ready,
            source_ready=item.source_ready,
            revision=item.revision,
            metric_id=item.metric_id or None,
            input_summary=("参数范围以原查询规则合同为准",),
            output_summary=(
                f"已发布指标：{item.metric_id}"
                if item.metric_id
                else "已发布查询；输出字段以查询规则合同为准",
            ),
            limitations=(
                UNVERIFIED,
                "目录管理可见性不授予业务查询权限。",
                "详细业务口径及数据限制以原发布规则为准；本目录未提供完整口径定义。",
            ),
        )
        for item in rules
        if item.source_id in SOURCE_KEYS
    )
    resources = []
    for source, key in SOURCE_KEYS.items():
        selected = tuple(item for item in services if item.source_id == source)
        if not selected:
            continue
        times = {item.data_as_of for item in selected}
        resources.append(
            ResourceView(
                resource_key=key,
                display_name=NAMES[key],
                mode="read_only_database",
                source_ids=(source,),
                configuration="ready"
                if selected and all(item.source_ready for item in selected)
                else "unknown",
                publication="published" if selected else "not_published",
                authority_refs=tuple(item.authority_ref for item in selected),
                data_as_of=next(iter(times)) if len(times) == 1 else None,
                limitations=(UNVERIFIED,),
            )
        )
    return CatalogPart(tuple(resources), services)


def project_knowledge(runtime, operations, actor) -> CatalogPart:
    bases = tuple(runtime.knowledge_bases)
    if len(bases) > 1000:
        raise CatalogSourceError()
    services, refs, source_ids = [], [], []
    for base in bases:
        catalog = operations.get_document_catalog(base.kb_id, actor_id=actor.actor_id, role=actor)
        if catalog.kb_id != base.kb_id:
            raise CatalogSourceError()
        source_ids.append(base.kb_id)
        if catalog.active_release_id:
            # The public catalog validates the active pointer and its release/index binding.
            releases = operations.list_releases(
                base.kb_id, actor_id=actor.actor_id, role=actor, limit=100
            )
            active = next(
                (item for item in releases if item.release_id == catalog.active_release_id), None
            )
            if active is not None and (active.kb_id != base.kb_id or active.status != "ready"):
                raise CatalogSourceError()
            ref = AuthorityRef(
                kind="kb_release",
                id=catalog.active_release_id,
                version=str(active.release_number) if active is not None else None,
            )
            refs.append(ref)
            services.append(
                ServiceView(
                    resource_key="knowledge",
                    display_name=base.name,
                    kind="knowledge_retrieval",
                    authority_ref=ref,
                    source_id=base.kb_id,
                    source_version=catalog.active_release_id,
                    input_summary=("受控知识检索请求",),
                    output_summary=("授权文档证据引用",),
                    limitations=(
                        UNVERIFIED,
                        "活动发布指针不替代检索授权。",
                        "只匹配活动 Release；若有界历史列表未覆盖其发布序号，版本保持未知。",
                    ),
                )
            )
    if not source_ids:
        return CatalogPart()
    resource = ResourceView(
        resource_key="knowledge",
        display_name=NAMES["knowledge"],
        mode="knowledge_release",
        source_ids=tuple(source_ids),
        configuration="unknown",
        publication="published" if refs else "not_published",
        authority_refs=tuple(refs),
        limitations=(UNVERIFIED, "发布状态表示至少一个可见知识库具有活动发布版本。"),
    )
    return CatalogPart((resource,), tuple(services))


def project_trade(artifact) -> CatalogPart:
    ref = AuthorityRef(
        kind="foreign_trade_snapshot", id=artifact.snapshot_id, version=artifact.schema_version
    )
    limits = (
        UNVERIFIED,
        f"离线快照生成时间：{artifact.generated_at.isoformat()}",
        f"观察期间：{artifact.period_start or '未知'} 至 {artifact.period_end or '未知'}；不等同业务数据截止时间。",
        "离线观察产物；不提供实时数据、买家明细或已验证业务结论。",
        *artifact.limitations,
    )
    resource = ResourceView(
        resource_key="foreign_trade",
        display_name=NAMES["foreign_trade"],
        mode="offline_snapshot",
        source_ids=(artifact.source_id,),
        configuration="ready",
        publication="published",
        authority_refs=(ref,),
        limitations=limits,
    )
    service = ServiceView(
        resource_key="foreign_trade",
        display_name="外贸离线快照",
        kind="snapshot_read",
        authority_ref=ref,
        source_id=artifact.source_id,
        source_version=artifact.snapshot_id,
        input_summary=("读取当前已生成快照",),
        output_summary=("离线观察快照；原接口权限单独校验",),
        limitations=limits,
    )
    return CatalogPart((resource,), (service,))


def project_mappings(
    registry, sources: dict[str, str], metrics: dict[str, tuple[str, ...]]
) -> CatalogPart:
    pointer = registry.runtime_state()
    if pointer is None or not pointer.active_release_id:
        return CatalogPart()
    release = registry.get_release(pointer.active_release_id)
    if release is None or (
        release.release_id,
        release.release_version,
        release.entity_content_version,
    ) != (
        pointer.active_release_id,
        pointer.active_release_version,
        pointer.entity_content_version,
    ):
        raise CatalogSourceError()
    snapshot = EntityRegistrySnapshot.model_validate(release.snapshot_json)
    approved = {
        (item.source_id, item.logical_field_ref) for item in registry.approved_binding_fields()
    }
    counts = Counter(
        binding.source_id
        for entity in snapshot.entities
        if entity.enabled
        for binding in entity.source_bindings
        if (binding.source_id, binding.logical_field_ref) in approved
        and binding.source_id in sources
    )
    ref = AuthorityRef(
        kind="entity_registry_release",
        id=release.release_id,
        version=release.entity_content_version,
        definition_hash=release.content_sha256,
    )
    return CatalogPart(
        mappings=tuple(
            MappingView(
                resource_key=sources[source],
                registry_release_ref=ref,
                source_id=source,
                reviewed_binding_count=count,
                metric_ids=metrics.get(source, ()),
            )
            for source, count in sorted(counts.items())
        )
    )


def build_catalog(
    readers: tuple[Callable[[], CatalogPart], ...],
    mapping_reader,
    reauthorize,
    *,
    reader_authorities: tuple[str, ...] | None = None,
) -> HubCatalog:
    """Re-read each authority before delivery; withhold the entire changed partition."""
    reauthorize()
    parts, errors, successful = [], [], []
    authorities = reader_authorities or ("unknown",) * len(readers)
    if len(authorities) != len(readers):
        raise ValueError("catalog reader identities must match readers")
    issues = []

    def failure(exc, authority):
        if isinstance(exc, CatalogSourceError):
            error = exc
        elif isinstance(exc, PermissionError) or getattr(exc, "status_code", None) in (401, 403):
            error = CatalogSourceError("forbidden", "CATALOG_READ_FORBIDDEN")
        else:
            # Only public, enumerated failure codes cross the management boundary.
            detail = getattr(exc, "detail", None)
            reason = {
                "foreign_trade_not_preprocessed": "CATALOG_NOT_PREPARED",
                "foreign_trade_audit_unavailable": "CATALOG_AUDIT_UNAVAILABLE",
            }.get(detail if isinstance(detail, str) else "", "CATALOG_DEPENDENCY_UNAVAILABLE")
            error = CatalogSourceError(reason=reason)
        issues.append(
            CatalogReadIssue(authority=authority, status=error.status, reason_code=error.reason)
        )
        return error

    for authority, reader in zip(authorities, readers, strict=True):
        try:
            before = reader()
            parts.append(before)
            successful.append((authority, reader, before))
        except Exception as exc:
            errors.append(failure(exc, authority))
    resources = tuple(item for part in parts for item in part.resources)
    services = tuple(item for part in parts for item in part.services)
    sources = {source: item.resource_key for item in resources for source in item.source_ids}
    metrics = {
        source: tuple(
            sorted(
                {item.metric_id for item in services if item.source_id == source and item.metric_id}
            )
        )
        for source in sources
    }
    mapping_errors, mappings = [], ()
    try:
        before = mapping_reader(sources, metrics)
        mappings = before.mappings
    except Exception as exc:
        mapping_errors.append(failure(exc, "entity_registry"))
    parts = []
    for authority, reader, before in successful:
        try:
            if before != reader():
                raise CatalogSourceError("unavailable", "CATALOG_VERSION_CHANGED")
            parts.append(before)
        except Exception as exc:
            errors.append(failure(exc, authority))
    resources = tuple(item for part in parts for item in part.resources)
    services = tuple(item for part in parts for item in part.services)
    visible = {source for item in resources for source in item.source_ids}
    if not mapping_errors:
        try:
            if mappings != mapping_reader(sources, metrics).mappings:
                raise CatalogSourceError("unavailable", "CATALOG_VERSION_CHANGED")
            if any(item.source_id not in visible for item in mappings):
                raise CatalogSourceError("unavailable", "CATALOG_VERSION_CHANGED")
        except Exception as exc:
            mappings = ()
            mapping_errors.append(failure(exc, "entity_registry"))
    reauthorize()
    now = datetime.now(UTC)

    def section(items, failures):
        if not failures:
            return Section(status="ready" if items else "empty", observed_at=now, items=items)
        # An earlier disabled/forbidden source must not hide a dependency outage.
        error = next((item for item in failures if item.status == "unavailable"), failures[0])
        status = (
            "partial"
            if items
            else (
                error.status
                if all(item.status == error.status for item in failures)
                else "unavailable"
            )
        )
        return Section(status=status, observed_at=now, reason_code=error.reason, items=items)

    return HubCatalog(
        request_id=str(uuid4()),
        generated_at=now,
        resources=section(resources, errors),
        services=section(services, errors),
        mappings=section(mappings, mapping_errors),
        issues=tuple(issues),
    )
