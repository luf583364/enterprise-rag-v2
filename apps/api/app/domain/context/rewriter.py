"""LLM-backed follow-up query rewriting (2026-07-08).

The deterministic ladder in `resolver.py` handles the *enumerable* follow-up
shapes (verify / correction / continue / "X呢" / a fixed vocabulary of
subject-less openers). Real conversations keep producing shapes outside that
vocabulary — "在建产能有多少" after a 日本东丽 turn carries no subject, no cue
word from the regex lists, and so fell through to `new_question` with the topic
discarded. Hard rules written per bug report don't generalize.

This module is the generalization: a *small* LLM acts as the rewrite brain for
the 5-round short-term memory window. Division of labor:

- The regex ladder stays the fast path — greetings, verify, continue, "X呢",
  and the known subject-less patterns never pay for an LLM call.
- Only the residual case (classified `new_question`, no inherited context,
  history present, no explicit DB slot in the raw text) consults the LLM,
  which decides whether the turn depends on context and, if so, folds the
  topic into one standalone query.
- Any failure — timeout, bad JSON, model unavailable — degrades to the
  original resolution. The rewriter can only ever *add* context recovery;
  it must never lose the user's literal question.

The rewriter must NEVER answer, invent facts, or change intent — it only
completes the omitted subject/qualifiers from history.
"""

from __future__ import annotations

import json
from typing import Protocol, runtime_checkable

from app.domain.context.resolver import _SUBJECT_PREDICATE_RE
from app.domain.context.query_plan import QueryPlan
from app.domain.generation.generator import Generator
from app.domain.retrieval.evidence import EvidencePack
from app.schemas.chat import ChatTurn

_MAX_TURN_CHARS = 200
_MAX_HISTORY_CHARS = 2000
_MAX_REWRITTEN_CHARS = 512


@runtime_checkable
class QueryRewriter(Protocol):
    def rewrite(self, query: str, history: list[ChatTurn]) -> str | None: ...


_REWRITE_SYSTEM = (
    "你是企业知识问答的查询改写器。给定最近的对话历史和用户当前输入，"
    "判断当前输入是否省略了主语、对象或限定词而依赖历史语境。\n"
    "规则：\n"
    "1. 若依赖历史：把当前输入改写为一条独立完整、可直接用于检索的查询，"
    "只补全省略的主体与限定词（公司、产品、时间等），原句其余部分逐字保留，"
    "不新增信息，不回答问题"
    "（例如历史在问“日本东丽”，当前输入“在建产能有多少”应改写为"
    "“日本东丽在建产能有多少”）。\n"
    "2. 若当前输入本身已完整，或是与历史无关的新话题：不改写，"
    "即使措辞可以润色也不要改写。\n"
    '3. 只输出一个 JSON 对象：{"rewritten": true或false, "standalone_query": "..."}，'
    "不要输出任何其他文字或解释。\n"
    "对话历史（从旧到新）：\n{history}\n"
    "当前输入：{query}\n"
    "JSON："
)

_QUERY_PLAN_SYSTEM = (
    "你是企业知识问答的受约束查询判官。给定历史和当前输入，只输出一个 JSON 对象，"
    "不回答问题、不虚构事实。字段必须为 relation_type、action、conversation_action、effective_query、history_scope、"
    "router_required、execution_mode、memory_target、confidence、reason_tags。\n"
    "conversation_action 只能是 new_question/continue_topic/recall_user/recall_assistant/"
    "verify_previous_answer/correct_previous_answer/clarify。"
    "枚举：relation_type=standalone/recent_context_followup/history_recall/"
    "distant_context_followup/ambiguous；action=pass_through/rewrite/memory_read/clarify。\n"
    "完整新问题必须 action=pass_through、conversation_action=new_question 且 effective_query 保留原句；"
    "追问必须 conversation_action=continue_topic；用户问答案是否准确时必须"
    "conversation_action=verify_previous_answer；用户表示答案不正确时必须"
    "conversation_action=correct_previous_answer。后两者 action=rewrite，effective_query 必须是"
    "历史中上一条完整用户问题，不能改写或补造事实。依赖历史但可消解时 action=rewrite，"
    "effective_query 补齐主体；无法消解时 action=clarify；只有明确询问会话历史时才 memory_read。\n"
    "rewrite 必须有非空 effective_query；memory_read 必须 scope=full、router_required=false、"
    "execution_mode=conversation_history，并提供 memory_target；clarify 必须 router_required=false、"
    "execution_mode=clarification。confidence 取 0 到 1。\n"
    "示例：历史在问日本东丽，当前输入“在建产能有多少”时，输出"
    '{"relation_type":"recent_context_followup","action":"rewrite",'
    '"conversation_action":"continue_topic",'
    '"effective_query":"日本东丽在建产能有多少","history_scope":"recent",'
    '"router_required":true,"execution_mode":"normal","memory_target":null,'
    '"confidence":0.95,"reason_tags":["subject_omitted"]}。\n'
    "对话历史（从旧到新）：\n{history}\n当前输入：{query}\nJSON："
)

