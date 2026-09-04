from __future__ import annotations

from typing import Iterable

import pytest
from pydantic import ValidationError

from app.application.entity_registry_approval_catalog import (
    DenyAllEntityRegistryFields,
    P0SalesAnalyticsApprovedEntityFields,
)
from app.domain.entity_registry.matcher import PublishedEntityMatcher, normalize_entity_text
from app.domain.entity_registry.models import (
    EntityAlias,
    EntityDraft,
    EntityRegistrySnapshot,
    EntitySourceBinding,
)
from app.domain.entity_registry.validation import validate_entity_registry_snapshot


class _Sources:
    def __init__(self, enabled: Iterable[str] = ("sales",)) -> None:
        self._enabled = set(enabled)

    def is_source_enabled(self, source_id: str) -> bool:
        return source_id in self._enabled


class _Fields:
    def __init__(self, approved: Iterable[tuple[str, str]] = (("sales", "product_code"),)) -> None:
        self._approved = set(approved)

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id, logical_field_ref) in self._approved


def _entity(
    entity_id: str,
    *,
    name: str,
    aliases: tuple[str, ...],
    bindings: tuple[tuple[str, str, str], ...] = (("sales", "product_code", "PP"),),
    enabled: bool = True,
) -> EntityDraft:
    return EntityDraft(
        entity_id=entity_id,
        revision=1,
        canonical_name=name,
        entity_type="product",
        aliases=tuple(EntityAlias(value=value) for value in aliases),
        source_bindings=tuple(
            EntitySourceBinding(source_id=source, logical_field_ref=field, match_value=value)
            for source, field, value in bindings
        ),
        enabled=enabled,
        created_at="2026-08-13T08:00:00+00:00",
        updated_at="2026-08-13T08:00:00+00:00",
    )


def test_domain_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EntitySourceBinding.model_validate(
            {
                "source_id": "sales",
                "logical_field_ref": "product_code",
                "match_value": "PP",
                "sql": "select * from sales",
            }
        )


def test_p0_sales_entity_field_catalog_approves_only_sales_customer() -> None:
    fields = P0SalesAnalyticsApprovedEntityFields()

    assert fields.is_logical_field_approved("sales_lf_2024_2025", "sales_customer")
    assert [(item.source_id, item.logical_field_ref, item.display_name) for item in fields.approved_fields()] == [
        ("sales_lf_2024_2025", "sales_customer", "销售客户"),
    ]
    assert DenyAllEntityRegistryFields().approved_fields() == ()
    for rejected in (
        "logistics_customer",
        "receiver_phone",
        "cellphone",
        "ship_to_address",
        "driver_name",
        "vehicle_number",
        "BUYCOMPANYNAME",
    ):
        assert not fields.is_logical_field_approved("sales_lf_2024_2025", rejected)
    assert not fields.is_logical_field_approved("unapproved-source", "sales_customer")


def test_p0_sales_entity_field_catalog_matches_the_enabled_runtime_source() -> None:
    result = validate_entity_registry_snapshot(
        EntityRegistrySnapshot(
            entities=(
                _entity(
                    "customer_dhe",
                    name="东华能源",
                    aliases=("东华",),
                    bindings=(
                        ("sales_lf_2024_2025", "sales_customer", "东华能源"),
                    ),
                ),
            )
        ),
        sources=_Sources(("sales_lf_2024_2025",)),
        fields=P0SalesAnalyticsApprovedEntityFields(),
    )

    assert result.valid
    assert result.blocking_issues == ()


def test_validation_accepts_a_governed_snapshot() -> None:
    snapshot = EntityRegistrySnapshot(
        entities=(_entity("product_pp", name="聚丙烯", aliases=("PP",)),)
    )

    result = validate_entity_registry_snapshot(snapshot, sources=_Sources(), fields=_Fields())

    assert result.valid
    assert result.blocking_issues == ()


