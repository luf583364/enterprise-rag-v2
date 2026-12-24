"""Synthetic raw-byte/ownership/parser tests; no model or external service."""

import pytest

from app.api.upload_security import UploadRejected, validate_upload
from app.application.conversation.chat_attachment_service import (
    ChatAttachmentService,
    _validate_upload,
)
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRejected
from app.domain.ingestion.parsers.csv_parser import CsvParser
from app.domain.ingestion.parsers.router import ParserRouter, UnsupportedDocument
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore

DATA = b'\xef\xbb\xbfid,note,flag,value\r\n001,"a,b\r\nc",false,0\r\n001,,,\r\n'


def test_csv_chat_roundtrip_preserves_bytes_and_rows(tmp_path):
    store = FileChatAttachmentStore(tmp_path / "blobs")
    service = ChatAttachmentService(
        store=store, parser_router=ParserRouter(allow_csv=True), allow_csv=True
    )
    record = service.upload(
        actor_id="a", session_id="s", file_name="source.csv", content_type="text/csv", data=DATA
    )
    _, original = store.read_owned_original(record.attachment_ref, actor_id="a", session_id="s")
    assert original == DATA
    with pytest.raises(ChatAttachmentNotFound):
        store.read_owned_original(record.attachment_ref, actor_id="other", session_id="s")
    path = tmp_path / "source.csv"
    path.write_bytes(original)
    document = CsvParser().parse(
        str(path), file_id="f", file_name="source.csv", content_type="text/csv"
    )
    assert document.tables[0].raw_matrix == [
        ["id", "note", "flag", "value"],
        ["001", "a,b\r\nc", "false", "0"],
        ["001", "", "", ""],
    ]


def test_csv_requires_both_chat_opt_in_and_parser_registration(tmp_path):
    with pytest.raises(ChatAttachmentRejected) as exc:
        _validate_upload("data.csv", "text/csv", DATA)
    assert exc.value.code == "ATTACHMENT_TYPE_UNSUPPORTED"
    with pytest.raises(UnsupportedDocument):
        ParserRouter().select("text/csv", "data.csv")
    assert isinstance(ParserRouter(allow_csv=True).select("text/csv", "data.csv"), CsvParser)
    with pytest.raises(UploadRejected) as exc:
        validate_upload("data.csv", "text/csv", DATA)
    assert exc.value.code == "UNSUPPORTED_FILE_TYPE"
    store = FileChatAttachmentStore(tmp_path / "blobs")
    service = ChatAttachmentService(store=store, parser_router=ParserRouter(allow_csv=True))
    with pytest.raises(ChatAttachmentRejected):
        service.save_original(
            actor_id="a", session_id="s", file_name="data.csv", content_type="text/csv", data=DATA
        )


@pytest.mark.parametrize("data", [b"\xff,b", b"a,\x00b"])
def test_invalid_csv_upload_rejected(data):
    with pytest.raises(ChatAttachmentRejected):
        _validate_upload("data.csv", "text/csv", data, allow_csv=True)


def test_csv_parser_bounds_and_malformed_quotes(tmp_path, monkeypatch):
    from app.domain.ingestion.parsers import csv_parser

    path = tmp_path / "x.csv"
    path.write_bytes(b"a,b\n1,2\n")
    monkeypatch.setattr(csv_parser, "MAX_CSV_CELLS", 3)
    with pytest.raises(ValueError, match="CSV_RESOURCE_LIMIT"):
        CsvParser().parse(str(path), file_id="f", file_name="x.csv", content_type="text/csv")
    path.write_bytes(b'a,"unclosed')
    import csv

    with pytest.raises(csv.Error):
        CsvParser().parse(str(path), file_id="f", file_name="x.csv", content_type="text/csv")


def test_runtime_parser_factory_preserves_default_closed_csv(monkeypatch):
    from app.core.config import Settings
    from app.infrastructure.ocr import factory

    monkeypatch.setattr(factory, "build_advanced_pdf_parser", lambda _, *, allow_ocr: None)
    settings = Settings(_env_file=None)
    with pytest.raises(UnsupportedDocument):
        factory.build_parser_router(settings).select("text/csv", "data.csv")
    assert isinstance(
        factory.build_parser_router(settings, allow_csv=True).select("text/csv", "data.csv"),
        CsvParser,
    )
