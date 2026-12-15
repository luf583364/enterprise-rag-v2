# Controlled data query v1

Owner-approved scope: `2026-10-19-controlled-data-platform-execution-plan.md`.
The independent application service lives in the existing backend. Agent and BI
share the LF execution, Evidence, Analysis and Delivery chain.

With `FF_V2_SALES_PROVIDER_V1` enabled, monthly sales amount uses the versioned
business endpoint. The DHE execution process needs the endpoint binding, current
authorization and release artifacts. Oracle access belongs to the business-side
publisher. The sales BI consumes structured `detail.code`, `detail.message`
and `detail.request_id` for recognized execution failures and retains support for
existing string errors. [Sales provider contract and operational setup](business_sales_provider_v1.md)

2026-10-20 extension: the owner confirmed the same access pattern for the two
existing monthly logistics metrics. See [the logistics decision](../decisions/2026-10-20-controlled-logistics-data-v1.md).
`POST /api/data/logistics/query` accepts `logistics-data-query.v1`, with
`rule_id=shipment_count|delivery_quantity_total`, and returns `logistics-data-result.v1`.
All other request fields, complete-month bounds, definition binding, authentication,
audit, cancellation and failure rules below apply. Sales and logistics schemas
reject each other's metrics. The logistics source is server-bound to
`logistics_lf_2024_2025`; monthly grouping uses approved actual outbound dates,
and delivery quantity uses tonnes. No raw records or arbitrary filters are added.

`StructuredDataQueryEnvelopeV1.data_query` is the typed union of these explicitly
versioned requests. The service uses the selected metric's subject for both
authorization provenance and evidence requirements. The new endpoint additionally
requires `FF_V2_CONTROLLED_LOGISTICS_DATA_V1`; default false, local intent true.
Existing source/rule restrictions persist after disabling this flag if logistics
rule state, grants or access audit already exists. Source readiness is checked
against the logistics profile and `express_db`, independently of sales.

## Public request

`POST /api/data/sales/query` accepts `sales-data-query.v1`:

```json
{
  "schema_version": "sales-data-query.v1",
  "rule_id": "sales_amount_total",
  "rule_version": "1",
  "definition_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "period_start": "2024-01-01",
  "period_end_exclusive": "2024-04-01",
  "granularity": "month"
}
```

Published rule IDs are `sales_order_count`, `sales_amount_total`, and
`sales_actual_payable_total`. They use the existing single metric-to-query
mapping in `lf_analytics_request.py`. Rule version is `1`; granularity is month.
`definition_hash` must be the current 64-character lowercase SHA-256 value from
the authorized rule directory (the value above is illustrative). The HTTP and
typed service boundaries compare it before execution and before delivery; a
changed definition returns 409. A missing or malformed hash returns 422, so
pre-release clients must refresh with the matching frontend version. The server
does not silently fill in the latest definition for an old client.
The period must contain complete months inside `[2024-01-01, 2026-01-01)`.
The owner confirmed the LF sales currency on 2026-10-19. Current LF amount
selections use metric definition v2 with unit CNY; order counts remain unchanged.
The rule hash includes that exact definition. Legacy v1 evidence and other sources
retain their original units and limitations. This is a currency confirmation,
not a numeric conversion. When present, chart.unit must match all verified series.
Unknown fields, SQL, physical table/source selectors, role/grant claims,
unsupported versions and unsupported dimensions are rejected before execution.

HTTP authentication and the live source/rule authorization boundary remain
mandatory. `admin` is resolved through the existing formal authorization system.
Its username grants nothing. Rule management is separate from data access.

## Routing and authorization

`StructuredDataQueryEnvelopeV1`, schema `structured-data-query-envelope.v1`,
is a distinct server-owned ingress. It binds the typed request to the trusted
actor, authentication session, authorization revision, request/trace IDs and
runtime snapshot. `conversation_context` is exactly null. Its temporary
`ContextPacket` has `session_id=null`, no selected turns and no memory read or
write; the packet revision is request-local zero, not a fabricated chat revision.

The envelope canonical hash covers the full typed selection. Its `raw_query`
is the canonical typed request JSON for trace/display lineage only. No model or
natural-language parser interprets it. The server uses the existing
`AuthorizedScopeService.authorize`, resource authorization decoration and
`RoutePlanValidator`, then submits the resulting `RoutePlan` to the same
`GovernedAnalyticsChatPrimary.run` used by Agent. The explicit semantic selection
is consumed directly when creating `AnalysisDirectiveV2` and the fixed LF
execution plan. The directive and plan remain bound to the request hash, metric,
period, exact profile/source versions, policies and grant.

The strict Artifact registry adds an exact structured-envelope codec. The
existing V4 runtime and InputV2 accept this declared schema in addition to the
legacy query envelope. Legacy V3 state continues to reject the new schema;
arbitrary envelope schemas remain rejected. Existing chat DTOs are unchanged.

Agent Query Routing checks the selected LF sales rule(s) before issuing an
executable plan, using the same current access guard; denied and unavailable
rules have explicit safe terminal messages. Historical analysis still uses its
existing artifact-bound scope guard. No alternate metric or broader source is
selected to get around denial.

Primary ingress checks the same current access guard before execution and before
returning an answer. The governed analytics tool also checks current rule access
before any source preflight/query and after the database returns. This covers
registered report/scheduled consumers that invoke the tool without ordinary
chat ingress. Revocation or disabling fails closed; SQL is never retried using a
different source or relaxed rule. Existing read-only executor, timeout, budgets,
cancellation, schema fingerprint, quality gate and evidence verification remain
in the common execution chain.

