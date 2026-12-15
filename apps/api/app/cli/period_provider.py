"""Serve the latest authorized daily business publication through the shared mTLS listener."""

import json
import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from uuid import uuid4

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from app.domain.analytics.period_dataset import (
    PERIOD_RULES,
    Hash,
    PeriodBucket,
    PeriodDataset,
    PeriodDelegation,
    PeriodObservation,
    PeriodReceipt,
    PeriodProviderRequest,
    publication_scope,
)
from app.domain.analytics.sales_provider import SalesProviderError
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.infrastructure.db.sales_provider import verify_delegation


class PublicationGrant(ContractModel):
    scope_hash: Hash
    exact_selection_hash: Hash | None = None
    actor_id: ContractId
    source_id: ContractId
    valid_until: AwareDatetime
    publication: Path | None = None
    whole_source_oracle: bool = False
    coverage_start: date | None = None
    coverage_end_exclusive: date | None = None

    @model_validator(mode="after")
    def _one_source(self):
        if self.whole_source_oracle:
            if (
                self.publication is not None
                or self.coverage_start is None
                or self.coverage_end_exclusive is None
                or self.coverage_start >= self.coverage_end_exclusive
            ):
                raise ValueError("live binding requires a confirmed coverage window")
        elif self.publication is None:
            raise ValueError("missing daily publication")
        return self


class DailyPublication(ContractModel):
    schema_version: str = Field(pattern=r"^period-publication\.v1$")
    scope_hash: Hash
    data_as_of: AwareDatetime
    unit: str
    days: tuple[PeriodBucket, ...]


def selected_dataset(publication, query):
    available = {bucket.start: bucket for bucket in publication.days}
    if len(available) != len(publication.days):
        raise ValueError("duplicate publication day")
    cursor = query.period_start
    buckets = []
    with localcontext() as ctx:
        ctx.prec = 64
        while cursor < query.period_end_exclusive:
            start = cursor
            end = (
                (start.replace(day=28) + timedelta(days=4)).replace(day=1)
                if query.granularity == "month"
                else start + timedelta(days=1)
            )
            amounts, counts = {}, {}
            while cursor < end:
                if cursor not in available:
                    raise SalesProviderError("PERIOD_OUTSIDE_COVERAGE", status=422)
                next_day = cursor + timedelta(days=1)
                daily = query.model_copy(
                    update={
                        "period_start": cursor,
                        "period_end_exclusive": next_day,
                        "granularity": "day",
                    }
                )
                (bucket,) = (
                    PeriodDataset(unit=publication.unit, buckets=(available[cursor],))
                    .normalized(daily)
                    .buckets
                )
                for row in bucket.rows:
                    amounts[row.grade] = amounts.get(row.grade, 0) + Decimal(row.value)
                    if row.shipments is not None:
                        counts[row.grade] = counts.get(row.grade, 0) + row.shipments
                cursor = next_day
            rows = tuple(
                PeriodObservation(
                    grade=grade, value=format(value, "f"), shipments=counts.get(grade)
                )
                for grade, value in amounts.items()
            )
            buckets.append(PeriodBucket(start=start, rows=rows))
    return PeriodDataset(unit=publication.unit, buckets=tuple(buckets)).normalized(query)


class BusinessPeriodService:
    def __init__(self, grants_file: Path, key):
        self.grants_file = grants_file
        self.key = key

    def authorize(self, selection, scope, now):
        grants = TypeAdapter(list[PublicationGrant]).validate_json(self.grants_file.read_bytes())
        matches = [
            g
            for g in grants
            if g.scope_hash == scope
            and g.actor_id == selection["actor_id"]
            and g.source_id == selection["source_id"]
            and g.valid_until > now
        ]
        if not matches:
            raise SalesProviderError("ACCESS_DENIED", status=403)
        key = canonical_sha256(selection)
        query = selection["query"]
        eligible = [
            g
            for g in matches
            if g.exact_selection_hash in (None, key)
            and (
                not g.whole_source_oracle
                or g.coverage_start.isoformat() <= query["period_start"]
                and query["period_end_exclusive"] <= g.coverage_end_exclusive.isoformat()
            )
        ]
        if not eligible:
            raise SalesProviderError("PERIOD_OUTSIDE_COVERAGE", status=422)
        if len(eligible) != 1:
            raise SalesProviderError("ACCESS_DENIED", status=403)
        return eligible[0]

    def query(self, headers, raw, peer_der):
        now = datetime.now(UTC)
        prefix, _, token = headers.get("Authorization", "").partition(" ")
        if prefix != "Bearer":
            raise SalesProviderError("INVALID_CREDENTIAL", status=401)
        claim = verify_delegation(token, self.key, peer_der, now, claim_type=PeriodDelegation)
        payload = json.loads(raw)
        if canonical_sha256(payload) != claim.body_hash:
            raise SalesProviderError("ACCESS_DENIED", status=403)
        wire = PeriodProviderRequest.model_validate(payload)
        selection = wire.selection.model_dump(mode="json")
        key = canonical_sha256(selection)
        query = wire.selection.query
        if (
            payload["schema_version"] != "period-query.v1"
            or key != payload["selection_hash"]
            or headers.get("X-Request-ID") != payload["request_id"]
            or TypeAdapter(AwareDatetime).validate_python(payload["expires_at"]) != claim.expires_at
            or selection["source_id"] != PERIOD_RULES[query.rule_id][1]
        ):
            raise SalesProviderError("INVALID_REQUEST", status=400)
        scope = publication_scope(selection)
        grant = self.authorize(selection, scope, now)
        if grant.whole_source_oracle:
            from app.infrastructure.db.oracle_period_provider import read_live_period

            try:
                data, data_as_of = read_live_period(
                    query, selection, grant, payload["request_id"], claim.expires_at
                )
            except SalesProviderError:
                raise
            except Exception as exc:
                # Keep bind values, connection strings and driver messages out of logs.
                logging.getLogger(__name__).warning(
                    "Period Oracle read failed: rule=%s request_id=%s error_type=%s",
                    query.rule_id,
                    payload["request_id"],
                    type(exc).__name__,
                )
                raise SalesProviderError("SERVICE_UNAVAILABLE", status=503) from None
        else:
            publication = DailyPublication.model_validate_json(grant.publication.read_bytes())
            if publication.scope_hash != scope or publication.data_as_of > now:
                raise SalesProviderError("DEFINITION_CHANGED", status=409)
            data = selected_dataset(publication, query)
            data_as_of = publication.data_as_of
        digest = canonical_sha256(data)
        version = canonical_sha256({"scope": scope, "content": digest})
        unchanged = payload.get("known_hash") == digest and payload.get("known_version") == version
        finished = datetime.now(UTC)
        if finished >= claim.expires_at:
            raise SalesProviderError("PROVIDER_QUERY_TIMEOUT", status=504)
        if self.authorize(selection, scope, finished) != grant:
            raise SalesProviderError("ACCESS_DENIED", status=403)
        return PeriodReceipt(
            schema_version="period-receipt.v1",
            request_id=payload["request_id"],
            receipt_id=uuid4().hex,
            selection_hash=key,
            data_version=version,
            data_as_of=data_as_of,
            content_hash=digest,
            outcome="unchanged" if unchanged else "full",
            data=None if unchanged else data,
        )
