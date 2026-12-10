"""Structure-preserving Markdown parser.

The parser deliberately stops at the normalized ``ParsedDocument`` boundary:
it recognizes Markdown elements and provenance, but does not decide final
retrieval chunk sizes. The downstream deterministic chunker owns that budget.
"""

from __future__ import annotations

import re

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.text_parser import read_document_text

_MARKDOWN_TYPES = {"text/markdown", "text/x-markdown", "application/x-markdown"}
_ATX_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_SETEXT_HEADING_RE = re.compile(r"^[ \t]{0,3}(=+|-+)[ \t]*$")
_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
_LIST_RE = re.compile(r"^[ \t]{0,3}(?:[-+*]|\d+[.)])[ \t]+\S")
_BLOCKQUOTE_RE = re.compile(r"^[ \t]{0,3}>[ \t]?.*$")
_THEMATIC_BREAK_RE = re.compile(r"^[ \t]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")


class MarkdownParser:
    """Parse Markdown into headings, prose, lists, tables and fenced code."""

    def supports(self, content_type: str, file_name: str) -> bool:
        normalized_type = content_type.lower().split(";", 1)[0]
        return normalized_type in _MARKDOWN_TYPES or file_name.lower().endswith(".md")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        text = read_document_text(path)
        blocks = parse_markdown_blocks(text)
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=[],
        )


def parse_markdown_blocks(text: str) -> list[ParsedBlock]:
    """Return deterministic structural blocks with 1-based line provenance."""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    blocks: list[ParsedBlock] = []
    heading_stack: list[tuple[int, str]] = []
    index = 0

    def add_block(kind: str, start: int, end: int) -> None:
        content = "\n".join(lines[start : end + 1]).strip("\n")
        if not content.strip():
            return
        block_no = len(blocks)
        blocks.append(
            ParsedBlock(
                block_id=f"md-b{block_no}",
                kind=kind,
                text=content,
                source_span=f"lines:{start + 1}-{end + 1}",
                heading_path=[title for _level, title in heading_stack],
                line_start=start + 1,
                line_end=end + 1,
            )
        )

    if lines and lines[0].strip() == "---":
        closing = _find_front_matter_end(lines)
        if closing is not None:
            add_block("front_matter", 0, closing)
            index = closing + 1

    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        atx = _ATX_HEADING_RE.match(line)
        if atx:
            _set_heading(heading_stack, len(atx.group(1)), atx.group(2).strip())
            index += 1
            continue

        if index + 1 < len(lines) and _SETEXT_HEADING_RE.match(lines[index + 1]):
            marker = _SETEXT_HEADING_RE.match(lines[index + 1])
            assert marker is not None
            level = 1 if marker.group(1).startswith("=") else 2
            _set_heading(heading_stack, level, line.strip())
            index += 2
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            end = _find_fence_end(lines, index, fence.group(1)[0], len(fence.group(1)))
            add_block("markdown_code", index, end)
            index = end + 1
            continue

        if _is_markdown_table_start(lines, index):
            end = index + 1
            while end + 1 < len(lines) and _is_table_row(lines[end + 1]):
                end += 1
            add_block("markdown_table", index, end)
            index = end + 1
            continue

        if _starts_html_table(line):
            end = index
            while end + 1 < len(lines) and "</table>" not in lines[end].lower():
                end += 1
            add_block("markdown_table", index, end)
            index = end + 1
            continue

        if _LIST_RE.match(line):
            end = _find_list_end(lines, index)
            add_block("markdown_list", index, end)
            index = end + 1
            continue

        if _BLOCKQUOTE_RE.match(line):
            end = index
            while end + 1 < len(lines) and _BLOCKQUOTE_RE.match(lines[end + 1]):
                end += 1
            add_block("markdown_blockquote", index, end)
            index = end + 1
            continue

        if _THEMATIC_BREAK_RE.match(line):
            index += 1
            continue

        end = _find_paragraph_end(lines, index)
        add_block("paragraph", index, end)
        index = end + 1

    return blocks


def _set_heading(stack: list[tuple[int, str]], level: int, title: str) -> None:
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, title))


def _find_front_matter_end(lines: list[str]) -> int | None:
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            return index
    return None


def _find_fence_end(lines: list[str], start: int, marker: str, width: int) -> int:
    closing = re.compile(rf"^[ \t]{{0,3}}{re.escape(marker)}{{{width},}}[ \t]*$")
    for index in range(start + 1, len(lines)):
        if closing.match(lines[index]):
            return index
    return len(lines) - 1


def _find_list_end(lines: list[str], start: int) -> int:
    end = start
    index = start + 1
    while index < len(lines):
        line = lines[index]
        if _LIST_RE.match(line) or line.startswith(("  ", "\t")):
            end = index
            index += 1
            continue
        if not line.strip() and index + 1 < len(lines):
            next_line = lines[index + 1]
            if _LIST_RE.match(next_line) or next_line.startswith(("  ", "\t")):
                end = index
                index += 1
                continue
        break
    return end


def _find_paragraph_end(lines: list[str], start: int) -> int:
    end = start
    index = start + 1
    while index < len(lines) and lines[index].strip():
        if _is_block_start(lines, index):
            break
        if index + 1 < len(lines) and _SETEXT_HEADING_RE.match(lines[index + 1]):
            break
        end = index
        index += 1
    return end


def _is_block_start(lines: list[str], index: int) -> bool:
    line = lines[index]
    return bool(
        _ATX_HEADING_RE.match(line)
        or _FENCE_RE.match(line)
        or _LIST_RE.match(line)
        or _BLOCKQUOTE_RE.match(line)
        or _THEMATIC_BREAK_RE.match(line)
        or _is_markdown_table_start(lines, index)
        or _starts_html_table(line)
    )


def _is_markdown_table_start(lines: list[str], index: int) -> bool:
    return (
        index + 1 < len(lines)
        and _is_table_row(lines[index])
        and _is_table_separator(lines[index + 1])
    )


def _is_table_row(line: str) -> bool:
    return len(_table_cells(line)) >= 2


def _is_table_separator(line: str) -> bool:
    cells = _table_cells(line)
    return len(cells) >= 2 and all(
        re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells
    )


def _table_cells(line: str) -> list[str]:
    stripped = line.strip().strip("|")
    if "|" not in stripped:
        return []
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped)]


def _starts_html_table(line: str) -> bool:
    return bool(re.search(r"<table(?:\s|>)", line, re.IGNORECASE))
