"""Administrator-only offline DSH image transfer; no activation or task execution.

export --image-id sha256:... --runtime-manifest checked-runtime.json --bundle new-directory
import --expected-image-id sha256:... --bundle transferred-directory

Use an already checked DshOfficeRuntime.manifest() JSON from the isolated build
environment. Only version/resource identities are copied, never skill contents,
repository files, environment values or provider credentials. An exact image ID
must come from the independent approved build record: hashes are integrity checks,
not a substitute for reviewing the image/build context. No API imports or .env.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import re
import stat
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

SCHEMA = "enterprise-office-offline-bundle.v1"
SDK_VERSION = "0.2.1rc2"
PROFILE_ID = "enterprise-office-sdk.v1"
MANIFEST_NAME = "manifest.json"
IMAGE_NAME = "image.tar"
MAX_MANIFEST_BYTES = 262_144
MAX_RUNTIME_MANIFEST_BYTES = 2 * 1024**2
MAX_IMAGE_BYTES = 32 * 1024**3
HASH = re.compile(r"[0-9a-f]{64}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
OCI_EMPTY = "application/vnd.oci.empty.v1+json"
DOCKER_ATTESTATION = "application/vnd.docker.attestation.manifest.v1+json"
OCI_LAYERS = {
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.v1.tar+gzip",
    "application/vnd.oci.image.layer.v1.tar+zstd",
}


class BundleError(ValueError):
    """Stable safe error code, without Docker output or supplied document data."""


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise BundleError(code)


def _image_id(value: object) -> str:
    _require(
        isinstance(value, str) and IMAGE_ID.fullmatch(value) is not None,
        "image_id_invalid",
    )
    return value


def _safe_path(path: Path, *, directory: bool = False) -> Path:
    path = path.absolute()
    for item in (path, *path.parents):
        info = item.lstat()
        _require(
            not stat.S_ISLNK(info.st_mode)
            and not (
                getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ),
            "bundle_link_rejected",
        )
    info = path.stat()
    _require(
        stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode),
        "bundle_path_invalid",
    )
    if not directory:
        _require(info.st_nlink == 1, "bundle_link_rejected")
    return path


def _object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, "manifest_duplicate_key")
        result[key] = value
    return result


def _json(data: bytes, *, max_bytes: int = MAX_MANIFEST_BYTES) -> dict | list:
    _require(len(data) <= max_bytes, "manifest_too_large")
    try:
        return json.loads(data, object_pairs_hook=_object)
    except (ValueError, UnicodeError, RecursionError):
        raise BundleError("manifest_invalid") from None


def _read_json(path: Path, *, max_bytes: int = MAX_MANIFEST_BYTES) -> dict:
    path = _safe_path(path)
    with path.open("rb") as source:
        result = _json(source.read(max_bytes + 1), max_bytes=max_bytes)
    _require(isinstance(result, dict), "manifest_invalid")
    return result


def _resources(value: object, image_id: str) -> dict:
    _require(
        isinstance(value, dict) and 1 <= len(value) <= 512, "resource_manifest_invalid"
    )
    for name, digest in value.items():
        _require(
            isinstance(name, str)
            and len(name) <= 256
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", name) is not None
            and all(part not in {"", ".", ".."} for part in name.split("/"))
            and isinstance(digest, str)
            and HASH.fullmatch(digest) is not None,
            "resource_manifest_invalid",
        )
    _require(
        value.get("dsh-image-sha256") == image_id.split(":", 1)[1],
        "resource_image_mismatch",
    )
    return dict(value)


def _runtime_identity(value: dict, image_id: str) -> dict:
    _require(value.get("image_id") == image_id, "runtime_image_mismatch")
    _require(value.get("sdk_version") == SDK_VERSION, "sdk_version_unsupported")
    _require(value.get("runtime_version") == SDK_VERSION, "runtime_version_unsupported")
    _require(value.get("profile_id") == PROFILE_ID, "profile_unsupported")
    return {
        "image_id": image_id,
        "sdk_version": SDK_VERSION,
        "runtime_version": SDK_VERSION,
        "profile_id": PROFILE_ID,
        "resource_hashes": _resources(value.get("resource_hashes"), image_id),
    }


def _docker(arguments: list[str], *, stdin=None, timeout: int = 30) -> str:
    try:
        result = subprocess.run(
            ["docker", *arguments],
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=timeout,
            shell=False,
        )
        _require(len(result.stdout) <= 2 * 1024**2, "docker_response_too_large")
        return result.stdout.decode("utf-8", errors="strict")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise BundleError("docker_operation_failed") from None


def _inspect(image_id: str) -> None:
    records = _json(_docker(["image", "inspect", image_id]).encode("utf-8"))
    _require(isinstance(records, list) and len(records) == 1, "image_inspect_invalid")
    record = records[0]
    _require(
        isinstance(record, dict) and record.get("Id") == image_id,
        "image_identity_mismatch",
    )
    _labels(record.get("Config"))


def _labels(config: object) -> None:
    _require(isinstance(config, dict), "image_inspect_invalid")
    labels = config.get("Labels")
    _require(isinstance(labels, dict), "image_inspect_invalid")
    _require(
        labels.get("enterprise-rag.office.sdk") == SDK_VERSION, "image_sdk_mismatch"
    )
    _require(
        labels.get("enterprise-rag.office.profile") == PROFILE_ID,
        "image_profile_mismatch",
    )


def _digest(source) -> tuple[str, int]:
    source.seek(0)
    digest, size = hashlib.sha256(), 0
    while data := source.read(1024**2):
        size += len(data)
        _require(size <= MAX_IMAGE_BYTES, "image_too_large")
        digest.update(data)
    _require(size > 0, "image_empty")
    return digest.hexdigest(), size


def _annotations(value: object) -> None:
    """Allow inert OCI provenance, never names Docker/containerd may activate."""
    allowed = {
        "com.docker.official-images.bashbrew.arch",
        "vnd.docker.reference.digest",
        "vnd.docker.reference.type",
        "in-toto.io/predicate-type",
        *(
            "org.opencontainers.image." + name
            for name in (
                "created",
                "authors",
                "url",
                "documentation",
                "source",
                "version",
                "revision",
                "vendor",
                "licenses",
                "title",
                "description",
                "base.name",
                "base.digest",
            )
        ),
    }
    _require(isinstance(value, dict), "image_metadata_invalid")
    for key, text in value.items():
        _require(
            isinstance(key, str)
            and isinstance(text, str)
            and len(text) <= 4096
            and (
                key in allowed
                or re.fullmatch(
                    r"containerd\.io/distribution\.source\.[A-Za-z0-9.-]+", key
                )
                is not None
            ),
            "image_tags_rejected",
        )


def _oci_image(
    archive, members, data, image_id: str, config: str, layers: list[str]
) -> set[str]:
    """Validate the exact root and every materialized descendant, without extraction.

    Docker's containerd store exports a pinned multi-platform index with only
    cached platform branches. Missing *other* platforms are not downloaded.
    Exactly one runnable platform and its optional attestation may be present.
    """
    _require(
        _json(data("oci-layout")) == {"imageLayoutVersion": "1.0.0"},
        "image_metadata_invalid",
    )
    wrapper = _json(data("index.json"))
    _require(
        isinstance(wrapper, dict) and wrapper.get("schemaVersion") == 2,
        "image_metadata_invalid",
    )
    _annotations(wrapper.get("annotations", {}))
    roots = wrapper.get("manifests")
    _require(isinstance(roots, list) and len(roots) == 1, "image_count_invalid")
    _require(
        isinstance(roots[0], dict) and roots[0].get("digest") == image_id,
        "archive_image_mismatch",
    )
    expected = {"index.json", "oci-layout"}
    checked = {}
    runnable, attestations, missing = [], [], []

    def descriptor(ref, allowed):
        _require(
            isinstance(ref, dict)
            and set(ref)
            <= {
                "mediaType",
                "digest",
                "size",
                "platform",
                "annotations",
                "data",
            },
            "image_metadata_invalid",
        )
        digest = _image_id(ref.get("digest"))
        _require(ref.get("mediaType") in allowed, "image_metadata_invalid")
        _require(
            type(ref.get("size")) is int and 0 < ref["size"] <= MAX_IMAGE_BYTES,
            "image_metadata_invalid",
        )
        _annotations(ref.get("annotations", {}))
        if "data" in ref:
            _require(
                isinstance(ref["data"], str)
                and len(ref["data"]) <= MAX_MANIFEST_BYTES * 2,
                "image_metadata_invalid",
            )
            try:
                inline = base64.b64decode(ref["data"], validate=True)
            except (binascii.Error, ValueError):
                raise BundleError("image_metadata_invalid") from None
            _require(
                len(inline) == ref["size"]
                and "sha256:" + hashlib.sha256(inline).hexdigest() == digest,
                "image_blob_hash_mismatch",
            )
        return "blobs/sha256/" + digest.split(":", 1)[1]

    def blob(ref, allowed):
        name = descriptor(ref, allowed)
        member = members.get(name)
        _require(
            member is not None and member.isfile() and member.size == ref["size"],
            "image_blob_size_mismatch",
        )
        identity = (ref["digest"], ref["size"], ref["mediaType"])
        if name in checked:
            _require(checked[name] == identity, "image_metadata_invalid")
        else:
            with archive.extractfile(member) as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            _require("sha256:" + digest == ref["digest"], "image_blob_hash_mismatch")
            checked[name] = identity
        expected.add(name)
        return name

    def visit(ref, depth=0):
        _require(depth <= 4, "image_metadata_invalid")
        name = blob(ref, {OCI_INDEX, OCI_MANIFEST})
        node = _json(data(name))
        _require(
            isinstance(node, dict)
            and node.get("schemaVersion") == 2
            and node.get("mediaType") == ref["mediaType"],
            "image_metadata_invalid",
        )
        _annotations(node.get("annotations", {}))
        if ref["mediaType"] == OCI_INDEX:
            children = node.get("manifests")
            _require(
                isinstance(children, list) and 1 <= len(children) <= 128,
                "image_metadata_invalid",
            )
            seen = set()
            for child in children:
                child_name = descriptor(child, {OCI_INDEX, OCI_MANIFEST})
                _require(child_name not in seen, "image_metadata_invalid")
                seen.add(child_name)
                if child_name in members:
                    visit(child, depth + 1)
                else:
                    # The immutable root authenticates this unavailable branch;
                    # absent blobs cannot silently supply another platform.
                    missing.append(child)
            return
        annotations = ref.get("annotations", {})
        attestation = (
            annotations.get("vnd.docker.reference.type") == "attestation-manifest"
        )
        cfg_name = blob(
            node.get("config"), {OCI_CONFIG, OCI_EMPTY} if attestation else {OCI_CONFIG}
        )
        cfg = _json(data(cfg_name))
        _require(isinstance(cfg, dict), "image_metadata_invalid")
        descriptors = node.get("layers")
        _require(
            isinstance(descriptors, list) and 1 <= len(descriptors) <= 256,
            "image_metadata_invalid",
        )
        layer_names = [
            blob(item, {"application/vnd.in-toto+json"} if attestation else OCI_LAYERS)
            for item in descriptors
        ]
        if node["config"]["mediaType"] == OCI_EMPTY:
            # BuildKit OCI 1.1 attestations use an empty config rather than
            # a runnable image config. Authenticate their explicit subject
            # against the same included platform; do not execute the artifact.
            _require(
                cfg == {} and node.get("artifactType") == DOCKER_ATTESTATION,
                "image_attestation_invalid",
            )
            subject = node.get("subject")
            blob(subject, {OCI_MANIFEST})
            _require(
                subject["digest"] == annotations.get("vnd.docker.reference.digest"),
                "image_attestation_invalid",
            )
        else:
            rootfs = cfg.get("rootfs")
            _require(
                isinstance(rootfs, dict)
                and rootfs.get("type") == "layers"
                and isinstance(rootfs.get("diff_ids"), list)
                and len(rootfs["diff_ids"]) == len(layer_names),
                "image_metadata_invalid",
            )
            for digest in rootfs["diff_ids"]:
                _image_id(digest)
        if attestation:
            _require(
                node["config"]["mediaType"] == OCI_EMPTY
                or cfg.get("os") == cfg.get("architecture") == "unknown",
                "image_metadata_invalid",
            )
            attestations.append(annotations.get("vnd.docker.reference.digest"))
        else:
            _require(
                cfg.get("os") == "linux"
                and isinstance(cfg.get("architecture"), str)
                and cfg["architecture"] not in {"", "unknown"},
                "image_platform_invalid",
            )
            platform = ref.get("platform", {})
            _require(
                isinstance(platform, dict)
                and platform.get("os", cfg["os"]) == cfg["os"]
                and platform.get("architecture", cfg["architecture"])
                == cfg["architecture"],
                "image_platform_invalid",
            )
            runnable.append(
                (ref["digest"], cfg_name, layer_names, cfg, platform.get("variant"))
            )

    visit(roots[0])
    _require(len(runnable) == 1, "image_count_invalid")
    selected_digest, selected_config, selected_layers, selected, variant = runnable[0]
    _require(
        selected_config == config and selected_layers == layers,
        "archive_image_mismatch",
    )
    _require(
        len(attestations) <= 1
        and all(item == selected_digest for item in attestations),
        "image_attestation_invalid",
    )
    for ref in missing:
        platform = ref.get("platform")
        _require(isinstance(platform, dict), "image_platform_invalid")
        if (
            ref.get("annotations", {}).get("vnd.docker.reference.type")
            == "attestation-manifest"
        ):
            _image_id(ref["annotations"].get("vnd.docker.reference.digest"))
        else:
            _require(
                (
                    platform.get("os"),
                    platform.get("architecture"),
                    platform.get("variant"),
                )
                != (selected["os"], selected["architecture"], variant),
                "image_platform_incomplete",
            )
    return expected


def _archive(source, image_id: str) -> dict:
    """Validate image identity/closure; production callers also require DSH labels."""
    source.seek(0)
    try:
        with tarfile.open(fileobj=source, mode="r:") as archive:
            members = {}
            for member in archive:
                path = PurePosixPath(member.name)
                _require(
                    len(members) < 8192
                    and member.name not in members
                    and not path.is_absolute()
                    and ".." not in path.parts
                    and str(path) == member.name.rstrip("/")
                    and "\\" not in member.name
                    and ":" not in member.name
                    and (member.isfile() or member.isdir()),
                    "image_archive_boundary_invalid",
                )
                members[member.name] = member

            def data(name: str) -> bytes:
                member = members.get(name)
                _require(
                    member is not None
                    and member.isfile()
                    and member.size <= MAX_MANIFEST_BYTES,
                    "image_metadata_invalid",
                )
                with archive.extractfile(member) as stream:
                    return stream.read(MAX_MANIFEST_BYTES + 1)

            manifest = _json(data("manifest.json"))
            _require(
                isinstance(manifest, list) and len(manifest) == 1, "image_count_invalid"
            )
            entry = manifest[0]
            _require(
                isinstance(entry, dict)
                and set(entry) <= {"Config", "RepoTags", "Layers"}
                and (entry.get("RepoTags") is None or entry.get("RepoTags") == []),
                "image_tags_rejected",
            )
            config = entry.get("Config")
            _require(
                isinstance(config, str) and config in members, "image_metadata_invalid"
            )
            config_bytes = data(config)
            configuration = _json(config_bytes)
            _require(isinstance(configuration, dict), "image_metadata_invalid")
            layers = entry.get("Layers")
            _require(
                isinstance(layers, list) and 1 <= len(layers) <= 256,
                "image_metadata_invalid",
            )
            _require(
                all(
                    isinstance(item, str) and item in members and members[item].isfile()
                    for item in layers
                ),
                "image_metadata_invalid",
            )
            expected = {"manifest.json", config, *layers}
            if "repositories" in members:
                _require(_json(data("repositories")) == {}, "image_tags_rejected")
                expected.add("repositories")
            if "index.json" in members:
                expected |= _oci_image(archive, members, data, image_id, config, layers)
            else:
                _require(
                    "sha256:" + hashlib.sha256(config_bytes).hexdigest() == image_id,
                    "archive_image_mismatch",
                )
                rootfs = configuration.get("rootfs")
                _require(
                    isinstance(rootfs, dict)
                    and rootfs.get("type") == "layers"
                    and isinstance(rootfs.get("diff_ids"), list)
                    and len(rootfs["diff_ids"]) == len(layers),
                    "image_metadata_invalid",
                )
                for layer, digest in zip(layers, rootfs["diff_ids"], strict=True):
                    _image_id(digest)
                    with archive.extractfile(members[layer]) as stream:
                        actual = (
                            "sha256:"
                            + hashlib.file_digest(stream, "sha256").hexdigest()
                        )
                    _require(actual == digest, "image_blob_hash_mismatch")
                # Classic Docker save may retain v1 layer metadata alongside
                # its compatibility layer.tar. No other files are accepted.
                for layer in layers:
                    for filename in ("VERSION", "json"):
                        name = str(PurePosixPath(layer).parent / filename)
                        if name in members:
                            content = data(name)
                            _require(
                                content.strip() == b"1.0"
                                if filename == "VERSION"
                                else isinstance(_json(content), dict),
                                "image_metadata_invalid",
                            )
                            expected.add(name)
            _require(
                {name for name, member in members.items() if member.isfile()}
                == expected,
                "image_archive_extra_member",
            )
            parents = {
                str(parent)
                for name in expected
                for parent in PurePosixPath(name).parents
            }
            _require(
                all(
                    name in parents
                    for name, member in members.items()
                    if member.isdir()
                ),
                "image_archive_extra_member",
            )
            return configuration
    except (tarfile.TarError, OSError, KeyError, TypeError, AttributeError):
        raise BundleError("image_archive_invalid") from None


def export_bundle(image_id: str, runtime_manifest: Path, bundle: Path) -> dict:
    image_id = _image_id(image_id)
    identity = _runtime_identity(
        _read_json(runtime_manifest, max_bytes=MAX_RUNTIME_MANIFEST_BYTES), image_id
    )
    _inspect(image_id)
    _safe_path(bundle.absolute().parent, directory=True)
    _require(not bundle.exists() and not bundle.is_symlink(), "bundle_already_exists")
    bundle.mkdir(mode=0o700)
    image = bundle.absolute() / IMAGE_NAME
    _docker(["image", "save", "--output", str(image), image_id], timeout=1800)
    _safe_path(image)
    with image.open("rb") as source:
        digest, size = _digest(source)
        _labels(_archive(source, image_id).get("config"))
    _require(
        {item.name for item in bundle.iterdir()} == {IMAGE_NAME},
        "bundle_entries_invalid",
    )
    manifest = {
        "schema_version": SCHEMA,
        **identity,
        "image_tar_sha256": digest,
        "image_tar_bytes": size,
    }
    # Manifest is written last: a failed export is never a valid bundle.
    (bundle / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def import_bundle(bundle: Path, expected_image_id: str) -> dict:
    expected_image_id = _image_id(expected_image_id)
    bundle = _safe_path(bundle, directory=True)
    _require(
        {item.name for item in bundle.iterdir()} == {MANIFEST_NAME, IMAGE_NAME},
        "bundle_entries_invalid",
    )
    manifest = _read_json(bundle / MANIFEST_NAME)
    _require(
        set(manifest)
        == {
            "schema_version",
            "image_id",
            "sdk_version",
            "runtime_version",
            "profile_id",
            "resource_hashes",
            "image_tar_sha256",
            "image_tar_bytes",
        },
        "manifest_fields_invalid",
    )
    _require(manifest["schema_version"] == SCHEMA, "bundle_version_unsupported")
    _runtime_identity(manifest, expected_image_id)
    _require(
        isinstance(manifest["image_tar_sha256"], str)
        and HASH.fullmatch(manifest["image_tar_sha256"]) is not None,
        "image_hash_invalid",
    )
    _require(
        type(manifest["image_tar_bytes"]) is int
        and 0 < manifest["image_tar_bytes"] <= MAX_IMAGE_BYTES,
        "image_size_invalid",
    )
    image = _safe_path(bundle / IMAGE_NAME)
    with image.open("rb") as source:
        digest, size = _digest(source)
        _require(digest == manifest["image_tar_sha256"], "image_hash_mismatch")
        _require(size == manifest["image_tar_bytes"], "image_size_mismatch")
        _labels(_archive(source, expected_image_id).get("config"))
        # Keep the verified descriptor open, so pathname replacement cannot
        # redirect Docker to a different file after verification.
        source.seek(0)
        _docker(["image", "load"], stdin=source, timeout=1800)
    _inspect(expected_image_id)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--image-id", required=True)
    export.add_argument("--runtime-manifest", type=Path, required=True)
    export.add_argument("--bundle", type=Path, required=True)
    load = commands.add_parser("import")
    load.add_argument("--expected-image-id", required=True)
    load.add_argument("--bundle", type=Path, required=True)
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "export":
            result = export_bundle(
                arguments.image_id, arguments.runtime_manifest, arguments.bundle
            )
        else:
            result = import_bundle(arguments.bundle, arguments.expected_image_id)
    except (BundleError, OSError) as exc:
        # Only stable safe codes, never Docker stderr, supplied JSON or paths.
        code = str(exc) if isinstance(exc, BundleError) else "bundle_io_failed"
        print(
            f"Offline bundle failed: {code}; no skill activation was performed.",
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            {
                "operation": arguments.command,
                "image_id": result["image_id"],
                "activated": False,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
