# ADR: Four-layer runtime and RAGFlow capability alignment

> **SUPERSEDED FOR RUNTIME DECOMPOSITION — DO NOT USE AS THE CURRENT LAYER
> COUNT.** Since 2026-07-26, the authoritative runtime is
> `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`. See
> [`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](2026-07-26-five-layer-runtime-delivery-boundary-v1.md).
> This file remains a historical decision and a source for the unaffected
> control-plane, adapter, failure, and rollout principles only.

## Status

Accepted for contract design on 2026-07-20. Superseded on 2026-07-26 **only in
runtime layer decomposition and Delivery ownership** by
`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`.

The Query Routing, Execution, Evidence, control-plane, RAGFlow capability,
customer-adapter, failure, and rollout decisions in this ADR remain valid.
New work must use the five-layer chain. Runtime implementation and rollout
remain subject to feature flags, regression gates, and owner approval.

## Context

The product is evolving from a fixed knowledge-QA, descriptive-analysis, and
report-generation flow into a private, governed business-analysis assistant.
The owner requires one stable main chain, modular capability management, safe
customer-database integration, and the ability to add or remove capabilities
without changing unrelated modules.

RAGFlow v0.26.4 was reviewed as a capability reference from user query through
retrieval, answer generation, citation handling, and delivery. RAGFlow is not a
target architecture to copy. Its useful retrieval and citation patterns must be
adapted to this product's stronger authorization, evidence, and audit
requirements.

## Historical decision (superseded layer decomposition)

The decision made on 2026-07-20 was to adopt one four-layer runtime. This layer
count and the combined Analysis/Delivery ownership are no longer current:

```text
Query Routing -> Execution -> Evidence -> Analysis/Delivery
```

Cross-cutting controls apply at every transition:

```text
Authentication / RBAC / Capability Allowlist / Source-Entity Binding
Row Policy / Field Policy / Read-only Enforcement / Budget / Audit / Trace
Runtime Data Profile / Customer Adapter Contract
```

The following owner decisions are frozen:

1. Query Routing may emit multiple atomic `Goal` values, but Execution alone
   decides whether the request needs a single call or a composite DAG.
2. Evidence may request a bounded delta replan. The customer-pilot default is
   at most one delta replan; open-ended agent loops are forbidden.
3. Every Evidence Bundle is an immutable, versioned snapshot. A delta replan
   creates a new revision and never mutates the previous revision.
4. Every final output, including ordinary RAG QA, passes through Analysis.
5. Analysis uses Claims First: candidate claims are structured and verified
   against evidence before final prose, tables, charts, or reports are composed.
6. Short-term conversation memory is read once in Query Routing. Retrieval and
   downstream modules consume the resulting context packet and do not create a
   second memory mechanism.
7. The core architecture and standard business contracts are identical for
   every customer. Database/API/ERP differences live only in adapters selected
   by a server-side Runtime Data Profile.
8. Server-side `SessionMessageStore` is the authoritative short-term-memory
   source. Client `history[]` remains a feature-flagged migration adapter until
   compatibility gates pass.
9. User-selected knowledge bases, documents, and attachments are requested
   scope only. The server recomputes authorized scope from role and source/
   entity bindings.
10. Traceability uses a sanitized Runtime Trace plus a restricted Replay Store
    containing permission-filtered immutable snapshots. Raw customer rows do
    not enter ordinary logs.
11. Formal top-level routing uses `proceed | clarify | reject` plus semantic
    `Goal[]`; `doc | db | hybrid | chat` are legacy comparison labels only.
12. Goals may declare acyclic business-semantic dependencies, but cannot name
    tools, execution steps, or scheduling order.
13. When semantic-model output is unavailable or low-confidence, routing may
    proceed only from a high-confidence deterministic path; otherwise it must
    clarify. Policy denial rejects.
14. Partial authorization may proceed with a safe limitation disclosure; full
    denial rejects without revealing whether hidden resources exist.
15. Clarification uses actor/session-bound PendingRouteState, creates a new
    immutable RoutePlan revision on resume, and is limited to two rounds by
    default in the customer pilot.

## Layer responsibilities

### 1. Query Routing

Owns request normalization, one shared short-term-memory read, LLM semantic
understanding, deterministic slot resolution, clarification, atomic goal
identification, scope intent, and top-level routing. It cannot retrieve data,
execute tools, assemble evidence, or generate a final answer.

Conceptual output:

```text
QueryEnvelope + ContextPacket + UnderstandingCandidate + ResolvedSlots
+ Goal[] + ScopeIntent + ClarificationDecision + RouteDecision
```

### 2. Execution

Owns single-versus-composite planning, DAG dependencies, capability resolution,
plan validation, budgets, scheduling, timeout, retry, cancellation, and tool
invocation. Tools return typed result envelopes and cannot compose final prose
or citations.

Conceptual output:

```text
ExecutionPlanSnapshot + ToolResultEnvelope[] + StepStatus[]
+ BudgetUsage + PolicyDecision[] + ExecutionLimitation[]
```

### 3. Evidence

Owns result validation, normalization, provenance, redaction, deduplication,
conflict detection, goal coverage, sufficiency, limitations, and safe evidence
references. It cannot write management conclusions or call a tool directly.

Conceptual output:

```text
EvidenceBundle(revision) + SufficiencyDecision + MissingRequirement[]
```

### 4. Analysis and delivery

Owns analysis-strategy selection, candidate claims, claim/evidence verification,
calculation-lineage checks, limitations, citation mapping, answer/report
composition, and delivery adapters. It cannot access a database, vector store,
or execution tool directly.

Conceptual output:

```text
VerifiedAnalysisSnapshot -> Answer | Table | Chart | Report | Refusal
```

## RAGFlow capability alignment

Decision labels:

- **Keep**: an existing product capability remains the foundation.
- **Adapt**: use the pattern but fit it to the four-layer/data-control model.
- **Add**: capability is materially missing from the live path.
- **Defer**: not needed for the controlled customer pilot.
- **Reject**: conflicts with the approved architecture or data boundary.

| Reference capability | Decision | Target owner/module | Product-specific rule | Priority |
|---|---|---|---|---|
| Recent-turn context | Keep/Adapt | Query / Context Tool | Read once from authoritative server SessionMessageStore | P0 |
| Multi-turn standalone query | Keep/Adapt | Query / Understanding | Preserve raw query and deterministic slots | Existing |
| LLM semantic understanding | Keep | Query / Understanding | Model proposes meaning; guards remain authoritative | Existing |
| Deterministic business slots | Keep | Query / Resolver | Order, time, product, and company slots outrank LLM | Existing |
| Atomic multi-goal identification | Adapt | Query / Goal Builder | Identify goals but do not select tools | P0 |
| Clarification | Keep | Query / Policy Validator | Missing material slots must not be guessed | Existing |
| Attachment/document scope intent | Add | Query / Scope Intent | IDs are requests, never authorization grants | P1 |
| Query-derived metadata intent | Add | Query / Scope Intent | Only allowlisted fields/operators can be proposed | P1 |
| Keyword expansion | Adapt | Execution / Query Enricher | Retrieval-only; cannot change route or slots | P1 |
| Cross-language expansion | Defer | Execution / Query Enricher | Enable only for proven bilingual corpus needs | P2 |
| Single/composite planner | Add/Connect | Execution / Planner | Execution is the only owner of this decision | P0 |
| Plan validation | Keep/Enhance | Execution / Plan Validator | Validate DAG, budget, registry, and ScopeGrant | P0 |
| Capability registry | Add | Execution / Registry | Stable ID, versioned contract, replaceable provider | P0 |
| Scheduler and dependency handling | Enhance | Execution / Scheduler | Parallel only when steps and scope are independent | P0 |
| TableFact exact retrieval | Keep | Execution / Knowledge Search | Exact governed business facts precede generic recall | Existing |
| Sparse/full-text retrieval | Add | Execution / Sparse Retriever | Run within the authorized source/document scope | P0 |
| Dense/vector retrieval | Keep/Upgrade | Execution / Dense Retriever | Replace pilot-inadequate storage after benchmark | P0 |
| Sparse+dense candidate fusion | Add | Execution / Candidate Fusion | Preserve component scores; tune on frozen eval | P0 |
| Cross-encoder reranking | Keep | Execution / Reranker | Rerank only already-authorized candidates | Existing |
| Parent-child context expansion | Add | Execution / Context Expander | Preserve child hit and parent provenance | P1 |
| ToC/PageIndex enhancement | Adapt/Defer | Execution / Context Expander | Add only if long-document eval proves need | P2 |
| Multi-KB retrieval | Defer/Design seam | Execution / Knowledge Search | Per-KB authorization and embedding compatibility first | P2 |
| Direct SQL then vector fallback | Reject | Execution / Planner | Data-source changes must be explicit plan steps | — |
| Free-form SQL against customer DB | Reject | Execution / Business Lookup | Only governed, parameterized, read-only capabilities | — |
| Web search | Defer | Execution / Optional Tool | External evidence is outside initial private-data boundary | — |
| GraphRAG/RAPTOR | Defer | Execution / Optional Retriever | Add only from measured global-question failures | — |
| Open-ended deep-research loop | Reject | Execution / Replanner | Bounded delta replan only | — |
| Tool result envelope | Keep/Standardize | Execution boundary | Include status, provenance, policy, timing, error | P0 |
| Result normalization | Keep/Enhance | Evidence / Normalizer | One canonical EvidenceItem family | P0 |
| Safe metadata enrichment | Adapt | Evidence / Provenance Binder | Allowlist only; no backend-row leakage | P0 |
| Retrieval-score decomposition | Add | Evidence / Provenance | Keep sparse, dense, fusion, rerank, selection reasons | P1 |
| Evidence deduplication | Add | Evidence / Deduplicator | Merge duplicates without losing source lineage | P1 |
| Evidence conflict detection | Keep/Enhance | Evidence / Conflict Detector | Material numeric conflicts block definitive claims | P0 |
| Goal coverage | Add | Evidence / Coverage Evaluator | Evaluate every Goal/Evidence Requirement | P0 |
| Evidence sufficiency | Connect existing | Evidence / Sufficiency Judge | Deterministic first; optional LLM can only advise | P0 |
| Bounded delta replan | Connect existing | Evidence -> Execution | New Evidence revision; pilot maximum one | P0 |
| Citation-source preparation | Keep/Enhance | Evidence / Safe References | Stable Evidence IDs and safe citation metadata | P0 |
| Direct LLM final answer | Reject | Analysis | Claims First is mandatory | — |
| Grounded ordinary RAG answer | Adapt | Analysis / Grounded Strategy | Lightweight path, same verification and citations | P0 |
| Single descriptive analysis | Keep/Adapt | Analysis / Single Strategy | Facts/calculations remain distinct from inference | P0 |
| Composite analysis | Add/Connect | Analysis / Composite Strategy | Combine verified goals, not raw tool responses | P0 |
| Candidate claim builder | Add | Analysis / Claim Builder | Structured claims precede prose | P0 |
| Claim-evidence alignment | Add | Analysis / Claim Verifier | Unsupported claims are removed, rewritten, or refused | P0 |
| Citation insertion/repair | Adapt | Analysis / Citation Builder | Render from verified Claim-Evidence mapping | P0 |
| Limitation disclosure | Add/Standardize | Analysis / Limitation Builder | Missing, conflicting, or scoped-out data is explicit | P0 |
| Report generation | Keep/Adapt | Analysis / Report Strategy | Consume VerifiedAnalysisSnapshot only | P1 |
| Multimodal answer/TTS | Defer | Analysis / Delivery Adapter | Not required for initial customer pilot | — |
| SSE delivery and trace | Keep/Enhance | Analysis / Delivery Adapter | Preserve the frozen event contract and audit IDs | P0 |
| Long-term user memory | Defer | Outside pilot scope | Requires retention, deletion, consent, and isolation policy | — |

## Execution capability decomposition

RAG must not remain a monolithic service. Its target decomposition is:

```text
KnowledgeSearchCapability
  -> QueryEnricher (optional)
  -> Exact/TableFact Retriever
  -> Sparse Retriever
  -> Dense Retriever
  -> Candidate Fusion
  -> Cross-Encoder Reranker
  -> Parent/Section Context Expander (optional)
  -> ToolResultEnvelope
```

Business lookup and descriptive analytics are sibling capabilities:

```text
CapabilityRegistry
  |- knowledge.search
  |- business.lookup
  |- analytics.descriptive
  `- future owner-approved capability
```

No capability owns query memory, final narrative generation, or frontend
citation mapping.

## Failure and rollback semantics

| Failure | Required behavior |
|---|---|
| Authorization/scope failure | Fail closed; do not invoke the tool |
| Tool unavailable | Typed failed/degraded step; scheduler follows plan policy |
| Partial composite failure | Preserve successful envelopes; Evidence judges sufficiency |
| Evidence insufficient | At most one pilot delta replan, then limitation/refusal |
| Evidence conflict | Preserve both; block unsupported definitive claims |
| Claim verification failure | Remove/rewrite/refuse; never silently publish |
| Optional module disabled | Use documented previous path without changing data controls |
| Contract version mismatch | Reject at boundary and emit auditable error |

## Modularity and configuration requirements

Every runtime capability must declare:

- stable capability ID and owning layer;
- interface version and typed input/output;
- dependencies and data-access scope;
- timeout, execution budget, and failure behavior;
- trace/audit fields and rollback behavior;
- a real `FF_V2_*` runtime boundary.

The switch must follow the repository configuration standard: typed default-off
configuration, root `.env` with a Chinese comment and local intent,
`.env.example` with safe default `false`, both YAML mirrors, enabled/disabled
tests, and a working rollback path. Feature flags cannot bypass the control
plane.

Customer adapters are deployment bindings, not business-logic forks. They map
physical database/API/ERP interfaces into one versioned standard business
model, publish a capability/field availability manifest, and emit the same
typed tool-result contracts. Core planners and analyzers cannot branch on a
customer name, table, field, connector type, or physical schema.

## Non-functional constraints

- **Data control:** authorization is resolved before execution; requested
  resources are reauthorized; retries cannot broaden scope; answer-facing DTOs
  expose only allowlisted fields.
- **Auditability:** every transition preserves request, trace, actor,
  workspace, Runtime Data Profile, release/index, plan, tool-call, Evidence
  revision, and analysis-snapshot provenance. Restricted replay reads are also
  audited.
- **Determinism:** business slots, policy decisions, arithmetic results, and
  citation identity do not depend on free-form model output.
- **Compatibility:** a disabled optional capability preserves logs, SSE
  contracts, citations, and the previous working path.
- **Performance:** planners and registries must remain lightweight; expensive
  enrichment, reranking, and claim verification are separately budgeted and
  observable.
- **Operability:** each module exposes per-stage latency, status, failure code,
  fallback, and budget usage.

## Consequences

### Positive

- New capabilities attach through stable extension points instead of adding a
  parallel orchestration path.
- RAG, database analysis, and reporting share one evidence and delivery model.
- Customer data scope remains reviewable across retries and composite plans.
- Individual retrieval, analysis, or delivery implementations can be replaced
  without changing adjacent layers.
- Claims First provides stronger factual and citation guarantees than
  post-generation citation decoration alone.

### Negative

- Typed boundaries and contract tests add initial implementation work.
- Claims First and claim verification add latency and model/token cost.
- Immutable Evidence revisions require additional storage and retention rules.
- Existing services that currently span multiple responsibilities need gradual
  migration rather than a single in-place rewrite.

### Neutral

- RAGFlow remains a reference implementation, not an upstream dependency.
- Deferred capabilities can be reconsidered only from regression evidence and
  an owner-approved ADR.

## Alternatives considered

### Copy the RAGFlow chat pipeline

Rejected. It would reintroduce a monolithic path combining query refinement,
retrieval, generation, and citation decoration, and its direct SQL/web/deep-
research options do not match the customer data-control boundary.

### Design all interfaces before capability alignment

Rejected. Interfaces would be revised as soon as hybrid retrieval, immutable
Evidence revisions, composite planning, or Claims First were introduced.

### Let every tool generate its own final answer

Rejected. This would duplicate prompts, citation mapping, refusal rules, logs,
and data-leak prevention across tools.

### Unbounded autonomous agent loop

Rejected. It makes cost, latency, scope, and audit behavior unpredictable.

## Contract-design order

The next phase designs and reviews one boundary at a time:

1. `QueryEnvelope -> RoutePlan`
2. `RoutePlan -> ExecutionPlan`
3. `ExecutionStep -> ToolResultEnvelope`
4. `ToolResultEnvelope[] -> EvidenceBundle/SufficiencyDecision`
5. `EvidenceBundle -> VerifiedAnalysisSnapshot`
6. `VerifiedAnalysisSnapshot -> delivery DTOs/SSE`

No runtime implementation begins until the affected boundary contract is
owner-approved and its compatibility/rollback tests are specified.

## References

- RAGFlow v0.26.4 chat pipeline:
  <https://github.com/infiniflow/ragflow/blob/v0.26.4/api/db/services/dialog_service.py>
- RAGFlow v0.26.4 retrieval and reranking:
  <https://github.com/infiniflow/ragflow/blob/v0.26.4/rag/nlp/search.py>
- Repository modular runtime governance: `AGENTS.md`
- Existing system operating guide:
  `docs/architecture/system_operating_guide.md`
- Approved Query ingress contract:
  `docs/api/query_envelope_v1.md`
- Approved Query Routing output contract:
  `docs/api/route_plan_v1.md`
