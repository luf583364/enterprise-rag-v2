"""Versioned, owner-governed product-to-knowledge binding registry."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from app.domain.analytics.product_identity import ProductIdentity, normalize_product_token


class ProductBindingResolution(BaseModel):
    status: Literal["resolved", "not_found", "not_enabled", "ambiguous"]
    identity: ProductIdentity | None = None
    candidate_ids: list[str] = Field(default_factory=list)
    reason: str


class ProductKnowledgeRegistry(BaseModel):
    products: list[ProductIdentity] = Field(default_factory=list)

    @model_validator(mode="after")
    def _reject_cross_product_collisions(self) -> ProductKnowledgeRegistry:
        master_ids: set[str] = set()
        source_ids: dict[str, str] = {}
        aliases: dict[str, str] = {}
        for product in self.products:
            if product.product_master_id in master_ids:
                raise ValueError(f"duplicate product_master_id: {product.product_master_id}")
            master_ids.add(product.product_master_id)
            for source_id in product.source_product_ids:
                owner = source_ids.setdefault(source_id, product.product_master_id)
                if owner != product.product_master_id:
                    raise ValueError(f"source product id belongs to multiple products: {source_id}")
            for alias in product.mention_tokens:
                normalized = normalize_product_token(alias)
                owner = aliases.setdefault(normalized, product.product_master_id)
                if owner != product.product_master_id:
                    raise ValueError(f"product alias belongs to multiple products: {alias}")
        return self

    @classmethod
    def from_yaml(cls, path: Path | str | None) -> ProductKnowledgeRegistry:
        if path is None or not str(path).strip():
            return cls()
        candidate = Path(path)
        if not candidate.exists():
            return cls()
        payload = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
        return cls.model_validate(payload)

    def by_master_id(self, product_master_id: str) -> ProductIdentity | None:
        return next(
            (
                product
                for product in self.products
                if product.product_master_id == product_master_id
            ),
            None,
        )

    def resolve(
        self, text: str, *, source_product_id: str | None = None
    ) -> ProductBindingResolution:
        candidates = [
            product
            for product in self.products
            if (
                product.matches_source_id(source_product_id)
                if source_product_id is not None
                else product.is_mentioned_in(text)
            )
        ]
        candidates = list({item.product_master_id: item for item in candidates}.values())
        if not candidates:
            return ProductBindingResolution(
                status="not_found",
                reason="product_identity_not_found",
            )
        if len(candidates) > 1:
            return ProductBindingResolution(
                status="ambiguous",
                candidate_ids=sorted(item.product_master_id for item in candidates),
                reason="product_identity_ambiguous",
            )
        identity = candidates[0]
        if not identity.enabled:
            return ProductBindingResolution(
                status="not_enabled",
                identity=identity,
                candidate_ids=[identity.product_master_id],
                reason=f"product_identity_{identity.status}",
            )
        return ProductBindingResolution(
            status="resolved",
            identity=identity,
            candidate_ids=[identity.product_master_id],
            reason="product_identity_enabled",
        )

    def resolve_source_exact(self, value: str) -> ProductIdentity:
        # Database product labels must not become substring searches across the registry.
        matches = [p for p in self.products if p.matches_source_id(value)]
        if len(matches) != 1:
            raise ValueError("PRODUCT_BINDING_AMBIGUOUS" if matches else "PRODUCT_BINDING_MISSING")
        if not matches[0].enabled:
            raise ValueError("PRODUCT_BINDING_NOT_ENABLED")
        return matches[0]


def resolve_registry_path(value: str | Path | None, *, repo_root: Path) -> Path | None:
    if value is None or not str(value).strip():
        return None
    path = Path(value)
    return path if path.is_absolute() else repo_root / path
