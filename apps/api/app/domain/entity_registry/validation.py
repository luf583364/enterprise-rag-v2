"""Deterministic publication validation for Entity Registry v1."""

from __future__ import annotations

from collections import defaultdict

from app.domain.entity_registry.matcher import normalize_entity_text
from app.domain.entity_registry.models import (
    EntityRegistrySnapshot,
    EntityRegistryValidationIssue,
    EntityRegistryValidationResult,
)
from app.domain.entity_registry.ports import (
    ApprovedEntityRegistryFields,
    ApprovedEntityRegistrySources,
)


def validate_entity_registry_snapshot(
    snapshot: EntityRegistrySnapshot,
    *,
    sources: ApprovedEntityRegistrySources,
    fields: ApprovedEntityRegistryFields,
) -> EntityRegistryValidationResult:
    """Return all deterministic blockers without touching a model or database.

    The input is a candidate publication snapshot. Registry draft persistence,
    authorization and physical-source mapping remain outside this pure function.
    """

    issues: list[EntityRegistryValidationIssue] = []
    if not snapshot.entities and not snapshot.associations:
        issues.append(
            _issue(
                "ENTITY_REGISTRY_EMPTY",
                "entities",
                "不能发布空的实体字典快照。",
            )
        )
    _validate_entity_ids(snapshot, issues)
    _validate_enabled_entities(snapshot, issues, sources=sources, fields=fields)
    _validate_alias_collisions(snapshot, issues)
    return EntityRegistryValidationResult(
        valid=not issues,
        blocking_issues=tuple(sorted(issues, key=lambda item: (item.path, item.code))),
        warnings=(),
    )


def _validate_entity_ids(
    snapshot: EntityRegistrySnapshot,
    issues: list[EntityRegistryValidationIssue],
) -> None:
    seen: dict[str, int] = {}
    for index, entity in enumerate(snapshot.entities):
        prior = seen.get(entity.entity_id)
        if prior is not None:
            issues.append(
                _issue(
                    "ENTITY_ID_DUPLICATE",
                    f"entities[{index}].entity_id",
                    "实体标识不能重复。",
                )
            )
        else:
            seen[entity.entity_id] = index


def _validate_enabled_entities(
    snapshot: EntityRegistrySnapshot,
    issues: list[EntityRegistryValidationIssue],
    *,
    sources: ApprovedEntityRegistrySources,
    fields: ApprovedEntityRegistryFields,
) -> None:
    for index, entity in enumerate(snapshot.entities):
        prefix = f"entities[{index}]"
        if not entity.enabled:
            continue
        if not normalize_entity_text(entity.canonical_name):
            issues.append(
                _issue(
                    "CANONICAL_NAME_REQUIRED",
                    f"{prefix}.canonical_name",
                    "启用实体必须有标准名称。",
                )
            )
        if not entity.aliases:
            issues.append(
                _issue("ALIASES_REQUIRED", f"{prefix}.aliases", "启用实体至少需要一个别名。")
            )
        if not entity.source_bindings:
            issues.append(
                _issue(
                    "SOURCE_BINDINGS_REQUIRED",
                    f"{prefix}.source_bindings",
                    "启用实体至少需要一个来源绑定。",
                )
            )

        binding_values: dict[tuple[str, str], str] = {}
        for binding_index, binding in enumerate(entity.source_bindings):
            binding_path = f"{prefix}.source_bindings[{binding_index}]"
            if not normalize_entity_text(binding.match_value):
                issues.append(
                    _issue(
                        "MATCH_VALUE_REQUIRED",
                        f"{binding_path}.match_value",
                        "来源匹配值不能为空。",
                    )
                )
            if not sources.is_source_enabled(binding.source_id):
                issues.append(
                    _issue(
                        "SOURCE_NOT_ENABLED", f"{binding_path}.source_id", "来源未注册或未启用。"
                    )
                )
            if not fields.is_logical_field_approved(binding.source_id, binding.logical_field_ref):
                issues.append(
                    _issue(
                        "LOGICAL_FIELD_NOT_APPROVED",
                        f"{binding_path}.logical_field_ref",
                        "逻辑字段未获数据字典批准。",
                    )
                )
            binding_key = (binding.source_id, binding.logical_field_ref)
            previous_value = binding_values.get(binding_key)
            if previous_value is not None and previous_value != binding.match_value:
                issues.append(
                    _issue(
                        "SOURCE_BINDING_CONFLICT",
                        binding_path,
                        "同一来源和逻辑字段不能绑定多个匹配值。",
                    )
                )
            else:
                binding_values[binding_key] = binding.match_value


def _validate_alias_collisions(
    snapshot: EntityRegistrySnapshot,
    issues: list[EntityRegistryValidationIssue],
) -> None:
    alias_owners: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for index, entity in enumerate(snapshot.entities):
        if not entity.enabled:
            continue
        aliases = (entity.canonical_name, *(alias.value for alias in entity.aliases))
        for alias in aliases:
            normalized = normalize_entity_text(alias)
            if normalized:
                alias_owners[normalized].append((index, entity.entity_id))
    for owners in alias_owners.values():
        entity_ids = {entity_id for _, entity_id in owners}
        if len(entity_ids) <= 1:
            continue
        for index, _entity_id in owners:
            issues.append(
                _issue(
                    "ALIAS_COLLISION",
                    f"entities[{index}].aliases",
                    "规范化别名不能指向多个启用实体。",
                )
            )


def _issue(code: str, path: str, message: str) -> EntityRegistryValidationIssue:
    return EntityRegistryValidationIssue(code=code, path=path, message=message)
