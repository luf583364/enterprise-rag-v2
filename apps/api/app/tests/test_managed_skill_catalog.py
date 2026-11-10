from datetime import UTC, datetime, timedelta
from dataclasses import replace
from hashlib import sha256

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.skills.managed_skill_catalog_service import ManagedSkillCatalogService
from app.application.skills.managed_skill_import import inspect_skill_files
from app.domain.identity.models import UserStatus
from app.domain.skill_runtime.managed import (
    ManagedSkillArtifactV1,
    ManagedSkillError,
    ManagedSkillRunV1,
    ManagedSkillVersionV1,
)
from app.infrastructure.persistence.db import Base, make_engine, make_session_factory
from app.infrastructure.persistence.managed_skill_tables import (  # noqa: F401
    ManagedSkillRow,
    ManagedSkillVersionRow,
    ManagedSkillRunRow,
    ManagedSkillGrantRow,
    ManagedSkillPackageFileRow,
)
from app.infrastructure.persistence.sqlite_managed_skill_store import SqliteManagedSkillStore
from app.infrastructure.persistence.tables import UserActivityRow


def actor(actor_id="admin", roles=("admin",), capabilities=None):
    return AuthorizationContext(
        actor_id,
        actor_id,
        UserStatus.ACTIVE,
        roles,
        frozenset(
            capabilities
            if capabilities is not None
            else {"system.runtime.read", "system.platform.manage", "authorization.grant.manage"}
        ),
        1,
    )


@pytest.fixture
def setup():
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[
            ManagedSkillRow.__table__,
            ManagedSkillVersionRow.__table__,
            ManagedSkillPackageFileRow.__table__,
            ManagedSkillGrantRow.__table__,
            ManagedSkillRunRow.__table__,
            UserActivityRow.__table__,
        ],
    )
    store = SqliteManagedSkillStore(make_session_factory(engine))
    actors = {
        "admin": actor(),
        "employee": actor("employee", ("analyst",), ()),
        "other": actor("other", ("reader",), ()),
    }
    departments = {"employee": frozenset({"sales"})}
    resources = {"office/SKILL.md": sha256(b"official office skill").hexdigest()}
    settings = {"enabled": True, "health": ()}
    service = ManagedSkillCatalogService(
        store,
        enabled=lambda: settings["enabled"],
        resolve_actor=lambda value: actors[value],
        effective_departments=lambda value: departments.get(value, frozenset()),
        subject_exists=lambda kind, value: (
            value in {"employee", "other", "analyst", "sales", "admin"}
        ),
        official_resources=lambda: resources.copy(),
        health=lambda _: settings["health"],
        official_skill_files=lambda: (("office/SKILL.md", b"official office skill"),),
    )
    yield service, store, actors, departments, resources, settings
    engine.dispose()


def run_record(pin, *, mode="trial", actor_id="admin", key="request-1"):
    now = datetime.now(UTC)
    return ManagedSkillRunV1(
        run_id=f"run-{key}",
        actor_id=actor_id,
        workspace_id="organization-default",
        session_id="owned-session",
        skill_pin=pin,
        idempotency_key=key,
        payload_hash="b" * 64,
        mode=mode,
        trace_id=f"trace-{key}",
        input_ref=f"input-{key}",
        created_at=now,
        updated_at=now,
    )


def successful_trial(service, store, actors, version):
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    run, _ = store.create_run(
        run_record(version.skill_pin, key=f"trial-{version.skill_pin.revision}")
    )
    run = store.transition_run(
        run.run_id, expected_revision=run.revision, status="running", now=datetime.now(UTC)
    )
    run = store.transition_run(
        run.run_id, expected_revision=run.revision, status="verifying", now=datetime.now(UTC)
    )
    run = store.transition_run(
        run.run_id,
        expected_revision=run.revision,
        status="succeeded",
        now=datetime.now(UTC),
        artifacts=(
            ManagedSkillArtifactV1(
                artifact_id="artifact-test",
                filename="minutes.docx",
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                size_bytes=2048,
                sha256="c" * 64,
                verified_content_hash="d" * 64,
            ),
        ),
    )
    return store.update_version_state(
        state.model_copy(update={"trial_run_id": run.run_id, "revision": state.revision + 1}),
        expected_revision=state.revision,
        actor_id=actors["admin"].actor_id,
    )


