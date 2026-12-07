from dataclasses import replace
from pathlib import Path

import pytest

from app.application.skills.skill_package_inspection import inspect_skill_package
from app.domain.skill_runtime.ingress import MAX_SKILL_MD_BYTES, SkillIngressError


def _package(tmp_path: Path, header: str = "name: sample\ndescription: A sample skill") -> Path:
    root = tmp_path / "sample"
    root.mkdir()
    (root / "SKILL.md").write_text(f"---\n{header}\n---\n# Instructions\n", encoding="utf-8")
    return root


def test_inspection_is_sealed_and_does_not_execute_scripts(tmp_path):
    root = _package(tmp_path)
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "run.py").write_text("raise RuntimeError('must never execute')", encoding="utf-8")
    package = inspect_skill_package(root, enabled=True)
    assert package.inspection.runtime_status == "needs_adapter"
    assert package.inspection.reason_codes == ("SKILL_SCRIPTS_NOT_EXECUTABLE",)
    original = dict(package.files)["SKILL.md"]
    (root / "SKILL.md").write_text("modified", encoding="utf-8")
    assert dict(package.files)["SKILL.md"] == original
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_HASH_MISMATCH"):
        replace(package, files=(("SKILL.md", b"modified"),))


def test_disabled_inspection_never_reads_files(tmp_path):
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INGRESS_DISABLED"):
        inspect_skill_package(tmp_path / "missing", enabled=False)


@pytest.mark.parametrize(
    "header",
    [
        "name: sample\nname: sample\ndescription: duplicate",
        "name: sample\ndescription: !!python/object/apply:os.system [echo unsafe]",
        "name: sample\ndescription: &value test\nmetadata: {key: *value}",
        "name: sample\ndescription: 42",
        "name: sample",
        "name: Sample\ndescription: bad name",
        "name: other\ndescription: directory mismatch",
        "name: sample\ndescription: test\nmetadata: {key: 1}",
        "name: sample\ndescription: test\ncompatibility: 1",
    ],
)
def test_invalid_frontmatter_is_rejected(tmp_path, header):
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(_package(tmp_path, header), enabled=True)


def test_allowed_tools_do_not_grant_execution(tmp_path):
    root = _package(tmp_path, "name: sample\ndescription: test\nallowed-tools: shell sql")
    inspection = inspect_skill_package(root, enabled=True).inspection
    assert inspection.runtime_status == "needs_review"
    assert "allowed-tools" not in inspection.model_dump_json()
    assert "scope_grant" not in inspection.model_dump_json()


@pytest.mark.parametrize("content", [b"no header", b"---\nname: sample\n---\n\xff"])
def test_bad_bytes_rejected(tmp_path, content):
    root = _package(tmp_path)
    (root / "SKILL.md").write_bytes(content)
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(root, enabled=True)


def test_frontmatter_size_limit(tmp_path):
    root = _package(tmp_path)
    (root / "SKILL.md").write_bytes(b"x" * (MAX_SKILL_MD_BYTES + 1))
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(root, enabled=True)


def test_case_colliding_paths_rejected(tmp_path, monkeypatch):
    root = _package(tmp_path)
    monkeypatch.setattr(
        "app.application.skills.skill_package_inspection.os.walk",
        lambda *a, **k: [(str(root), [], ["SKILL.md", "skill.md"])],
    )
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(root, enabled=True)


def test_link_cannot_escape_package(tmp_path):
    root = _package(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("not package content", encoding="utf-8")
    try:
        (root / "linked.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation unavailable on this platform")
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(root, enabled=True)


def test_configured_adapter_flags_are_default_off_and_require_enforced_controls(
    monkeypatch, tmp_path
):
    import os
    from app.core.config import FeatureFlags

    for key in tuple(os.environ):
        if key.startswith("FF_V2_"):
            monkeypatch.delenv(key)
    defaults = FeatureFlags(_env_file=None)
    assert not defaults.skill_package_ingress_v1 and not defaults.aihot_read_v1
    path = tmp_path / "isolated.env"
    path.write_text(
        "FF_V2_SKILL_PACKAGE_INGRESS_V1=false\nFF_V2_AIHOT_READ_V1=false\n", encoding="utf-8"
    )
    local = FeatureFlags(_env_file=path)
    assert not local.skill_package_ingress_v1 and not local.aihot_read_v1
    controls = dict(
        skill_package_ingress_v1=True,
        authorized_scope_grant=True,
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="enforce",
        network_modes_v1=True,
        model_access_v1=True,
        web_search_v1=True,
    )
    assert FeatureFlags(_env_file=None, aihot_read_v1=True, **controls).aihot_read_v1
    for key in controls:
        values = {**controls, key: "legacy" if key.endswith("runtime_mode") else False}
        with pytest.raises(ValueError, match="FF_V2_AIHOT_READ_V1 requires"):
            FeatureFlags(_env_file=None, aihot_read_v1=True, **values)


def test_public_configuration_mirrors_safe_flags_with_chinese_comments():
    import yaml
    from app.core.config import FeatureFlags

    root = Path(__file__).parents[4]
    example_lines = (root / ".env.example").read_text(encoding="utf-8").splitlines()
    yaml_lines = (
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8").splitlines()
    )
    mirror = yaml.safe_load("\n".join(yaml_lines))["feature_flags"]
    for key in ("skill_package_ingress_v1", "aihot_read_v1", "office_table_processing_v1"):
        assert FeatureFlags.model_fields[key].default is False
        env_name = "FF_V2_" + key.upper() + "=false"
        index = example_lines.index(env_name)
        assert example_lines[index - 1].startswith("# ") and any(
            ord(c) > 127 for c in example_lines[index - 1]
        )
        index = yaml_lines.index("  " + key + ": false")
        assert any(ord(c) > 127 for c in yaml_lines[index - 1])
        assert mirror[key] is False


def test_reviewed_wrapper_is_compatible_but_not_implicitly_approved():
    root = Path(__file__).parents[2] / "config/skills/aihot-read"
    package = inspect_skill_package(root, enabled=True)
    assert (
        package.inspection.name == "aihot-read"
        and package.inspection.runtime_status == "needs_review"
    )
    assert (
        package.inspection.metadata["upstream-commit"] == "6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48"
    )


def test_windows_reparse_point_is_rejected_without_link_privileges(tmp_path, monkeypatch):
    from types import SimpleNamespace

    root = _package(tmp_path)
    original = Path.lstat

    def reparse(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        return (
            SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
            if path == root
            else info
        )

    monkeypatch.setattr(Path, "lstat", reparse)
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_INVALID"):
        inspect_skill_package(root, enabled=True)


def test_directory_and_file_count_is_bounded(tmp_path, monkeypatch):
    root = _package(tmp_path)
    monkeypatch.setattr("app.application.skills.skill_package_inspection.MAX_PACKAGE_FILES", 1)
    for index in range(5):
        (root / f"directory-{index}").mkdir()
    with pytest.raises(SkillIngressError, match="SKILL_PACKAGE_LIMIT_EXCEEDED"):
        inspect_skill_package(root, enabled=True)
