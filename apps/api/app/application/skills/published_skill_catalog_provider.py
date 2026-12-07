"""Read exact reviewed artifacts; no discovery, imports, installation or execution."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from app.application.skills.skill_catalog_provider import SkillCatalogLookupError
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.authorization.capabilities import is_registered_capability
from app.domain.query_routing.hashing import canonical_json
from app.domain.skill_runtime.catalog import SkillCatalogReleaseV2
from app.domain.skill_runtime.ingress import (
    InspectedSkillPackage,
    ReviewedSkillBindingV1,
    SkillPackageInspectionV1,
    SkillSupplyChainReviewV1,
)
from app.domain.skill_runtime.manifest import SkillManifestV1, SkillManifestV2, SkillPinV1


@dataclass(frozen=True, slots=True)
class PublishedSkillArtifact:
    ref: VersionedArtifactRefV1
    content: bytes

    def __post_init__(self) -> None:
        if sha256(self.content).hexdigest() != self.ref.artifact_hash:
            raise SkillCatalogLookupError("SKILL_PACKAGE_HASH_MISMATCH")
        value = json.loads(self.content)
        if canonical_json(value).encode("utf-8") != self.content:
            raise SkillCatalogLookupError("SKILL_ARTIFACT_NOT_CANONICAL")


@dataclass(frozen=True, slots=True)
class PublishedSkillCatalogProvider:
    release: SkillCatalogReleaseV2
    manifests: tuple[SkillManifestV1 | SkillManifestV2, ...]
    reviews: tuple[ReviewedSkillBindingV1, ...]
    packages: tuple[InspectedSkillPackage, ...]
    artifacts: tuple[PublishedSkillArtifact, ...]
    active_release: Callable[[], VersionedArtifactRefV1 | None]
    revoked: Callable[[VersionedArtifactRefV1], bool]
    enabled: Callable[[], bool]

    def __post_init__(self) -> None:
        release = SkillCatalogReleaseV2.model_validate(self.release.model_dump())
        manifests = tuple(type(item).model_validate(item.model_dump()) for item in self.manifests)
        reviews = tuple(
            ReviewedSkillBindingV1.model_validate(item.model_dump()) for item in self.reviews
        )
        object.__setattr__(self, "release", release)
        object.__setattr__(self, "manifests", manifests)
        object.__setattr__(self, "reviews", reviews)
        object.__setattr__(
            self,
            "packages",
            tuple(
                InspectedSkillPackage(
                    SkillPackageInspectionV1.model_validate(p.inspection.model_dump()), p.files
                )
                for p in self.packages
            ),
        )
        if len(release.entries) != len(manifests) or len({m.to_pin() for m in manifests}) != len(
            manifests
        ):
            raise SkillCatalogLookupError("SKILL_CATALOG_MANIFEST_CLOSURE_MISMATCH")
        for entry in release.entries:
            manifest = next((m for m in manifests if m.to_pin() == entry.skill_pin), None)
            if (
                manifest is None
                or entry.manifest_ref != manifest.to_ref()
                or (entry.display_name, entry.safe_description, entry.supported_goal_types)
                != (manifest.display_name, manifest.safe_description, manifest.supported_goal_types)
            ):
                raise SkillCatalogLookupError("SKILL_CATALOG_ENTRY_MANIFEST_MISMATCH")
            if not all(
                is_registered_capability(p) for p in manifest.required_functional_permission_ids
            ):
                raise SkillCatalogLookupError("SKILL_FUNCTIONAL_CAPABILITY_NOT_REGISTERED")
            if isinstance(manifest, SkillManifestV2):
                self._validate_binding(manifest)
        if len({a.ref for a in self.artifacts}) != len(self.artifacts):
            raise SkillCatalogLookupError("SKILL_ARTIFACT_PIN_DUPLICATE")

    def _require_current(self) -> None:
        if not self.enabled():
            raise SkillCatalogLookupError("SKILL_PACKAGE_INGRESS_DISABLED")
        if self.active_release() != self.release.to_ref() or self.revoked(self.release.to_ref()):
            raise SkillCatalogLookupError("SKILL_RELEASE_INACTIVE")

    def get_release(self) -> SkillCatalogReleaseV2:
        self._require_current()
        return self.release

    def resolve_manifest(self, skill_pin: SkillPinV1) -> SkillManifestV1 | SkillManifestV2:
        self._require_current()
        manifest = next((m for m in self.manifests if m.to_pin() == skill_pin), None)
        if manifest is None:
            raise SkillCatalogLookupError("SKILL_MANIFEST_NOT_FOUND")
        if self.revoked(manifest.to_ref()):
            raise SkillCatalogLookupError("SKILL_RELEASE_INACTIVE")
        if isinstance(manifest, SkillManifestV2):
            self._validate_binding(manifest, check_revocation=True)
        return manifest

    def resolve_artifact(
        self, ref: VersionedArtifactRefV1, *, check_revocation: bool = True
    ) -> dict:
        if check_revocation:
            self._require_current()
            if self.revoked(ref):
                raise SkillCatalogLookupError("SKILL_RELEASE_INACTIVE")
        artifact = next((a for a in self.artifacts if a.ref == ref), None)
        if artifact is None:
            raise SkillCatalogLookupError("SKILL_ARTIFACT_NOT_PUBLISHED")
        value = json.loads(artifact.content)
        if not isinstance(value, dict):
            raise SkillCatalogLookupError("SKILL_ARTIFACT_INVALID")
        return value

    def _validate_binding(
        self, manifest: SkillManifestV2, *, check_revocation: bool = False
    ) -> None:
        review = next(
            (r for r in self.reviews if r.to_ref() == manifest.reviewed_binding_ref), None
        )
        package = next(
            (p for p in self.packages if p.inspection.package_ref == manifest.source_package_ref),
            None,
        )
        if (
            review is None
            or package is None
            or review.source_package_ref != manifest.source_package_ref
        ):
            raise SkillCatalogLookupError("SKILL_BINDING_NOT_REVIEWED")
        for field in (
            "skill_id",
            "revision",
            "skill_version",
            "origin",
            "display_name",
            "safe_description",
            "owning_layer",
            "effect_class",
            "supported_goal_types",
            "required_functional_permission_ids",
            "required_execution_capability_ids",
            "required_source_capability_ids",
            "tool_contract_refs",
            "input_schema_ref",
            "output_schema_ref",
            "plan_template_ref",
            "budget_ceiling",
        ):
            if getattr(review, field) != getattr(manifest, field):
                raise SkillCatalogLookupError("SKILL_BINDING_MANIFEST_MISMATCH")
        refs = (
            manifest.reviewed_binding_ref,
            manifest.source_package_ref,
            review.adapter_ref,
            review.supply_chain_review_ref,
            manifest.input_schema_ref,
            manifest.output_schema_ref,
            manifest.plan_template_ref,
            *manifest.tool_contract_refs,
        )
        if check_revocation and any(self.revoked(ref) for ref in refs):
            raise SkillCatalogLookupError("SKILL_RELEASE_INACTIVE")
        for ref in refs[2:]:
            self.resolve_artifact(ref, check_revocation=check_revocation)
        receipt = SkillSupplyChainReviewV1.model_validate(
            self.resolve_artifact(review.supply_chain_review_ref, check_revocation=check_revocation)
        )
        if (
            receipt.source_package_ref,
            receipt.adapter_ref,
            receipt.reviewer_id,
            receipt.reviewed_at,
        ) != (
            review.source_package_ref,
            review.adapter_ref,
            review.reviewer_id,
            review.reviewed_at,
        ):
            raise SkillCatalogLookupError("SKILL_BINDING_NOT_REVIEWED")
