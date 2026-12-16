"""Literal field lookups in a single admitted document. No retrieval or model I/O."""

import re

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1
from app.domain.agent_run.knowledge_answer_draft import (
    KnowledgeTableRowClaim,
    is_plain_knowledge_table_value,
)
from app.domain.db.slots import extract_brand_identifiers
from app.domain.generation.evidence_table import parse_evidence_table_row
from app.domain.table_facts.alias_dict import PRODUCT_MODEL_ALIASES
from app.domain.table_facts.normalize import normalize_header


def document_lookup(request):
    """Return (source, literal or bound row) pairs only for a complete, unique answer."""
    if type(request) is not GoalAnalysisRequestV1 or len(request.entries) != 1:
        return ()
    entry = request.entries[0]
    goal = entry.goal
    if (
        goal.goal_type != "knowledge.question_answer"
        or goal.output_intent != "answer"
        or goal.document_answer_purpose != "document_content"
        or len(goal.subjects) != 1
        or goal.depends_on_goal_ids
        or entry.directive.dimension_ids
        or entry.directive.time_scope
        or any(c.kind != "business_identifier" for c in goal.constraint_refs)
    ):
        return ()
    subject = goal.subjects[0]
    items = request.evidence_view.items
    if not items or any(
        x.goal_id != goal.goal_id
        or x.subject_refs != (subject.subject_id,)
        or x.requirement_id != goal.requirement_id
        or not x.content.knowledge_base_lineage
        for x in items
    ):
        return ()
    if (
        len(
            {
                (
                    x.content.knowledge_base_id,
                    x.content.file_id,
                    x.content.knowledge_base_lineage.document_revision_id,
                )
                for x in items
            }
        )
        != 1
    ):
        return ()
    query = goal.standalone_query.strip().rstrip("？?。")
    if re.search(
        r"不含|排除|不要|忽略|除外|目前|最新|现行|预测|估算|解释|分析|总结|仅用|不要用", query
    ):
        return ()
    if all(x.content.file_name == subject.display_label for x in items):
        return _literal_fields(query, items)
    return _identified_rows(query, subject, items)


def _identified_rows(query, subject, items):
    """Use the original header and unit, never an inferred table caption."""
    label = subject.display_label
    if not is_plain_knowledge_table_value(label) or len(label) > 512:
        return ()
    codes = extract_brand_identifiers(query)
    if not 2 <= len(codes) <= 8:
        return ()
    selector = r"\s*(?:和|与|及|、|，|,)\s*".join(map(re.escape, codes))
    match = re.fullmatch(
        rf"(?:请)?(?:查阅|查询|根据|对照|按|在)?{re.escape(label)}(?:中)?[，,：:\s]*"
        rf"{selector}\s*的\s*(.+?)(?:分别|各)?(?:是多少|是什么|为多少|有哪些)",
        query,
        re.I,
    )
    if not match:
        return ()
    fields = re.split(r"\s*(?:和|与|及|、|，|,)\s*", match[1])
    rows = {}
    for item in items:
        row = parse_evidence_table_row(item)
        if row is None or row.cells[0].upper() not in codes:
            continue
        key = row.cells[0].upper()
        if key in rows or not (item.content.row_id or "").strip():
            return ()
        rows[key] = (item, row)
    if (
        set(rows) != set(codes)
        or len(rows) != len(codes)
        or len({(r.table_id, r.title, r.headers) for _, r in rows.values()}) != 1
        or len({r.row_id for _, r in rows.values()}) != len(rows)
        or len({item.evidence_id for item, _ in rows.values()}) != len(rows)
    ):
        return ()
    headers = rows[codes[0]][1].headers
    if normalize_header(headers[0]).casefold() not in PRODUCT_MODEL_ALIASES:
        return ()
    indices = [0]
    for field in fields:
        matches = [
            i
            for i, name in enumerate(headers)
            if field.casefold()
            in (name.casefold(), re.sub(r"[（(][^()（）]+[)）]$", "", name).strip().casefold())
        ]
        if len(matches) != 1 or matches[0] in indices:
            return ()
        indices.append(matches[0])
    result = []
    for key in codes:
        item, row = rows[key]
        columns = tuple(headers[i] for i in indices)
        cells = tuple(row.cells[i] for i in indices)
        if not all(is_plain_knowledge_table_value(v) for v in (*columns, *cells)):
            return ()
        if any(not re.fullmatch(r"[+-]?\d+(?:\.\d+)?[%％]?", v) for v in cells[1:]):
            return ()
        result.append(
            (
                item,
                KnowledgeTableRowClaim(
                    title=label,
                    columns=columns,
                    cells=cells,
                    subject_id=subject.subject_id,
                    evidence_ids=(item.evidence_id,),
                ),
            )
        )
    return tuple(result)


