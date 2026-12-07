"""Plain text / Markdown parser for the text-first ingestion path."""

from __future__ import annotations

import codecs
import re
from pathlib import Path

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument

_TEXT_TYPES = {"text/plain", "text/markdown", "text/x-markdown", "application/x-markdown"}
_TEXT_SUFFIXES = (".txt", ".md")

RTF_AS_TEXT_MESSAGE = (
    "文件实际是 RTF 富文本，不能仅修改扩展名当作纯文本。"
    "请另存为 UTF-8 文本、Markdown 或 DOCX 后上传。"
)
TEXT_DECODE_FAILED_MESSAGE = (
    "无法可靠解码 TXT 或 Markdown 文件。请在编辑器中确认原文可读，另存为 UTF-8 后重新上传。"
)
_BOM_ENCODINGS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
_HAN_PAIR = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]{2}")
_NON_TEXT_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")


class TextDecodeError(ValueError):
    def __init__(self) -> None:
        super().__init__(TEXT_DECODE_FAILED_MESSAGE)


def read_document_text(path: str) -> str:
    """Read TXT or Markdown without substituting any undecodable bytes."""
    data = Path(path).read_bytes()
    encoding = next((codec for bom, codec in _BOM_ENCODINGS if data.startswith(bom)), "utf-8")
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        if encoding != "utf-8":
            raise TextDecodeError() from None
        text = _decode_legacy_chinese(data)
    if _NON_TEXT_CONTROL.search(text):
        raise TextDecodeError()
    return text


def _decode_legacy_chinese(data: bytes) -> str:
    try:
        text = data.decode("gb18030")
    except UnicodeDecodeError:
        raise TextDecodeError() from None
    # shortcut: require Chinese evidence for BOM-less legacy input until it can declare its charset.
    if not _HAN_PAIR.search(text) or _HAN_PAIR.search(data.decode("utf-8", "surrogateescape")):
        raise TextDecodeError()
    return text


def is_rtf_document(data: bytes) -> bool:
    return data.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{\\rtf")


class TextParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        normalized_type = content_type.lower().split(";", 1)[0]
        return normalized_type in _TEXT_TYPES or file_name.lower().endswith(_TEXT_SUFFIXES)

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        text = read_document_text(path).replace("\r\n", "\n").replace("\r", "\n").strip()
        blocks = (
            [ParsedBlock(block_id="b0", kind="paragraph", text=text, source_span="file")]
            if text
            else []
        )
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=[],
        )
