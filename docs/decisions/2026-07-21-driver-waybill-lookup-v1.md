# Driver Waybill Lookup v1

## Status

Accepted for local verification on 2026-07-21. Customer production activation
still requires owner review of the customer-specific binding.

## Context

Users need to ask for a driver's waybill records in natural language. The
configured Oracle metadata confirms `EXPUSER.EP_EXPRESSORDER` contains
`DRIVERNAME`, `DRIVERCARNUMBER`, `DRIVERTEL` and `DRIVERIDCARD`. An unrestricted
query or an LLM-generated SQL statement would violate the governed-query and
data-control requirements.

## Decision

Register `express_by_driver` as a governed, exact-name query. Query Routing
extracts the driver name as a deterministic business identifier; the existing
`business.order.lookup` Goal and RoutePlan DB adapter remain the single main
chain. Execution binds `driver_name` as a parameter and returns at most 50 rows
ordered by creation time.

The result allowlist includes waybill number, related order, governed status,
timestamps, driver name, vehicle plate, carrier and destination. Driver phone
and ID-card fields are deliberately excluded from SQL and result contracts.
Only `system`, `admin` and `logistics` roles may execute the query. Audit stores
the slot key, query ID, outcome, row count and release ID, never the driver name.

The independent runtime gate is `FF_V2_DRIVER_WAYBILL_LOOKUP_V1`. Disabled mode
refuses before database execution and preserves every existing order/waybill-ID
query.

## Consequences

### Positive

- Natural-language driver lookup is deterministic and parameterized.
- Sensitive phone and ID-card values never enter the result DTO.
- The operation remains visible in the existing query, audit and release trace.
- Customer onboarding changes bindings/catalog metadata, not orchestration.

### Negative

- Exact names may match more than one physical driver; V1 returns all exact-name
  matches with vehicle plates and does not claim a unique identity.
- Date filtering for driver records requires a separate approved query shape;
  V1 will not silently ignore an additional date constraint.

## Alternatives considered

- Free-form SQL generation was rejected because it cannot guarantee field,
  table, row-limit or role boundaries.
- Fuzzy name search was rejected because it can mix people and broaden scope.
- Returning phone/ID fields and masking in the browser was rejected because
  sensitive values should not leave the governed backend boundary.
