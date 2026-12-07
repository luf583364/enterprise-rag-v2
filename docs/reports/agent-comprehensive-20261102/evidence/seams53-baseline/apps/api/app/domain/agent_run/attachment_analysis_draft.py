"""Untrusted attachment proposals; only Analysis can bind their source references."""
import re
from typing import Literal

from pydantic import Field, model_validator, model_serializer
from app.domain.agent_run.claims import UnsupportedSummary
from app.domain.agent_run.attachment_request_coverage import AttachmentRequirementGapV1

from app.domain.agent_run.attachment_document_template import (
    AttachmentDocumentContentV2, AttachmentOutlineItemV2,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel

ATTACHMENT_SELECTED_RANGE_ONLY = 'ATTACHMENT_SELECTED_RANGE_ONLY'

# Existing candidate limits, shared by validation and the model-visible schema.
_DRAFT_SLOT_LIMITS = {'conclusion': (0, 1), 'overview': (0, 1),
                      'finding': (0, 8), 'recommendation': (0, 12)}
_DRAFT_ROW_LIMIT = 32
_DRAFT_CLAIMS_DESCRIPTION = (
    'Source-bound candidates selected for the actual user request. No slot is mandatory. '
    'Do not add overview, diagnosis or advice unless needed for the requested task. '
    'Keep requested detail and constraints; document slots must satisfy: '
    + '; '.join(f'{slot} count {minimum}..{maximum}'
                for slot, (minimum, maximum) in _DRAFT_SLOT_LIMITS.items())
    + f'. All record_set rows together must not exceed {_DRAFT_ROW_LIMIT}. '
    'These counts apply after recommendation items and mixed record groups are expanded. '
    'Summarize or consolidate related findings without omitting user requirements; '
    'do not remove valid recommendations to repair a finding-count error.'
)


class AttachmentDraftRejectedDocumentV1(ContractModel):
    """Server-selected repair target; never grants evidence or source authority."""

    candidate_index: int = Field(strict=True, ge=0, le=21)
    slot: Literal['conclusion', 'overview', 'finding', 'recommendation']
    reason_code: Literal['ATTACHMENT_SEMANTIC_NOT_ENTAILED']
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode='wrap')
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop('unsupported_summary', None)
        return value


class AttachmentDraftRejectedRecordV1(ContractModel):
    """One rejected row occurrence in the normalized, hash-bound input draft."""

    candidate_index: int = Field(strict=True, ge=0, le=21)
    row_index: int = Field(strict=True, ge=0, le=31)
    reason_code: Literal['ATTACHMENT_SEMANTIC_NOT_ENTAILED']
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode='wrap')
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop('unsupported_summary', None)
        return value


class AttachmentDraftReviewV1(ContractModel):
    schema_version: Literal['attachment-draft-review.v1'] = 'attachment-draft-review.v1'
    request_id: ContractId
    draft_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    rejected_documents: tuple[AttachmentDraftRejectedDocumentV1, ...] = Field(max_length=22)
    rejected_records: tuple[AttachmentDraftRejectedRecordV1, ...] = Field(default=(), max_length=32)
    missing_requirements: tuple[AttachmentRequirementGapV1, ...] = ()
    coverage_document_indices: tuple[int, ...] = ()
    allowed_source_refs: tuple[ContractId, ...] = ()

    @model_serializer(mode='wrap')
    def _omit_empty_records(self, handler):
        value = handler(self)
        if not self.rejected_records:
            value.pop('rejected_records', None)
        for name in ('missing_requirements', 'coverage_document_indices', 'allowed_source_refs'):
            if not getattr(self, name):
                value.pop(name, None)
        return value

    @model_validator(mode='after')
    def _unique_indices(self):
        indices = [item.candidate_index for item in self.rejected_documents]
        if len(indices) != len(set(indices)):
            raise ValueError('draft review candidate indices must be unique')
        records = [(item.candidate_index, item.row_index) for item in self.rejected_records]
        if len(records) != len(set(records)):
            raise ValueError('draft review record coordinates must be unique')
        if set(indices) & {index for index, _ in records}:
            raise ValueError('draft review candidate cannot be both document and record')
        if not indices and not records and not self.missing_requirements:
            raise ValueError('draft review requires rejected content or a missing requirement')
        if self.missing_requirements and not self.allowed_source_refs:
            raise ValueError('coverage repair must retain its authorized source scope')
        if not self.missing_requirements and (self.coverage_document_indices or self.allowed_source_refs):
            raise ValueError('coverage repair metadata requires an actual missing requirement')
        if (len(set(self.coverage_document_indices)) != len(self.coverage_document_indices)
                or any(type(index) is not int or not 0 <= index <= 21 for index in self.coverage_document_indices)
                or len(set(self.allowed_source_refs)) != len(self.allowed_source_refs)):
            raise ValueError('coverage repair coordinates and source refs must be unique and in range')
        return self


class _DraftOutlineItem(AttachmentOutlineItemV2):
    title: str = Field(default='', max_length=120)
    note: str = Field(default='', max_length=1200)


