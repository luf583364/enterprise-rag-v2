"""Recover a file selection from the already-read, owned conversation snapshot.

This chooses references only. Existing manifest and egress guards still decide
whether their current versions may be read or sent; no historical bytes are sent.
"""

import re
from pathlib import PurePath
from typing import Literal

from pydantic import ValidationError

from app.application.conversation.server_memory_service import PreparedServerMemory
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.context.resolver import (
    previous_output_kind,
    references_previous_output,
    resolve_context,
)
from app.domain.context.session_store import StoredConversationMessage
from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation
from app.schemas.chat import ChatTurn
from app.schemas.events import AgentFilesEvent

_FILE_REFERENCE = re.compile(
    r"这份|那份|(?:该|此|上述|上面|之前|刚才|上传的)(?:附件|文件|文档|资料|表格|计划|报告)"
)
_NEW_TOPIC = re.compile(
    r"换个话题|另一个问题|新话题|"
    r"(?:不(?:再)?|别|不要)(?:用|使用|看|读|读取|分析|参考|依据).{0,12}(?:文件|附件|文档)"
)


def delivered_output_view(
    message: StoredConversationMessage,
) -> AnswerViewModelV1 | AnswerViewModelV2 | None:
    raw = (message.structured_result or {}).get("answer_view_model")
    version = raw.get("schema_version") if isinstance(raw, dict) else None
    if version == "answer-view-model.v1":
        model = AnswerViewModelV1
    elif version == "answer-view-model.v2":
        model = AnswerViewModelV2
    else:
        return None
    try:
        view = model.model_validate(raw)
    except ValidationError:
        return None
    return view if view.status in {"ready", "partial"} else None


def typed_output_target(
    history: tuple[StoredConversationMessage, ...],
    kind: Literal["analysis", "workbook"],
) -> (
    tuple[StoredConversationMessage, AnswerViewModelV1 | AnswerViewModelV2 | AgentFilesEvent] | None
):
    """Select a delivered object only. Ownership and current access remain caller checks."""
    for message in reversed(history):
        if message.role != "assistant" or message.delivery_status != "complete":
            continue
        raw_files = (message.structured_result or {}).get("agent_files")
        if kind == "analysis" and raw_files is None:
            view = delivered_output_view(message)
            if view is not None:
                return message, view
        elif kind == "workbook" and raw_files is not None:
            files = AgentFilesEvent.model_validate(raw_files)
            if all(item.filename.lower().endswith(".xlsx") for item in files.files):
                return message, files
    return None


def inherited_attachment_refs(prepared: PreparedServerMemory) -> tuple[str, ...]:
    request = prepared.request
    if (
        prepared.mode != "primary"
        or prepared.user_message is None
        or request.attachment_refs
        or request.kb_id
        or request.resource_ids
        or request.collection_name
        or request.resource_scope_mode in {"scoped", "all_authorized"}
        or request.workspace_mode == "business"
        or request.answer_method == "web_search"
        or request.skill_selection
        or request.instruction_skill_selection
        or request.requested_analysis_output_ref
        or request.clarification_resume
        or _NEW_TOPIC.search(request.message)
        or (
            requests_requirement_explanation(request.message)
            and not references_previous_output(request.message)
        )
    ):
        return ()
    history = prepared.history_messages
    if any(
        item.actor_id != prepared.user_message.actor_id or item.session_id != request.session_id
        for item in history
    ):
        return ()
    kind = previous_output_kind(request.message)
    try:
        typed = typed_output_target(history, kind) if kind is not None else None
    except ValidationError:
        return ()
    if (
        typed is not None
        and isinstance(typed[1], AgentFilesEvent)
        and typed[1].session_id != request.session_id
    ):
        return ()
    # A failed delivery does not revoke the user's explicit file selection.
    # Walk only the contiguous same-task failed-user tail, never arbitrary older
    # uploads or failed assistant facts. The caller re-resolves current access.
    while history and history[-1].role == "user" and history[-1].delivery_status == "failed":
        failed_query = history[-1].content
        blocks = (history[-1].structured_result or {}).get("blocks", [])
        selected = [
            ref
            for block in blocks
            if isinstance(block, dict) and block.get("kind") == "attachments"
            for ref in (block.get("payload") or {}).get("attachment_refs", [])
        ]
        if selected:
            if len(selected) > 32 or not all(
                isinstance(ref, str) and ref.startswith("att_") for ref in selected
            ):
                return ()
            refs = tuple(dict.fromkeys(selected))
            resolution = resolve_context(
                request.message,
                [ChatTurn(role=item.role, content=item.content) for item in history],
            )
            if resolution.inherited_context is None and not (
                len(refs) == 1 and _FILE_REFERENCE.search(request.message)
            ):
                return ()
            if typed is None:
                return () if kind == "workbook" else refs
            break  # Explicitly named delivered output owns its own input lineage.
        if (
            _NEW_TOPIC.search(failed_query)
            or resolve_context(
                failed_query,
                [ChatTurn(role=item.role, content=item.content) for item in history[:-1]],
            ).inherited_context
            is None
        ):
            return ()
        history = history[:-1]
    if typed is not None:
        previous = typed[0]
        typed_view = (
            delivered_output_view(previous) if isinstance(typed[1], AgentFilesEvent) else typed[1]
        )
        if typed_view is None:
            return ()
        view = typed_view.model_dump(mode="json")
    else:
        if (
            not history
            or history[-1].role != "assistant"
            or history[-1].delivery_status != "complete"
        ):
            return ()
        previous = history[-1]
        # Older prose metadata can still supply its own citations. It cannot
        # supply an explicitly referenced workbook, or vice versa.
        if kind == "workbook" or (
            kind == "analysis" and (previous.structured_result or {}).get("agent_files") is not None
        ):
            return ()
        view = (previous.structured_result or {}).get("answer_view_model")
    if not isinstance(view, dict) or view.get("status") not in {"ready", "partial"}:
        return ()
    citations = view.get("citations") or []
    if not citations or not all(
        isinstance(item, dict)
        and item.get("source_type") == "temporary_attachment"
        and isinstance(item.get("file_id"), str)
        and item["file_id"].startswith("att_")
        for item in citations
    ):
        return ()
    refs = tuple(dict.fromkeys(item["file_id"] for item in citations))
    if len(refs) > 32:
        return ()
    named = {
        item["file_id"]
        for item in citations
        if isinstance(item.get("file_name"), str)
        and len(stem := PurePath(item["file_name"]).stem) >= 2
        and stem in request.message
    }
    if named:
        return tuple(ref for ref in refs if ref in named)
    resolution = resolve_context(
        request.message, [ChatTurn(role=item.role, content=item.content) for item in history]
    )
    if resolution.inherited_context is not None:
        return refs
    # Singular references to several previous files remain ambiguous.
    if len(refs) == 1 and _FILE_REFERENCE.search(request.message):
        return refs
    return ()
