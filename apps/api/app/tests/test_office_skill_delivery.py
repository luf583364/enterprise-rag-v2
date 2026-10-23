from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import fitz
import pytest
from docx import Document
from PIL import Image

from app.application.office_skill_delivery import derive_office_artifact
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.office_document_executor import OfficeOperationFile, OfficeOperationResult


def setup_derivative(*, altered=False, revoke=False, wrong_source=False):
    source = Document()
    source.add_paragraph("Verified total 120")
    buffer = BytesIO()
    source.save(buffer)
    data = buffer.getvalue()
    metadata = SimpleNamespace(filename="result.docx", sha256=sha256(data).hexdigest(),
        verified_content_hash=sha256(b"Verified total 120").hexdigest())
    calls = []

    def download(*args):
        calls.append(args)
        if revoke and len(calls) > 1:
            raise ManagedSkillError("skill_not_available", status_code=404)
        return metadata, data

    async def convert(*_, **__):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Verified total 999" if altered else "Verified total 120")
            content = pdf.tobytes()
        return result(content, "pdf", "application/pdf")

    async def render(*_, **__):
        content = BytesIO()
        Image.new("RGB", (50, 50), "white").save(content, format="PNG")
        return result(content.getvalue(), "png", "image/png")

    def result(content, kind, media):
        return OfficeOperationResult(files=(OfficeOperationFile(name=f"result.{kind}", format=kind,
            media_type=media, data=content, sha256=sha256(content).hexdigest(), backend="fixture",
            missing_fonts=()),), source_sha256="a" * 64 if wrong_source else metadata.sha256)

    return SimpleNamespace(runs=SimpleNamespace(download=download), operations=SimpleNamespace(
        convert=convert, render_images=render)), calls


@pytest.mark.anyio
@pytest.mark.parametrize("output", ["pdf", "png"])
async def test_only_verified_owned_source_is_derived_and_rechecked_afterward(output):
    bridge, calls = setup_derivative()
    result = await derive_office_artifact(bridge, "actor", "run", "session", "artifact", output)
    assert result.format == output
    assert calls == [("actor", "run", "session", "artifact")] * 2


@pytest.mark.anyio
@pytest.mark.parametrize("case,code", [("altered", "skill_conversion_content_changed"),
    ("revoke", "skill_not_available"), ("wrong_source", "skill_conversion_source_changed")])
async def test_changed_pdf_or_revoked_sources_never_reach_delivery(case, code):
    bridge, _ = setup_derivative(**{case: True})
    with pytest.raises(ManagedSkillError, match=code):
        await derive_office_artifact(bridge, "actor", "run", "session", "artifact", "pdf")
