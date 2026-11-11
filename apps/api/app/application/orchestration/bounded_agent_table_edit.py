"""Table projections over authorized, version-bound files."""

from io import BytesIO
from pydantic import ValidationError

from app.domain.agent_run.attachment_read import AttachmentReadSource
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftClaimV1,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.generated_table_edit import (
    GeneratedTableBaseV1,
    GeneratedTableBaseRowV1,
    GeneratedTableEditV1,
)


def table_title_scope_hint(claim: AttachmentDraftClaimV1, sources: dict) -> dict | None:
    """Suggest a row-verifiable title before review when it enumerates distinct cell values."""
    record = claim.record_set
    if not record or not claim.row_source_chunk_ids or not all(claim.row_source_chunk_ids):
        return None
    mentions = set()
    for values in zip(*record.rows):
        named = {value for value in values if value in record.title}
        if len(named) > 1:
            mentions.update(named)
    if not mentions:
        return None
    read = {
        key: text for ref in claim.source_refs for key, text in sources[ref]["read_chunks"].items()
    }
    for index, selection in enumerate(claim.row_source_chunk_ids):
        selected_text = "\n".join(read[key] for key in selection)
        if any(value not in selected_text for value in mentions):
            return {
                "row_index": index,
                "title": record.title,
                "suggested_title": "、".join(
                    c for i, c in enumerate(record.columns) if i != claim.source_type_column
                ),
            }
    return None


def summary_table_excerpt(
    source: AttachmentReadSource, retained: dict, *, cited_ids: set[str] | None = None
) -> AttachmentDraftClaimV1 | None:
    """Propose native cell values only when their header and rows match this run's read manifest."""
    manifest = source.manifest
    if (
        source.original is None
        or manifest.source_truncated
        or not retained.get("summary_read_finished")
        or not DocxParserReal().supports(manifest.content_type, manifest.file_name)
    ):
        return None
    if (
        retained["manifest_hash"] != manifest.manifest_hash
        or retained["source_version"] != source.source_version
        or retained["content_sha256"] != source.content_sha256
    ):
        raise ValueError("AGENT_ATTACHMENT_MANIFEST_CHANGED")
    # Match cells from the native matrix, never split a rendered row on a literal pipe.
    locators = retained["read_locators"]
    read = {
        (loc["table_id"], loc["row_start"], retained["read_chunks"][key]): key
        for key, loc in locators.items()
        if loc.get("table_id") and loc.get("row_start") == loc.get("row_end")
    }
    # A narrative with one incidental appendix should not acquire an arbitrary table.
    # An implicit whole-document binding does not identify any particular row as relevant.
    focused = cited_ids or set()
    if focused == set(retained["read_chunks"]):
        focused = set()
    if not focused and len(read) * 2 <= len(retained["read_chunks"]):
        return None
    table_hits = {}
    for (table_id, row_number, _), key in read.items():
        if row_number > 1 and key in focused:
            table_hits[table_id] = table_hits.get(table_id, 0) + 1
    if focused and max(table_hits.values(), default=0) < 2:
        return None
    parsed = DocxParserReal().parse(
        BytesIO(source.original),
        file_id=manifest.attachment_ref,
        file_name=manifest.file_name,
        content_type=manifest.content_type,
    )
    for table in sorted(parsed.tables, key=lambda t: -table_hits.get(t.table_id, 0)):
        matrix = table.raw_matrix
        if len(matrix) < 3:
            continue
        columns = tuple(matrix[0])
        header = read.get((table.table_id, 1, " | ".join(columns)))
        if (
            not header
            or not 2 <= len(columns) <= 7
            or len(set(columns)) != len(columns)
            or not all(columns)
            or "来源类型" in columns
        ):
            continue
        rows, ids = [], [header]
        for number, row in enumerate(matrix[1:], start=2):
            key = read.get((table.table_id, number, " | ".join(row)))
            if key and (not focused or key in focused) and len(row) == len(columns) and all(row):
                rows.append((*row, "原文明确"))
                ids.append(key)
            if len(rows) == 4:
                break
        if len(rows) >= 2:
            try:
                record = AttachmentRecordSetV1(
                    title="原表节选", columns=(*columns, "来源类型"), rows=tuple(rows)
                )
            except ValidationError:
                continue  # A table outside the record contract cannot supplement a valid narrative.
            return AttachmentDraftClaimV1(
                source_refs=(manifest.attachment_ref,),
                source_chunk_ids=tuple(ids),
                row_source_chunk_ids=tuple((header, key) for key in ids[1:]),
                statement_kind="fact",
                source_type_column=len(columns),
                record_set=record,
            )
    return None


