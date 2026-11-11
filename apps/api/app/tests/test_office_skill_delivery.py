from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import fitz
import pytest
from docx import Document
from PIL import Image

from app.application.delivery.office_skill_delivery import derive_office_artifact
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.office_document_executor import OfficeOperationFile, OfficeOperationResult


def setup_derivative(*, altered=False, revoke=False, wrong_source=False):
    source = Document()
    source.add_paragraph("Verified total 120")
    buffer = BytesIO()
    source.save(buffer)
    data = buffer.getvalue()
    metadata = SimpleNamespace(
        filename="result.docx",
        sha256=sha256(data).hexdigest(),
        verified_content_hash=sha256(b"Verified total 120").hexdigest(),
    )
    calls = []

    def download(*args, **kwargs):
        assert kwargs == {"derivative": True}
        calls.append(args)
        if revoke and len(calls) > 1:
            raise ManagedSkillError("skill_not_available", status_code=404)
        return metadata, data

    async def convert(*_, **__):
        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (72, 72), "Verified total 999" if altered else "Verified total 120"
            )
            content = pdf.tobytes()
        return result(content, "pdf", "application/pdf")

    async def render(*_, **__):
        content = BytesIO()
        Image.new("RGB", (50, 50), "white").save(content, format="PNG")
        return result(content.getvalue(), "png", "image/png")

    def result(content, kind, media):
        return OfficeOperationResult(
            files=(
                OfficeOperationFile(
                    name=f"result.{kind}",
                    format=kind,
                    media_type=media,
                    data=content,
                    sha256=sha256(content).hexdigest(),
                    backend="fixture",
                    missing_fonts=(),
                ),
            ),
            source_sha256="a" * 64 if wrong_source else metadata.sha256,
        )

    return SimpleNamespace(
        runs=SimpleNamespace(download=download),
        operations=SimpleNamespace(convert=convert, render_images=render),
    ), calls


@pytest.mark.anyio
@pytest.mark.parametrize("output", ["pdf", "png"])
async def test_only_verified_owned_source_is_derived_and_rechecked_afterward(output):
    bridge, calls = setup_derivative()
    result = await derive_office_artifact(bridge, "actor", "run", "session", "artifact", output)
    assert result.format == output
    assert calls == [("actor", "run", "session", "artifact")] * 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case,code",
    [
        ("altered", "skill_conversion_content_changed"),
        ("revoke", "skill_not_available"),
        ("wrong_source", "skill_conversion_source_changed"),
    ],
)
async def test_changed_pdf_or_revoked_sources_never_reach_delivery(case, code):
    bridge, _ = setup_derivative(**{case: True})
    with pytest.raises(ManagedSkillError, match=code):
        await derive_office_artifact(bridge, "actor", "run", "session", "artifact", "pdf")


@pytest.mark.anyio
@pytest.mark.parametrize("output", ["pdf", "png"])
async def test_full_copy_preview_refuses_before_native_recalculation(output):
    calls = []

    def download(*args, **kwargs):
        calls.append(args)
        assert kwargs == {"derivative": True}
        raise ManagedSkillError("skill_copy_preview_unavailable", status_code=409)

    # No operations object: neither conversion nor rendering may run on the full copy.
    bridge = SimpleNamespace(runs=SimpleNamespace(download=download))
    with pytest.raises(ManagedSkillError, match="skill_copy_preview_unavailable"):
        await derive_office_artifact(bridge, "actor", "run", "session", "artifact", output)
    assert calls == [("actor", "run", "session", "artifact")]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "pdf_text,accepted",
    [
        ("FALSE\nTrue\nTRUE\nFalse\n0\nAbC", True),
        ("FALSE\nTRUE\nTRUE\nFalse\n0\nAbC", False),  # A literal string must not change case.
        ("TRUE\nTrue\nTRUE\nFalse\n0\nAbC", False),  # A real false must not turn true.
        ("FALSE\nTrue\nTRUE\nFalse\nAbC", False),  # Zero must not disappear.
        ("FALSE\nTrue\nTRUE\nFalse\n0\nabc", False),
    ],
)
async def test_xlsx_pdf_boolean_display_preserves_typed_values_and_literal_text(pdf_text, accepted):
    from openpyxl import Workbook
    from app.infrastructure.storage.office_artifacts import inspect_office_bytes

    book = Workbook()
    for value in (False, "True", True, "False", 0, "AbC"):
        book.active.append([value])
    content = BytesIO()
    book.save(content)
    data = content.getvalue()
    metadata = SimpleNamespace(
        filename="result.xlsx",
        sha256=sha256(data).hexdigest(),
        verified_content_hash=sha256(inspect_office_bytes(data, "xlsx").encode()).hexdigest(),
    )

    async def convert(*_, **__):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), pdf_text)
            output = pdf.tobytes()
        return OfficeOperationResult(
            source_sha256=metadata.sha256,
            files=(
                OfficeOperationFile(
                    name="result.pdf",
                    format="pdf",
                    media_type="application/pdf",
                    data=output,
                    sha256=sha256(output).hexdigest(),
                    backend="fixture",
                    missing_fonts=(),
                ),
            ),
        )

    bridge = SimpleNamespace(
        runs=SimpleNamespace(download=lambda *_, **__: (metadata, data)),
        operations=SimpleNamespace(convert=convert),
    )
    if accepted:
        assert (
            await derive_office_artifact(bridge, "actor", "run", "session", "artifact", "pdf")
        ).format == "pdf"
    else:
        with pytest.raises(ManagedSkillError, match="skill_conversion_content_changed"):
            await derive_office_artifact(bridge, "actor", "run", "session", "artifact", "pdf")