def _outline_items(values):
    if not isinstance(values, (list, tuple)) or len(values) > 16:
        raise ValueError('draft outline requires at most 16 items')
    return [_DraftOutlineItem.model_validate({'text': value} if isinstance(value, str) else value)
            for value in values]


def _paragraph(document):
    """Keep all untrusted words before verification; only normalize layout."""
    title, body, note = (document.get(key, '') for key in ('title', 'body', 'note'))
    for value, limit in ((title, 120), (body, 1200), (note, 1200)):
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError('draft text exceeds document field bounds')
    parts = [f'{title}：{body}' if title else body]
    for item in _outline_items(document.get('items', ())):
        parts.extend([f'{item.title}：{item.text}' if item.title else item.text,
                      *item.children, item.note])
    parts.append(note)
    return '；'.join(part.replace('\r\n', ' ').replace('\r', ' ').replace('\n', ' ')
                    for part in parts if part)


_RECORD_SOURCE_KINDS = {'原文明确': 'fact', '补充建议': 'recommendation'}


def required_record_source_labels(query: str) -> tuple[str, ...]:
    """Recognize only an explicit request to include both formal source classes."""
    labels = tuple(_RECORD_SOURCE_KINDS)
    if any(re.search(r'(?:仅|只)\s*(?:要|需要?|保留|列出|包含)\s*[“"「]?'
                     + re.escape(label), query) for label in labels):
        return ()
    for clause in re.split(r'[。；;\n]', query):
        if not re.search(r'来源(?:类型|分类)\s*(?:要|需|须)?\s*(?:区分|分为|分别标注)', clause):
            continue
        if all(label in clause for label in labels):
            return labels
    return ()


def missing_record_source_labels(draft: "AttachmentAnalysisDraftV1",
                                 required: tuple[str, ...]) -> tuple[str, ...]:
    if not required:
        return ()
    provided = {row[claim.source_type_column]
                for claim in draft.claims if claim.record_set is not None
                and claim.source_type_column is not None for row in claim.record_set.rows}
    return tuple(label for label in required if label not in provided)


def normalize_attachment_document_presentation(value):
    """Shared unverified single-document layout adapter; no source or slot changes."""
    if not isinstance(value, dict):
        return value
    document = dict(value)
    if document.get('slot') in {'conclusion', 'recommendation'}:
        if document['slot'] == 'recommendation' and len(_outline_items(document.get('items', ()))) > 1:
            raise ValueError('multiple recommendation items require draft-level expansion; '
                             'a single-candidate revision must retain all text in one body, '
                             'not add or split candidate indices')
        document['body'] = _paragraph(document)
        document.update(title='', items=(), note='')
    return document


class AttachmentDraftClaimV1(ContractModel):
    source_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    source_chunk_ids: tuple[ContractId, ...] | None = Field(default=None, min_length=1, max_length=256,
        description='Optional exact chunks already read that support every statement in this claim. Omit to use all actually read chunks of source_refs. Headings alone do not support body summaries; include the relevant body chunks for each summarized point.')
    document: AttachmentDocumentContentV2 | None = None
    record_set: AttachmentRecordSetV1 | None = None
    statement_kind: Literal["fact", "recommendation"] | None = None
    source_type_column: int | None = Field(default=None, ge=0, le=7)

    @model_validator(mode="before")
    @classmethod
    def _normalize_document_presentation(cls, value):
        if not isinstance(value, dict) or not isinstance(value.get('document'), dict):
            return value
        value = dict(value)
        document = dict(value['document'])
        slot = document.get('slot')
        implied_kind = {'conclusion': 'inference', 'overview': 'inference',
                        'finding': 'fact', 'recommendation': 'recommendation'}.get(slot)
        if value.get('statement_kind') is not None:
            accepted = {implied_kind}
            if slot in {'conclusion', 'overview'}:
                accepted.add('fact')  # The server still classifies these as inference.
            if value['statement_kind'] not in accepted:
                raise ValueError('document statement kind conflicts with its slot')
            value['statement_kind'] = None
        value['document'] = normalize_attachment_document_presentation(document)
        return value

    @model_validator(mode="after")
    def _unique_sources(self):
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValueError("duplicate attachment source reference")
        if self.source_chunk_ids is not None and len(set(self.source_chunk_ids)) != len(self.source_chunk_ids):
            raise ValueError('duplicate attachment source chunk')
        if (self.document is None) == (self.record_set is None):
            raise ValueError("one draft claim requires either document or record_set")
        if self.document is not None:
            if self.statement_kind is not None or self.source_type_column is not None:
                raise ValueError("document slots own their statement kind")
        else:
            if self.statement_kind is None or self.source_type_column is None:
                raise ValueError("records require statement kind and source type column")
            if self.source_type_column >= len(self.record_set.columns):
                raise ValueError("source type column is outside the record")
            supplementary = self.record_set.supplementary_columns
            if supplementary and (self.statement_kind != 'recommendation'
                                  or self.source_type_column in supplementary):
                raise ValueError('mixed records require recommendation semantics and an original source column')
            labels = (set(_RECORD_SOURCE_KINDS) if supplementary else
                      {label for label, kind in _RECORD_SOURCE_KINDS.items() if kind == self.statement_kind})
            if any(row[self.source_type_column] not in labels for row in self.record_set.rows):
                raise ValueError("record source labels must match statement kind")
        return self


