"""Bounded reads over the existing parser manifest, with stable original locators."""

from dataclasses import dataclass, field
import json
from pydantic import BaseModel, Field

from app.domain.context.attachment_analysis import (
    AttachmentAnalysisManifestV1,
    build_attachment_chunks,
    chunk_ordinal,
)
from app.domain.agent_run.attachment_full_text_execution import (
    ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS,
)
from app.domain.tokens.estimator import estimate_tokens

READ_CHAR_LIMIT = 4_000
READ_CHUNK_LIMIT = 32


def adjacent_read_context(sources, selected):
    """Offer nearby already-read text for repair; only explicit selections become premises."""
    nearby = {}
    remaining = READ_CHAR_LIMIT
    for ref, source in sources.items():
        read = source.get("read_chunks", {})
        reused = set(source.get("reused_chunk_ids", ()))
        wanted = set()
        for key in selected.keys() & read.keys():
            position = chunk_ordinal(ref, key)
            if position is not None:
                wanted.update((position - 1, position + 1))
        for key, text in read.items():
            if (
                key not in selected
                and key not in reused
                and len(text) <= remaining
                and chunk_ordinal(ref, key) in wanted
            ):
                nearby[key] = text
                remaining -= len(text)
    return nearby


class AttachmentReadGap(BaseModel):
    missing: str = Field(min_length=1, max_length=200)
    impact: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)
    stop_when: str = Field(min_length=1, max_length=200)


@dataclass(frozen=True)
class AttachmentReadSource:
    manifest: AttachmentAnalysisManifestV1
    source_version: str
    content_sha256: str
    original: bytes | None = field(default=None, repr=False, compare=False)


def select_attachment_read(
    source: AttachmentReadSource,
    *,
    chunk_ids=(),
    query=None,
    start_at_chunk_id=None,
    token_budget=None,
    check=lambda: None,
):
    manifest = source.manifest
    chunks = build_attachment_chunks(
        manifest, target_tokens=ATTACHMENT_FULL_TEXT_CHUNK_TARGET_TOKENS
    ).chunks
    wanted = set(chunk_ids)
    if wanted and not wanted <= {chunk.chunk_id for chunk in chunks}:
        raise ValueError("AGENT_ATTACHMENT_CHUNK_UNKNOWN")
    if sum(bool(selector) for selector in (wanted, query, start_at_chunk_id)) > 1:
        raise ValueError("AGENT_ATTACHMENT_READ_SELECTION_CONFLICT")
    if start_at_chunk_id:
        start = next(
            (i for i, chunk in enumerate(chunks) if chunk.chunk_id == start_at_chunk_id), None
        )
        if start is None:
            raise ValueError("AGENT_ATTACHMENT_CHUNK_UNKNOWN")
    else:
        start = 0
    matching = [
        chunk
        for chunk in chunks[start:]
        if (chunk.chunk_id in wanted if wanted else query in chunk.text if query else True)
    ]
    selected = []
    chars = 0
    tokens = 0
    for chunk in matching:
        check()
        if token_budget is None:
            if (
                len(selected) >= READ_CHUNK_LIMIT
                or selected
                and chars + len(chunk.text) > READ_CHAR_LIMIT
            ):
                break
        else:
            # Include JSON escaping and the next task-state reference, not just prose.
            wire = json.dumps(
                chunk.model_dump(
                    mode="json", exclude={"attachment_ref", "file_name", "token_estimate"}
                ),
                ensure_ascii=False,
            )
            cost = estimate_tokens(json.dumps(wire, ensure_ascii=False)) + estimate_tokens(
                chunk.chunk_id
            )
            if selected and tokens + cost > token_budget:
                break
            tokens += cost
        selected.append(chunk)
        chars += len(chunk.text)
        if (token_budget is None and chars >= READ_CHAR_LIMIT) or (
            token_budget is not None and tokens >= token_budget
        ):
            break
    return {
        "source_ref": manifest.attachment_ref,
        "file_name": manifest.file_name,
        "source_version": source.source_version,
        "content_sha256": source.content_sha256,
        "manifest_hash": manifest.manifest_hash,
        "source_truncated": manifest.source_truncated,
        "parser": manifest.parser_name,
        "total_chunks": len(chunks),
        "total_segments": len(manifest.segments),
        "read_chunks": [
            chunk.model_dump(mode="json", exclude={"attachment_ref", "file_name", "token_estimate"})
            for chunk in selected
        ],
        "text": "\n".join(chunk.text for chunk in selected),
        "read_chars": chars,
        "single_chunk_over_char_budget": len(selected) == 1 and chars > READ_CHAR_LIMIT,
        "read_scope": "complete"
        if len(selected) == len(chunks) and not manifest.source_truncated
        else "partial",
        "unread_chunk_count": len(chunks) - len(selected),
        "matching_chunk_count": len(matching),
        **(
            {
                "query_mode": "exact_substring",
                "read_hint": "No exact substring matched. To read the source directly omit query and chunk_ids; otherwise choose relevant chunk IDs from the index. A list of keywords is not an OR search.",
            }
            if query and not matching
            else {}
        ),
        "next_chunk_id": matching[len(selected)].chunk_id
        if len(selected) < len(matching)
        else None,
        "index": [
            {
                "chunk_id": chunk.chunk_id,
                "locator": chunk.locator.model_dump(mode="json", exclude_none=True),
                "preview": chunk.text[:100],
            }
            for chunk in chunks[:64]
        ],
        "index_complete": len(chunks) <= 64,
        "limitations": ["未检查页面渲染或视觉效果"]
        + (["解析未覆盖全部原件，不能据此宣称全文已核对"] if manifest.source_truncated else []),
    }
