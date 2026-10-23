import io
import zipfile

import pytest
from docx import Document

from app.infrastructure.storage.file_store import RevisionBlobNotFound
from app.infrastructure.storage.office_artifacts import (
    OfficeArtifactRejected, OfficeArtifactStore, inspect_office_bytes,
)


def document(text="合成会议：采购数量 120。负责人：待确认。"):
    target = io.BytesIO()
    doc = Document()
    doc.add_paragraph(text)
    doc.save(target)
    return target.getvalue()


def add_part(data, name, value):
    target = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as original, zipfile.ZipFile(target, "w") as changed:
        for info in original.infolist():
            changed.writestr(info, original.read(info))
        changed.writestr(name, value)
    return target.getvalue()


def test_real_docx_bytes_are_inspected_and_staged_in_owner_run_scope(tmp_path):
    store = OfficeArtifactStore(tmp_path / "office")
    data = document()
    artifact = store.stage(data, "docx", workspace_id="w", actor_id="alice", run_id="run-a")
    assert "120" in artifact.extracted_text and "待确认" in artifact.extracted_text
    assert store.read(artifact.artifact_id, expected_sha256=artifact.sha256,
                      workspace_id="w", actor_id="alice", run_id="run-a") == data
    for actor, run in [("bob", "run-a"), ("alice", "run-b")]:
        with pytest.raises(RevisionBlobNotFound):
            store.read(artifact.artifact_id, expected_sha256=artifact.sha256,
                       workspace_id="w", actor_id=actor, run_id=run)


@pytest.mark.parametrize("path,value,code", [
    ("../outside", b"bad", "entry_rejected"),
    ("word/vbaProject.bin", b"macro", "active_content_rejected"),
    ("word/embeddings/thing.bin", b"embedded", "active_content_rejected"),
    ("word/malicious.xml", b'<!DOCTYPE x [<!ENTITY y "secret">]><x>&y;</x>', "entities_rejected"),
    ("word/test.rels", b'<Relationships><Relationship TargetMode="External" Target="http://internal"/></Relationships>', "external_reference_rejected"),
])
def test_malicious_office_packages_are_rejected(path, value, code):
    with pytest.raises(OfficeArtifactRejected, match=code):
        inspect_office_bytes(add_part(document(), path, value), "docx")


def test_extension_does_not_establish_file_type_and_hidden_footer_is_checked():
    with pytest.raises(OfficeArtifactRejected):
        inspect_office_bytes(document(), "xlsx")
    footer = b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Unapproved 999</w:t></w:r></w:p></w:hdr>'
    assert "999" in inspect_office_bytes(add_part(document(), "word/header9.xml", footer), "docx")
