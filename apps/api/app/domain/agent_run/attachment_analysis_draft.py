"""Untrusted attachment proposals; only Analysis can bind their source references."""

import re
from typing import Annotated, Literal

from pydantic import Field, model_validator, model_serializer
from app.domain.agent_run.claims import UnsupportedSummary
from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequirementCoverageV1,
    AttachmentRequirementGapV1,
)

from app.domain.agent_run.attachment_document_template import (
    AttachmentDocumentContentV2,
    AttachmentOutlineItemV2,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel

ATTACHMENT_SELECTED_RANGE_ONLY = "ATTACHMENT_SELECTED_RANGE_ONLY"
ATTACHMENT_CITATION_SCOPE_INFO = "ATTACHMENT_CITATION_SCOPE_INFO"

# Existing candidate limits, shared by validation and the model-visible schema.
_DRAFT_SLOT_LIMITS = {
    "conclusion": (0, 1),
    "overview": (0, 1),
    "finding": (0, 8),
    "recommendation": (0, 12),
}
_DRAFT_CLAIMS_DESCRIPTION = (
    "Source-bound candidates selected for the actual user request. No slot is mandatory. "
    "Do not add overview, diagnosis or advice unless needed for the requested task. "
    "Keep requested detail and constraints; document slots must satisfy: "
    + "; ".join(
        f"{slot} count {minimum}..{maximum}"
        for slot, (minimum, maximum) in _DRAFT_SLOT_LIMITS.items()
    )
    + ". "
    "These counts apply after recommendation items and mixed record groups are expanded. "
    "Summarize or consolidate related findings without omitting user requirements; "
    "do not remove valid recommendations to repair a finding-count error."
)


class AttachmentDraftRejectedDocumentV1(ContractModel):
    """Server-selected repair target; never grants evidence or source authority."""

    candidate_index: int = Field(strict=True, ge=0, le=21)
    slot: Literal["conclusion", "overview", "finding", "recommendation"]
    reason_code: Literal["ATTACHMENT_SEMANTIC_NOT_ENTAILED"]
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop("unsupported_summary", None)
        return value


class AttachmentDraftRejectedRecordV1(ContractModel):
    """One rejected row occurrence in the normalized, hash-bound input draft."""

    candidate_index: int = Field(strict=True, ge=0, le=21)
    row_index: int = Field(strict=True, ge=0)
    reason_code: Literal["ATTACHMENT_SEMANTIC_NOT_ENTAILED"]
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop("unsupported_summary", None)
        return value


class AttachmentDraftRequirementProgressV1(ContractModel):
    requirement_id: ContractId
    requirement: str
    candidate_completion: Literal["answered", "partial", "unanswered", "context"]
    verified_completion: Literal["answered", "partial", "unanswered", "context"]
    information_state: Literal["determinate", "bounded_unknown", "not_assessed"]
    verified_claim_ids: tuple[ContractId, ...] = ()

    @classmethod
    def from_coverage(cls, item: AttachmentRequirementCoverageV1, verified_ids: set[str]):
        verified_completion = item.effective_completion(verified_ids)
        return cls(
            requirement_id=item.requirement_id,
            requirement=item.requirement,
            candidate_completion=item.effective_completion(set(item.claim_ids)),
            verified_completion=verified_completion,
            information_state=(item.information_state or "not_assessed")
            if verified_completion == "answered"
            else "not_assessed",
            verified_claim_ids=tuple(
                claim_id for claim_id in item.claim_ids if claim_id in verified_ids
            ),
        )


class AttachmentDraftReviewV1(ContractModel):
    schema_version: Literal["attachment-draft-review.v1"] = "attachment-draft-review.v1"
    request_id: ContractId
    draft_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    rejected_documents: tuple[AttachmentDraftRejectedDocumentV1, ...] = Field(max_length=22)
    rejected_records: tuple[AttachmentDraftRejectedRecordV1, ...] = ()
    missing_requirements: tuple[AttachmentRequirementGapV1, ...] = ()
    coverage_document_indices: tuple[int, ...] = ()
    coverage_record_coordinates: tuple[
        tuple[
            Annotated[int, Field(strict=True, ge=0, le=21)],
            Annotated[int, Field(strict=True, ge=0)],
        ],
        ...,
    ] = ()
    allowed_source_refs: tuple[ContractId, ...] = ()
    requirements: tuple[AttachmentDraftRequirementProgressV1, ...] = ()
    technical_failures: tuple[str, ...] = ()

    @model_serializer(mode="wrap")
    def _omit_empty_records(self, handler):
        value = handler(self)
        if not self.rejected_records:
            value.pop("rejected_records", None)
        for name in (
            "missing_requirements",
            "coverage_document_indices",
            "coverage_record_coordinates",
            "allowed_source_refs",
            "requirements",
            "technical_failures",
        ):
            if not getattr(self, name):
                value.pop(name, None)
        return value

    @model_validator(mode="after")
    def _unique_indices(self):
        indices = [item.candidate_index for item in self.rejected_documents]
        if len(indices) != len(set(indices)):
            raise ValueError("draft review candidate indices must be unique")
        records = [(item.candidate_index, item.row_index) for item in self.rejected_records]
        if len(records) != len(set(records)):
            raise ValueError("draft review record coordinates must be unique")
        if set(indices) & {index for index, _ in records}:
            raise ValueError("draft review candidate cannot be both document and record")
        if not indices and not records and not self.missing_requirements:
            raise ValueError("draft review requires rejected content or a missing requirement")
        if self.missing_requirements and not self.allowed_source_refs:
            raise ValueError("coverage repair must retain its authorized source scope")
        if not self.missing_requirements and (
            self.coverage_document_indices
            or self.coverage_record_coordinates
            or self.allowed_source_refs
        ):
            raise ValueError("coverage repair metadata requires an actual missing requirement")
        if (
            len(set(self.coverage_document_indices)) != len(self.coverage_document_indices)
            or any(
                type(index) is not int or not 0 <= index <= 21
                for index in self.coverage_document_indices
            )
            or len(set(self.allowed_source_refs)) != len(self.allowed_source_refs)
        ):
            raise ValueError(
                "coverage repair coordinates and source refs must be unique and in range"
            )
        if (
            len(set(self.coverage_record_coordinates)) != len(self.coverage_record_coordinates)
            or set(self.coverage_record_coordinates) & set(records)
            or {i for i, _ in self.coverage_record_coordinates}
            & (set(indices) | set(self.coverage_document_indices))
        ):
            raise ValueError(
                "coverage record coordinates must be unique and separate from rejected content and documents"
            )
        return self


class _DraftOutlineItem(AttachmentOutlineItemV2):
    title: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=1200)


