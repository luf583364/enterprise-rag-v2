"""Typed attachment records inside Analysis; verified values use the existing Delivery contract."""

from __future__ import annotations

import json
from typing import Annotated, Literal, Protocol, runtime_checkable

from pydantic import Field, model_serializer, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV1
from app.domain.agent_run.analysis_verification import AnalysisVerificationResultV2
from app.domain.agent_run.analysis_output import (
    VerifiedDataViewV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataCellV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, ContractId, NonEmptyStr


class AttachmentRecordSetV1(ContractModel):
    title: NonEmptyStr
    columns: tuple[NonEmptyStr, ...] = Field(min_length=2, max_length=8)
    rows: tuple[tuple[NonEmptyStr, ...], ...] = Field(min_length=1)
    supplementary_columns: tuple[Annotated[int, Field(strict=True, ge=0, le=7)], ...] = Field(
        default=(), max_length=8
    )
    source_type_column: SkipJsonSchema[int | None] = Field(default=None, strict=True, ge=0, le=7)

    @model_serializer(mode="wrap")
    def _omit_unspecified_source_column(self, handler):
        value = handler(self)
        if self.source_type_column is None:
            value.pop("source_type_column", None)
        return value

    @model_validator(mode="after")
    def _rectangular(self):
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("attachment record columns must be unique")
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("attachment records must be rectangular")
        if self.source_type_column is not None and self.source_type_column >= len(self.columns):
            raise ValueError("source type column is outside the record")
        if len(set(self.supplementary_columns)) != len(self.supplementary_columns) or any(
            index >= len(self.columns) for index in self.supplementary_columns
        ):
            raise ValueError("supplementary column indices must be unique and in range")
        if any(
            not row[index].startswith("补充建议：") or not row[index][len("补充建议：") :].strip()
            for row in self.rows
            for index in self.supplementary_columns
        ):
            raise ValueError(
                "supplementary cells require an explicit advice prefix and nonempty content"
            )
        if len(self.claim_text) > 16_000:
            raise ValueError("attachment record set exceeds Claim text budget")
        return self

    @property
    def claim_text(self) -> str:
        # Verification sees the full field/value association, not disconnected cells.
        return json.dumps(
            self.model_dump(
                exclude={"supplementary_columns"} if not self.supplementary_columns else set()
            ),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )


class AttachmentRecordCandidateV1(ContractModel):
    claim_id: ContractId
    record_set: AttachmentRecordSetV1


class AttachmentDocumentProposalV1(ContractModel):
    schema_version: Literal["attachment-document-proposal.v1"] = "attachment-document-proposal.v1"
    candidates: AnalysisCandidateSetV1
    records: tuple[AttachmentRecordCandidateV1, ...] = ()

    @model_validator(mode="after")
    def _closed(self):
        claims = {claim.claim_id: claim for claim in self.candidates.claims}
        if len({record.claim_id for record in self.records}) != len(self.records):
            raise ValueError("duplicate attachment record binding")
        for record in self.records:
            claim = claims.get(record.claim_id)
            if (
                claim is None
                or claim.statement_kind not in {"fact", "recommendation"}
                or (
                    claim.statement_kind == "recommendation"
                    and claim.verification_mode != "premise_bound_interpretation"
                )
                or claim.text != record.record_set.claim_text
            ):
                raise ValueError(
                    "attachment record metadata must match its complete candidate Claim"
                )
        return self


@runtime_checkable
class AttachmentDocumentStrategyPort(Protocol):
    def propose_document(self, analysis_input: AnalysisInputV1) -> AttachmentDocumentProposalV1: ...


def verified_attachment_record_views(
    proposal: AttachmentDocumentProposalV1,
    verification: AnalysisVerificationResultV2,
) -> tuple[VerifiedDataViewV1, ...]:
    if (
        verification.candidate_set_hash != proposal.candidates.candidate_set_hash
        or verification.analysis_input_hash != proposal.candidates.analysis_input_hash
    ):
        raise ValueError("attachment record verification must bind the proposal and Analysis input")
    accepted = {claim.claim_id: claim for claim in verification.verified_claims}
    views = []
    for record in proposal.records:
        claim = accepted.get(record.claim_id)
        if claim is None:
            continue
        if (
            claim.text != record.record_set.claim_text
            or claim.verification_reason_code != "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
        ):
            raise ValueError("attachment records require independent semantic verification")
        evidence_ids = tuple(ref.evidence_id for ref in claim.evidence_refs)
        if not evidence_ids:
            raise ValueError("verified attachment records require Evidence")
        data = record.record_set
        columns = tuple(
            VerifiedDataColumnV1(
                column_id=f"column-{index}",
                semantic_field_id=f"attachment.record.column.{index}",
                label_key=label,
                value_type="string",
                sensitivity="internal",
            )
            for index, label in enumerate(data.columns)
        )
        views.append(
            VerifiedDataViewV1.create(
                data_view_id=f"attachment-records-{canonical_sha256(record)[:24]}",
                kind="record_set",
                title_key=data.title,
                subject_refs=claim.scope.subject_refs,
                columns=columns,
                rows=tuple(
                    VerifiedDataRowV1(
                        row_id=f"row-{index}",
                        cells=tuple(
                            VerifiedDataCellV1(
                                column_id=column.column_id,
                                value=value,
                                status="supported",
                                evidence_ids=evidence_ids,
                            )
                            for column, value in zip(columns, row, strict=True)
                        ),
                    )
                    for index, row in enumerate(data.rows)
                ),
            )
        )
    grouped = {}
    pages = {}
    for view in views:
        table = (
            view.title_key,
            tuple(column.label_key for column in view.columns),
            tuple(sorted(view.subject_refs)),
        )
        key = (table, pages.get(table, 0))
        previous = grouped.get(key)
        if previous is not None and len(previous.rows) + len(view.rows) > 32:
            pages[table] = key[1] + 1
            key = (table, pages[table])
            previous = None
        if previous is None:
            grouped[key] = view
            continue
        values = previous.model_dump(exclude={"schema_version", "content_hash"})
        values.update(
            data_view_id=f"attachment-records-{canonical_sha256([previous.data_view_id, view.data_view_id])[:24]}",
            subject_refs=tuple(dict.fromkeys((*previous.subject_refs, *view.subject_refs))),
            rows=tuple(
                row.model_copy(update={"row_id": f"row-{index}"})
                for index, row in enumerate((*previous.rows, *view.rows))
            ),
        )
        grouped[key] = VerifiedDataViewV1.create(**values)
    return tuple(grouped.values())


def attachment_record_from_view(view: VerifiedDataViewV1) -> AttachmentRecordSetV1 | None:
    """Recognize the declared record shape, preserving every verified field and row."""
    if (
        view.kind != "record_set"
        or not view.rows
        or any(
            column.semantic_field_id != f"attachment.record.column.{index}"
            for index, column in enumerate(view.columns)
        )
    ):
        return None
    rows = []
    for row in view.rows:
        by_column = {cell.column_id: cell for cell in row.cells}
        cells = [by_column[column.column_id] for column in view.columns]
        if any(cell.status != "supported" or not isinstance(cell.value, str) for cell in cells):
            return None
        rows.append(tuple(cell.value for cell in cells))
    return AttachmentRecordSetV1(
        title=view.title_key, columns=tuple(c.label_key for c in view.columns), rows=tuple(rows)
    )
