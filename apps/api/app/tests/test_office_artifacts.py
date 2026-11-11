import io
import zipfile

import pytest
from docx import Document

from app.infrastructure.storage.file_store import RevisionBlobNotFound
from app.infrastructure.storage.office_artifacts import (
    OfficeArtifactRejected,
    OfficeArtifactStore,
    inspect_office_bytes,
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
    assert (
        store.read(
            artifact.artifact_id,
            expected_sha256=artifact.sha256,
            workspace_id="w",
            actor_id="alice",
            run_id="run-a",
        )
        == data
    )
    for actor, run in [("bob", "run-a"), ("alice", "run-b")]:
        with pytest.raises(RevisionBlobNotFound):
            store.read(
                artifact.artifact_id,
                expected_sha256=artifact.sha256,
                workspace_id="w",
                actor_id=actor,
                run_id=run,
            )


@pytest.mark.parametrize(
    "path,value,code",
    [
        ("../outside", b"bad", "entry_rejected"),
        ("word/vbaProject.bin", b"macro", "active_content_rejected"),
        ("word/embeddings/thing.bin", b"embedded", "active_content_rejected"),
        (
            "word/malicious.xml",
            b'<!DOCTYPE x [<!ENTITY y "secret">]><x>&y;</x>',
            "entities_rejected",
        ),
        (
            "word/test.rels",
            b'<Relationships><Relationship TargetMode="External" Target="http://internal"/></Relationships>',
            "external_reference_rejected",
        ),
    ],
)
def test_malicious_office_packages_are_rejected(path, value, code):
    with pytest.raises(OfficeArtifactRejected, match=code):
        inspect_office_bytes(add_part(document(), path, value), "docx")


def test_extension_does_not_establish_file_type_and_hidden_footer_is_checked():
    with pytest.raises(OfficeArtifactRejected):
        inspect_office_bytes(document(), "xlsx")
    footer = b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Unapproved 999</w:t></w:r></w:p></w:hdr>'
    assert "999" in inspect_office_bytes(add_part(document(), "word/header9.xml", footer), "docx")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le", "utf-16-be"])
def test_xml_entities_are_rejected_independent_of_encoding(encoding):
    xml = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<!DOCTYPE x [<!ENTITY proof "expanded">]><x>&proof;</x>'
    )
    if encoding == "utf-8":
        xml = xml.replace("UTF-16", "UTF-8")
    with pytest.raises(OfficeArtifactRejected, match="office_xml_entities_rejected"):
        inspect_office_bytes(add_part(document(), "word/probe.xml", xml.encode(encoding)), "docx")


def test_plain_utf16_xml_remains_accepted():
    data = '<?xml version="1.0" encoding="UTF-16"?><x>plain</x>'.encode("utf-16")
    assert inspect_office_bytes(add_part(document(), "word/probe.xml", data), "docx")


@pytest.mark.parametrize(
    "formula",
    [
        '=WEBSERVICE("https://example.invalid/probe")',
        '=HYPERLINK("https://example.invalid/probe","open")',
        "=cmd|' /C echo probe'!A0",
        "='[external.xlsx]Sheet1'!A1",
    ],
)
def test_candidate_workbook_rejects_unsafe_uncached_formulas(formula):
    from openpyxl import Workbook

    workbook, content = Workbook(), io.BytesIO()
    workbook.active["A1"] = "authorized source"
    workbook.active["B1"] = formula
    workbook.save(content)
    workbook.close()
    with pytest.raises(OfficeArtifactRejected, match="office_formula_not_allowed"):
        inspect_office_bytes(content.getvalue(), "xlsx")


def test_safe_formula_preserves_independent_cached_value_extraction():
    from openpyxl import Workbook

    workbook, content = Workbook(), io.BytesIO()
    workbook.active.append([1, 2, "=SUM(A1:B1)"])
    workbook.save(content)
    workbook.close()
    result = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(content.getvalue())) as original,
        zipfile.ZipFile(result, "w") as changed,
    ):
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"<v></v>", b"<v>3</v>")
            changed.writestr(entry, data)
    assert inspect_office_bytes(result.getvalue(), "xlsx") == "1\n2\n3"


@pytest.mark.parametrize("y,code", [(20, None), (5806805760, "office_pptx_text_outside_slide")])
def test_pptx_xml_text_is_not_proof_when_its_text_box_is_outside_the_slide(y, code):
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(
            "ppt/presentation.xml",
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:sldSz cx="12191695" cy="6858000"/></p:presentation>',
        )
        z.writestr(
            "ppt/slides/slide1.xml",
            f'''<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:spPr><a:xfrm><a:off x="20" y="{y}"/><a:ext cx="500" cy="500"/></a:xfrm></p:spPr><p:txBody><a:p><a:r><a:t>Actual text</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>''',
        )
    if code:
        with pytest.raises(OfficeArtifactRejected, match=code):
            inspect_office_bytes(target.getvalue(), "pptx")
    else:
        assert inspect_office_bytes(target.getvalue(), "pptx") == "Actual text"
