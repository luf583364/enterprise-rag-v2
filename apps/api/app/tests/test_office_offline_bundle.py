"""Offline bundle checks use synthetic Docker archives; no daemon/network."""

import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

import pytest

from scripts import skills_v1_offline_bundle as bundle


def labels():
    return {
        "enterprise-rag.office.sdk": bundle.SDK_VERSION,
        "enterprise-rag.office.profile": bundle.PROFILE_ID,
    }


def oci_entries(image_labels=None, fault=None, *, root_manifest=False, empty_attestation=False):
    entries = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}

    def add(value, media):
        raw = (
            json.dumps(value, separators=(",", ":")).encode() if isinstance(value, dict) else value
        )
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        entries["blobs/sha256/" + digest.split(":")[1]] = raw
        return {"digest": digest, "size": len(raw), "mediaType": media}

    layer = add(b"synthetic layer", "application/vnd.oci.image.layer.v1.tar")
    config_value = {
        "architecture": "amd64",
        "os": "linux",
        "config": {"Labels": image_labels or labels()},
        "rootfs": {"type": "layers", "diff_ids": [layer["digest"]]},
    }
    config = add(config_value, bundle.OCI_CONFIG)
    if fault == "blob_size":
        layer["size"] += 1
    image = add(
        {"schemaVersion": 2, "mediaType": bundle.OCI_MANIFEST, "config": config, "layers": [layer]},
        bundle.OCI_MANIFEST,
    )
    platform_ref = {**image, "platform": {"os": "linux", "architecture": "amd64"}}
    proof_layer = add(b'{"synthetic":"attestation"}', "application/vnd.in-toto+json")
    proof_config = add(
        ({} if fault != "empty_config" else {"unexpected": True})
        if empty_attestation
        else {
            "os": "unknown",
            "architecture": "unknown",
            "config": {},
            "rootfs": {"type": "layers", "diff_ids": [proof_layer["digest"]]},
        },
        bundle.OCI_EMPTY if empty_attestation else bundle.OCI_CONFIG,
    )
    proof_extra = {}
    if empty_attestation:
        proof_config["data"] = base64.b64encode(
            entries["blobs/sha256/" + proof_config["digest"].split(":")[1]]
        ).decode()
        if fault == "inline_mismatch":
            proof_config["data"] = base64.b64encode(b"[]").decode()
        elif fault == "inline_invalid":
            proof_config["data"] = "not base64!"
        elif fault == "descriptor_url":
            proof_config["urls"] = ["https://example.invalid/not-fetched"]
        subject = dict(image)
        if fault == "subject_size":
            subject["size"] += 1
        elif fault == "subject_digest":
            subject["digest"] = "sha256:" + "d" * 64
        proof_extra = {
            "artifactType": bundle.DOCKER_ATTESTATION if fault != "artifact_type" else "unknown",
            "subject": subject,
        }
    proof = add(
        {
            "schemaVersion": 2,
            "mediaType": bundle.OCI_MANIFEST,
            "config": proof_config,
            "layers": [proof_layer],
            **proof_extra,
        },
        bundle.OCI_MANIFEST,
    )
    proof_ref = {
        **proof,
        "platform": {"os": "unknown", "architecture": "unknown"},
        "annotations": {
            "vnd.docker.reference.type": "attestation-manifest",
            "vnd.docker.reference.digest": image["digest"]
            if fault != "attestation"
            else "sha256:" + "c" * 64,
        },
    }
    absent = {
        "mediaType": bundle.OCI_MANIFEST,
        "digest": "sha256:" + "a" * 64,
        "size": 123,
        "platform": {"os": "linux", "architecture": "arm64"},
    }
    if fault == "missing_selected_platform":
        absent["platform"]["architecture"] = "amd64"
    children = [platform_ref, proof_ref, absent]
    if fault == "two_platforms":
        alternate = add({**config_value, "architecture": "arm64"}, bundle.OCI_CONFIG)
        alternate_image = add(
            {
                "schemaVersion": 2,
                "mediaType": bundle.OCI_MANIFEST,
                "config": alternate,
                "layers": [layer],
            },
            bundle.OCI_MANIFEST,
        )
        children = [
            *children[:2],
            {**alternate_image, "platform": {"os": "linux", "architecture": "arm64"}},
        ]
    if root_manifest:
        root = image
        for item in (proof_layer, proof_config, proof):
            del entries["blobs/sha256/" + item["digest"].split(":")[1]]
    else:
        root = add(
            {"schemaVersion": 2, "mediaType": bundle.OCI_INDEX, "manifests": children},
            bundle.OCI_INDEX,
        )
    entries["index.json"] = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": bundle.OCI_INDEX,
            "manifests": [
                {
                    **root,
                    "annotations": {
                        "containerd.io/distribution.source.docker.io": "library/python"
                    },
                }
            ],
        }
    ).encode()
    config_name = "blobs/sha256/" + config["digest"].split(":")[1]
    layer_name = "blobs/sha256/" + layer["digest"].split(":")[1]
    entries["manifest.json"] = json.dumps(
        [{"Config": config_name, "RepoTags": None, "Layers": [layer_name]}]
    ).encode()
    if fault == "blob_hash":
        entries[layer_name] = b"altered-but-same"[: len(entries[layer_name])].ljust(
            len(entries[layer_name]), b"x"
        )
    elif fault == "config_hash":
        entries[config_name] = entries[config_name].replace(b'"amd64"', b'"arm64"')
    elif fault == "missing_config":
        del entries[config_name]
    elif fault == "extra_blob":
        add(b"unrelated-secret-file", "application/octet-stream")
    elif fault == "extra_file":
        entries["install.ps1"] = b"must never run"
    elif fault == "extra_directory":
        entries["unused/"] = None
    elif fault == "tag":
        wrapper = json.loads(entries["index.json"])
        wrapper["manifests"][0]["annotations"]["org.opencontainers.image.ref.name"] = "current"
        entries["index.json"] = json.dumps(wrapper).encode()
    elif fault == "cross_root":
        wrapper = json.loads(entries["index.json"])
        wrapper["manifests"][0]["digest"] = image["digest"]
        entries["index.json"] = json.dumps(wrapper).encode()
    elif fault == "inline_without_blob":
        del entries["blobs/sha256/" + proof_config["digest"].split(":")[1]]
    return root["digest"], entries


