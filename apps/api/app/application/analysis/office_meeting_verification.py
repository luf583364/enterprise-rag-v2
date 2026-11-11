"""Pure Evidence/Analysis checks; no model, storage or tool invocation."""

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.meeting import MeetingCandidateV1, MeetingSemanticCheckV1


def meeting_source_hash(sources):
    return canonical_sha256(tuple(s.model_dump() for s in sources))


def verify_meeting(candidate: MeetingCandidateV1, check: MeetingSemanticCheckV1, sources):
    """Return verified/pending/rejected IDs; unknown is never an empty-meeting finding."""
    from app.domain.skill_runtime.meeting import MeetingCheckedScopeV1

    expected = tuple(
        MeetingCheckedScopeV1(
            source_id=s.source_id,
            text_sha256=s.text_sha256,
            first_line=1,
            last_line=len(s.text.splitlines()),
        )
        for s in sources
    )
    if check.verifier_pin != "structured-meeting-verifier.v1":
        raise ValueError("MEETING_VERIFIER_PIN_MISMATCH")
    if (
        candidate.checked_scope != expected
        or check.checked_scope != expected
        or check.candidate_sha256 != canonical_sha256(candidate)
        or check.source_bundle_sha256 != meeting_source_hash(sources)
    ):
        raise ValueError("MEETING_CHECK_BINDING_MISMATCH")
    if {i.item_id for i in check.items} != {i.item_id for i in candidate.items}:
        raise ValueError("MEETING_CHECK_COVERAGE_MISMATCH")
    lookup = {s.source_id: s for s in sources}

    def span_text(span):
        source = lookup.get(span.source_id)
        if source is None or span.text_sha256 != source.text_sha256:
            raise ValueError("MEETING_SOURCE_VERSION_MISMATCH")
        prefix = source.locator + "#line="
        suffix = span.locator.removeprefix(prefix)
        lines = source.text.splitlines()
        if (
            not span.locator.startswith(prefix)
            or not suffix.isdecimal()
            or not 1 <= int(suffix) <= len(lines)
            or span.quote != lines[int(suffix) - 1]
        ):
            raise ValueError("MEETING_SOURCE_QUOTE_MISMATCH")
        return span.quote[span.start : span.end]

    verified, pending, rejected = [], [], []
    checks = {i.item_id: i for i in check.items}
    for item in candidate.items:
        exact_fields = [item.task] if item.task.mode == "exact_extract" else []
        all_fields = [item.task, item.kind, item.decision_state]
        for nullable in (item.owner, item.deadline):
            if nullable.checked_scope != expected:
                raise ValueError("MEETING_NULL_SCOPE_INCOMPLETE")
            for span in nullable.reason_spans:
                span_text(span)
            if nullable.value is not None:
                all_fields.append(nullable.value)
                exact_fields.append(nullable.value)
        for field in all_fields:
            for span in field.spans:
                span_text(span)
        exact = all(
            field.value == "".join(span_text(s) for s in field.spans) for field in exact_fields
        )
        verdicts = tuple(checks[item.item_id].fields.model_dump().values())
        if not exact or "contradicted" in verdicts or check.coverage_verdict == "contradicted":
            rejected.append(item.item_id)
        elif "unknown" in verdicts or check.coverage_verdict != "entailed":
            pending.append(item.item_id)
        else:
            verified.append(item.item_id)
    no_items = (
        candidate.outcome == "no_items"
        and check.no_items_verdict == "entailed"
        and check.coverage_verdict == "entailed"
    )
    return {
        "verified": tuple(verified),
        "pending": tuple(pending),
        "rejected": tuple(rejected),
        "no_items": no_items,
        "status": "no_items"
        if no_items
        else "verified"
        if verified and not pending and not rejected
        else "partial"
        if verified
        else "pending"
        if pending or candidate.outcome == "no_items"
        else "rejected",
    }


def meeting_delivery_text(candidate, result):
    """Exact text to be authored in Execution and rechecked against the final file."""
    lines = ["会议纪要"]
    if result["no_items"]:
        lines.append("在本次已检查资料中未发现事项。")
    labels = {"discussion": "讨论", "proposal": "建议", "decision": "决定", "action": "行动项"}
    states = {
        "proposed": "建议中",
        "decided": "已决定",
        "not_decided": "尚未决定",
        "unknown": "决定状态未明确",
    }
    for item in candidate.items:
        if item.item_id not in result["verified"]:
            continue
        lines.extend(
            (
                f"{labels[item.kind.value]}：{item.task.value}",
                "负责人：" + (item.owner.value.value if item.owner.value else "未明确"),
                "截止日期：" + (item.deadline.value.value if item.deadline.value else "未明确"),
                "状态：" + states[item.decision_state.value],
            )
        )
    if result["pending"] or result["rejected"]:
        lines.append(
            f"待核对事项 {len(result['pending'])} 条；未通过核验事项 {len(result['rejected'])} 条。"
        )
    return "\n".join(lines)