_UNDERSTANDING_SYSTEM = (
    "你是企业分析助手的语义理解器。只输出 JSON，不回答问题。"
    "仅输出 workspace_candidate、task_candidate、capability_candidates、entity_mentions、"
    "time_expression、goal_candidates、desired_output、deliverable_spec、missing_information、confidence。"
    "goal_candidates 中每项只允许 candidate_id、ordinal、goal_type、objective、standalone_query、"
    "entity_mentions、time_expression、slot_candidates、depends_on_candidate_ids、confidence；"
    "slot_candidates 每项只允许 slot_type 和 value。"
    "不得输出 SQL、表名、列名、连接、角色、权限、工具参数或结论。"
    "workspace_candidate 只能是 knowledge/business/hybrid/general_chat/clarify；"
    "desired_output 只能是 answer/analysis/report。"
    "对话历史（从旧到新）：\n{history}\n当前输入：{query}\nJSON："
)


def build_rewrite_prompt(query: str, history: list[ChatTurn]) -> str:
    return _build_prompt(_REWRITE_SYSTEM, query, history)


def build_query_plan_prompt(query: str, history: list[ChatTurn]) -> str:
    return _build_prompt(_QUERY_PLAN_SYSTEM, query, history)


def build_understanding_prompt(query: str, history: list[ChatTurn]) -> str:
    return _build_prompt(_UNDERSTANDING_SYSTEM, query, history)


def _build_prompt(system: str, query: str, history: list[ChatTurn]) -> str:
    lines: list[str] = []
    total = 0
    for turn in history:
        content = turn.content.strip()
        if not content:
            continue
        if len(content) > _MAX_TURN_CHARS:
            content = content[:_MAX_TURN_CHARS] + "…"
        line = f"{turn.role}: {content}"
        total += len(line)
        if total > _MAX_HISTORY_CHARS:
            break
        lines.append(line)
    return system.replace("{history}", "\n".join(lines)).replace("{query}", query)


def parse_rewrite(raw: str, *, original: str) -> str | None:
    """Extract the rewritten standalone query; None means "keep the original"."""

    text = (raw or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(parsed, dict) or not parsed.get("rewritten"):
        return None
    rewritten = str(parsed.get("standalone_query") or "").strip()
    if not rewritten or rewritten == original.strip():
        return None
    return rewritten[:_MAX_REWRITTEN_CHARS]


def parse_query_plan(raw: str, *, original: str) -> QueryPlan | None:
    """Strictly parse the structured verdict, retaining old JSON as a fallback."""

    text = (raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    try:
        plan = QueryPlan.model_validate({**parsed, "raw_query": original.strip()})
    except (TypeError, ValueError):
        rewritten = parse_rewrite(raw, original=original)
        if rewritten is None:
            return None
        return QueryPlan(
            raw_query=original.strip(),
            action="rewrite",
            relation_type="recent_context_followup",
            effective_query=rewritten,
            history_scope="recent",
            rule_hit=None,
            reason_tags=["legacy_rewrite_output"],
        )
    if plan.action in {"pass_through", "rewrite"} and not (plan.effective_query or "").strip():
        return None
    if plan.confidence < 0.6:
        return None
    return plan


class LlmQueryRewriter:
    """Folds short-term context into a standalone query via a small LLM."""

    def __init__(self, generator: Generator) -> None:
        self._generator = generator

    def rewrite(self, query: str, history: list[ChatTurn]) -> str | None:
        if not history:
            return None
        # A query carrying its own subject + predicate ("贵州能源生产什么型号…")
        # is self-contained — skip the LLM entirely. This reuses the resolver's
        # guard (same package) so the two layers agree on "self-contained", and
        # it stops the model from "helpfully" rephrasing complete questions.
        if _SUBJECT_PREDICATE_RE.search(query):
            return None
        prompt = build_rewrite_prompt(query, history)
        evidence = EvidencePack(query=query, items=[])
        try:
            raw = self._generator.generate(prompt, evidence)
        except Exception:
            return None
        return parse_rewrite(str(raw), original=query)

    def plan(self, query: str, history: list[ChatTurn]) -> QueryPlan | None:
        if not history or _SUBJECT_PREDICATE_RE.search(query):
            return None
        evidence = EvidencePack(query=query, items=[])
        try:
            raw = self._generator.generate(build_query_plan_prompt(query, history), evidence)
        except Exception:
            return None
        return parse_query_plan(str(raw), original=query)


class LlmSemanticUnderstander:
    """Use the existing generator seam for the non-executable understanding DTO."""

    def __init__(self, generator: Generator) -> None:
        self._generator = generator

    def generate(self, query: str, memory: list[ChatTurn]) -> str:
        evidence = EvidencePack(query=query, items=[])
        return str(self._generator.generate(build_understanding_prompt(query, memory), evidence))
