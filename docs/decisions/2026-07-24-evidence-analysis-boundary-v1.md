# ADR: Evidence → Analysis versioned boundary v1

## Status

Accepted for contract implementation on 2026-07-24. Runtime handoff, Shadow
execution, authoritative cutover, and Legacy removal are not approved by this
decision and require later owner-gated batches.

The Evidence → Analysis contract remains accepted. Its runtime-layer context
was updated on 2026-07-26 by
`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`, which promotes Delivery
to a formal fifth layer without changing this boundary's contract semantics.

## Context

The repository currently contains three Evidence-era shapes:

- `EvidencePack`, consumed by the authoritative Legacy RAG answer path;
- `EvidenceBundle`, consumed by the early Claims/Verified Snapshot seam;
- `GovernedEvidenceBundle`, produced by the versioned Execution → Evidence
  contracts and sufficiency loop.

The authoritative `AnswerService` still accepts `EvidencePack` and asks a
generator to compose final text directly. The existing
`VerifiedSnapshotBuilder` accepts the older `EvidenceBundle`. Neither path is
the approved target boundary:

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

This mismatch makes multi-subject coverage, conflict handling, partial
Evidence, Claim verification, and Citation lineage difficult to enforce at one
stable point.

## Decision

The future ordinary-data boundary into Analysis is:

```text
GovernedEvidenceBundle v1
+ EvidenceSufficiencyDecision v1
+ AnalysisDirective v1
+ AnalysisBudget v1
-> AnalysisInput v1
```

The future immutable Analysis output is
`VerifiedAnalysisSnapshot v2`. The v2 name is intentional: the repository
already contains a `vas-v1` object with a materially different and looser
shape. That contract will not be silently changed.

Batch 1 adds contracts and contract tests only. It does not invoke Analysis,
change the authoritative chat path, add a feature flag, modify SSE, or remove a
Legacy DTO.

## Boundary ownership

### Evidence owns

- candidate admission and data classification;
- provenance and freshness assessment;
- deduplication and conflict detection;
- requirement and subject coverage;
- immutable Bundle revisions;
- sufficiency and bounded-Delta decisions;
- stable Evidence identity and citation locators.

Evidence does not create Claims, calculations, comparisons, recommendations,
answer prose, charts, or reports.

### Analysis owns

- strategy selection from a typed directive;
- candidate and verified Claims;
- calculation lineage;
- explicit comparison matrices;
- inference/recommendation classification;
- limitations derived from the handed-off decision and Evidence;
- the immutable Verified Analysis Snapshot.

Analysis does not access a database, vector store, retrieval service, tool,
provider, customer adapter, or conversation memory. It cannot broaden
authorized scope or request an unbounded retry.

### Delivery owns

Delivery later renders a Verified Analysis Snapshot into the existing answer,
table, chart, report, and SSE shapes. Citation locators remain owned by
Evidence; Analysis stores Evidence references, not a second citation mapping.

## Handoff rules

An `AnalysisInputV1` is valid only when all of the following hold:

1. Bundle ID, revision, ref, and hash match the embedded sealed Bundle.
2. The Sufficiency Decision points to the same Bundle revision and hash.
3. Request, Plan, ScopeGrant, and Runtime refs match the Bundle.
4. The decision outcome is `sufficient` or `stop_with_limitations`.
5. `delta_required` and `refused` never enter Analysis.
6. A limited handoff carries explicit, unique limitations.
7. The handoff occurs after the decision and before ScopeGrant expiry.
8. Every comparison subject is declared by the sealed Evidence requirements.
9. Unknown fields are rejected and all contracts are immutable.

The contract contains no field for SQL, DSN, physical table names, vector
collections, provider clients, unrestricted backend rows, Tool objects, or
arbitrary metadata.

## Claims and comparisons

Verified Claims are separated into:

- fact;
- calculation;
- comparison;
- inference;
- recommendation.

Every Verified Claim has at least one exact Evidence reference. Calculation
Claims also have a declared calculation lineage.

A comparison matrix is a closed grid:

```text
requested subjects × requested dimensions
```

Every grid cell must exist and be classified as `supported`, `missing`, or
`conflicted`. Missing subjects are therefore explicit data, not silently
dropped output. Each supported cell carries its Evidence IDs; a conflicted cell
requires multiple Evidence refs and cannot carry one definitive value.