def _outline_items(values):
    if not isinstance(values, (list, tuple)) or len(values) > 16:
        raise ValueError("draft outline requires at most 16 items")
    return [
        _DraftOutlineItem.model_validate({"text": value} if isinstance(value, str) else value)
        for value in values
    ]


def _paragraph(document):
    """Keep all untrusted words before verification; only normalize layout."""
    title, body, note = (document.get(key, "") for key in ("title", "body", "note"))
    for value, limit in ((title, 120), (body, 1200), (note, 1200)):
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError("draft text exceeds document field bounds")
    parts = [f"{title}：{body}" if title else body]
    for item in _outline_items(document.get("items", ())):
        parts.extend(
            [f"{item.title}：{item.text}" if item.title else item.text, *item.children, item.note]
        )
    parts.append(note)
    return "；".join(
        part.replace("\r\n", " ").replace("\r", " ").replace("\n", " ") for part in parts if part
    )


_RECORD_SOURCE_KINDS = {"原文明确": "fact", "补充建议": "recommendation"}


def required_record_source_labels(query: str) -> tuple[str, ...]:
    """Recognize only an explicit request to include both formal source classes."""
    labels = tuple(_RECORD_SOURCE_KINDS)
    if any(
        re.search(r'(?:仅|只)\s*(?:要|需要?|保留|列出|包含)\s*[“"「]?' + re.escape(label), query)
        for label in labels
    ):
        return ()
    for clause in re.split(r"[。；;\n]", query):
        if not re.search(r"来源(?:类型|分类)\s*(?:要|需|须)?\s*(?:区分|分为|分别标注)", clause):
            continue
        if all(label in clause for label in labels):
            return labels
    return ()


