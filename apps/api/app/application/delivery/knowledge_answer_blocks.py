"""Project verified knowledge rows into the existing AnswerView table contract."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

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


def claim_with_references(claim: GoalDeliveryClaimV1, citation_numbers: dict[str, int]) -> str:
    references = "".join(f"〔{citation_numbers[item]}〕" for item in claim.citation_ids)
    # A reference beside a closing fence or delimiter would change the Markdown block.
    return claim.text + ("\n\n" if references and "\n" in claim.text else "") + references


_LIST_REQUEST = re.compile(
    r"(?:不要|不用|无需|别用|避免).{0,5}表格|无表格|纯文[字本]|仅用文字|"
    r"列表|项目符号|分点|分条|编号步骤|plain\s*text|\bbullets?\b|\blist\b|no tables?",
    re.I,
)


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
    rows: list[tuple[GoalDeliveryClaimV1, tuple[str, ...]]] = field(default_factory=list)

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


def knowledge_answer_blocks(
    body: str,
    entries: Sequence[GoalDeliveryEntryV1],
    citations: Sequence[CitationItemV2],
    digest: str,
) -> tuple[SummaryBlockV1 | DataTableBlockV1, ...]:
    """Lift only standalone, cited claims actually present in this authorized rendering."""
    numbers = {item.citation_id: i for i, item in enumerate(citations, 1)}
    summary_id = f"goal-summary-{digest[:24]}"
    matches = []
    for entry in entries:
        allow_pairs = not _LIST_REQUEST.search(entry.standalone_query)
        for claim in entry.claims:
            content = _table_content(claim.text, allow_pairs=allow_pairs)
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
            matches.append((start, end, entry.goal_id, claim, content))
    parts: list[str | _Table] = []
    cursor = 0
    for start, end, goal_id, claim, (title, headers, rows) in sorted(matches, key=lambda m: m[0]):
        if start < cursor:
            continue
        paragraph = body[cursor:start].strip("\n")
        if paragraph:
            parts.append(paragraph)
        table = parts[-1] if parts else None
        if (
            not isinstance(table, _Table)
            or (table.goal_id, table.subjects, table.dimension_id, table.title, table.headers)
            != (goal_id, claim.subject_ids, claim.dimension_id, title, headers)
            or len(table.rows) + len(rows) > 200
        ):
            table = _Table(goal_id, claim.subject_ids, claim.dimension_id, title, headers)
            parts.append(table)
        table.rows.extend((claim, row) for row in rows)
        cursor = end
    if remainder := body[cursor:].strip("\n"):
        parts.append(remainder)
    if not matches or len(parts) > 32:
        parts = [body]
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