def test_validation_blocks_an_empty_registry_snapshot() -> None:
    result = validate_entity_registry_snapshot(
        EntityRegistrySnapshot(entities=()),
        sources=_Sources(),
        fields=_Fields(),
    )

    assert not result.valid
    assert [issue.code for issue in result.blocking_issues] == ["ENTITY_REGISTRY_EMPTY"]


@pytest.mark.parametrize(
    ("snapshot", "expected_code"),
    [
        (
            EntityRegistrySnapshot(
                entities=(
                    _entity("product_pp", name="聚丙烯", aliases=("PP",)),
                    _entity("product_pph", name="聚乙烯", aliases=("ＰＰ",)),
                )
            ),
            "ALIAS_COLLISION",
        ),
        (
            EntityRegistrySnapshot(
                entities=(
                    _entity(
                        "product_pp",
                        name="聚丙烯",
                        aliases=("PP",),
                        bindings=(
                            ("sales", "product_code", "PP"),
                            ("sales", "product_code", "PPH"),
                        ),
                    ),
                )
            ),
            "SOURCE_BINDING_CONFLICT",
        ),
        (
            EntityRegistrySnapshot(
                entities=(
                    _entity(
                        "product_pp",
                        name="聚丙烯",
                        aliases=("PP",),
                        bindings=(("disabled-source", "product_code", "PP"),),
                    ),
                )
            ),
            "SOURCE_NOT_ENABLED",
        ),
        (
            EntityRegistrySnapshot(
                entities=(
                    _entity(
                        "product_pp",
                        name="聚丙烯",
                        aliases=("PP",),
                        bindings=(("sales", "unapproved_field", "PP"),),
                    ),
                )
            ),
            "LOGICAL_FIELD_NOT_APPROVED",
        ),
    ],
)
def test_validation_blocks_conflicts_and_unapproved_bindings(
    snapshot: EntityRegistrySnapshot,
    expected_code: str,
) -> None:
    result = validate_entity_registry_snapshot(snapshot, sources=_Sources(), fields=_Fields())

    assert not result.valid
    assert expected_code in {issue.code for issue in result.blocking_issues}


def test_matcher_normalizes_full_width_connectors_and_prefers_longest_alias() -> None:
    snapshot = EntityRegistrySnapshot(
        entities=(
            _entity("product_pp", name="聚丙烯", aliases=("PP",)),
            _entity("grade_pph_y40", name="PPH Y40", aliases=("ＰＰＨ－Ｙ４０",)),
        )
    )

    matches = PublishedEntityMatcher(snapshot).match("请看 PPH Y40 的销量")

    assert normalize_entity_text("ＰＰＨ－Ｙ４０") == "pphy40"
    assert [match.entity_id for match in matches] == ["grade_pph_y40"]


def test_matcher_returns_multiple_non_overlapping_entities() -> None:
    snapshot = EntityRegistrySnapshot(
        entities=(
            _entity("product_pp", name="聚丙烯", aliases=("PP",)),
            _entity(
                "product_pe",
                name="聚乙烯",
                aliases=("PE",),
                bindings=(("sales", "product_code", "PE"),),
            ),
        )
    )

    matches = PublishedEntityMatcher(snapshot).match("PP 与 PE 销量对比")

    assert [match.entity_id for match in matches] == ["product_pp", "product_pe"]


def test_matcher_does_not_capture_a_short_code_inside_a_longer_ascii_token() -> None:
    snapshot = EntityRegistrySnapshot(
        entities=(_entity("product_pp", name="聚丙烯", aliases=("PP",)),)
    )

    assert PublishedEntityMatcher(snapshot).match("PPH Y40 销量") == ()


def test_matcher_fails_closed_when_an_invalid_snapshot_has_an_ambiguous_alias() -> None:
    snapshot = EntityRegistrySnapshot(
        entities=(
            _entity("product_pp", name="聚丙烯", aliases=("PP",)),
            _entity("product_other", name="其他产品", aliases=("PP",)),
        )
    )

    assert PublishedEntityMatcher(snapshot).match("PP 销量") == ()