def missing_record_source_labels(
    draft: "AttachmentAnalysisDraftV1", required: tuple[str, ...]
) -> tuple[str, ...]:
    if not required:
        return ()
    provided = {
        row[claim.source_type_column]
        for claim in draft.claims
        if claim.record_set is not None and claim.source_type_column is not None
        for row in claim.record_set.rows
    }
    return tuple(label for label in required if label not in provided)


def normalize_attachment_document_presentation(value):
    """Shared unverified single-document layout adapter; no source or slot changes."""
    if not isinstance(value, dict):
        return value
    document = dict(value)
    if document.get("slot") in {"conclusion", "recommendation"}:
        if (
            document["slot"] == "recommendation"
            and len(_outline_items(document.get("items", ()))) > 1
        ):
            raise ValueError(
                "multiple recommendation items require draft-level expansion; "
                "a single-candidate revision must retain all text in one body, "
                "not add or split candidate indices"
            )
        document["body"] = _paragraph(document)
        document.update(title="", items=(), note="")
    return document


class AttachmentDraftClaimV1(ContractModel):
    source_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    source_chunk_ids: tuple[ContractId, ...] | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Optional exact chunks already read that support every statement in this claim. Omit to use all actually read chunks of source_refs. Headings alone do not support body summaries; include the relevant body chunks for each summarized point.",
    )
    row_source_chunk_ids: (
        tuple[Annotated[tuple[ContractId, ...], Field(min_length=1, max_length=256)] | None, ...]
        | None
    ) = Field(
        default=None,
        description="For tables, one selection per row in order. A non-null selection REPLACES source_chunk_ids for that row; it is not added to the common selection. Include the subject, source header, values AND shared qualifications from other paragraphs that give meaning to the output title/columns. Null entries inherit source_chunk_ids.",
    )
    document: AttachmentDocumentContentV2 | None = Field(
        default=None,
        description="Narrative only; mutually exclusive with record_set. Put narrative and a table in separate claims, preserving both and their source selections.",
    )
    record_set: AttachmentRecordSetV1 | None = Field(
        default=None,
        description="Table only; document must be absent/null. Requires statement_kind and source_type_column on this claim.",
    )
    statement_kind: Literal["fact", "recommendation"] | None = None
    source_type_column: int | None = Field(
        default=None,
        ge=0,
        le=7,
        description="Zero-based index of the source classification column in this record_set. "
        "Its cells contain source labels (原文明确 or 补充建议), not business values. "
        "For columns [批次, 待办, 来源性质], use index 2.",
    )

    def chunks_for_row(self, index: int):
        return (
            self.row_source_chunk_ids[index] if self.row_source_chunk_ids else None
        ) or self.source_chunk_ids

    @model_serializer(mode="wrap")
    def _preserve_legacy_shape(self, handler):
        value = handler(self)
        if self.row_source_chunk_ids is None:
            value.pop("row_source_chunk_ids", None)
        if value.get("record_set") is not None:
            value["record_set"].pop("source_type_column", None)
        return value

    @model_validator(mode="before")
    @classmethod
    def _normalize_document_presentation(cls, value):
        if not isinstance(value, dict) or not isinstance(value.get("document"), dict):
            return value
        value = dict(value)
        document = dict(value["document"])
        slot = document.get("slot")
        implied_kind = {
            "conclusion": "inference",
            "overview": "inference",
            "finding": "fact",
            "recommendation": "recommendation",
        }.get(slot)
        if value.get("statement_kind") is not None:
            accepted = {implied_kind}
            if slot in {"conclusion", "overview"}:
                accepted.add("fact")  # The server still classifies these as inference.
            if value["statement_kind"] not in accepted:
                raise ValueError("document statement kind conflicts with its slot")
            value["statement_kind"] = None
        value["document"] = normalize_attachment_document_presentation(document)
        return value

    @model_validator(mode="after")
    def _unique_sources(self):
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValueError("duplicate attachment source reference")
        if self.source_chunk_ids is not None and len(set(self.source_chunk_ids)) != len(
            self.source_chunk_ids
        ):
            raise ValueError("duplicate attachment source chunk")
        if (self.document is None) == (self.record_set is None):
            present = [
                name for name in ("document", "record_set") if getattr(self, name) is not None
            ]
            raise ValueError(
                "one draft claim requires either document or record_set, never both; "
                f"non-null fields: {present}. If both carry content, split them into two claims and retain "
                "both contents and their source_refs/source_chunk_ids. Keep row_source_chunk_ids, "
                "statement_kind and source_type_column only on the table claim. Do not delete other claims."
            )
        if self.row_source_chunk_ids is not None:
            if self.record_set is None or len(self.row_source_chunk_ids) != len(
                self.record_set.rows
            ):
                raise ValueError("row source selections must align with record_set.rows")
            if any(ids and len(ids) != len(set(ids)) for ids in self.row_source_chunk_ids):
                raise ValueError("duplicate attachment chunk in row source selection")
        if self.document is not None:
            if self.statement_kind is not None or self.source_type_column is not None:
                raise ValueError("document slots own their statement kind")
        else:
            if self.statement_kind is None or self.source_type_column is None:
                missing = [
                    name
                    for name in ("statement_kind", "source_type_column")
                    if getattr(self, name) is None
                ]
                raise ValueError(
                    "record_set requires non-null "
                    + ", ".join(missing)
                    + "; include a source-classification column in columns and every row, "
                    "then set source_type_column to its zero-based index on this claim, not inside record_set. "
                    f"Allowed label/kind pairs: {_RECORD_SOURCE_KINDS}. Preserve the other cells."
                )
            if self.source_type_column >= len(self.record_set.columns):
                raise ValueError("source type column is outside the record")
            if self.record_set.source_type_column not in (None, self.source_type_column):
                raise ValueError("record source type column conflicts with its draft binding")
            supplementary = self.record_set.supplementary_columns
            if supplementary and (
                self.statement_kind != "recommendation" or self.source_type_column in supplementary
            ):
                raise ValueError(
                    "mixed records require recommendation semantics and an original source column"
                )
            labels = (
                set(_RECORD_SOURCE_KINDS)
                if supplementary
                else {
                    label
                    for label, kind in _RECORD_SOURCE_KINDS.items()
                    if kind == self.statement_kind
                }
            )
            if any(row[self.source_type_column] not in labels for row in self.record_set.rows):
                invalid_rows = [
                    index
                    for index, row in enumerate(self.record_set.rows)
                    if row[self.source_type_column] not in labels
                ]
                matching = [
                    index
                    for index in range(len(self.record_set.columns))
                    if index not in supplementary
                    and all(row[index] in labels for row in self.record_set.rows)
                ]
                correction = (
                    f" The existing classification column is at index {matching[0]}; use that index."
                    if len(matching) == 1
                    else " Check the zero-based classification column index. Add a separate classification "
                    "column to the header and each row if absent."
                )
                raise ValueError(
                    "record source labels must match statement kind; "
                    f"source_type_column={self.source_type_column}, row_indices={invalid_rows}, "
                    f"allowed_labels={sorted(labels)}." + correction + " "
                    "Preserve supported data cells and use the label that matches the statement kind."
                )
            object.__setattr__(
                self,
                "record_set",
                self.record_set.model_copy(update={"source_type_column": self.source_type_column}),
            )
        return self


