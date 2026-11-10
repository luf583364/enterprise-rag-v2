import asyncio
import base64
import io
import json
import stat
import zipfile
from hashlib import sha1

import pytest

from app.application.skills.managed_skill_import import (
    import_github_skill,
    inspect_zip_skill,
    package_adapter_reasons,
)
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.governed_http import ProviderRequestFailed

MANIFEST = b"---\nname: sample\ndescription: sample\nlicense: MIT\n---\nKeep the original input.\n"


def archive(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name, value in files:
            if isinstance(name, str) and "\\" in name:
                entry = zipfile.ZipInfo()
                entry.filename = name
                name = entry
            target.writestr(name, value)
    return output.getvalue()


def test_zip_keeps_relative_assets_and_license_without_executing():
    result = inspect_zip_skill(
        archive(
            [
                ("sample/SKILL.md", MANIFEST),
                ("sample/references/layout.txt", b"layout"),
                ("sample/scripts/run.py", b"raise RuntimeError('not executed')"),
            ]
        )
    )
    assert result.inspection.license == "MIT"
    assert dict(result.files)["references/layout.txt"] == b"layout"
    assert package_adapter_reasons(result) == ("skill_executable_resources_need_adapter",)


@pytest.mark.parametrize(
    "path",
    [
        "../escape",
        "/escape",
        "C:/escape",
        "a\\escape",
        "a/../escape",
        "NUL.txt",
        "file.txt:stream",
        "a//x",
        "trailing.",
    ],
)
def test_zip_rejects_windows_and_posix_path_escapes(path):
    with pytest.raises(ManagedSkillError, match="path_invalid"):
        inspect_zip_skill(archive([("SKILL.md", MANIFEST), (path, b"bad")]))


def test_zip_rejects_symlinks_and_case_collisions():
    entry = zipfile.ZipInfo("linked")
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ManagedSkillError, match="link_forbidden"):
        inspect_zip_skill(archive([("SKILL.md", MANIFEST), (entry, b"../outside")]))
    with pytest.raises(ManagedSkillError, match="duplicate_path"):
        inspect_zip_skill(archive([("SKILL.md", MANIFEST), ("skill.md", MANIFEST)]))


def test_compressed_zip_expansion_and_duplicate_yaml_fail_closed():
    with pytest.raises(ManagedSkillError, match="limit_exceeded"):
        inspect_zip_skill(
            archive([("SKILL.md", MANIFEST), ("large.txt", b"x" * (10 * 1024 * 1024))])
        )
    with pytest.raises(ManagedSkillError, match="invalid"):
        inspect_zip_skill(
            archive([("SKILL.md", b"---\nname: sample\nname: other\ndescription: invalid\n---")])
        )


def test_corrupt_yaml_is_a_safe_import_failure():
    with pytest.raises(ManagedSkillError, match="invalid"):
        inspect_zip_skill(archive([("SKILL.md", b"---\nname: sample\ndescription: [broken\n---")]))


def test_plugin_bundle_is_not_an_executable_skill():
    result = inspect_zip_skill(
        archive([("SKILL.md", MANIFEST), ("plugin.json", b'{"modules":[]}')])
    )
    assert package_adapter_reasons(result) == ("skill_plugin_bundle_not_executable",)


def test_github_pins_commit_and_checks_git_blob_digest():
    commit, subtree = "a" * 40, "b" * 40
    digest = sha1(b"blob " + str(len(MANIFEST)).encode() + b"\0" + MANIFEST).hexdigest()
    calls = []

    class Client:
        def request_bytes(self, policy, url, **kwargs):
            calls.append(url)
            assert policy.check_url(url) == ("api.github.com", 443)
            assert "authorization" not in kwargs["headers"]
            kwargs["authorize"]()
            if "/commits/" in url:
                value = {"sha": commit}
            elif url.endswith(commit):
                value = {"tree": [{"path": "skills", "type": "tree", "sha": subtree}]}
            elif "/git/trees/" in url:
                value = {
                    "tree": [
                        {
                            "path": "SKILL.md",
                            "type": "blob",
                            "mode": "100644",
                            "size": len(MANIFEST),
                            "sha": digest,
                        }
                    ]
                }
            else:
                value = {"encoding": "base64", "content": base64.b64encode(MANIFEST).decode()}
            return json.dumps(value).encode()

    result = asyncio.run(
        import_github_skill("owner/repo", "main", "skills", client=Client(), authorize=lambda: None)
    )
    assert result.inspection.source_commit == commit
    assert result.inspection.source_repository == "https://github.com/owner/repo"
    assert len(calls) == 4


def test_github_never_follows_redirect_to_arbitrary_host():
    calls = []

    class Client:
        def request_bytes(self, policy, url, **kwargs):
            calls.append(url)
            raise ProviderRequestFailed(http_status=302)

    with pytest.raises(ManagedSkillError, match="fetch_failed"):
        asyncio.run(
            import_github_skill(
                "owner/repo", "main", "skills", client=Client(), authorize=lambda: None
            )
        )
    assert len(calls) == 1


@pytest.mark.parametrize(
    "repo", ["https://github.com/owner/repo", "owner/../private", "../repo", "owner/repo@host"]
)
def test_github_accepts_only_public_repository_identifier(repo):
    with pytest.raises(ManagedSkillError, match="repository_invalid"):
        asyncio.run(import_github_skill(repo, "main", "skills", authorize=lambda: None))