def pack_entries(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as target:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                target.addfile(info)
            else:
                info.size = len(data)
                target.addfile(info, io.BytesIO(data))
    return output.getvalue()


def archive_bytes(*, tags=None, oci=False, bad_sdk=False, additional=None, multiple=False):
    image_labels = labels()
    if bad_sdk:
        image_labels["enterprise-rag.office.sdk"] = "unapproved"
    layer = b"synthetic layer, never extracted or executed"
    config = json.dumps(
        {
            "config": {"Labels": image_labels},
            "rootfs": {
                "type": "layers",
                "diff_ids": ["sha256:" + hashlib.sha256(layer).hexdigest()],
            },
        }
    ).encode()
    config_hash = hashlib.sha256(config).hexdigest()
    image_id = "sha256:" + config_hash
    entries = {
        config_hash + ".json": config,
        "layer/layer.tar": layer,
    }
    record = {"Config": config_hash + ".json", "RepoTags": tags, "Layers": ["layer/layer.tar"]}
    entries["manifest.json"] = json.dumps([record, record] if multiple else [record]).encode()
    if oci:
        image_id, entries = oci_entries(image_labels)
    entries.update(additional or {})
    return image_id, pack_entries(entries)


def runtime(image_id):
    return {
        "image_id": image_id,
        "sdk_version": bundle.SDK_VERSION,
        "runtime_version": bundle.SDK_VERSION,
        "profile_id": bundle.PROFILE_ID,
        "resource_hashes": {
            "dsh-image-sha256": image_id.split(":", 1)[1],
            "agent-worker.py": "a" * 64,
            "office-docx/SKILL.md": "b" * 64,
        },
        "skill_files": [{"path": "must-not-copy.txt", "data": "private source contents"}],
        "provider_secret": "must-not-copy-secret",
    }


def write_bundle(directory, image_id, image_bytes):
    directory.mkdir()
    manifest = {
        "schema_version": bundle.SCHEMA,
        **{
            key: value
            for key, value in runtime(image_id).items()
            if key not in {"skill_files", "provider_secret"}
        },
        "image_tar_sha256": hashlib.sha256(image_bytes).hexdigest(),
        "image_tar_bytes": len(image_bytes),
    }
    (directory / "image.tar").write_bytes(image_bytes)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class FakeDocker:
    def __init__(self, image_id, image_bytes):
        self.image_id, self.image_bytes = image_id, image_bytes
        self.calls = []
        self.loaded_bytes = None
        self.inspect_labels = labels()
        self.inspect_id = image_id

    def __call__(self, arguments, *, stdin=None, timeout=30):
        self.calls.append(arguments)
        if arguments[:2] == ["image", "inspect"]:
            assert arguments[2] == self.image_id
            return json.dumps([{"Id": self.inspect_id, "Config": {"Labels": self.inspect_labels}}])
        if arguments[:2] == ["image", "save"]:
            assert arguments == ["image", "save", "--output", arguments[3], self.image_id]
            Path(arguments[3]).write_bytes(self.image_bytes)
            return ""
        if arguments == ["image", "load"]:
            assert stdin is not None
            self.loaded_bytes = stdin.read()
            return "Loaded image ID: " + self.image_id
        pytest.fail("Unexpected Docker operation, including activation/network/exec")


@pytest.mark.parametrize("oci", [False, True])
def test_exact_image_roundtrip_preserves_identity_without_copying_source_or_activation(
    tmp_path, monkeypatch, oci
):
    image_id, image = archive_bytes(oci=oci)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    checked = tmp_path / "runtime.json"
    checked.write_text(json.dumps(runtime(image_id)), encoding="utf-8")
    target = tmp_path / "bundle"
    manifest = bundle.export_bundle(image_id, checked, target)
    assert {item.name for item in target.iterdir()} == {"manifest.json", "image.tar"}
    assert "must-not-copy" not in (target / "manifest.json").read_text(encoding="utf-8")
    assert bundle.import_bundle(target, image_id) == manifest
    assert docker.loaded_bytes == image
    assert [args[:2] for args in docker.calls] == [
        ["image", "inspect"],
        ["image", "save"],
        ["image", "load"],
        ["image", "inspect"],
    ]


@pytest.mark.parametrize(
    "image_id",
    [
        "office:latest",
        "sha256:" + "a" * 12,
        "sha256:" + "A" * 64,
        "--help",
        "sha256:" + "a" * 64 + "; command",
    ],
)
def test_export_accepts_only_exact_image_id_before_files_or_docker(tmp_path, monkeypatch, image_id):
    docker = FakeDocker("unused", b"")
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="image_id_invalid"):
        bundle.export_bundle(image_id, tmp_path / "missing", tmp_path / "new")
    assert docker.calls == [] and not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "future"},
        {"sdk_version": "future"},
        {"runtime_version": "future"},
        {"profile_id": "unapproved"},
        {"image_id": "sha256:" + "c" * 64},
        {"image_tar_sha256": "a" * 64},
        {"image_tar_bytes": 1},
        {"image_tar_bytes": True},
        {"resource_hashes": {"dsh-image-sha256": "c" * 64}},
        {"script": "run.ps1"},
        {"resource_hashes": {"../secret": "c" * 64}},
    ],
)
def test_manifest_failure_precedes_docker_load(tmp_path, monkeypatch, change):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    manifest = write_bundle(target, image_id, image)
    (target / "manifest.json").write_text(json.dumps(manifest | change), encoding="utf-8")
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


