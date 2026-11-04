"""Pure projections over an already authorized, hash-checked generated table."""
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1, AttachmentDraftClaimV1
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.generated_table_edit import GeneratedTableBaseV1, GeneratedTableBaseRowV1, GeneratedTableEditV1


def build_generated_table_base(*, base_ref, sheet_name, columns, rows,
                               analysis_draft: AttachmentAnalysisDraftV1) -> GeneratedTableBaseV1:
    """Bind actual delivered cells to their original candidates, never model history."""
    available = []
    for claim in analysis_draft.claims:
        record = claim.record_set
        if record is None or tuple(columns) != record.columns:
            continue
        for values in record.rows:
            available.append(GeneratedTableBaseRowV1(values=values, record_title=record.title,
                source_refs=claim.source_refs, source_chunk_ids=claim.source_chunk_ids,
                statement_kind=claim.statement_kind, source_type_column=claim.source_type_column,
                supplementary_columns=record.supplementary_columns))
    bound = []
    cursor = 0
    for values in rows:
        matches = [(index, row) for index, row in enumerate(available[cursor:], start=cursor)
                   if row.values == tuple(values)]
        if not matches or any(row != matches[0][1] for _, row in matches):
            raise ValueError('AGENT_GENERATED_TABLE_BASE_ROW_UNBOUND')
        cursor, row = matches[0]
        cursor += 1
        bound.append(row)
    return GeneratedTableBaseV1(base_ref=base_ref, sheet_name=sheet_name,
                               columns=columns, rows=tuple(bound))


def apply_generated_table_edit(base: GeneratedTableBaseV1,
                               edit: GeneratedTableEditV1) -> AttachmentAnalysisDraftV1:
    """Filter in original order and optionally append; the result remains unverified."""
    if edit.base_ref != base.base_ref:
        raise ValueError('AGENT_GENERATED_TABLE_BASE_MISMATCH')
    if set(edit.new_columns) & set(base.columns) or len(base.columns) + len(edit.new_columns) > 8:
        raise ValueError('AGENT_GENERATED_TABLE_COLUMNS_CONFLICT')
    if any(number > len(base.rows) for number in edit.row_numbers):
        raise ValueError('AGENT_GENERATED_TABLE_ROW_OUT_OF_RANGE')
    additions = dict(zip(edit.row_numbers, edit.new_values or ((),) * len(edit.row_numbers), strict=True))
    supplementary_new = tuple(index for index, kind in enumerate(edit.new_column_kinds)
                              if kind == 'supplementary')
    groups = []
    for number in sorted(additions):
        row = base.rows[number - 1]
        supplementary = (*row.supplementary_columns, *(len(base.columns) + index for index in supplementary_new))
        identity = (row.record_title, row.source_refs, row.source_chunk_ids,
                    'recommendation' if supplementary else row.statement_kind,
                    row.source_type_column, supplementary)
        appended = list(additions[number])
        for index in supplementary_new:
            if not appended[index].startswith('补充建议：'):
                appended[index] = '补充建议：' + appended[index]
        values = (*row.values, *appended)
        if groups and groups[-1][0] == identity:
            groups[-1][1].append(values)
        else:
            groups.append((identity, [values]))
    claims = []
    for (title, refs, chunks, kind, type_column, supplementary), rows in groups:
        claims.append(AttachmentDraftClaimV1(source_refs=refs, source_chunk_ids=chunks,
            statement_kind=kind, source_type_column=type_column,
            record_set=AttachmentRecordSetV1(title=title, columns=(*base.columns, *edit.new_columns), rows=rows,
                                             supplementary_columns=supplementary)))
    return AttachmentAnalysisDraftV1(claims=claims)