def published(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    state = successful_trial(service, store, actors, version)
    skill = service.publish(
        actors["admin"],
        version.skill_pin,
        expected_revision=1,
        expected_state_revision=state.revision,
    )
    return version, skill


def test_retained_exact_dependency_bundles_survive_latest_upgrade_and_rollback(setup):
    service, store, actors, _, resources, _ = setup
    first, skill = published(setup)
    bundle1 = first.resource_hashes.copy()
    retained = {first.skill_pin.content_hash: bundle1}
    service._version_resources = lambda version: retained.get(version.skill_pin.content_hash)
    resources["office/SKILL.md"] = sha256(b"new original official bytes").hexdigest()
    service._official_skill_files = lambda: (("office/SKILL.md", b"new original official bytes"),)
    second = service.register_official(actors["admin"], "meeting_minutes")
    retained[second.skill_pin.content_hash] = second.resource_hashes.copy()
    state = successful_trial(service, store, actors, second)
    skill = service.publish(
        actors["admin"],
        second.skill_pin,
        expected_revision=skill.revision,
        expected_state_revision=state.revision,
    )
    assert service.health_reasons(first) == service.health_reasons(second) == ()
    old_state = store.get_version(first.skill_pin.skill_id, first.skill_pin.revision)[1]
    rolled_back = service.publish(
        actors["admin"],
        first.skill_pin,
        expected_revision=skill.revision,
        expected_state_revision=old_state.revision,
    )
    assert rolled_back.active_revision == first.skill_pin.revision
    assert first.resource_hashes == bundle1
    # Removing/replacing an exact old bundle is explicit unavailability, not
    # permission to execute with the newer bundle or mutate the original pin.
    retained.pop(first.skill_pin.content_hash)
    assert service.health_reasons(first) == ("skill_dependency_bundle_unavailable",)
    retained[first.skill_pin.content_hash] = second.resource_hashes
    assert service.health_reasons(first) == ("skill_office_resources_changed",)
    assert store.get_version(first.skill_pin.skill_id, 1)[0] == first


def grant(service, actors, skill, *, kind="USER", subject="employee", **extra):
    return service.replace_grants(
        actors["admin"],
        skill.skill_id,
        ({"subject_type": kind, "subject_id": subject, **extra},),
        expected_revision=skill.revision,
    )


def test_published_content_is_sealed_and_packages_keep_original_bytes(setup):
    service, store, actors, *_ = setup
    version, _ = published(setup)
    data = version.model_dump()
    data["description"] = "mutated"
    with pytest.raises(ValidationError, match="content hash"):
        ManagedSkillVersionV1.model_validate(data)
    assert b"SKILL" not in dict(store.read_package(version.skill_pin.skill_id, 1).files)["SKILL.md"]
    with pytest.raises(ManagedSkillError, match="revision_conflict"):
        store.create_version(version, store.read_package(version.skill_pin.skill_id, 1))


def test_no_actor_including_admin_can_discover_without_explicit_grant(setup):
    service, _, actors, *_ = setup
    version, skill = published(setup)
    assert service.available(actors["admin"]) == ()
    assert service.available(actors["employee"]) == ()
    grant(service, actors, skill)
    assert service.available(actors["employee"])[0][0].skill_pin == version.skill_pin
    assert service.available(actors["other"]) == ()


@pytest.mark.parametrize(("kind", "subject"), [("ROLE", "analyst"), ("DEPARTMENT", "sales")])
def test_grants_use_current_roles_and_effective_departments(setup, kind, subject):
    service, _, actors, departments, *_ = setup
    version, skill = published(setup)
    grant(service, actors, skill, kind=kind, subject=subject)
    assert service.authorize(actors["employee"], version.skill_pin) == version
    if kind == "ROLE":
        actors["employee"] = replace(actors["employee"], role_keys=())
    else:
        departments.clear()
    assert service.available(actors["employee"]) == ()


def test_missing_department_does_not_match_and_grants_are_or_combined(setup):
    service, _, actors, departments, *_ = setup
    version, skill = published(setup)
    departments.clear()
    skill = grant(service, actors, skill, kind="DEPARTMENT", subject="sales")
    assert service.available(actors["employee"]) == ()
    service.replace_grants(
        actors["admin"],
        skill.skill_id,
        (
            {"subject_type": "DEPARTMENT", "subject_id": "sales"},
            {"subject_type": "USER", "subject_id": "employee"},
        ),
        expected_revision=skill.revision,
    )
    assert service.authorize(actors["employee"], version.skill_pin) == version


def test_grant_expiry_and_disable_revoke_access_without_rewriting_version(setup):
    service, store, actors, *_ = setup
    version, skill = published(setup)
    skill = grant(service, actors, skill, valid_until=datetime.now(UTC) - timedelta(seconds=1))
    assert service.available(actors["employee"]) == ()
    skill = grant(service, actors, skill)
    service.disable(actors["admin"], skill.skill_id, expected_revision=skill.revision)
    with pytest.raises(ManagedSkillError, match="not_available"):
        service.authorize(actors["employee"], version.skill_pin, require_active_version=False)
    assert store.get_version(skill.skill_id, 1)[0] == version


def test_check_and_import_are_not_publication_or_trial_proof(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    assert state.compatibility == "ready"
    with pytest.raises(ManagedSkillError, match="publication_gate_failed"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )
    run, _ = store.create_run(run_record(version.skill_pin))
    state = store.update_version_state(
        state.model_copy(update={"trial_run_id": run.run_id, "revision": state.revision + 1}),
        expected_revision=state.revision,
        actor_id=actors["admin"].actor_id,
    )
    with pytest.raises(ManagedSkillError, match="publication_gate_failed"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )


def test_resource_drift_and_unavailable_runtime_block_publication(setup):
    service, store, actors, _, resources, settings = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    state = successful_trial(service, store, actors, version)
    resources["office/SKILL.md"] = "f" * 64
    with pytest.raises(ManagedSkillError, match="execution_unavailable"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )
    resources["office/SKILL.md"] = sha256(b"official office skill").hexdigest()
    settings["health"] = ("office_sandbox_unavailable",)
    assert (
        service.check(
            actors["admin"], version.skill_pin, expected_revision=state.revision
        ).compatibility
        == "unavailable"
    )


def test_upgrade_keeps_started_pin_but_rejects_new_submission_with_old_pin(setup):
    service, store, actors, *_ = setup
    old, skill = published(setup)
    skill = grant(service, actors, skill)
    new = service.register_official(actors["admin"], "meeting_minutes")
    state = successful_trial(service, store, actors, new)
    service.publish(
        actors["admin"],
        new.skill_pin,
        expected_revision=skill.revision,
        expected_state_revision=state.revision,
    )
    assert service.authorize(actors["employee"], old.skill_pin, require_active_version=False) == old
    with pytest.raises(ManagedSkillError, match="not_available"):
        service.authorize(actors["employee"], old.skill_pin)


def test_import_never_enables_uploaded_scripts_and_binding_creates_new_version(setup):
    service, _, actors, *_ = setup
    package = inspect_skill_files(
        {
            "SKILL.md": b"---\nname: sample\ndescription: sample\n---\ntext",
            "scripts/run.py": b"raise RuntimeError('never run')",
        }
    )
    version = service.import_package(actors["admin"], package, origin="zip")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    assert state.compatibility == "needs_adapter"
    with pytest.raises(ManagedSkillError, match="requires_code_adapter"):
        service.bind_adapter(actors["admin"], version.skill_pin, "meeting_minutes")


def test_actor_revocation_legacy_credentials_and_disabled_flag_fail_closed(setup):
    service, _, actors, _, _, settings = setup
    stale = actors["admin"]
    actors["admin"] = replace(stale, capability_keys=frozenset())
    with pytest.raises(ManagedSkillError, match="capability_denied"):
        service.register_official(stale, "meeting_minutes")
    with pytest.raises(ManagedSkillError, match="session_required"):
        service.available(replace(stale, credential_kind="legacy_api_key"))
    settings["enabled"] = False
    with pytest.raises(ManagedSkillError, match="disabled"):
        service.available(stale)


def test_idempotency_conflict_cancel_and_late_success_are_atomic(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    run, created = store.create_run(run_record(version.skill_pin))
    assert created
    duplicate, created = store.create_run(run_record(version.skill_pin))
    assert not created and duplicate == run
    with pytest.raises(ManagedSkillError, match="idempotency_conflict"):
        store.create_run(
            run_record(version.skill_pin).model_copy(update={"payload_hash": "e" * 64})
        )
    cancelled = store.transition_run(
        run.run_id, expected_revision=run.revision, status="cancelling", now=datetime.now(UTC)
    )
    with pytest.raises(ManagedSkillError, match="revision_conflict"):
        store.transition_run(
            run.run_id, expected_revision=run.revision, status="running", now=datetime.now(UTC)
        )
    cancelled = store.transition_run(
        run.run_id, expected_revision=cancelled.revision, status="cancelled", now=datetime.now(UTC)
    )
    with pytest.raises(ManagedSkillError, match="transition_invalid"):
        store.transition_run(
            run.run_id,
            expected_revision=cancelled.revision,
            status="succeeded",
            now=datetime.now(UTC),
        )


def test_other_employee_or_session_cannot_read_run(setup):
    service, store, actors, *_ = setup
    version, skill = published(setup)
    grant(service, actors, skill)
    run, _ = store.create_run(run_record(version.skill_pin, mode="employee", actor_id="employee"))
    with pytest.raises(ManagedSkillError, match="not_found"):
        service.owned_run(actors["other"], run.run_id, session_id=run.session_id)
    with pytest.raises(ManagedSkillError, match="not_found"):
        service.owned_run(actors["employee"], run.run_id, session_id="other-session")
    assert service.owned_run(actors["employee"], run.run_id, session_id=run.session_id) == run


def test_candidate_artifacts_cannot_be_exposed_as_success_before_verifying(setup):
    service, store, actors, *_ = setup
    version = service.register_official(actors["admin"], "meeting_minutes")
    run, _ = store.create_run(run_record(version.skill_pin))
    with pytest.raises(ManagedSkillError, match="transition_invalid"):
        store.transition_run(
            run.run_id, expected_revision=run.revision, status="succeeded", now=datetime.now(UTC)
        )
    run = store.transition_run(
        run.run_id, expected_revision=run.revision, status="running", now=datetime.now(UTC)
    )
    run = store.transition_run(
        run.run_id, expected_revision=run.revision, status="verifying", now=datetime.now(UTC)
    )
    with pytest.raises(ValidationError, match="verified artifacts"):
        store.transition_run(
            run.run_id, expected_revision=run.revision, status="succeeded", now=datetime.now(UTC)
        )


def test_mutations_keep_actor_and_safe_metadata_in_existing_audit_log(setup):
    service, store, actors, *_ = setup
    _, skill = published(setup)
    grant(service, actors, skill)
    with store._sessions() as session:
        rows = session.scalars(select(UserActivityRow).order_by(UserActivityRow.activity_id)).all()
        assert any(row.action == "managed_skill.publish" for row in rows)
        last = rows[-1]
        assert last.action == "managed_skill.grants.replace" and last.actor_user_id == "admin"
        assert last.metadata_json["current"][0]["subject_id"] == "employee"
        assert last.metadata_json["previous"] == []
        assert all("SKILL.md" not in str(row.metadata_json) for row in rows)


def test_audit_failure_rolls_back_import_transaction(setup, monkeypatch):
    service, store, actors, *_ = setup

    def fail(*_args, **_kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("app.infrastructure.persistence.sqlite_managed_skill_store._audit", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        service.register_official(actors["admin"], "meeting_minutes")
    assert store.list_skills() == ()