Access audit is mandatory at HTTP, Primary and tool boundaries. It records only
actor/rule/request IDs, stage, outcome and authorization revision through the
existing immutable rule audit store. It does not log SQL, credentials or source
rows and does not increment authorization revision. HTTP start and final outcome,
and Primary/tool authorization checks, must fail closed if audit persistence fails.
Current synchronous audit/guard tests pass; actual HTTP audit and asynchronous
execution are covered by the fix-batch tests recorded in the implementation
handoff; actual logged-in API audit acceptance is recorded separately.

Historical ad-hoc sales report reuse also requires the current rule checks: the
coordinator derives rule IDs from the verified historical artifact's typed
`query_specs`, rather than from a newly worded request. Primary forwards its
current access guard to that coordinator. Disabling a rule or revoking its grant
must prevent historical reuse from delivering the same sales facts. This final
compatibility patch has passed its focused historical-access regression.

The same restriction applies to historical Analysis reads and report routing,
through `CurrentHistoricalAnalysisScopeRevalidator`, and to saved V4 standard,
scheduled and ad-hoc reports through the central `ReportArtifactScopeAuthorizer`
used for listing, preview and export. These checks retain the existing artifact
ownership/source scope checks and derive sales rules from the shared verified
artifact helper. The saved-report guard applies this batch's rule set only to an
exact LF sales profile identity in `data_profile_refs`; another source's identically
named metric cannot activate the LF-specific restriction. Missing or unrecognized
lineage in a declared LF historical artifact fails closed. Runtime
wiring retains these guards when persisted rule history exists even after rollout
flags are turned off. The 31-case synchronous integration suite passed before the
last exact-source isolation adjustment; the final focused regression passed seven
cases. The repair batch also passed the historical access suite including HTTP,
the shared service/API/routing suite and seven browser scenarios with mocked APIs.
Real LF read-only source probes passed; authenticated Agent/BI comparison remains
unverified. The dated implementation record distinguishes each evidence level.

## Response

`sales-data-result.v1` contains `request_id`, `trace_id`, rule ID/version/definition hash,
`period_start`, `period_end_exclusive`, `granularity`, `source_id` and
`answer_view: AnswerViewModelV2`. Numeric values, missing states, charts,
tables, cutoff time, limitations and citation identity come from verified
Delivery blocks. The frontend does not recalculate business values or infer
currency. No report generation or chat persistence is required to read data.

## Failure and rollback

Unauthenticated requests are rejected by HTTP authentication. Source/rule denial,
revocation and actor changes return safe denied outcomes. Invalid semantic input
is rejected by the strict schema; unavailable runtime binding and failed quality,
schema or Evidence verification stay explicit failures. Internal query text,
connection information and authorization details are not public errors.

The existing LF closure provider exposes `published_profile(query_id)` for
control-plane metadata. It verifies the same exact profile, binding and quality
gate artifacts as execution, without a database/schema probe and without granting
data access. Missing or invalid metadata makes the data module unavailable; it
must not prevent unrelated RAG startup or remove persisted access restrictions.
Actual execution still requires the current grant and Oracle schema preflight.
Primary runs that blocking preflight in the existing AnyIO worker pool under the
existing execution timeout. A four-slot semaphore stays held until each physical
probe finishes, even when its caller is cancelled; saturation and timeout are
explicit failures. Oracle connection/call limits and read-only checks remain in
the original adapter. This applies to ordinary LF queries and fixed sales reports.

`FF_V2_CONTROLLED_DATA_API_V1` guards the new HTTP/typed entry; disabling it
removes that entry without changing existing chat DTOs. Rule access enforcement
has its independent runtime switch and remains attached to shared LF consumers
when the HTTP entry is disabled, so rollback cannot restore wider old access.
Configuration mirrors and exact local state are maintained in the implementation
handoff. No runtime source or database binding is silently changed by this API.

## Verification

The sales BI page loads only the rule directory on entry and queries business
data after a user action. It has no periodic polling. Focus/visibility checks
revalidate authorization without remounting unchanged charts; denial, changed
definition, failure or timeout clears the result. Backend checks before/after
each execution remain authoritative.

### Optional monthly descriptive statistics

`FF_V2_SALES_BI_SUMMARY_V1` (default false; requires the controlled data API)
extends Analysis only for `structured-data-query-envelope.v1`. The existing
`registered_formula` lineage uses the closed `monthly_summary.*` vocabulary:
mean, peak, low, latest, half_change, latest_change, peak_vs_mean, low_vs_mean,
peak_share, largest_decline.YYYY-MM, quarter.YYYY-Qn and quarter_change.YYYY-Qn.
All calculations bind the same validated full-month period_sum Evidence inputs;
snapshot validation independently derives the complete expected result set and
rejects changes in value, formula, order, unit or Evidence. No response fields,
SSE events or citation mapping change.

The BI renderer uses these metric IDs for its six cards, selects exact existing
source periods for labels, and formats Decimal strings for display. It does not
calculate statistics. Missing comparison formulas mean unavailable, not zero.
Disabling the switch and restarting restores the original period_sum response
and renderer. See [definitions and rollout](../decisions/2026-10-19-sales-bi-monthly-summary-v1.md).

`test_controlled_data_query_service.py` covers strict request fields, all three
semantic metrics, no-memory/no-NLP Routing, actual authorization/validator use,
source denial, hash-bound structured artifacts and LF compilation into the
existing runtime, old V3 rejection, and rule revocation before and after source
execution. Existing QueryEnvelope, AnalysisDirective, LF execution, Artifact and
five-layer tests cover compatibility. Actual source query and browser acceptance
are recorded separately from fake-adjacent-layer tests.
