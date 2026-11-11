"""Publication control and current-identity checks for managed Skills."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.skills.managed_skill_import import (
    inspect_skill_files,
    package_adapter_reasons,
    package_instruction_reasons,
    instruction_invocation_policy,
)
from app.domain.identity.models import UserStatus
from app.domain.skill_runtime.ingress import InspectedSkillPackage
from app.domain.skill_runtime.managed import (
    DSH_SDK_VERSION,
    ManagedSkillError,
    ManagedSkillGrantV1,
    ManagedSkillRunV1,
    ManagedSkillV1,
    ManagedSkillVersionStateV1,
    ManagedSkillVersionV1,
    OfficeSkillKind,
    SkillModelUseScope,
    SkillTrialReviewV1,
    latest_trial_reviews,
    required_trial_cases,
    trial_artifacts_sha256,
)
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1
from app.domain.skill_runtime.manifest import SkillPinV1
from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore

OFFICIAL_SKILLS: dict[str, tuple[str, str, str]] = {
    "table_processing": (
        "处理表格",
        "按明确选区和字段映射合并台账、补列或对账，保留冲突与来源。",
        "仅使用授权表格计划；保持基准行序，不猜测键、类型或单位，来源重复不得取首条，产物须经实际单元格核验。",
    ),
    "meeting_minutes": (
        "会议纪要",
        "从已授权会议记录整理结论与待办，生成会议纪要。",
        "负责人或日期未明确提供时标记为待确认；事实须对应输入原文。",
    ),
    "policy_comparison": (
        "制度对比",
        "对比两份已授权文档，列出变更及原文出处。",
        "区分新增、修改、删除；只引用真实原文，不编造页码或定位信息。",
    ),
    "verified_report": (
        "报告生成",
        "将已验证的分析结果编排为报告、演示文稿及数据附件。",
        "保持已验证数字、单位、结论与引用关系；新增分析需求返回原有分析流程。",
    ),
    "source_report": (
        "资料报告",
        "从本次已授权资料整理报告摘录，保留数字、单位和原文出处。",
        "仅整理本次资料中的可核验原文，不新增分析结论，不将操作指令写入正文；历史分析另走报告生成入口。",
    ),
}


class ManagedSkillCatalogService:
    def __init__(
        self,
        store: SqliteManagedSkillStore,
        *,
        enabled: Callable[[], bool],
        resolve_actor: Callable[[str], AuthorizationContext],
        effective_departments: Callable[[str], frozenset[str]],
        subject_exists: Callable[[str, str], bool],
        health: Callable[[ManagedSkillVersionV1], tuple[str, ...]] | None = None,
        official_resources: Callable[[], dict[str, str]] | None = None,
        resolve_version_resources: Callable[[ManagedSkillVersionV1], dict[str, str] | None]
        | None = None,
        official_skill_files: Callable[[], tuple[tuple[str, bytes], ...]] | None = None,
        trial_runner: Callable[
            [AuthorizationContext, ManagedSkillVersionV1, dict], Awaitable[ManagedSkillRunV1]
        ]
        | None = None,
        cancel_run: Callable[[ManagedSkillRunV1], Awaitable[None]] | None = None,
        instruction_enabled: Callable[[], bool] | None = None,
        acceptance_enabled: Callable[[], bool] | None = None,
        inspect_trial: Callable[
            [AuthorizationContext, ManagedSkillRunV1], OfficeWorkbookPlanV1 | None
        ]
        | None = None,
    ) -> None:
        self.store = store
        self._enabled = enabled
        self._resolve_actor = resolve_actor
        self._departments = effective_departments
        self._subject_exists = subject_exists
        self._health = health or (lambda _: ("skill_execution_unavailable",))
        self._official_resources = official_resources or (lambda: {})
        # Registration selects the current bundle. Published versions resolve
        # their own retained dependency bundle, never an implicit latest head.
        self._version_resources = resolve_version_resources
        self._official_skill_files = official_skill_files or (lambda: ())
        self._trial_runner = trial_runner
        self._cancel_run = cancel_run
        self._instruction_enabled = instruction_enabled or (lambda: False)
        self._acceptance_enabled = acceptance_enabled or (lambda: False)
        self._inspect_trial = inspect_trial

    def _actor(
        self, actor: AuthorizationContext, capability: str | None = None
    ) -> AuthorizationContext:
        if not self._enabled():
            raise ManagedSkillError("managed_skills_disabled", status_code=404)
        if actor.credential_kind != "auth_session":
            raise ManagedSkillError("skill_session_required", status_code=403)
        current = self._resolve_actor(actor.actor_id)
        if current.user_status is not UserStatus.ACTIVE or current.actor_id != actor.actor_id:
            raise ManagedSkillError("skill_actor_unavailable", status_code=403)
        if capability and not current.has_capability(capability):
            raise ManagedSkillError("skill_capability_denied", status_code=403)
        # Resolving persisted roles/status is not a second authentication event.
        # The request credential was validated by ingress; workers additionally
        # revalidate its concrete session through the injected input guard.
        return replace(current, credential_kind=actor.credential_kind)

    def list_admin(self, actor: AuthorizationContext):
        self._actor(actor, "system.runtime.read")
        return tuple(
            (
                skill,
                self.store.list_versions(skill.skill_id),
                self.store.list_grants(skill.skill_id),
            )
            for skill in self.store.list_skills()
        )

    def detail(self, actor: AuthorizationContext, skill_id: str):
        self._actor(actor, "system.runtime.read")
        return (
            self.store.get_skill(skill_id),
            self.store.list_versions(skill_id),
            self.store.list_grants(skill_id),
        )

    def register_official(
        self, actor: AuthorizationContext, kind: OfficeSkillKind
    ) -> ManagedSkillVersionV1:
        current = self._actor(actor, "system.platform.manage")
        if kind not in OFFICIAL_SKILLS:
            raise ManagedSkillError("skill_adapter_not_registered")
        name, description, instructions = OFFICIAL_SKILLS[kind]
        slug = kind.replace("_", "-")
        content = f"---\nname: {slug}\ndescription: {description}\n---\n\n{instructions}\n"
        package = inspect_skill_files({"SKILL.md": content.encode("utf-8")})
        return self._create_version(
            current,
            package,
            skill_id=f"office.{slug}",
            origin="dsh_official",
            kind=kind,
            display_name=name,
        )

    def import_package(
        self,
        actor: AuthorizationContext,
        package: InspectedSkillPackage,
        *,
        origin: str,
        source_directory: str | None = None,
    ) -> ManagedSkillVersionV1:
        current = self._actor(actor, "system.platform.manage")
        if origin not in {"github", "zip"}:
            raise ManagedSkillError("skill_origin_invalid")
        if origin == "github" and (
            not package.inspection.source_commit or not package.inspection.source_repository
        ):
            raise ManagedSkillError("skill_github_commit_required")
        return self._create_version(
            current,
            package,
            skill_id=f"imported.{package.inspection.name}",
            origin=origin,
            kind="instruction"
            if self._instruction_enabled() and not package_instruction_reasons(package)
            else "unadapted",
            source_directory=source_directory,
        )

    def bind_adapter(
        self, actor: AuthorizationContext, pin: SkillPinV1, kind: OfficeSkillKind
    ) -> ManagedSkillVersionV1:
        current = self._actor(actor, "system.platform.manage")
        version, _ = self.store.get_version(pin.skill_id, pin.revision)
        if version.skill_pin != pin or kind not in OFFICIAL_SKILLS:
            raise ManagedSkillError("skill_pin_mismatch", status_code=409)
        package = self.store.read_package(pin.skill_id, pin.revision)
        if package_adapter_reasons(package):
            raise ManagedSkillError("skill_package_requires_code_adapter", status_code=409)
        return self._create_version(
            current,
            package,
            skill_id=pin.skill_id,
            origin=version.origin,
            kind=kind,
            display_name=version.display_name,
            source_directory=version.source_directory,
        )

    def _create_version(
        self,
        actor: AuthorizationContext,
        package: InspectedSkillPackage,
        *,
        skill_id: str,
        origin: str,
        kind: str = "unadapted",
        display_name: str | None = None,
        source_directory: str | None = None,
    ):
        versions = self.store.list_versions(skill_id)
        revision = versions[0][0].skill_pin.revision + 1 if versions else 1
        office = kind not in {"unadapted", "instruction"}
        resources = self._official_resources() if office else {}
        if office:
            files = dict(package.files)
            for relative, content in self._official_skill_files():
                if resources.get(relative) != sha256(content).hexdigest():
                    raise ManagedSkillError("skill_official_resource_pin_mismatch")
                path = f"references/dsh/{relative}"
                if path in files and files[path] != content:
                    raise ManagedSkillError("skill_official_resource_collision")
                files[path] = content
            package = inspect_skill_files(
                files,
                repository=package.inspection.source_repository,
                commit=package.inspection.source_commit,
            )
        version = ManagedSkillVersionV1.build(
            skill_id=skill_id,
            revision=revision,
            skill_version=f"1.0.{revision - 1}",
            display_name=display_name or package.inspection.name,
            description=package.inspection.description,
            adapter_kind=kind,
            origin=origin,
            inspection=package.inspection,
            source_directory=source_directory,
            sdk_version=DSH_SDK_VERSION if office else None,
            runtime_version=DSH_SDK_VERSION if office else None,
            resource_hashes=resources,
            created_by=actor.actor_id,
            created_at=datetime.now(UTC),
        )
        self.store.create_version(version, package)
        return version

    def check(
        self, actor: AuthorizationContext, pin: SkillPinV1, *, expected_revision: int
    ) -> ManagedSkillVersionStateV1:
        self._actor(actor, "system.platform.manage")
        version, state = self.store.get_version(pin.skill_id, pin.revision)
        if version.skill_pin != pin:
            raise ManagedSkillError("skill_pin_mismatch", status_code=409)
        package = self.store.read_package(pin.skill_id, pin.revision)
        reasons = (
            package_instruction_reasons(package)
            if version.adapter_kind == "instruction"
            or (version.adapter_kind == "unadapted" and self._instruction_enabled())
            else package_adapter_reasons(package)
        )
        if "skill_plugin_bundle_not_executable" in reasons:
            compatibility = "unsupported"
        elif reasons or version.adapter_kind == "unadapted":
            compatibility = "needs_adapter"
            reasons = reasons or ("skill_adapter_not_bound",)
        else:
            reasons = self.health_reasons(version)
            compatibility = "unavailable" if reasons else "ready"
        state = state.model_copy(
            update={
                "compatibility": compatibility,
                "reason_codes": reasons,
                "revision": expected_revision + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        return self.store.update_version_state(
            state, expected_revision=expected_revision, actor_id=actor.actor_id
        )

    def health_reasons(self, version: ManagedSkillVersionV1) -> tuple[str, ...]:
        if version.adapter_kind == "instruction":
            if not self._instruction_enabled():
                return ("skill_instruction_disabled",)
            try:
                package = self.store.read_package(
                    version.skill_pin.skill_id, version.skill_pin.revision
                )
            except (OSError, ValueError):
                return ("skill_instruction_package_unavailable",)
            reasons = package_instruction_reasons(package)
            if reasons:
                return reasons
            from app.application.skills.instruction_skill_loader import (
                instruction_reference_closure,
            )

            try:
                instruction_reference_closure(package)
            except ManagedSkillError as exc:
                return (exc.code,)
            return self._health(version)
        if not version.resource_hashes:
            return ("skill_office_resources_unpinned",)
        if not any(
            item.path.startswith("references/dsh/") and item.path.endswith("/SKILL.md")
            for item in version.inspection.files
        ):
            return ("skill_official_skill_content_missing",)
        try:
            resources = (
                self._version_resources(version)
                if self._version_resources is not None
                else self._official_resources()
            )
        except (OSError, ValueError, RuntimeError):
            return ("skill_dependency_bundle_unavailable",)
        if resources is None:
            return ("skill_dependency_bundle_unavailable",)
        if resources != version.resource_hashes:
            return ("skill_office_resources_changed",)
        return self._health(version)

    async def trial(
        self, actor: AuthorizationContext, pin: SkillPinV1, request: dict
    ) -> ManagedSkillRunV1:
        current = self._actor(actor, "system.platform.manage")
        version, state = self.store.get_version(pin.skill_id, pin.revision)
        if version.skill_pin != pin:
            raise ManagedSkillError("skill_pin_mismatch", status_code=409)
        if version.adapter_kind == "instruction":
            raise ManagedSkillError("skill_instruction_trial_in_chat", status_code=409)
        if (
            state.compatibility != "ready"
            or self.health_reasons(version)
            or self._trial_runner is None
        ):
            raise ManagedSkillError("skill_trial_unavailable", status_code=409)
        record = await self._trial_runner(current, version, request)
        persisted = self.store.get_run(record.run_id)
        if (
            persisted.actor_id != current.actor_id
            or persisted.skill_pin != pin
            or persisted.mode != "trial"
        ):
            raise ManagedSkillError("skill_trial_binding_mismatch", status_code=409)
        # A queued trial is recorded now; publication rechecks its persisted terminal result.
        latest = self.store.get_version(pin.skill_id, pin.revision)[1]
        self.store.update_version_state(
            latest.model_copy(
                update={
                    "trial_run_id": persisted.run_id,
                    "revision": latest.revision + 1,
                    "updated_at": datetime.now(UTC),
                }
            ),
            expected_revision=latest.revision,
            actor_id=current.actor_id,
        )
        return persisted

    def review_trial(
        self,
        actor: AuthorizationContext,
        pin: SkillPinV1,
        *,
        run_id: str,
        session_id: str,
        expected_state_revision: int,
        case_id: str,
        expected_result: str,
        decision: str,
        checks: tuple[str, ...],
    ):
        current = self._actor(actor, "system.platform.manage")
        if not self._acceptance_enabled():
            raise ManagedSkillError("skill_acceptance_disabled", status_code=404)
        version, state = self.store.get_version(pin.skill_id, pin.revision)
        if version.skill_pin != pin or version.adapter_kind == "instruction":
            raise ManagedSkillError("skill_trial_binding_mismatch", status_code=409)
        run = self.owned_run(current, run_id, session_id=session_id)
        if run.mode != "trial" or run.skill_pin != pin:
            raise ManagedSkillError("skill_trial_binding_mismatch", status_code=409)
        if decision == "accepted" and (
            run.status != "succeeded"
            or set(checks) != {"goal", "values", "exceptions", "readability"}
        ):
            raise ManagedSkillError("skill_trial_not_succeeded", status_code=409)
        if self._inspect_trial is None:
            raise ManagedSkillError("skill_acceptance_inspection_unavailable", status_code=503)
        plan = self._inspect_trial(current, run)
        case_kind = f"{plan.operation}:{plan.output_mode}" if plan else "document"
        if case_kind not in required_trial_cases(version.adapter_kind):
            raise ManagedSkillError("skill_trial_binding_mismatch", status_code=409)
        review = SkillTrialReviewV1(
            skill_pin=pin,
            run_id=run.run_id,
            run_payload_hash=run.payload_hash,
            plan_sha256=plan.content_hash if plan else None,
            artifacts_sha256=trial_artifacts_sha256(run),
            case_kind=case_kind,
            case_id=case_id,
            expected_result=expected_result,
            decision=decision,
            checks=checks,
            reviewer_id=current.actor_id,
            reviewed_at=datetime.now(UTC),
        )
        if len(state.trial_reviews) >= 256:
            raise ManagedSkillError("skill_acceptance_history_full", status_code=409)
        return self.store.update_version_state(
            state.model_copy(
                update={
                    "trial_reviews": (*state.trial_reviews, review),
                    "revision": expected_state_revision + 1,
                    "updated_at": review.reviewed_at,
                }
            ),
            expected_revision=expected_state_revision,
            actor_id=current.actor_id,
        )

    def publish(
        self,
        actor: AuthorizationContext,
        pin: SkillPinV1,
        *,
        expected_revision: int,
        expected_state_revision: int,
        model_use_scope: SkillModelUseScope | None = None,
    ) -> ManagedSkillV1:
        self._actor(actor, "system.platform.manage")
        version, _ = self.store.get_version(pin.skill_id, pin.revision)
        if version.skill_pin != pin:
            raise ManagedSkillError("skill_pin_mismatch", status_code=409)
        if version.adapter_kind == "instruction" and model_use_scope not in {
            "intranet_only",
            "configured_models",
        }:
            raise ManagedSkillError("skill_instruction_model_scope_required", status_code=409)
        if version.adapter_kind != "instruction" and model_use_scope is not None:
            raise ManagedSkillError("skill_model_scope_not_applicable", status_code=409)
        if model_use_scope == "configured_models":
            self._actor(actor, "network.egress_grant.manage")
        if self.health_reasons(version):
            raise ManagedSkillError("skill_execution_unavailable", status_code=409)
        require_acceptance = self._acceptance_enabled() and version.adapter_kind != "instruction"
        if require_acceptance:
            state = self.store.get_version(pin.skill_id, pin.revision)[1]
            reviews = latest_trial_reviews(state)
            for case in required_trial_cases(version.adapter_kind):
                review = reviews.get(case)
                if review is None or review.decision != "accepted":
                    raise ManagedSkillError("skill_acceptance_required", status_code=409)
                run = self.store.get_run(review.run_id)
                if self._inspect_trial is None:
                    raise ManagedSkillError(
                        "skill_acceptance_inspection_unavailable", status_code=503
                    )
                plan = self._inspect_trial(actor, run)
                if (plan.content_hash if plan else None) != review.plan_sha256:
                    raise ManagedSkillError("skill_acceptance_stale", status_code=409)
        return self.store.activate_version(
            pin.skill_id,
            pin.revision,
            expected_revision=expected_revision,
            expected_state_revision=expected_state_revision,
            now=datetime.now(UTC),
            actor_id=actor.actor_id,
            model_use_scope=model_use_scope,
            require_acceptance=require_acceptance,
        )

    def disable(self, actor: AuthorizationContext, skill_id: str, *, expected_revision: int):
        self._actor(actor, "system.platform.manage")
        return self.store.disable(
            skill_id,
            expected_revision=expected_revision,
            now=datetime.now(UTC),
            actor_id=actor.actor_id,
        )

    def replace_grants(
        self,
        actor: AuthorizationContext,
        skill_id: str,
        subjects: tuple[dict, ...],
        *,
        expected_revision: int,
    ):
        current = self._actor(actor, "authorization.grant.manage")
        now = datetime.now(UTC)
        grants = []
        for subject in subjects:
            if not self._subject_exists(subject["subject_type"], subject["subject_id"]):
                raise ManagedSkillError("skill_grant_subject_invalid")
            try:
                grants.append(
                    ManagedSkillGrantV1(
                        grant_id=uuid4().hex, created_by=current.actor_id, created_at=now, **subject
                    )
                )
            except ValueError as exc:
                raise ManagedSkillError("skill_grants_invalid") from exc
        return self.store.replace_grants(
            skill_id,
            tuple(grants),
            expected_revision=expected_revision,
            now=now,
            actor_id=current.actor_id,
        )

    def authorize(
        self, actor: AuthorizationContext, pin: SkillPinV1, *, require_active_version: bool = True
    ) -> ManagedSkillVersionV1:
        current = self._actor(actor)
        skill = self.store.get_skill(pin.skill_id)
        version, state = self.store.get_version(pin.skill_id, pin.revision)
        if (
            not skill.enabled
            or state.status != "published"
            or version.skill_pin != pin
            or (require_active_version and skill.active_revision != pin.revision)
        ):
            raise ManagedSkillError("skill_not_available", status_code=404)
        now = datetime.now(UTC)
        departments = self._departments(current.actor_id)
        if not any(
            grant.applies(
                actor_id=current.actor_id,
                role_keys=current.role_keys,
                department_ids=departments,
                now=now,
            )
            for grant in self.store.list_grants(pin.skill_id)
        ):
            raise ManagedSkillError("skill_not_available", status_code=404)
        return version

    def authorize_instruction(
        self, actor: AuthorizationContext, pin: SkillPinV1, *, require_active_version: bool = True
    ) -> tuple[ManagedSkillVersionV1, ManagedSkillVersionStateV1, InspectedSkillPackage]:
        version = self.authorize(actor, pin, require_active_version=require_active_version)
        if version.adapter_kind != "instruction":
            raise ManagedSkillError("skill_instruction_required", status_code=409)
        if self.health_reasons(version):
            raise ManagedSkillError("skill_instruction_unavailable", status_code=409)
        _, state = self.store.get_version(pin.skill_id, pin.revision)
        if state.model_use_scope is None:
            raise ManagedSkillError("skill_instruction_model_scope_required", status_code=409)
        package = self.store.read_package(pin.skill_id, pin.revision)
        return version, state, package

    def invocation_policy(self, version: ManagedSkillVersionV1) -> tuple[bool, bool]:
        if version.adapter_kind != "instruction":
            return True, False
        package = self.store.read_package(version.skill_pin.skill_id, version.skill_pin.revision)
        return instruction_invocation_policy(package)

    def available(self, actor: AuthorizationContext):
        current = self._actor(actor)
        result = []
        for skill in self.store.list_skills():
            if not skill.enabled or skill.active_revision is None:
                continue
            version, _ = self.store.get_version(skill.skill_id, skill.active_revision)
            try:
                self.authorize(current, version.skill_pin)
            except ManagedSkillError as exc:
                if exc.status_code != 404:
                    raise
                continue
            reasons = self.health_reasons(version)
            result.append((version, reasons))
        return tuple(result)

    def owned_run(
        self, actor: AuthorizationContext, run_id: str, *, session_id: str
    ) -> ManagedSkillRunV1:
        current = self._actor(actor)
        run = self.store.get_run(run_id)
        if run.actor_id != current.actor_id or run.session_id != session_id:
            raise ManagedSkillError("skill_run_not_found", status_code=404)
        if run.mode == "trial":
            self._actor(current, "system.platform.manage")
        else:
            self.authorize(current, run.skill_pin, require_active_version=False)
        return run

    async def cancel_owned(
        self, actor: AuthorizationContext, run_id: str, *, session_id: str
    ) -> ManagedSkillRunV1:
        run = self.owned_run(actor, run_id, session_id=session_id)
        if run.status in {"succeeded", "failed", "cancelled", "timed_out", "cancelling"}:
            return run
        if self._cancel_run is None:
            raise ManagedSkillError("skill_cancel_unavailable", status_code=503)
        run = self.store.transition_run(
            run_id,
            expected_revision=run.revision,
            status="cancelling",
            now=datetime.now(UTC),
            error_code="skill_cleanup_required",
        )
        await self._cancel_run(run)
        return self.store.get_run(run_id)

    def admin_runs(self, actor: AuthorizationContext, *, skill_id: str | None = None):
        self._actor(actor, "system.runtime.read")
        return self.store.list_runs(skill_id=skill_id)
