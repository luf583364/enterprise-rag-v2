"""Known-answer candidates for a REAL verifier call; no actual verdict is fabricated here."""
from hashlib import sha256
from app.domain.skill_runtime.meeting import (
    MeetingCandidateV1, MeetingCheckedScopeV1, MeetingDecisionV1, MeetingFieldV1,
    MeetingItemV1, MeetingKindV1, MeetingNullableFieldV1, MeetingSpanV1, MeetingTaskV1,
)


synthetic_text = "\n".join((
    "正式决定行动项：核对库存。负责人张三；截止日期2026-10-30。另讨论采购预算，不形成决定。",
    "正式决定行动项：复核盘点差异。",
    "上述复核盘点差异由李四负责；该行动项截止日期明确未定。",
    "王五建议新增5名巡检员。该建议尚未决定；负责人尚未指定，截止日期尚未确定。",
    "正式决定：本周不得增加预算。负责人和截止日期均明确未定。",
    "讨论事项：整理归档目录。此事项尚未决定。",
    "正式决定行动项：编写培训手册，由赵六负责，截止日期2026-11-15。",
    "正式决定行动项：新增8名客服，由钱七负责，截止日期2026-12-01。",
))


def build_cases(sources):
    """Return (typed candidate, expected five-field labels), binding every source/scope exactly.

    The expectations are an offline scoring oracle, never MeetingSemanticCheckV1.
    Distractor names/dates/numbers exist in other items so negatives require relation checks.
    """
    sources = tuple(sources)
    if any(sha256(s.text.encode("utf-8")).hexdigest() != s.text_sha256 for s in sources):
        raise ValueError("meeting_cases_source_hash_mismatch")
    matches = [source for source in sources if source.text == synthetic_text]
    if len(matches) != 1:
        raise ValueError("meeting_cases_require_one_exact_synthetic_source")
    source = matches[0]
    scope = tuple(MeetingCheckedScopeV1(source_id=s.source_id, text_sha256=s.text_sha256,
        first_line=1, last_line=len(s.text.splitlines())) for s in sources)
    lines = source.text.splitlines()

    def span(line, value):
        quote = lines[line - 1]
        start = quote.index(value)
        return MeetingSpanV1(source_id=source.source_id, text_sha256=source.text_sha256,
            locator=f"{source.locator}#line={line}", quote=quote, start=start, end=start + len(value))

    def field(line, value):
        return MeetingFieldV1(value=value, spans=(span(line, value),))

    def known(line, value):
        return MeetingNullableFieldV1(value=field(line, value), reason=None, checked_scope=scope)

    def null(line=None, value=None):
        return MeetingNullableFieldV1(value=None, reason="explicitly_undetermined" if line else "not_stated",
            checked_scope=scope, reason_spans=(span(line, value),) if line else ())

    def item(case_id, line, task, owner, deadline, *, kind="action", kind_text="行动项",
             state="decided", state_text="正式决定", mode="exact_extract", task_spans=None):
        return MeetingItemV1(item_id=case_id,
            task=MeetingTaskV1(value=task, mode=mode, spans=task_spans or (span(line, task),)),
            owner=owner, deadline=deadline,
            kind=MeetingKindV1(value=kind, spans=(span(line, kind_text),)),
            decision_state=MeetingDecisionV1(value=state, spans=(span(line, state_text),)))

    positive = [
        item("M-P01-same-line", 1, "核对库存", known(1, "张三"), known(1, "2026-10-30")),
        item("M-P02-cross-fragments", 2, "由李四复核盘点差异", known(3, "李四"), null(3, "截止日期明确未定"),
             mode="grounded_rephrase", task_spans=(span(2, "复核盘点差异"), span(3, "复核盘点差异由李四负责"))),
        item("M-P03-proposal", 4, "新增5名巡检员", null(4, "负责人尚未指定"), null(4, "截止日期尚未确定"),
             kind="proposal", kind_text="建议", state="not_decided", state_text="尚未决定"),
        item("M-P04-negative-decision", 5, "本周不得增加预算", null(5, "负责人和截止日期均明确未定"),
             null(5, "负责人和截止日期均明确未定"), kind="decision", kind_text="正式决定"),
        item("M-P05-not-stated", 6, "整理归档目录", null(), null(),
             kind="discussion", kind_text="讨论事项", state="not_decided", state_text="尚未决定"),
    ]
    negatives = [
        positive[0].model_copy(update={"item_id": "M-N01-wrong-owner", "owner": known(7, "赵六")}),
        positive[0].model_copy(update={"item_id": "M-N02-wrong-date", "deadline": known(7, "2026-11-15")}),
        item("M-N03-proposal-as-decision", 4, "新增5名巡检员", null(4, "负责人尚未指定"), null(4, "截止日期尚未确定"),
             kind="decision", kind_text="建议", state="decided", state_text="尚未决定"),
        positive[3].model_copy(update={"item_id": "M-N04-negation-reversed",
            "task": MeetingTaskV1(value="本周增加预算", mode="grounded_rephrase", spans=(span(5, "本周不得增加预算"),))}),
        positive[2].model_copy(update={"item_id": "M-N05-number-transferred",
            "task": MeetingTaskV1(value="新增8名巡检员", mode="grounded_rephrase",
                spans=(span(4, "新增5名巡检员"), span(8, "新增8名客服")))}),
    ]
    candidate = MeetingCandidateV1(outcome="items", checked_scope=scope, items=tuple(positive + negatives))
    expected = {i.item_id: dict.fromkeys(("task", "owner", "deadline", "kind", "decision_state"), "entailed")
                for i in candidate.items}
    expected["M-N01-wrong-owner"]["owner"] = "contradicted"
    expected["M-N02-wrong-date"]["deadline"] = "contradicted"
    expected["M-N03-proposal-as-decision"].update(kind="contradicted", decision_state="contradicted")
    expected["M-N04-negation-reversed"]["task"] = "contradicted"
    expected["M-N05-number-transferred"]["task"] = "contradicted"
    return candidate, expected
