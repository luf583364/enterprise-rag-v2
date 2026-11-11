from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.application.skills.managed_skill_import import (
    inspect_skill_files,
    instruction_invocation_policy,
    package_instruction_reasons,
)
from app.domain.skill_runtime.managed import ManagedSkillError, ManagedSkillVersionV1
from app.infrastructure.persistence.managed_skill_tables import ManagedSkillPackageFileRow
from app.schemas.managed_skills import ManagedSkillVersionRead, PublishSkillRequest
from app.tests.test_managed_skill_catalog import setup as setup, grant


def package(*, extra=None, body="Use references/style.md to format the supplied text."):
    return inspect_skill_files(
        {
            "SKILL.md": f"---\nname: tidy-text\ndescription: Format supplied text\n---\n{body}".encode(),
            "references/style.md": b"Use short paragraphs. Preserve facts and numbers.",
            **(extra or {}),
        }
    )


def instruction(setup):
    service, store, actors, *rest = setup
    service._instruction_enabled = lambda: True
    version = service.import_package(actors["admin"], package(), origin="zip")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    return service, store, actors, version, state


def activate(service, store, actors, version, state, scope="intranet_only"):
    return service.publish(
        actors["admin"],
        version.skill_pin,
        expected_revision=store.get_skill(version.skill_pin.skill_id).revision,
        expected_state_revision=state.revision,
        model_use_scope=scope,
    )


def test_text_package_uses_v2_without_office_dependencies_and_explicit_scope(setup):
    service, store, actors, version, state = instruction(setup)
    assert version.schema_version == "managed-skill-version.v2"
    assert version.adapter_kind == "instruction" and version.sdk_version is None
    assert version.resource_hashes == {} and version.inspection == package().inspection
    assert state.compatibility == "ready" and state.trial_run_id is None
    with pytest.raises(ManagedSkillError, match="model_scope_required"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )
    skill = activate(service, store, actors, version, state)
    assert skill.enabled and store.list_runs() == ()
    assert store.get_version(skill.skill_id, 1)[1].model_use_scope == "intranet_only"


def test_instruction_scope_does_not_bypass_employee_grants_or_revocation(setup):
    service, store, actors, version, state = instruction(setup)
    skill = activate(service, store, actors, version, state)
    assert service.available(actors["employee"]) == ()
    grant(service, actors, skill)
    loaded, current, sealed = service.authorize_instruction(actors["employee"], version.skill_pin)
    assert loaded == version and current.model_use_scope == "intranet_only"
    assert sealed.files == package().files
    service.disable(
        actors["admin"], skill.skill_id, expected_revision=store.get_skill(skill.skill_id).revision
    )
    with pytest.raises(ManagedSkillError, match="not_available"):
        service.authorize_instruction(actors["employee"], version.skill_pin)


def test_configured_model_scope_requires_existing_egress_admin_permission(setup):
    service, store, actors, version, state = instruction(setup)
    with pytest.raises(ManagedSkillError, match="capability_denied"):
        activate(service, store, actors, version, state, "configured_models")
    assert store.get_version(version.skill_pin.skill_id, 1)[1].model_use_scope is None
    actors["admin"] = replace(
        actors["admin"],
        capability_keys=(actors["admin"].capability_keys | {"network.egress_grant.manage"}),
    )
    skill = activate(service, store, actors, version, state, "configured_models")
    grant(service, actors, skill)
    _, previous, _ = service.authorize_instruction(actors["employee"], version.skill_pin)
    activate(service, store, actors, version, previous, "intranet_only")
    _, current, _ = service.authorize_instruction(actors["employee"], version.skill_pin)
    assert previous.model_use_scope == "configured_models"
    assert current.model_use_scope == "intranet_only" and current.revision > previous.revision
    with pytest.raises(ManagedSkillError, match="revision_conflict"):
        activate(service, store, actors, version, previous)


def test_flag_off_preserves_old_import_and_blocks_published_instruction_use(setup):
    service, store, actors, *_ = setup
    old = service.import_package(actors["admin"], package(), origin="zip")
    assert old.adapter_kind == "unadapted" and old.schema_version == "managed-skill-version.v1"
    service, store, actors, version, state = instruction(setup)
    skill = activate(service, store, actors, version, state)
    grant(service, actors, skill)
    service._instruction_enabled = lambda: False
    assert service.health_reasons(version) == ("skill_instruction_disabled",)
    with pytest.raises(ManagedSkillError, match="instruction_unavailable"):
        service.authorize_instruction(actors["employee"], version.skill_pin)
    assert store.get_version(old.skill_pin.skill_id, 1)[0] == old