class AttachmentAnalysisDraftV1(ContractModel):
    schema_version: Literal["attachment-analysis-draft.v1"] = "attachment-analysis-draft.v1"
    claims: tuple[AttachmentDraftClaimV1, ...] = Field(
        min_length=1, max_length=22, description=_DRAFT_CLAIMS_DESCRIPTION)

    @model_validator(mode='before')
    @classmethod
    def _expand_recommendation_items(cls, value):
        if not isinstance(value, dict) or not isinstance(value.get('claims'), (list, tuple)):
            return value
        expanded = []
        for claim in value['claims']:
            record = claim.get('record_set') if isinstance(claim, dict) else None
            column = claim.get('source_type_column') if isinstance(claim, dict) else None
            if isinstance(record, dict) and column is None:
                supplementary = record.get('supplementary_columns')
                columns, rows = record.get('columns'), record.get('rows')
                if (isinstance(columns, (list, tuple))
                        and isinstance(rows, (list, tuple)) and rows
                        and all(isinstance(row, (list, tuple)) and len(row) == len(columns) for row in rows)):
                    source_columns = [index for index in range(len(columns)) if all(
                        isinstance(row[index], str) and row[index] in _RECORD_SOURCE_KINDS for row in rows)]
                    no_supplementary = ('supplementary_columns' not in record or
                        isinstance(supplementary, (list, tuple)) and not supplementary)
                    misplaced = (claim.get('statement_kind') is None
                        and isinstance(supplementary, (list, tuple)) and len(supplementary) == 1
                        and type(supplementary[0]) is int and source_columns == list(supplementary))
                    if len(source_columns) == 1 and (no_supplementary or misplaced):
                        # A unique formal-label column defines only the unverified
                        # source role. Never overwrite a declared column or kind;
                        # existing continuous grouping and verification still apply.
                        column = source_columns[0]
                        if misplaced:
                            record = {key: item for key, item in record.items() if key != 'supplementary_columns'}
                        claim = {**claim, 'source_type_column': column,
                            'statement_kind': (_RECORD_SOURCE_KINDS[rows[0][column]]
                                if claim.get('statement_kind') is None else claim['statement_kind']),
                            'record_set': record}
            if (isinstance(record, dict) and not record.get('supplementary_columns')
                    and claim.get('statement_kind') in {'fact', 'recommendation'}
                    and type(column) is int and column >= 0
                    and isinstance(record.get('rows'), (list, tuple))
                    and all(isinstance(row, (list, tuple)) and len(row)>column for row in record['rows'])):
                kinds = _RECORD_SOURCE_KINDS
                labels = [row[column] for row in record['rows']]
                if all(isinstance(label, str) for label in labels) and set(labels)==set(kinds):
                    # Row labels are explicit; contiguous groups retain every
                    # cell and the original order before independent verification.
                    groups = []
                    for row, label in zip(record['rows'], labels, strict=True):
                        kind = kinds[label]
                        if not groups or groups[-1]['statement_kind'] != kind:
                            groups.append({**claim, 'statement_kind': kind,
                                'record_set': {**record, 'rows': []}})
                        groups[-1]['record_set']['rows'].append(row)
                    expanded.extend(groups)
                    continue
            document = claim.get('document') if isinstance(claim, dict) else None
            if isinstance(document, dict) and 'items' in claim and 'items' not in document:
                claim = {**claim, 'document': {**document, 'items': claim['items']}}
                claim.pop('items')
                document = claim['document']
            if isinstance(document, dict) and document.get('slot') == 'recommendation':
                items = _outline_items(document.get('items', ()))
                if items:
                    expanded.extend({**claim, 'document': {**document, 'items': [item.model_dump()]}}
                                    for item in items)
                    continue
            expanded.append(claim)
        return {**value, 'claims': expanded}

    @model_validator(mode="after")
    def _slots(self):
        errors = []
        rows = sum(len(item.record_set.rows) for item in self.claims if item.record_set)
        if rows > _DRAFT_ROW_LIMIT:
            errors.append(f'claims[*].record_set.rows: actual={rows}, maximum={_DRAFT_ROW_LIMIT}')
        slots = [item.document.slot for item in self.claims if item.document]
        if slots:
            for slot, (minimum, maximum) in _DRAFT_SLOT_LIMITS.items():
                count = slots.count(slot)
                if not minimum <= count <= maximum:
                    errors.append(f'claims[document.slot={slot}]: actual={count}, '
                                  f'minimum={minimum}, maximum={maximum}')
        if errors:
            raise ValueError('draft exceeds attachment claim limits; ' + '; '.join(errors))
        return self