@pytest.mark.parametrize("extra", [".env", "install.ps1", "README.txt", "business.json", "nested"])
def test_extra_files_or_directories_are_rejected_without_read_or_execution(
    tmp_path, monkeypatch, extra
):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    if extra == "nested":
        (target / extra).mkdir()
    else:
        (target / extra).write_text("private content, never read", encoding="utf-8")
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="bundle_entries_invalid"):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


@pytest.mark.parametrize(
    "bad_archive",
    ["tag", "repositories", "multiple", "traversal", "different_config", "oci_tag", "bad_sdk"],
)
def test_archive_metadata_cannot_activate_tags_or_change_verified_identity(
    tmp_path, monkeypatch, bad_archive
):
    kwargs = {}
    if bad_archive == "tag":
        kwargs["tags"] = ["enterprise-office:current"]
    elif bad_archive == "repositories":
        kwargs["additional"] = {"repositories": b'{"office":{"current":"layer"}}'}
    elif bad_archive == "multiple":
        kwargs["multiple"] = True
    elif bad_archive == "traversal":
        kwargs["additional"] = {"../run.ps1": b"not executed"}
    elif bad_archive == "bad_sdk":
        kwargs["bad_sdk"] = True
    elif bad_archive == "oci_tag":
        kwargs["oci"] = True
        kwargs["additional"] = {
            "index.json": json.dumps(
                {
                    "schemaVersion": 2,
                    "manifests": [
                        {
                            "digest": "sha256:" + "a" * 64,
                            "annotations": {"org.opencontainers.image.ref.name": "current"},
                        }
                    ],
                }
            ).encode()
        }
    image_id, image = archive_bytes(**kwargs)
    if bad_archive == "different_config":
        image_id = "sha256:" + "d" * 64
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []
    assert not (tmp_path / "run.ps1").exists()


