"""Project verified knowledge rows into the existing AnswerView table contract."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import groupby
from typing import Literal

from app.domain.agent_run.answer_view_model import (
    CitationItemV2,
    ContentBindingV1,
    DataTableBlockV1,
    DataTableCellV1,
    DataTableColumnV1,
    DataTableRowV1,
    SummaryBlockV1,
)
from app.domain.agent_run.goal_delivery import GoalDeliveryClaimV1, GoalDeliveryEntryV1
from app.domain.agent_run.knowledge_answer_draft import is_plain_knowledge_table_value

SHORT_FACT_LENGTH = 120
ORDERED_ITEM_MARKER = re.compile(r"\d+[.)]\s+")


def claim_with_references(
    claim: GoalDeliveryClaimV1,
    citation_numbers: dict[str, int],
    *,
    repeats: Sequence[GoalDeliveryClaimV1] = (),
) -> str:
    ids = dict.fromkeys(cid for c in (claim, *repeats) for cid in c.citation_ids)
    references = "".join(f"〔{citation_numbers[item]}〕" for item in ids)
    # A reference beside a closing fence or delimiter would change the Markdown block.
    return claim.text + ("\n\n" if references and "\n" in claim.text else "") + references


_CONCLUSION = re.compile(
    r"^(?:#{1,3} +)?(?:核心结论|主要结论|结论|直接回答|答案|结论摘要)(?:[：:] *|\n+)\S"
)
_DETAIL = re.compile(r"^(?:#{1,3} +)?(?:依据|背景|明细|数据|原文依据|计算过程)(?:[：:]|\n)")
_KEEP_ORDER = re.compile(
    r"原顺序|按顺序|依次|逐条|先.{1,20}(?:再|后)|最后.{0,6}结论|结论.{0,3}放最后"
)


def preserve_reading_order(query: str) -> bool:
    return bool(_KEEP_ORDER.search(query))


def _plain_fact_line(text: str) -> bool:
    return bool(
        text
        and text[0].isalnum()
        and is_plain_knowledge_table_value(text)
        and not ORDERED_ITEM_MARKER.match(text)
        and not re.match(
            r"^(?:第.{1,5}步|步骤|首先|其次|然后|最后|[一二三四五六七八九十]+[、.]|\d+、)", text
        )
    )


def statement_key(text: str) -> str | None:
    """Only complete prose may be shared. Keep numbers, qualifiers and topic labels literal."""
    lines = text.strip().splitlines()
    if len(lines) > 1 and re.match(r"^#{1,3} ", lines[0]):
        lines = [line for line in lines[1:] if line.strip()]
    # Numeric statements can be listed, but never deduplicated as prose.
    if len(lines) != 1 or not _plain_fact_line(lines[0]) or lines[0][0].isdigit():
        return None
    return text.strip().removesuffix("。")


def reading_groups(
    claims: Sequence[GoalDeliveryClaimV1], query: str
) -> list[list[GoalDeliveryClaimV1]]:
    """Group display copies only. Never change the signed Claim or the citation catalog."""
    if len(claims) < 2 or preserve_reading_order(query):
        return [[c] for c in claims]
    groups: list[list[GoalDeliveryClaimV1]] = []
    seen: dict[str, list[GoalDeliveryClaimV1]] = {}
    previous_scope = None
    for claim in claims:
        key = statement_key(claim.text)
        # A new heading, structured block or scope starts a separate reading context.
        topic = claim.text.partition("\n")[0] if "\n" in claim.text else None
        scope = (claim.subject_ids, claim.dimension_id, topic)
        if not key or previous_scope != scope:
            seen.clear()
        if key and key in seen:
            seen[key].append(claim)
        else:
            groups.append([claim])
            if key:
                seen[key] = groups[-1]
        previous_scope = scope

    # Move only an independent, explicitly labelled conclusion over supporting material.
    # A procedure, an unlabelled paragraph or a scope change is an ordering barrier.
    first = claims[0]
    for i, (claim, *_) in enumerate(groups):
        if (claim.subject_ids, claim.dimension_id) != (first.subject_ids, first.dimension_id):
            break
        if _CONCLUSION.match(claim.text) and statement_key(claim.text):
            if i:
                groups.insert(0, groups.pop(i))
            break
        if not (
            (_DETAIL.match(claim.text) and statement_key(claim.text))
            or _table_content(claim.text, allow_pairs=False)
        ):
            break
    return groups


_PROSE_REQUEST = re.compile(
    r"(?:不要|不用|无需|不需要|别用|避免).{0,5}表格|无表格|纯文[字本]|[仅只]用文字|"
    r"用一段话|用一句话|plain\s*text|no tables?",
    re.I,
)
_LIST_REQUEST = re.compile(
    r"列表(?!格)|项目符号|(?<!百)分点|分条|编号步骤|\bbullets?\b|\blist\b", re.I
)
_NO_LIST = re.compile(r"(?:不要|不用|无需|不需要|别用|避免)(?:使用|用)?(?:分点|分条|列表(?!格))")


def reading_preference(query: str) -> Literal["prose", "list", "auto"]:
    if _NO_LIST.search(query):
        return "auto" if "表格" in query and not _PROSE_REQUEST.search(query) else "prose"
    if _LIST_REQUEST.search(query):
        return "list"
    if _PROSE_REQUEST.search(query):
        return "prose"
    return "auto"


def is_short_fact(text: str) -> bool:
    return len(text) <= SHORT_FACT_LENGTH and _plain_fact_line(text)


def prefer_fact_list(count: int, preference: str = "auto") -> bool:
    return preference == "list" or (preference == "auto" and count >= 3)


def fact_paragraphs(
    claims: Sequence[GoalDeliveryClaimV1], query: str, numbers: dict[str, int]
) -> list[str]:
    """Format adjacent verified statements without joining different subjects or rich blocks."""
    preference = reading_preference(query)
    result = []
    for (_, _, short), run in groupby(
        reading_groups(claims, query),
        key=lambda group: (
            group[0].subject_ids,
            group[0].dimension_id,
            is_short_fact(group[0].text),
        ),
    ):
        lines = [claim_with_references(first, numbers, repeats=rest) for first, *rest in run]
        if short and preference == "prose":
            result.append(" ".join(lines))
        elif short and prefer_fact_list(len(lines), preference):
            result.append("\n".join("- " + text for text in lines))
        else:
            result.extend(lines)
    return result


def _table_content(
    text: str, *, allow_pairs: bool
) -> tuple[str | None, tuple[str, ...], list[tuple[str, ...]]] | None:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    title = lines.pop(0)[4:].strip() if lines and lines[0].startswith("### ") else None
    if not lines or (
        title is not None and (len(title) > 512 or not is_plain_knowledge_table_value(title))
    ):
        return None
    if all(line.startswith("|") and line.endswith("|") for line in lines) and len(lines) >= 3:
        cells = [tuple(cell.strip() for cell in line[1:-1].split("|")) for line in lines]
        headers, separator, *rows = cells
        if len(headers) < 2 or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in separator):
            return None
        if any(len(row) != len(headers) for row in cells):
            return None
    elif (
        allow_pairs
        and title
        and len(lines) >= 2
        and not re.search(r"流程|步骤|procedure|steps", title, re.I)
    ):
        # Older drafts can express a lookup table as one labelled pair per bullet.
        pairs = [
            re.fullmatch(r"[-*] ([^:：。！？;；]{1,80}?)(?:：|:\s+)(.+)", line) for line in lines
        ]
        if not all(pairs):
            return None
        headers = ("项目", title)
        rows = [(pair[1].strip(), pair[2].strip()) for pair in pairs]
    else:
        return None
    # Leave rich Markdown to its original renderer (links, emphasis, escaped separators).
    if (
        len(headers) > 256
        or len(rows) > 200
        or len(set(headers)) != len(headers)
        or any(
            not is_plain_knowledge_table_value(value) for row in [headers, *rows] for value in row
        )
    ):
        return None
    return title, headers, rows


@dataclass
class _Table:
    goal_id: str | None
    subjects: tuple[str, ...]
    dimension_id: str | None
    title: str | None
    headers: tuple[str, ...]
    sources: frozenset[tuple[str, str | None, str | None, str | None]]
    preference: str
    rows: list[tuple[GoalDeliveryClaimV1, tuple[str, ...]]] = field(default_factory=list)

    def accepts_columns(self, headers: tuple[str, ...], query: str) -> bool:
        if self.headers == headers:
            return True
        # A permutation requires a known source table, the same leading key and
        # an exact one-to-one match, including units. Never infer column synonyms.
        return (
            all(file_id and table_id for _, file_id, _, table_id in self.sources)
            and self.headers[0] == headers[0]
            and set(self.headers) == set(headers)
            and not preserve_reading_order(query)
        )

    def as_text(self, numbers: dict[str, int]) -> str:
        lines = [self.title] if self.title else []
        prefix = "- " if self.preference == "list" else ""
        for claim, values in self.rows:
            pairs = zip(self.headers, values, strict=True)
            references = "".join(f"〔{numbers[cid]}〕" for cid in claim.citation_ids)
            lines.append(prefix + "，".join(f"{k}：{v}" for k, v in pairs) + references)
        return ("\n" if prefix else "\n\n").join(lines)

    def block(self, block_id: str, order: int) -> DataTableBlockV1:
        claims = [claim for claim, _ in self.rows]
        evidence = tuple(dict.fromkeys(eid for claim in claims for eid in claim.evidence_ids))
        citations = tuple(dict.fromkeys(cid for claim in claims for cid in claim.citation_ids))
        columns = tuple(
            DataTableColumnV1(column_id=f"col-{i}", label=label, value_type="string")
            for i, label in enumerate(self.headers, 1)
        )
        rows = tuple(
            DataTableRowV1(
                row_id=f"row-{i}",
                cells=tuple(
                    DataTableCellV1(
                        column_id=col.column_id,
                        value=value,
                        formatted_value=value,
                        status="supported",
                        citation_ids=claim.citation_ids,
                    )
                    for col, value in zip(columns, values, strict=True)
                ),
            )
            for i, (claim, values) in enumerate(self.rows, 1)
        )
        return DataTableBlockV1(
            block_id=block_id,
            order=order,
            label=self.title,
            data_view_id=block_id,
            binding=ContentBindingV1(
                claim_ids=tuple(dict.fromkeys(c.claim_id for c in claims)),
                evidence_ids=evidence,
                data_view_ids=(block_id,),
            ),
            citation_ids=citations,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            preview_row_count=len(rows),
        )


def _parts(body, entries, numbers, citations) -> list[str | _Table]:
    """Lift only standalone, cited claims actually present in this authorized rendering."""
    if not entries:
        return [body]
    locators = {
        c.citation_id: (c.source_type, c.file_id, None if c.file_id else c.file_name, c.table_id)
        for c in citations
    }
    matches = []
    for entry in entries:
        preference = reading_preference(entry.standalone_query)
        for claim in entry.claims:
            content = _table_content(claim.text, allow_pairs=preference == "auto")
            if content is None or not all(cid in numbers for cid in claim.citation_ids):
                continue
            # A legacy multi-source claim binds the whole table, not each row to each source.
            if len(content[2]) > 1 and len(claim.evidence_ids) > 1:
                continue
            rendered = claim_with_references(claim, numbers)
            start = body.find(rendered)
            end = start + len(rendered)
            if (
                start < 0
                or (start and body[start - 2 : start] != "\n\n")
                or (end < len(body) and body[end : end + 2] != "\n\n")
                or body.find(rendered, end) >= 0
            ):
                continue
            sources = frozenset(locators[cid] for cid in claim.citation_ids)
            matches.append((start, end, entry, claim, content, sources, preference))
    parts: list[str | _Table] = []
    cursor = 0
    for start, end, entry, claim, content, sources, preference in sorted(
        matches, key=lambda m: m[0]
    ):
        title, headers, rows = content
        if start < cursor:
            continue
        paragraph = body[cursor:start].strip("\n")
        if paragraph:
            parts.append(paragraph)
        table = parts[-1] if parts else None
        if (
            not isinstance(table, _Table)
            or (table.goal_id, table.subjects, table.dimension_id, table.title)
            != (entry.goal_id, claim.subject_ids, claim.dimension_id, title)
            or table.sources != sources
            or len(sources) != 1
            or len(table.rows) + len(rows) > 200
            or not table.accepts_columns(headers, entry.standalone_query)
        ):
            table = _Table(
                entry.goal_id,
                claim.subject_ids,
                claim.dimension_id,
                title,
                headers,
                sources,
                preference,
            )
            parts.append(table)
        elif table.headers != headers:
            indexes = {name: i for i, name in enumerate(headers)}
            rows = [tuple(row[indexes[name]] for name in table.headers) for row in rows]
        table.rows.extend((claim, row) for row in rows)
        cursor = end
    if remainder := body[cursor:].strip("\n"):
        parts.append(remainder)
    if not matches or len(parts) > 32:
        return [body]
    # Use the same reading order for the text stream, copied answer and AnswerView.
    result: list[str | _Table] = []
    for part in parts:
        if isinstance(part, _Table) and part.preference != "auto":
            part = part.as_text(numbers)
        if isinstance(part, str) and result and isinstance(result[-1], str):
            result[-1] += "\n\n" + part
        else:
            result.append(part)
    # Repeating long headers per row can exceed the SummaryBlock body budget.
    if any(isinstance(item, str) and len(item) > 32_000 for item in result):
        return parts
    return result


def knowledge_answer_text(body, entries, citations) -> str:
    """Keep streamed and copied Markdown in the same row groups as the typed view."""
    numbers = {item.citation_id: i for i, item in enumerate(citations, 1)}
    parts = _parts(body, entries, numbers, citations)
    paragraphs = []
    for part in parts:
        if isinstance(part, str):
            paragraphs.append(part)
            continue
        # Keep original Markdown tables verbatim. Lifted key/value bullets need
        # the same table projection as the typed view even for a single claim.
        if len({c.claim_id for c, _ in part.rows}) == 1 and "|" in part.rows[0][0].text:
            paragraphs.append(claim_with_references(part.rows[0][0], numbers))
            continue
        lines = [f"### {part.title}"] if part.title else []
        lines.append("| " + " | ".join(part.headers) + " |")
        lines.append("| " + " | ".join("---" for _ in part.headers) + " |")
        for claim, values in part.rows:
            refs = "".join(f"〔{numbers[cid]}〕" for cid in claim.citation_ids)
            lines.append("| " + " | ".join(values) + f" {refs} |")
        paragraphs.append("\n".join(lines))
    return "\n\n".join(paragraphs)


def knowledge_answer_blocks(
    body: str,
    entries: Sequence[GoalDeliveryEntryV1],
    citations: Sequence[CitationItemV2],
    digest: str,
) -> tuple[SummaryBlockV1 | DataTableBlockV1, ...]:
    numbers = {item.citation_id: i for i, item in enumerate(citations, 1)}
    summary_id = f"goal-summary-{digest[:24]}"
    parts = _parts(body, entries, numbers, citations)
    blocks = []
    for i, part in enumerate(parts):
        if isinstance(part, _Table):
            blocks.append(part.block(f"goal-table-{digest[:24]}-{i}", i))
            continue
        sources = citations
        if len(parts) > 1:
            sources = [item for item in citations if f"〔{numbers[item.citation_id]}〕" in part]
        blocks.append(
            SummaryBlockV1(
                block_id=summary_id if i == 0 else f"{summary_id}-{i}",
                order=i,
                body=part,
                binding=ContentBindingV1(evidence_ids=tuple(item.evidence_id for item in sources)),
                citation_ids=tuple(item.citation_id for item in sources),
            )
        )
    return tuple(blocks)
