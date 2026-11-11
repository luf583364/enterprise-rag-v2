"""Isolated production Container/API; no identity or chat-handler overrides."""
from pathlib import Path
import argparse
import json
import os
import sys
import base64
import secrets
import shutil
import sqlite3
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
SYNTHETIC_READING_TEXT = "合成验收资料。任务名称：检查演练台账。负责人：张三。截止日期：尚未确定。预算金额：未提供。讨论中有人建议周五完成，但尚未形成决定。"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--port", type=int, default=5191)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--seed-synthetic-evidence", type=Path)
    parser.add_argument("--approve-upload-manifest", type=Path)
    parser.add_argument("--history-owner", choices=("employee",))
    parser.add_argument("--restore-history-grant", action="store_true")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if not workspace.is_relative_to(ROOT / "artifacts"):
        raise RuntimeError("isolated_workspace_must_be_under_artifacts")
    workspace.mkdir(parents=True, exist_ok=True)
    if args.seed_synthetic_evidence:
        evidence_path = args.seed_synthetic_evidence.resolve(strict=True)
        if not evidence_path.is_relative_to(ROOT / "docs/reports/skills-v1-synthetic"):
            raise RuntimeError("seed_must_be_synthetic_evidence")
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        source = Path(evidence["validation_workspace"]).resolve(strict=True)
        verified_seed = evidence.get("status") == "succeeded" or (
            args.history_owner and evidence.get("status") in {"partial_delivery_verified", "partial_meeting_delivery_verified"}
            and evidence.get("employee", {}).get("status") == "succeeded")
        if (evidence.get("synthetic_only") is not True or not verified_seed
                or source.parent != ROOT / "apps/api" or not source.name.startswith(".oa-")):
            raise RuntimeError("seed_synthetic_success_required")
        if (workspace / "application.db").exists():
            raise RuntimeError("seed_requires_fresh_destination")
        with sqlite3.connect(source.joinpath("application.db").as_uri() + "?mode=ro", uri=True) as src:
            with sqlite3.connect(workspace / "application.db") as dst:
                src.backup(dst)
        for name in ("attachments", "office"):
            shutil.copytree(source / name, workspace / name)
        (workspace / "seed.json").write_text(json.dumps({"source_evidence": str(evidence_path),
            "source_workspace": str(source), "snapshot": "sqlite_backup", "synthetic_only": True,
            "office_image": evidence["office_image"],
            "retained_skill_pin": evidence["trial"]["skill_pin"]}, indent=2), encoding="utf-8")
    seed = json.loads((workspace / "seed.json").read_text(encoding="utf-8")) if (workspace / "seed.json").exists() else {}
    image = seed.get("office_image", "sha256:c36dac09488f1a6855afb5ddf17b5b011e34127a6cf2c09853d012fae7ac3675")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise RuntimeError("synthetic_seed_requires_exact_image")
    from skills_v1_real_agent_probe import retained_models, safe_preflight
    from app.core.config import Settings, get_settings
    from app.core.app_config import get_app_config
    models, snapshot, model, readonly_engine = retained_models(Settings())
    # This fresh synthetic instance has no persisted continuation to decrypt.
    os.environ["ROUTE_CONTINUATION_ENCRYPTION_KEY"] = base64.b64encode(secrets.token_bytes(32)).decode()
    os.environ.update(DATABASE_URL=f"sqlite:///{(workspace / 'application.db').as_posix()}",
        OFFICE_ARTIFACT_ROOT=str(workspace / "office"),
        OFFICE_AGENT_IMAGE=image,
        OBSERVABILITY_LOG_DIR=str(workspace / "logs"), AUTH_COOKIE_SECURE="false",
        CORS_ORIGINS=f"http://127.0.0.1:{args.port + 1}")
    get_settings.cache_clear()
    settings = get_settings()
    assert Path(settings.database_url.removeprefix("sqlite:///")) == workspace / "application.db"
    from app.infrastructure.storage import file_store, chat_attachment_providers
    file_store._DEFAULT_ROOT = workspace / "raw_documents"
    chat_attachment_providers.DEFAULT_ROOT = workspace / "attachments"
    config = get_app_config()
    config.analytics["database_path"] = str(workspace / "business-empty.db")
    config.analytics["source_profile"] = models.scope.data_profile_id
    config.embedding["require_provider"] = False
    config.databases.clear()
    from app.application.bootstrap.container import get_container
    container = get_container()
    from app.api import model_access
    from app.infrastructure.persistence.sqlite_model_access_store import SQLiteModelAccessStore
    from app.infrastructure.model_access_secrets import ModelAccessCipher
    audit_store = SQLiteModelAccessStore(container.state_sessions, ModelAccessCipher(
        settings.model_access_encryption_key.get_secret_value(), settings.model_access_encryption_key_id))
    # Keep mandatory audit writes in this isolated database; publication reads stay read-only.
    models.store.record_operation = audit_store.record_operation
    # Read-only approved model source, with real per-request actor/session checks.
    model_access._store = lambda *_args, **_kwargs: models.store
    from app.infrastructure.persistence.tables import ModelAccessWorkspaceRow
    with container.state_sessions.begin() as db:
        existing = db.get(ModelAccessWorkspaceRow, (models.scope.workspace_id, models.scope.data_profile_id))
        if existing is None:
            db.add(ModelAccessWorkspaceRow(workspace_id=models.scope.workspace_id,
                data_profile_id=models.scope.data_profile_id, draft_revision=0,
                activation_revision=snapshot.activation_revision,
                state_payload=models.store.get_state(models.scope), draft_payload=None))
        elif existing.activation_revision != snapshot.activation_revision:
            raise RuntimeError("isolated_model_publication_changed")
    from app.api.auth import get_identity_service
    from app.domain.identity.models import UserRole
    from app.domain.identity.passwords import hash_password
    identity = get_identity_service(settings)
    for name, role in (("synthetic-admin", UserRole.ADMIN), ("synthetic-employee", UserRole.ANALYST)):
        if identity.store.get_user_by_username(name) is None:
            identity.store.create_user(username=name, display_name=name,
                password_hash=hash_password("Synthetic-office-2026!"), role=role,
                email=None, department=None, must_change_password=False, created_by=None)
    employee = identity.store.get_user_by_username("synthetic-employee")
    catalog = container.managed_skill_catalog_service
    if args.history_owner:
        if not seed:
            raise RuntimeError("history_requires_synthetic_snapshot")
        employee = identity.store.get_user_by_username(args.history_owner)
        if employee is None:
            raise RuntimeError("synthetic_history_owner_missing")
        if employee.password_hash == "unused-test-hash":
            admin_principal = identity.login("synthetic-admin", "Synthetic-office-2026!").principal
            identity.reset_password(actor=admin_principal, user_id=employee.user_id,
                new_password="Synthetic-initial-2026!")
            principal = identity.login(args.history_owner, "Synthetic-initial-2026!").principal
            identity.change_password(actor=principal, current_password="Synthetic-initial-2026!",
                new_password="Synthetic-office-2026!")
            (workspace / "history-identity-preparation.json").write_text(json.dumps({
                "actor_id": employee.user_id, "username": args.history_owner,
                "mechanism": "IdentityService.reset_password then change_password",
                "source_database_changed": False, "owner_changed": False}), encoding="utf-8")
    if (workspace / "seed.json").exists() and (not args.history_owner or args.restore_history_grant):
        login = identity.login("synthetic-admin", "Synthetic-office-2026!")
        admin = identity.authorization.resolve(login.principal)
        skill = catalog.store.get_skill("office.table-processing")
        catalog.replace_grants(admin, skill.skill_id, ({"subject_type": "USER", "subject_id": employee.user_id,
            "active": True},), expected_revision=skill.revision)
        if args.restore_history_grant:
            (workspace / "history-grant-restored.json").write_text(json.dumps({
                "actor_id": employee.user_id, "skill_id": skill.skill_id,
                "scope": "Existing synthetic owner USER grant in clone only",
                "source_or_model_permissions_changed": False}), encoding="utf-8")
    if args.approve_upload_manifest:
        from datetime import UTC, datetime, timedelta
        from uuid import uuid4
        from app.api.network_grants import build_network_source_service
        from app.api.network_policy import network_runtime
        from app.domain.authorization.roles import RoleType
        from app.domain.network_policy.contracts import EgressGrantCreateV1, original_attachment_source_id
        from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope
        path = args.approve_upload_manifest.resolve(strict=True)
        if not path.is_relative_to(workspace):
            raise RuntimeError("approval_manifest_outside_workspace")
        data = json.loads(path.read_text(encoding="utf-8"))
        session_id = data["session_id"]
        refs = data["attachment_refs"]
        reading_case = data.get("table_case") == "reading_fixed"
        expected_count = 1 if reading_case else 3 if data.get("table_case") == "multi_enrich" else 2
        if len(refs) != expected_count or len(set(refs)) != expected_count:
            raise RuntimeError("approval_synthetic_file_count_mismatch")
        if reading_case:
            original = workspace / "attachments" / refs[0] / "original.txt"
            if original.read_bytes() != SYNTHETIC_READING_TEXT.encode("utf-8"):
                raise RuntimeError("reading_grant_requires_exact_fixed_synthetic_text")
        roles = identity.store.roles
        role = roles.create_role(key="synthetic-egress-" + uuid4().hex[:12], name="Synthetic source approval",
            description="Isolated browser acceptance only", role_type=RoleType.CUSTOM, protected=False,
            actor_user_id=admin.actor_id, reason="Approve exact newly uploaded synthetic files")
        role, _ = roles.replace_role_capabilities(role_id=role.role_id, capability_keys=("network.egress_grant.manage",),
            expected_version=role.version, actor_user_id=admin.actor_id, reason="Temporary source approval")
        assignment = roles.assign_role(user_id=employee.user_id, role_id=role.role_id, valid_from=None,
            valid_until=datetime.now(UTC) + timedelta(minutes=5), expected_role_version=role.version,
            actor_user_id=admin.actor_id, reason="Synthetic owned-file approval")
        try:
            principal = identity.login("synthetic-employee", "Synthetic-office-2026!").principal
            owner = identity.authorization.resolve(principal)
            source_service = build_network_source_service(container, settings, models,
                identity.authorization.resolve_actor, original_scope_contains=lambda *_: False, snapshot=snapshot)
            grant_purpose = "attachment_analysis" if reading_case else "answer"
            binding, = [b for b in snapshot.policy_bindings("cloud", model.model_entry_id) if b.purpose == grant_purpose]
            scope = NetworkPolicyScope(settings.canonical_organization_id, network_runtime(container, principal, owner).data_profile_version)
            grants = []
            for ref in refs:
                source = source_service.resolve_grant_source(actor_id=owner.actor_id, source_kind="attachment",
                    source_id=original_attachment_source_id(ref))
                grant = source_service.create_grant(scope, EgressGrantCreateV1(source_kind="attachment",
                    source_id=source.source_id, source_version=source.version, content_hash=source.content_hash,
                    destination_id=binding.destination_id, destination_revision=binding.destination_revision,
                    purpose=grant_purpose, reason="Fixed synthetic attachment reading" if reading_case else "Synthetic browser Office task only",
                    expires_at=datetime.now(UTC) + timedelta(minutes=30)), actor_id=owner.actor_id,
                    session_id=session_id, request_id=uuid4().hex, trace_id=uuid4().hex)
                grants.append(grant.grant_id)
            (path.parent / "new-upload-grants.json").write_text(json.dumps({"session_id": session_id,
                "attachment_refs": refs, "grant_ids": grants, "old_grants_reused": False}), encoding="utf-8")
        finally:
            roles.revoke_role_assignment(assignment_id=assignment.assignment_id, expected_role_version=role.version,
                actor_user_id=admin.actor_id, reason="Synthetic approval complete")
        assert not identity.authorization.resolve_actor(employee.user_id).has_capability("network.egress_grant.manage")
        print('{"status":"synthetic_uploads_approved"}')
        readonly_engine.dispose()
        return
    from app.main import create_app
    app = create_app(start_background_workers=False)
    report = safe_preflight(settings, snapshot, model)
    report.update(api_port=args.port, workspace=str(workspace), full_container=True,
        production_chat_route=True, identity_overrides=False, model_calls=0, status="prepared")
    report["attachment_runtime"] = {
        "full_text_primary_constructed": container.attachment_full_text_primary is not None,
        "targeted_primary_constructed": container.attachment_targeted_primary is not None,
        "semantic_purpose": "attachment_analysis",
    }
    (workspace / "bootstrap.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "prepared", "workspace": str(workspace), "port": args.port}), flush=True)
    if not args.prepare_only:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    readonly_engine.dispose()


if __name__ == "__main__":
    main()