@pytest.mark.parametrize("change", ["id", "sdk", "profile"])
def test_load_must_be_followed_by_exact_daemon_identity_and_label_check(
    tmp_path, monkeypatch, change
):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    if change == "id":
        docker.inspect_id = "sha256:" + "f" * 64
    else:
        docker.inspect_labels["enterprise-rag.office." + change] = "wrong"
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError):
        bundle.import_bundle(target, image_id)
    assert docker.calls == [["image", "load"], ["image", "inspect", image_id]]


def test_existing_export_directory_is_never_overwritten(tmp_path, monkeypatch):
    image_id, image = archive_bytes()
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    checked = tmp_path / "runtime.json"
    checked.write_text(json.dumps(runtime(image_id)), encoding="utf-8")
    target = tmp_path / "existing"
    target.mkdir()
    (target / "business.txt").write_text("preserve", encoding="utf-8")
    with pytest.raises(bundle.BundleError, match="bundle_already_exists"):
        bundle.export_bundle(image_id, checked, target)
    assert (target / "business.txt").read_text(encoding="utf-8") == "preserve"
    assert docker.calls == [["image", "inspect", image_id]]


def test_bundle_hardlink_is_rejected(tmp_path, monkeypatch):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    linked = tmp_path / "linked-image"
    linked.hardlink_to(target / "image.tar")
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="bundle_link_rejected"):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


def test_docker_failure_never_prints_provider_or_document_details(monkeypatch, capsys):
    def fail(*args, **kwargs):
        assert kwargs["shell"] is False
        raise subprocess.CalledProcessError(1, args[0], stderr=b"secret diagnostics")

    monkeypatch.setattr(bundle.subprocess, "run", fail)
    with pytest.raises(bundle.BundleError) as error:
        bundle._docker(["image", "inspect", "sha256:" + "a" * 64])
    assert str(error.value) == "docker_operation_failed"
    assert capsys.readouterr().out == ""


def test_cli_import_reports_loaded_but_never_activated(tmp_path, monkeypatch, capsys):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    assert bundle.main(["import", "--expected-image-id", image_id, "--bundle", str(target)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {"operation": "import", "image_id": image_id, "activated": False}
    assert docker.calls == [["image", "load"], ["image", "inspect", image_id]]


def test_failed_export_never_leaves_a_valid_manifest(tmp_path, monkeypatch):
    image_id, image = archive_bytes(tags=["office:current"])
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    checked = tmp_path / "runtime.json"
    checked.write_text(json.dumps(runtime(image_id)), encoding="utf-8")
    target = tmp_path / "bundle"
    with pytest.raises(bundle.BundleError, match="image_tags_rejected"):
        bundle.export_bundle(image_id, checked, target)
    assert not (target / "manifest.json").exists()


def test_administrator_expected_identity_cannot_be_replaced_by_bundle_manifest(
    tmp_path, monkeypatch
):
    image_id, image = archive_bytes()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="runtime_image_mismatch"):
        bundle.import_bundle(target, "sha256:" + "e" * 64)
    assert docker.calls == []


def test_outer_archive_symbolic_link_is_never_followed(tmp_path, monkeypatch):
    image_id, original = archive_bytes()
    output = io.BytesIO(original)
    with tarfile.open(fileobj=output, mode="a") as archive:
        link = tarfile.TarInfo("external")
        link.type, link.linkname = tarfile.SYMTYPE, "../../private"
        archive.addfile(link)
    image = output.getvalue()
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="image_archive_boundary_invalid"):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


