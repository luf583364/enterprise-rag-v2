"""Export only complete verified rows; callers disclose any omitted candidates."""
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1


def verified_table_export(view: AnswerViewModelV1, draft: AttachmentAnalysisDraftV1):
    expected = [claim.record_set for claim in draft.claims if claim.record_set]
    if not expected or any(record.columns != expected[0].columns for record in expected):
        raise ValueError('AGENT_TABLE_COLUMNS_CONFLICT')
    blocks = [block for block in view.blocks if block.kind == 'data_table']
    columns = list(expected[0].columns)
    rows, lineage = [], []
    for block in blocks:
        if [column.label for column in block.columns] != columns or block.row_count != len(block.rows):
            raise ValueError('AGENT_TABLE_VERIFICATION_INCOMPLETE')
        for row_index, row in enumerate(block.rows):
            cells = {cell.column_id: cell for cell in row.cells}
            if any(cells[column.column_id].status != 'supported' for column in block.columns):
                raise ValueError('AGENT_TABLE_VERIFICATION_INCOMPLETE')
            rows.append([cells[column.column_id].value for column in block.columns])
            lineage.append((view.view_model_id, block.data_view_id, row_index + 1))
    submitted=[list(row) for record in expected for row in record.rows]
    accepted=[]
    accepted_lineage=[]
    for row in submitted:
        if row in rows:
            index=rows.index(row)
            accepted.append(rows.pop(index))
            accepted_lineage.append(lineage.pop(index))
    if rows or not accepted:
        raise ValueError('AGENT_TABLE_VERIFICATION_INCOMPLETE')
    return columns, accepted, accepted_lineage
