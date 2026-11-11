"""Approved logical relations over typed results; no field inference or data access."""

from collections import defaultdict
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import BusinessRecordsPayload
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr


class ResultRelationV1(ContractModel):
    schema_version: Literal["result-relation.v1"] = "result-relation.v1"
    relation_id: NonEmptyStr
    version: NonEmptyStr
    status: Literal["candidate", "approved", "disabled"] = "candidate"
    approval_ref: NonEmptyStr
    source_capability: NonEmptyStr
    target_capability: NonEmptyStr
    entity_namespace: NonEmptyStr
    source_fields: tuple[NonEmptyStr, ...] = Field(min_length=1)
    target_fields: tuple[NonEmptyStr, ...] = Field(min_length=1)
    source_grain: tuple[NonEmptyStr, ...] = Field(min_length=1)
    target_grain: tuple[NonEmptyStr, ...] = Field(min_length=1)
    cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"]
    max_keys: int = Field(ge=1, le=1000)

    @model_validator(mode="after")
    def _keys(self):
        if len(self.source_fields) != len(self.target_fields) or any(
            len(values) != len(set(values))
            for values in (
                self.source_fields,
                self.target_fields,
                self.source_grain,
                self.target_grain,
            )
        ):
            raise ValueError("RELATION_KEY_SCHEMA_INVALID")
        return self

    @property
    def content_hash(self):
        return canonical_sha256(self)


class ResultRelationProofV1(ContractModel):
    schema_version: Literal["result-relation-proof.v1"] = "result-relation-proof.v1"
    relation: ResultRelationV1
    source_goal_id: NonEmptyStr
    source_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    record_links: tuple[tuple[NonEmptyStr, tuple[NonEmptyStr, ...]], ...]


def select_result_relation(relations, source_capability, target_capability):
    matches = [
        r
        for r in relations
        if r.status == "approved"
        and r.source_capability == source_capability
        and r.target_capability == target_capability
    ]
    if len(matches) != 1:
        raise ValueError("RELATION_AMBIGUOUS" if matches else "RELATION_NOT_APPROVED")
    return matches[0]


def record_key(values, fields):
    # No coercion, case folding or alias matching at a database join boundary.
    key = tuple(values.get(field) for field in fields)
    if any(
        type(value) not in {str, int} or isinstance(value, str) and not value.strip()
        for value in key
    ):
        raise ValueError("RELATION_KEY_MISSING")
    return key


def relation_inputs(relation: ResultRelationV1, payload: BusinessRecordsPayload):
    """Deduplicate query keys while retaining the records that established each key."""
    if relation.status != "approved" or not isinstance(payload, BusinessRecordsPayload):
        raise ValueError("RELATION_NOT_APPROVED")
    if not set(relation.source_fields + relation.source_grain) <= set(payload.columns):
        raise ValueError("RELATION_SOURCE_SCHEMA_MISMATCH")
    keys, grains = {}, {}
    for record in payload.records:
        key = record_key(record.values, relation.source_fields)
        grain = record_key(record.values, relation.source_grain)
        if grain in grains and grains[grain] != record.values:
            raise ValueError("RELATION_SOURCE_IDENTITY_CONFLICT")
        grains[grain] = record.values
        keys.setdefault(key, []).append(record.record_id)
    if len(keys) > relation.max_keys:
        raise ValueError("RELATION_KEY_LIMIT")
    return {key: tuple(refs) for key, refs in keys.items()}


def verify_relation_result(relation, source, target):
    """Return record-ID links, preserving unmatched source records and both grains."""
    keys = relation_inputs(relation, source)
    if not set(relation.target_fields + relation.target_grain) <= set(target.columns):
        raise ValueError("RELATION_TARGET_SCHEMA_MISMATCH")
    matches, target_grains = defaultdict(list), {}
    for record in target.records:
        key = record_key(record.values, relation.target_fields)
        grain = record_key(record.values, relation.target_grain)
        if key not in keys:
            raise ValueError("RELATION_RESULT_OUTSIDE_INPUT")
        if grain in target_grains and target_grains[grain] != record.values:
            raise ValueError("RELATION_TARGET_IDENTITY_CONFLICT")
        target_grains[grain] = record.values
        matches[key].append(record.record_id)
    for key in keys:
        left = {
            record_key(r.values, relation.source_grain)
            for r in source.records
            if record_key(r.values, relation.source_fields) == key
        }
        right = {
            record_key(r.values, relation.target_grain)
            for r in target.records
            if record_key(r.values, relation.target_fields) == key
        }
        if (relation.cardinality in {"one_to_one", "one_to_many"} and len(left) > 1) or (
            relation.cardinality in {"one_to_one", "many_to_one"} and len(right) > 1
        ):
            raise ValueError("RELATION_CARDINALITY_VIOLATION")
    return tuple(
        (row.record_id, tuple(matches[record_key(row.values, relation.source_fields)]))
        for row in source.records
    )