@pytest.mark.parametrize("root_manifest", [False, True])
def test_containerd_exact_root_digest_and_available_platform_closure(root_manifest):
    image_id, entries = oci_entries(root_manifest=root_manifest)
    archive = pack_entries(entries)
    result = bundle._archive(io.BytesIO(archive), image_id)
    assert result["os"] == "linux" and result["architecture"] == "amd64"
    config_name = json.loads(entries["manifest.json"])[0]["Config"]
    assert image_id != "sha256:" + hashlib.sha256(entries[config_name]).hexdigest()


@pytest.mark.parametrize(
    "fault",
    [
        "blob_hash",
        "config_hash",
        "blob_size",
        "missing_config",
        "extra_blob",
        "extra_file",
        "extra_directory",
        "tag",
        "cross_root",
        "attestation",
        "two_platforms",
        "missing_selected_platform",
    ],
)
def test_containerd_closure_rejects_tampering_and_unrelated_members_before_load(
    tmp_path, monkeypatch, fault
):
    image_id, entries = oci_entries(fault=fault)
    image = pack_entries(entries)
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


def test_containerd_production_import_still_requires_dsh_labels(tmp_path, monkeypatch):
    image_id, entries = oci_entries({"unrelated.vendor": "official cached image"})
    image = pack_entries(entries)
    # Archive identity is a separate, reusable check; the production CLI must
    # still reject non-DSH images even when every digest is correct.
    assert bundle._archive(io.BytesIO(image), image_id)["architecture"] == "amd64"
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError, match="image_sdk_mismatch"):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []


def test_classic_config_identity_also_authenticates_actual_layer_content():
    image_id, image = archive_bytes(additional={"layer/layer.tar": b"changed layer"})
    with pytest.raises(bundle.BundleError, match="image_blob_hash_mismatch"):
        bundle._archive(io.BytesIO(image), image_id)


def test_buildkit_oci_11_attestation_roundtrip_preserves_exact_subject(tmp_path, monkeypatch):
    image_id, entries = oci_entries(empty_attestation=True)
    image = pack_entries(entries)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    checked = tmp_path / "runtime.json"
    checked.write_text(json.dumps(runtime(image_id)), encoding="utf-8")
    target = tmp_path / "bundle"
    manifest = bundle.export_bundle(image_id, checked, target)
    assert bundle.import_bundle(target, image_id) == manifest
    assert docker.loaded_bytes == image
    assert [args[:2] for args in docker.calls] == [
        ["image", "inspect"],
        ["image", "save"],
        ["image", "load"],
        ["image", "inspect"],
    ]


@pytest.mark.parametrize(
    "fault",
    [
        "empty_config",
        "inline_mismatch",
        "inline_invalid",
        "inline_without_blob",
        "descriptor_url",
        "subject_size",
        "subject_digest",
        "artifact_type",
        "attestation",
    ],
)
def test_buildkit_attestation_data_and_subject_fail_closed_before_load(
    tmp_path, monkeypatch, fault
):
    image_id, entries = oci_entries(empty_attestation=True, fault=fault)
    image = pack_entries(entries)
    target = tmp_path / "bundle"
    write_bundle(target, image_id, image)
    docker = FakeDocker(image_id, image)
    monkeypatch.setattr(bundle, "_docker", docker)
    with pytest.raises(bundle.BundleError):
        bundle.import_bundle(target, image_id)
    assert docker.calls == []