def build_generated_table_base(
    *, base_ref, sheet_name, columns, rows, analysis_draft: AttachmentAnalysisDraftV1
) -> GeneratedTableBaseV1:
    """Bind actual delivered cells to their original candidates, never model history."""
    available = []
    for claim in analysis_draft.claims:
        record = claim.record_set
        if record is None or tuple(columns) != record.columns:
            continue
        for index, values in enumerate(record.rows):
            available.append(
                GeneratedTableBaseRowV1(
                    values=values,
                    record_title=record.title,
                    source_refs=claim.source_refs,
                    source_chunk_ids=claim.chunks_for_row(index),
                    statement_kind=claim.statement_kind,
                    source_type_column=claim.source_type_column,
                    supplementary_columns=record.supplementary_columns,
                )
            )
    bound = []
    cursor = 0
    for values in rows:
        matches = [
            (index, row)
            for index, row in enumerate(available[cursor:], start=cursor)
            if row.values == tuple(values)
        ]
        if not matches or any(row != matches[0][1] for _, row in matches):
            raise ValueError("AGENT_GENERATED_TABLE_BASE_ROW_UNBOUND")
        cursor, row = matches[0]
        cursor += 1
        bound.append(row)
    return GeneratedTableBaseV1(
        base_ref=base_ref, sheet_name=sheet_name, columns=columns, rows=tuple(bound)
    )


def apply_generated_table_edit(
    base: GeneratedTableBaseV1, edit: GeneratedTableEditV1
) -> AttachmentAnalysisDraftV1:
    """Filter in original order and optionally append; the result remains unverified."""
    if edit.base_ref != base.base_ref:
        raise ValueError("AGENT_GENERATED_TABLE_BASE_MISMATCH")
    if set(edit.new_columns) & set(base.columns) or len(base.columns) + len(edit.new_columns) > 8:
        raise ValueError("AGENT_GENERATED_TABLE_COLUMNS_CONFLICT")
    if any(number > len(base.rows) for number in edit.row_numbers):
        raise ValueError("AGENT_GENERATED_TABLE_ROW_OUT_OF_RANGE")
    additions = dict(
        zip(edit.row_numbers, edit.new_values or ((),) * len(edit.row_numbers), strict=True)
    )
    supplementary_new = tuple(
        index for index, kind in enumerate(edit.new_column_kinds) if kind == "supplementary"
    )
    groups = []
    for number in sorted(additions):
        row = base.rows[number - 1]
        supplementary = (
            *row.supplementary_columns,
            *(len(base.columns) + index for index in supplementary_new),
        )
        identity = (
            row.record_title,
            row.source_refs,
            "recommendation" if supplementary else row.statement_kind,
            row.source_type_column,
            supplementary,
        )
        appended = list(additions[number])
        for index in supplementary_new:
            if not appended[index].startswith("补充建议："):
                appended[index] = "补充建议：" + appended[index]
        values = (*row.values, *appended)
        if groups and groups[-1][0] == identity:
            groups[-1][1].append(values)
            groups[-1][2].append(row.source_chunk_ids)
        else:
            groups.append((identity, [values], [row.source_chunk_ids]))
    claims = []
    for (title, refs, kind, type_column, supplementary), rows, selections in groups:
        shared = all(selection == selections[0] for selection in selections)
        claims.append(
            AttachmentDraftClaimV1(
                source_refs=refs,
                source_chunk_ids=selections[0] if shared else None,
                row_source_chunk_ids=None if shared else tuple(selections),
                statement_kind=kind,
                source_type_column=type_column,
                record_set=AttachmentRecordSetV1(
                    title=title,
                    columns=(*base.columns, *edit.new_columns),
                    rows=rows,
                    supplementary_columns=supplementary,
                ),
            )
        )
    return AttachmentAnalysisDraftV1(claims=claims)
