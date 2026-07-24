# Analysis Shadow Comparison v1

## Purpose

`analysis-shadow-comparison.v1` is an administrator-facing diagnostic contract
for the passive Evidence -> Analysis rollout. It does not replace the Legacy
answer, authorize data access, invoke a capability or become an answer DTO.

The runtime consumes the same already-authorized capability result as EE-13:

`GovernedEvidenceBundle + EvidenceSufficiencyDecision + AnalysisDirective`

and records the deterministic Analysis stages:

`directive -> handoff -> candidate -> verification -> snapshot`.

When `FF_V2_ANALYSIS_DIRECTIVE_V1=true`, `directive.source` is `routing` and
the record exposes only the safe Directive projection needed to compare
Routing intent with Evidence coverage. Older Routing output may use the
explicit `legacy_fallback` source. A formal `clarify` or `rejected` decision
must not fall back.

## API

All endpoints require administrator identity and
`FF_V2_ANALYSIS_SHADOW_V1=true`.

- `GET /api/admin/analysis-shadow-comparisons/summary`
- `GET /api/admin/analysis-shadow-comparisons`
- `GET /api/admin/analysis-shadow-comparisons/{comparison_id}`
- `POST /api/admin/analysis-shadow-comparisons/maintenance/purge-expired`

List filters:

- `verdict`
- `analysis_kind`
- `capability_id`
- `page`
- `page_size`

## Safety boundary

The Analysis Shadow:

- never accepts a database/vector/tool/provider object;
- never invokes a source or reads conversation memory;
- never expands `ScopeGrant`;
- never replaces Legacy answer, citations or SSE;
- persists only admitted, answer-facing verified output and safe control
  projections;
- does not persist SQL, credentials, raw unrestricted rows, prompts or rejected
  Evidence payloads.

The `VerifiedAnalysisSnapshotV2` included in the administrator detail response
is a debugging structure, not a Delivery answer.

The console correlates the record with the existing sanitized Query Log by
`request_id` and presents the Legacy `answer_preview` beside the verified
Shadow output. Query Log and Analysis Shadow have independent retention; a
missing Legacy preview is shown as unavailable and never hides or changes the
Shadow record.

## Verdicts

- `shadow_verified`
- `shadow_verified_with_limitations`
- `routing_gap`
- `evidence_gap`
- `analysis_gap`
- `budget_exceeded`
- `not_comparable`
- `shadow_error`

These verdicts identify the boundary where the run stopped. They are not an
automatic human quality label and never enter train/evaluation data.
Unexpected Analysis-stage exceptions are reduced to
`ANALYSIS_SHADOW_UNEXPECTED_FAILURE`; provider messages and exception details
do not enter the administrator contract.

## LangGraph compatibility

Every stage consumes and emits versioned framework-neutral contracts.
Request-local full Evidence is not a checkpoint DTO. A future graph runtime
should checkpoint only the existing handoff/analysis state projections and
artifact hashes, then resolve full authorized artifacts through the
orchestrator's request-local artifact boundary.