## Hash and lineage

- Analysis Input exposes a deterministic `analysis_input_hash`.
- Verified Analysis Snapshot content is hashed over the complete v2 payload.
- Snapshot Claim, calculation, and comparison references must resolve to the
  snapshot's declared Evidence references.
- The snapshot preserves Request, Plan, Evidence Bundle, Sufficiency Decision,
  and Directive lineage.

Ordinary Trace projections may store refs, hashes, counts, status, duration,
and safe reason codes only. Evidence text and business values remain outside
ordinary logs.

## Compatibility and migration

The migration is additive:

1. Batch 1: contracts and documentation only.
2. Batch 2: pure Evidence → Analysis handoff service, portable state projection,
   and disposable current-runtime adapter.
3. Later batch: Analysis strategies and ClaimVerifier v2.
4. Later batch: passive Shadow comparison using one already-authorized result.
5. Later owner gate: capability-by-capability Primary cutover.
6. Final owner gate: Legacy path removal.

Until the Primary gate, the existing `EvidencePack -> AnswerService` path
remains authoritative. No Batch 1 or Batch 2 object is injected into the chat
path.

## Feature flags

Batch 1 adds no runtime capability and therefore adds no flag. The first batch
that wires executable Analysis must introduce a real default-off
`FF_V2_ANALYSIS_PIPELINE_V1` boundary, root/example/YAML mirrors, enabled and
disabled tests, a Shadow mode, and a proven Legacy rollback.

No flag may bypass authorization, ScopeGrant checks, admission, sufficiency,
Claim verification, or Citation correspondence.

## Failure semantics

| Failure | Result |
|---|---|
| Bundle or Decision ref/hash mismatch | Reject handoff |
| Request/Plan/ScopeGrant/Runtime mismatch | Reject handoff |
| ScopeGrant expired | Reject handoff |
| `delta_required` | Return to bounded Execution/Evidence loop |
| `refused` | Preserve refusal; do not invoke Analysis |
| Limited Evidence without limitations | Reject handoff |
| Missing comparison cell | Represent as typed `missing`, never omit |
| Conflicting comparison cell | Preserve refs; block definitive value |
| Claim references absent Evidence | Reject snapshot |
| Snapshot content hash mismatch | Reject snapshot |

## Non-functional requirements

- **Security:** Analysis has no data-access dependency and cannot expand scope.
- **Auditability:** every boundary object is frozen, versioned, and hashable.
- **Determinism:** comparison completeness and reference closure are enforced
  without model judgment.
- **Compatibility:** the Legacy answer/SSE/Citation path is unchanged in Batch
  1.
- **Performance:** contract validation is local and bounded; later model work
  receives an explicit duration, Claim, cell, and output-token budget.
- **Operability:** future Shadow/Primary stages must expose safe per-stage
  latency, status, reason code, budget, and rollback state.

## Alternatives considered

### Extend `EvidencePack`

Rejected. `EvidencePack` is retrieval-oriented, lacks immutable revision,
ScopeGrant, coverage, conflict, and sufficiency bindings, and would preserve a
monolithic RAG path.

### Change the existing `VerifiedAnalysisSnapshot` in place

Rejected. Its loose `dict` projections and Legacy `EvidenceBundle` dependency
have different semantics. In-place change would be a silent contract break.

### Put output intent into `GovernedEvidenceBundle`

Rejected. Presentation and analysis intent are not Evidence responsibilities.
They enter through the separate `AnalysisDirective`.

### Let Analysis retry retrieval

Rejected. Evidence may issue one typed bounded requirement to Execution;
Analysis cannot create a hidden retrieval path.

## References

- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- `docs/decisions/2026-07-22-execution-evidence-runtime-v1.md`
- `docs/api/evidence_bundle_v1.md`
- `docs/api/evidence_sufficiency_delta_v1.md`
- `docs/api/analysis_input_v1.md`
- `docs/api/analysis_handoff_v1.md`
- `docs/api/verified_analysis_snapshot_v2.md`
- `docs/decisions/2026-07-24-analysis-handoff-runtime-neutral-v1.md`