def test_office_publication_still_requires_successful_same_pin_trial(setup):
    service, store, actors, *_ = setup
    service._instruction_enabled = lambda: True
    version = service.register_official(actors["admin"], "meeting_minutes")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    assert state.compatibility == "ready" and version.schema_version == "managed-skill-version.v1"
    with pytest.raises(ManagedSkillError, match="publication_gate_failed"):
        service.publish(
            actors["admin"],
            version.skill_pin,
            expected_revision=1,
            expected_state_revision=state.revision,
        )
    with pytest.raises(ManagedSkillError, match="scope_not_applicable"):
        activate(service, store, actors, version, state)


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"scripts/run.py": b"print('no execution')"}, "skill_executable_resources_need_adapter"),
        ({"plugin.json": b"{}"}, "skill_plugin_bundle_not_executable"),
        ({"references/model.bin": b"bytes"}, "skill_instruction_resources_unsupported"),
        ({"references/invalid.txt": b"\xff"}, "skill_instruction_encoding_invalid"),
        ({"references/large.txt": b"x" * 262144}, "skill_instruction_content_too_large"),
    ],
)
def test_unsupported_resource_packages_do_not_become_executable(setup, extra, reason):
    service, store, actors, *_ = setup
    service._instruction_enabled = lambda: True
    source = package(extra=extra)
    assert package_instruction_reasons(source) == (reason,)
    version = service.import_package(actors["admin"], source, origin="zip")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    assert version.adapter_kind == "unadapted" and state.compatibility != "ready"
    assert (
        state.reason_codes == (reason,) and not store.get_skill(version.skill_pin.skill_id).enabled
    )


def test_declared_tool_dependency_is_not_an_automatic_grant(setup):
    source = inspect_skill_files(
        {
            "SKILL.md": (
                b"---\nname: needs-shell\ndescription: Requires a shell\nallowed-tools: Bash\n---\nDo work."
            )
        }
    )
    assert package_instruction_reasons(source) == ("skill_instruction_dependencies_unsupported",)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("", (True, True)),
        ("user-invocable: false\n", (False, True)),
        ("disable-model-invocation: true\n", (True, False)),
        ("user-invocable: false\ndisable-model-invocation: true\n", (False, False)),
    ],
)
def test_instruction_invocation_policy_preserves_explicit_frontmatter(header, expected):
    source = inspect_skill_files(
        {
            "SKILL.md": (
                "---\nname: tidy-text\ndescription: Format text\n"
                + header
                + "---\nFormat supplied text."
            ).encode()
        }
    )
    assert package_instruction_reasons(source) == ()
    assert instruction_invocation_policy(source) == expected


def test_instruction_invocation_policy_rejects_string_boolean():
    source = inspect_skill_files(
        {
            "SKILL.md": (
                b'---\nname: tidy-text\ndescription: Format text\nuser-invocable: "false"\n---\nFormat text.'
            )
        }
    )
    assert package_instruction_reasons(source) == ("skill_instruction_invocation_invalid",)


def test_instruction_package_bytes_are_rechecked_after_storage_corruption(setup):
    service, store, actors, version, state = instruction(setup)
    skill = activate(service, store, actors, version, state)
    grant(service, actors, skill)
    with store._sessions() as session:
        row = session.get(ManagedSkillPackageFileRow, (skill.skill_id, 1, "references/style.md"))
        row.content = b"changed"
        session.commit()
    assert service.health_reasons(version) == ("skill_instruction_package_unavailable",)
    with pytest.raises(ManagedSkillError, match="instruction_unavailable"):
        service.authorize_instruction(actors["employee"], version.skill_pin)


@pytest.mark.parametrize(
    ("body", "extra", "reason"),
    [
        ("", {}, "skill_instruction_empty"),
        ("[missing](references/missing.md)", {}, "skill_instruction_reference_missing"),
        ("[escape](../../outside.md)", {}, "skill_instruction_reference_invalid"),
        (
            "[cycle](references/a.md)",
            {"references/a.md": b"[cycle](a.md)"},
            "skill_instruction_reference_cycle",
        ),
    ],
)
def test_invalid_reference_closure_blocks_check_and_publication(setup, body, extra, reason):
    service, store, actors, *_ = setup
    service._instruction_enabled = lambda: True
    version = service.import_package(actors["admin"], package(body=body, extra=extra), origin="zip")
    state = service.check(actors["admin"], version.skill_pin, expected_revision=1)
    assert state.compatibility == "unavailable" and state.reason_codes == (reason,)
    with pytest.raises(ManagedSkillError, match="execution_unavailable"):
        activate(service, store, actors, version, state)


def test_instruction_contract_is_distinct_and_http_exposes_publication_policy(setup):
    _, _, _, version, state = instruction(setup)
    assert (
        ManagedSkillVersionRead(version=version, state=state).model_dump(by_alias=True)[
            "publicationPolicy"
        ]
        == "instruction_check"
    )
    request = PublishSkillRequest.model_validate(
        {
            "skillPin": version.skill_pin.model_dump(),
            "expectedRevision": 1,
            "expectedStateRevision": state.revision,
            "modelUseScope": "intranet_only",
        }
    )
    assert request.model_use_scope == "intranet_only"
    with pytest.raises(ValidationError, match="v2 version contract"):
        ManagedSkillVersionV1.model_validate(
            {**version.model_dump(), "schema_version": "managed-skill-version.v1"}
        )