class AttachmentAnalysisDraftV1(ContractModel):
    schema_version: Literal["attachment-analysis-draft.v1"] = "attachment-analysis-draft.v1"
    claims: tuple[AttachmentDraftClaimV1, ...] = Field(
        min_length=1, max_length=22, description=_DRAFT_CLAIMS_DESCRIPTION
    )

    @model_validator(mode="before")
    @classmethod
    def _expand_recommendation_items(cls, value):
        if not isinstance(value, dict) or not isinstance(value.get("claims"), (list, tuple)):
            return value
        expanded = []
        for claim in value["claims"]:
            record = claim.get("record_set") if isinstance(claim, dict) else None
            column = claim.get("source_type_column") if isinstance(claim, dict) else None
            if isinstance(record, dict) and column is None:
                supplementary = record.get("supplementary_columns")
                columns, rows = record.get("columns"), record.get("rows")
                if (
                    isinstance(columns, (list, tuple))
                    and isinstance(rows, (list, tuple))
                    and rows
                    and all(
                        isinstance(row, (list, tuple)) and len(row) == len(columns) for row in rows
                    )
                ):
                    source_columns = [
                        index
                        for index in range(len(columns))
                        if all(
                            isinstance(row[index], str) and row[index] in _RECORD_SOURCE_KINDS
                            for row in rows
                        )
                    ]
                    no_supplementary = (
                        "supplementary_columns" not in record
                        or isinstance(supplementary, (list, tuple))
                        and not supplementary
                    )
                    misplaced = (
                        claim.get("statement_kind") is None
                        and isinstance(supplementary, (list, tuple))
                        and len(supplementary) == 1
                        and type(supplementary[0]) is int
                        and source_columns == list(supplementary)
                    )
                    if len(source_columns) == 1 and (no_supplementary or misplaced):
                        # A unique formal-label column defines only the unverified
                        # source role. Never overwrite a declared column or kind;
                        # existing continuous grouping and verification still apply.
                        column = source_columns[0]
                        if misplaced:
                            record = {
                                key: item
                                for key, item in record.items()
                                if key != "supplementary_columns"
                            }
                        claim = {
                            **claim,
                            "source_type_column": column,
                            "statement_kind": (
                                _RECORD_SOURCE_KINDS[rows[0][column]]
                                if claim.get("statement_kind") is None
                                else claim["statement_kind"]
                            ),
                            "record_set": record,
                        }
            if (
                isinstance(record, dict)
                and not record.get("supplementary_columns")
                and claim.get("statement_kind") in {"fact", "recommendation"}
                and type(column) is int
                and column >= 0
                and isinstance(record.get("rows"), (list, tuple))
                and all(
                    isinstance(row, (list, tuple)) and len(row) > column for row in record["rows"]
                )
            ):
                kinds = _RECORD_SOURCE_KINDS
                labels = [row[column] for row in record["rows"]]
                if all(isinstance(label, str) for label in labels) and set(labels) == set(kinds):
                    # Row labels are explicit; contiguous groups retain every
                    # cell and the original order before independent verification.
                    groups = []
                    selections = claim.get("row_source_chunk_ids")
                    if selections is not None and (
                        not isinstance(selections, (list, tuple)) or len(selections) != len(labels)
                    ):
                        raise ValueError("row source selections must align with record_set.rows")
                    for index, (row, label) in enumerate(zip(record["rows"], labels, strict=True)):
                        kind = kinds[label]
                        if not groups or groups[-1]["statement_kind"] != kind:
                            groups.append(
                                {
                                    **claim,
                                    "statement_kind": kind,
                                    "record_set": {**record, "rows": []},
                                }
                            )
                            if selections is not None:
                                groups[-1]["row_source_chunk_ids"] = []
                        groups[-1]["record_set"]["rows"].append(row)
                        if selections is not None:
                            groups[-1]["row_source_chunk_ids"].append(selections[index])
                    expanded.extend(groups)
                    continue
            document = claim.get("document") if isinstance(claim, dict) else None
            if isinstance(document, dict) and "items" in claim and "items" not in document:
                claim = {**claim, "document": {**document, "items": claim["items"]}}
                claim.pop("items")
                document = claim["document"]
            if isinstance(document, dict) and document.get("slot") == "recommendation":
                items = _outline_items(document.get("items", ()))
                if items:
                    expanded.extend(
                        {**claim, "document": {**document, "items": [item.model_dump()]}}
                        for item in items
                    )
                    continue
            expanded.append(claim)
        return {**value, "claims": expanded}

    @model_validator(mode="after")
    def _slots(self):
        errors = []
        slots = [item.document.slot for item in self.claims if item.document]
        if slots:
            for slot, (minimum, maximum) in _DRAFT_SLOT_LIMITS.items():
                count = slots.count(slot)
                if not minimum <= count <= maximum:
                    errors.append(
                        f"claims[document.slot={slot}]: actual={count}, "
                        f"minimum={minimum}, maximum={maximum}"
                    )
        if errors:
            raise ValueError("draft exceeds attachment claim limits; " + "; ".join(errors))
        return self
