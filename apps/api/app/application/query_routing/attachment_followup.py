"""Recover a file selection from the already-read, owned conversation snapshot.

This chooses references only. Existing manifest and egress guards still decide
whether their current versions may be read or sent; no historical bytes are sent.
"""

import re
from pathlib import PurePath
from typing import Literal

from pydantic import ValidationError

from app.application.conversation.server_memory_service import PreparedServerMemory
from app.domain.context.attachment_query_strategy import replacement_month_query
from app.domain.context.query_plan import ATTACHMENT_MONTH_RECALCULATION, QueryPlan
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
_FOREIGN_CHAT = re.compile(
    r"(?:上一?[个段次]?|前一[个段次]|另一?[个段次]?|其他|别的|之前)的?"
    r"(?:会话|对话|聊天(?:窗口|记录)?)"
)
_FILE_OBJECT = re.compile(
    r"附件|文件|[这那]份|上传的(?:表格|文档)|\.(?:xlsx?|docx?|pdf|csv|pptx?|png|jpe?g)(?![a-z0-9])",
    re.I,
)
_FILE_EXCLUSION = re.compile(
    r"不要|无需|无须|不用|不再|禁止|忽略|排除|别(?:再|读|看|用)|不(?:是|在|用|需要|读取)|并非|"
    r"忘(?:记)?了上传|没(?:有)?上传|未上传|无关"
)
_CHAT_LOCATION = re.compile(r"(?:在|来自|从)?(?:中|里|的|里面)?")


def references_foreign_attachment(query: str) -> bool:
    """A different conversation is never an alias for the current file or knowledge base."""
    for sentence in re.split(r"[。；;！!？?\n]", query):
        clauses = re.split(r"[，,：:]", re.sub(r"[ \t]", "", sentence))
        for index, clause in enumerate(clauses):
            if not _FOREIGN_CHAT.search(clause) or _FILE_EXCLUSION.search(clause):
                continue
            if _FILE_OBJECT.search(clause):
                return True
            # Only a detached location may qualify the adjacent clause. A change
            # of topic must not attach an earlier conversation to a current file.
            if _CHAT_LOCATION.fullmatch(_FOREIGN_CHAT.sub("", clause, count=1)):
                for adjacent in (index - 1, index + 1):
                    if 0 <= adjacent < len(clauses):
                        other = clauses[adjacent]
                        if _FILE_OBJECT.search(other) and not _FILE_EXCLUSION.search(other):
                            return True
    return False


_RECALCULATION = (
    re.compile(
        r"(?:(?:这次|本次|刚刚|刚)?新(?:上传|提交|换|版)?|(?:这次|本次|刚刚|刚)(?:上传|传|提交|替换))"
        r"的?(?:这份|这个|同名)?(?:版本|文件|附件|表格|表)"
    ),
    re.compile(r"(?:重新|再度|再次|再|重)(?:计算|统计|核算|算)"),
    re.compile(
        r"(?:(?:上次的|之前的)?(?:同一?个?|相同的?)|(?:上次|上一轮|刚才|之前)的?那?个?)"
        r"(?:自然)?月份?|月份?不变"
    ),
)
_MONTH_TERMS = (
    re.compile(r"(?:19|20)\d{2}年(?:0?[1-9]|1[0-2])月"),
    re.compile(r"销售额|实际应付(?:金额)?|销售金额"),
    re.compile(r"万元|元"),
)
_CONNECTIVES = re.compile(
    r"请问|请|麻烦|帮我|只|仅|按|使用|用|根据|基于|的|[中里内]|[\s，,。？?：:（）()]"
)
_RECALCULATION_WORDS = re.compile(r"把|将|改用|还是|一下|一次|一遍|数据|金额")
_MEASURE_REQUEST = re.compile(r"多少|统计|计算|核算|查询|查看|查|给出|合计|总计|汇总")
_MEASURE_WORDS = re.compile(r"这份|该|本次上传的|附件|文件|表格|一共|总共|是|为|有|单位|人民币")


def _single_terms(
    query: str, terms: tuple[re.Pattern, ...], words: re.Pattern
) -> tuple[str, ...] | None:
    """Remove each required term once. Unconsumed filters, exclusions or tasks deny reuse."""
    text = re.sub(r"[ \t]", "", query)
    values = []
    for pattern in terms:
        matches = pattern.findall(text)
        if len(matches) != 1:
            return None
        values.append(matches[0])
        text = pattern.sub(" ", text)
    if _CONNECTIVES.sub("", words.sub(" ", text)):
        return None
    return tuple(values)


def replacement_month_plan(
    prepared, bindings, history, *, prior_user_verified: bool
) -> QueryPlan | None:
    """Carry only explicit calendar month, measure and unit from the adjacent successful turn."""
    request = prepared.request
    if (
        not request.attachment_refs
        or prepared.inherited_attachment_refs
        or not _single_terms(request.message, _RECALCULATION, _RECALCULATION_WORDS)
    ):
        return None
    clarify = QueryPlan(
        raw_query=request.message,
        action="clarify",
        relation_type="ambiguous",
        history_scope="none",
        router_required=False,
        execution_mode="clarification",
        rule_hit=ATTACHMENT_MONTH_RECALCULATION,
    )
    if (
        not prior_user_verified
        or len(history) < 2
        or len(bindings) != 1
        or prepared.mode != "primary"
        or prepared.user_revision is None
        or tuple(request.attachment_refs) != (bindings[0].attachment_ref,)
        or request.kb_id
        or request.collection_name
        or request.resource_ids
        or request.resource_scope_mode in {"scoped", "all_authorized"}
        or request.workspace_mode == "business"
        or request.answer_method == "web_search"
        or request.skill_selection
        or request.instruction_skill_selection
        or request.requested_analysis_output_ref
        or request.clarification_resume
    ):
        return clarify
    user, reply = history[-2:]
    if (
        user.role != "user"
        or reply.role != "assistant"
        or prepared.user_message is None
        or (user.ordinal, reply.ordinal) != (prepared.user_revision - 2, prepared.user_revision - 1)
        or any(
            m.actor_id != prepared.user_message.actor_id
            or m.session_id != request.session_id
            or m.delivery_status != "complete"
            for m in (user, reply)
        )
    ):
        return clarify
    blocks = (user.structured_result or {}).get("blocks") or []
    refs = [
        ref
        for block in blocks
        if isinstance(block, dict) and block.get("kind") == "attachments"
        for ref in (block.get("payload") or {}).get("attachment_refs", [])
    ]
    view = (reply.structured_result or {}).get("answer_view_model")
    if (
        len(refs) != 1
        or refs[0] in request.attachment_refs
        or not isinstance(view, dict)
        or view.get("status") != "ready"
        or not view.get("citations")
        or any(
            not isinstance(c, dict)
            or c.get("source_type") != "temporary_attachment"
            or c.get("file_id") != refs[0]
            for c in view["citations"]
        )
    ):
        return clarify
    prior, actions = _MEASURE_REQUEST.subn(" ", user.content)
    conditions = _single_terms(prior, _MONTH_TERMS, _MEASURE_WORDS)
    if not actions or not conditions:
        return clarify
    return QueryPlan(
        raw_query=request.message,
        action="rewrite",
        relation_type="recent_context_followup",
        history_scope="none",
        rule_hit=ATTACHMENT_MONTH_RECALCULATION,
        effective_query=replacement_month_query(*conditions),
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
        or references_foreign_attachment(request.message)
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
