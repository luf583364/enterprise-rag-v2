# ADR: Context Quality Closure and Controlled Cutover v1

- Date: 2026-07-30
- Status: accepted for local verification
- Owner: human owner
- Contract: `docs/api/context_quality_cutover_v1.md`
- Capability: `context_quality_cutover_v1`

## Context

Context budget observation and atomic Memory/Evidence assembly exist, but the
new assembler has no closed quality comparison, human gate, deterministic
Canary, or Primary rollback boundary. A boolean assembly flag alone cannot
prove quality or safely control traffic.

## Decision

Add one framework-neutral quality/cutover boundary:

```text
paired Legacy/budget-v1 metrics
        -> deterministic quality gate
        -> mandatory owner approval
        -> Shadow | deterministic Canary | approved Primary
        -> Legacy fallback on every blocked/failure state
```

The comparison covers Evidence recall, answer completeness, citation
correctness, and latency. It may consume same-request Shadow measurements or an
auditable paired replay, but both sides must preserve identical governed scope.

The rollout decision is deterministic and payload-free. Canary hashes the
governed subject into 10,000 buckets. It never changes authorization or source
scope. Shadow always delivers Legacy. Canary requires a passed, owner-approved
quality gate. Primary additionally requires explicit Primary approval.

## Runtime boundary

Query Routing computes one rollout decision before Memory selection. The same
decision is passed to Analysis prompt preparation, preventing Memory and
Evidence from selecting different assemblers. The new assembler may be
observed while Legacy remains authoritative.

QueryLog and Trace record safe allocation/use/drop diagnostics. They do not
store raw context or introduce an SSE event. Any missing prerequisite, blocked
gate, invalid configuration, or assembly exception returns to Legacy with an
explicit reason.

## Alternatives rejected

- A single boolean that immediately enables budget assembly: no quality gate or
  deterministic exposure.
- Random Canary assignment: a subject would drift between paths.
- Model-approved promotion: business quality approval belongs to the owner.
- A second RAG pipeline or LangGraph migration: outside the frozen three-step
  scope.
- Raw prompt/answer capture in ordinary Trace: violates the safe observability
  boundary.

## Rollback

Set `FF_V2_CONTEXT_QUALITY_CUTOVER=false`, revoke the gate/Primary approval, or
set the mode to `shadow`, then restart the API. Legacy remains present in every
mode. No data-control flag can be bypassed.

## Acceptance

Tests must cover metric gates, paired lineage, deterministic buckets,
Shadow/Canary/Primary, missing approval, prerequisite failure, runtime assembly
failure, safe Trace fields, configuration mirrors, frontend diagnostics, and
Legacy rollback compatibility.