def lookup_row_matches(item, claim: KnowledgeTableRowClaim) -> bool:
    """Recheck identities and entire cells, including the original unit-bearing headers."""
    row = parse_evidence_table_row(item)
    if (
        row is None
        or not (item.content.row_id or "").strip()
        or claim.evidence_ids != (item.evidence_id,)
        or (claim.subject_id,) != item.subject_refs
        or claim.columns[0] != row.headers[0]
    ):
        return False
    values = dict(zip(row.headers, row.cells, strict=True))
    return all(
        values.get(column) == cell for column, cell in zip(claim.columns, claim.cells, strict=True)
    )


def _literal_fields(query, items):
    # Only self-contained event/location clauses about the expressly named entity.
    query = re.sub(r"[ \t]", "", query)
    match = re.fullmatch(
        r"(?:[^，,。！？?]*《[^《》]+》[^，,。！？?]*[，,])?"
        r"([\w（）()·]{2,80}?)(成立|设立|创建|创立|建成|投产)(?:于|时间是)?(?:哪一年|哪年|何时)"
        r"[，,？?](.+?)(?:各|分别)?(?:在哪里|在哪儿|位于何处|在哪|是什么)",
        query,
    )
    if match:
        name, event, places = match.groups()
        fields = [
            f.removesuffix("地") if f in {"注册地", "办公地", "生产地"} else f
            for f in re.split(r"[和与及、，,]", places)
        ]
        if len(set(fields)) != len(fields) or not all(
            re.fullmatch(r"(?:总部|公司|工厂|基地|注册|办公|生产)(?:地址|所在地|地)?", f)
            for f in fields
        ):
            return ()
        answers = []
        for item in items:
            for sentence in re.split(r"[。\n；;]", item.content.text):
                if not re.match(rf"{re.escape(name + event)}于?\d{{4}}年", sentence):
                    continue
                parts = re.split(r"[,，]", sentence)
                if not re.fullmatch(
                    rf"{re.escape(name + event)}于?\d{{4}}年(?:\d{{1,2}}月(?:\d{{1,2}}日)?)?",
                    parts[0],
                ):
                    return ()
                scope = parts[1 : 1 + len(fields)]
                if len(scope) != len(set(fields)) or not all(
                    sum(
                        bool(
                            re.fullmatch(
                                rf"{re.escape(f)}(?:位于|在|为|是|于|地为)[\w·]{{2,48}}", part
                            )
                        )
                        for part in scope
                    )
                    == 1
                    for f in fields
                ):
                    return ()
                answers.append(
                    (item, sentence[: sum(map(len, scope)) + len(fields) + len(parts[0])])
                )
        return tuple(answers) if len(answers) == 1 else ()

    # The printed date is a standalone line on the requested page, never a filename suffix.
    match = re.fullmatch(
        r"[^，,。！？?]*《[^《》]+》[，,]?(?:首页|第一页|第1页)(?:写的|标注的|显示的|的)?"
        r"(?:报告|出版|发布)?日期(?:是|为)?(?:哪天|多少|哪一天)[？?，,]"
        r"(.+?)(?:各|分别)?(?:是多少|为多少|是什么)",
        query,
    )
    if not match:
        return ()
    fields = re.split(r"[和与及、，,]", match[1])
    if len(set(fields)) != len(fields) or not all(
        re.fullmatch(r"[\w]{1,30}(?:率|占比|比例)", f) for f in fields
    ):
        return ()
    page = [i for i in items if i.content.page == 1 and not i.content.table_id]
    dates = [
        (i, d)
        for i in page
        for d in re.findall(r"(?m)^[ \t]*(\d{4}年\d{1,2}月\d{1,2}日)[ \t]*$", i.content.text)
    ]
    if len(dates) != 1:
        return ()
    for field in fields:
        hits = [(i, value) for i in page for value in metric_observations(i.content.text, field)]
        if len(hits) != 1:
            return ()
        dates.extend(hits)
    return tuple(dates)


def metric_observations(text, metric):
    """Only explicit observed values, excluding ranges, axes, and forecasts."""
    pattern = re.compile(
        rf"(?:^|[，,。；;：:\n])\s*(?:本期|本周|本月)?\s*({re.escape(metric)}"
        r"\s*(?:为|是|达|[:：=])\s*[+-]?\d{1,8}(?:\.\d{1,10})?\s*[%％])"
        r"(?=\s*(?:$|[，,。；;（(\n]))"
    )
    for sentence in re.split(r"[。；;！？\n]", text):
        if not re.search(r"预计|预测|预估|假设|目标|计划|示例|并非|更正|错误|区间", sentence):
            yield from pattern.findall(sentence)
