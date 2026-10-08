# Enterprise Skill Runtime Contracts V1

## 2026-09-08 selected-scope extension (current local configuration)

The current Catalog revision is 3 and publishes `knowledge.answer-policy@1.2.0`.
With `FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=true`, chat compiles
`KnowledgeSkillCompileRequestV2` (`knowledge-skill-compile-request.v2`). Its
`KnowledgeSkillScopeV1` binds the original grant, authorized catalog snapshot,
ordered selected source/KB pairs (1–3), authentication session and identity version.
It never replaces a grant with a client/model-created narrower grant.

Selection must match the current RoutePlan and be a subset of the grant, snapshot
and explicit scoped request. The existing executor schedules one node per selected
KB in one batch, sharing a 60-second budget with at most one call per KB. The
budget matches the maximum timeout of the published cloud Embedding binding, so a
governed provider call is not cancelled early by the Execution scheduler. Retrieval
uses pinned snapshots, current authorization and exact Evidence membership checks;
Evidence reuses cross-KB RRF and one citation pipeline. Delivery rechecks access.
Any selected backend failure is explicit and terminal; this extension currently
does not deliver partial backend successes.

The sealed P3 context accepts either the original V1 compile request or the new
versioned V2 request. V1 is retained for rollback. Turning the new flag off restores
the old fixed single-resource adapter described below. No public API/SSE DTO changes.
See [the accepted extension decision](../decisions/2026-09-08-knowledge-skill-selected-scope-v1.md).
The remaining P1–P4 descriptions below record the original limited rollout.

- Status: `P1 CATALOG + P2 FIXED-PIN COMPILATION + PASSIVE RESOLVER SHADOW + P3 FIXED E0 COCKPIT VALIDATION / DEFAULT-OFF`
- Date: 2026-09-03
- Governing decisions:
  - `2026-09-01-dsh-structure-adaptation-boundary-v1.md`
  - `2026-09-01-skill-capability-tool-separation-v1.md`
  - `2026-09-01-model-proposes-server-validates-skill-selection-v1.md`
  - `2026-09-01-initial-skill-scope-e0-read-only-v1.md`
  - `2026-09-01-skill-execution-plan-entry-v1.md`
  - `2026-09-01-executionbatch-first-document-primary-v1.md`

## Scope

This document defines immutable backend contracts for the Enterprise Skill
Runtime. P1 provides only a management Catalog read. P2 adds one server-side,
feature-flagged compiler for one reviewed built-in E0 Skill pin. P3 now exposes
that one exact, server-authorized E0 path through the existing intelligent-chat
cockpit; it has no public compile API, new database state, new SSE event, or
second execution entry point.

The first supported declaration class is curated built-in `E0_READ_ONLY`. A
contract instance does not itself grant access or cause work to execute.

## Contract ownership

| Contract | Owner | Purpose |
|---|---|---|
| `SkillManifestV1` | Execution extension boundary | One immutable built-in E0 Skill declaration |
| `SkillCatalogReleaseV1` | Catalog publication boundary | One exact, hash-sealed list of Skill declarations |
| `AuthorizedSkillSnapshotV1` | Request-scoped server closure | Exact request, RoutePlan, ScopeGrant, Catalog and expiry binding |
| `ModelSkillSnapshotViewV1` | Model-facing projection | Only the snapshot ID/hash and safe Skill summaries |
| `SkillSelectionCandidateV1` | Untrusted model output boundary | Candidate Skill choices only; not executable input |
| `ValidatedSkillSelectionV1` | Pure validation boundary | Exact candidate/snapshot closure result; not an `ExecutionPlan` |
| `SkillResolverShadowRecordV1` | Passive Execution-planning observation | Hash-sealed model suggestion, deterministic validation result and safe rejection reasons; never authoritative |
| `FixedE0SkillCompileRequestV1` | Server-side P2 input | Exact Catalog pin, RoutePlan, ScopeGrant, runtime and source-binding closure |
| `KnowledgeSkillScopeV1` | Server-side Execution input | Original grant, pinned catalog snapshot, ordered selected source/KB pairs and authenticated identity |
| `KnowledgeSkillCompileRequestV2` | Server-side P2 input | Versioned selected-scope compilation; retains the same Catalog/RoutePlan/runtime closure |
| `FixedE0SkillPlanCompilationV1` | P2 compiler output | Hash-sealed record containing exactly one scope-bound existing `ExecutionPlan` |
| `FixedE0PrimaryContextPacketV1` | P3 macro input | Exact P2/RoutePlan/Routing Analysis authority/ScopeGrant/runtime/evidence closure; no Tool handle or raw result |
| `FixedE0PrimaryRunResultV1` | P3 cockpit adapter output | One delivery-ready `AgentRunStateV2` and the existing verified Delivery artifact |
| `TaskProgressViewV1` | P3 read-only projection | Safe view derived only from Plan, ResultBatch and AgentRun facts |

## Invariants

1. All contracts use `extra=forbid` and are frozen. Collection fields are tuples
   and nested values are immutable contracts.
2. Every published object has a canonical SHA-256 content hash. A supplied hash
   mismatch is rejected.
3. `skill_id` is namespaced and `skill_version` is exact; `latest` is invalid.
4. First-release manifests are only `origin=builtin`, `owning_layer=execution`,
   and `effect_class=E0_READ_ONLY`.
5. A manifest describes capability requirements but is not an authorization
   source. It cannot carry credentials, SQL, direct Tool identity, resource IDs,
   ScopeGrant values, retry/parallelism controls, scripts, or direct data access.
6. Catalog releases contain one exact version per `skill_id`, ordered
   deterministically. They intentionally have no activation/canary lifecycle in
   this batch; that is a later rollout decision.
7. `AuthorizedSkillSnapshotV1` is server-side and binds request, RoutePlan,
   ScopeGrant, Catalog, capability-registry version, and expiry. Only its
   `ModelSkillSnapshotViewV1` projection may enter a model prompt; that view
   exposes safe display metadata, supported goals, required input names, and
   exact Skill pins while hiding all binding and policy internals.
8. A model candidate may only select a pinned Skill from its exact authorized
   snapshot. It cannot submit parameter values, Tool names, SQL, resources,
   roles, policies, retries, or budgets.
9. Snapshot-closure validation requires a caller-supplied, timezone-aware `now`
   and rejects an expired snapshot. It is not plan compilation: a later approved
   Execution validator must still bind current ScopeGrant, deterministic slots,
   effective budget, and the existing `ExecutionPlan`/`PlanExecutor` route.
10. `required_input_names` is currently reviewed catalog metadata for safe model
    guidance. Before any runtime wiring, a subsequent contract batch must bind
    it immutably to the referenced input schema so the two declarations cannot
    drift.
11. P2 accepts no model candidate, resolver output, caller-supplied Tool input,
    or mutable template. It accepts only an exact P1 Catalog release and exact
    built-in Skill pin, then uses the Owner-reviewed fixed template in server
    code.
12. P2 verifies the distinct functional permission, execution capability and
    source capability namespaces independently. It requires a currently valid
    `AuthorizedScopeGrant`, runs the existing `PlanValidator`, and binds the
    result through the existing `ExecutionScopeBinding` seam before returning
    a plan.
13. P2 creates no Tool execution context and imports neither `PlanExecutor`
    nor an Agent Tool. Compile failure returns a stable reason code before any
    Tool or data call. Evidence, Analysis and Delivery remain downstream of a
    future existing-`PlanExecutor` execution only.
14. P3 does not synthesize Analysis authority after execution. Its context
    packet hash-seals the Routing-owned `AnalysisDirective` and ready
    `AnalysisDirectiveDecision`, binds both to the exact RoutePlan revision,
    and uses the existing V2 Analysis handoff before verification and Delivery.
15. Resolver Shadow is observational only. It accepts an already-produced safe
    model candidate, calls the existing pure server validator, and emits a
    hash-sealed audit record. It has no model provider, Resolver authority,
    compiler, PlanExecutor, Tool, SQL, KB, filesystem or network access, and its
    audit-sink failure cannot change Primary selection or execution.

## Files

- `apps/api/app/domain/skill_runtime/manifest.py`
- `apps/api/app/domain/skill_runtime/catalog.py`
- `apps/api/app/domain/skill_runtime/selection.py`
- `apps/api/app/domain/skill_runtime/resolver_shadow.py`
- `apps/api/app/application/skill_resolver_shadow.py`
- `apps/api/app/domain/skill_runtime/fixed_e0_compile.py`
- `apps/api/app/application/fixed_e0_skill_plan_compiler.py`
- `apps/api/app/domain/skill_runtime/fixed_e0_primary.py`
- `apps/api/app/application/fixed_e0_primary_runtime.py`
- `apps/api/app/application/fixed_e0_chat_primary.py`
- `apps/api/app/domain/agent_run/task_progress.py`
- `apps/api/app/tests/test_skill_runtime_contract_v1.py`
- `apps/api/app/tests/test_fixed_e0_skill_plan_compiler.py`

## P1 fixed built-in E0 Catalog

P1 publishes one code-defined, hash-sealed Catalog release through
`GET /api/admin/skill-catalog`. The endpoint is intentionally a management
read surface, not a user availability or execution surface.

- It requires `FF_V2_SKILL_CATALOG_V1=true` and the existing registered
  `system.runtime.read` capability. The legacy deployment-key seam is subject
  to that same capability check.
- It returns only safe entry metadata, exact Skill pins, and the exact Catalog
  release identity/hash. It does not return Tool-contract references,
  functional/execution/source capability requirements, ScopeGrant values,
  artifact locations, credentials, or provider settings.
- `required_input_names` is explicitly labelled `reviewed_metadata_only` in
  this phase. It is not an executable schema binding and cannot be consumed by
  a model selector, resolver, compiler, or Tool.
- The built-in release is constructed from reviewed code. P1 does not scan
  `SKILL.md`, local directories, a database, or a network registry, and does
  not support `latest`, activation, canary, revocation, or mutable lifecycle
  state.
- The manifest references only close the declaration hash in P1. They are not
  resolved or executed here; a later Execution-phase contract must bind and
  revalidate the same exact artifact references before use.

## P2 fixed-pin E0 compilation

P2 is a preparation seam, not a user-visible execution feature. Its sole
supported mapping is deliberately explicit:

| Exact Skill pin family | Actual RoutePlan goal | Existing execution capability / Tool | Required source capability |
|---|---|---|---|
| `knowledge.answer-policy@1.0.0` | `knowledge.question_answer` | `knowledge_search` | `knowledge_text_search` |

The P1 manifest's supported-goal declaration is `knowledge_answer`; P2 does
not silently normalize it. The single reviewed template records the mapping to
the existing RoutePlan goal and rejects any other goal, pin, Catalog revision,
functional permission, execution capability, source binding, source capability,
expired ScopeGrant, or invalid plan.

`FixedE0SkillCompileRequestV1` is server-generated and hash-sealed. It closes
the request/trace/actor/workspace identity, RoutePlan identity/hash, exact
Catalog release and Skill pin, ScopeGrant, runtime provenance, source binding,
and an aware creation time. Its compiler output is likewise hash-sealed and
contains only the existing, validated and scope-bound `ExecutionPlan`.

The sole construction boundary is
`build_fixed_e0_skill_plan_compiler(...)`; it reads
`FF_V2_SKILL_FIXED_E0_COMPILATION_V1`. When disabled, compilation refuses with
`SKILL_FIXED_E0_COMPILATION_DISABLED` before plan construction. The flag does
not grant access, execute a Tool, or change any existing route.

P2 Primary compilation still does **not** consume a model Candidate or Resolver
output and does not introduce a generic template resolver, PlanExecutor
invocation, retry loop, second DAG, chat integration, or user/API input. The
independent Resolver Shadow may observe and validate a safe candidate, but its
record is never an input to this compiler and cannot change the fixed pin.

## Passive Resolver Shadow V1

`SkillResolverShadowV1.observe(...)` receives a model-facing
`SkillSelectionCandidateV1` (or its strict mapping form) and the exact
`AuthorizedSkillSnapshotV1`. It reuses
`validate_skill_selection_candidate(...)`; accepted, clarify and rejected
outcomes are recorded as `SkillResolverShadowRecordV1` with only safe Skill
pins, hashes, decisions and stable reason codes. Invalid or forbidden candidate
fields are not persisted. The Shadow does not produce an executable selection,
does not compile a plan, and is not connected to chat or a Tool.

`FF_V2_SKILL_RESOLVER_SHADOW_V1` defaults to `false` in safe configuration and
is `true` only in the owner's local verification configuration. Turning it off
prevents Shadow construction and produces zero Shadow audit records while the
deterministic fixed-pin Primary remains authoritative.

## P3 fixed E0 cockpit validation

`FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1` is the sole opt-in for exposing the
already governed P3 path in the existing intelligent-chat cockpit. It is
default-`false` in safe configuration and must only be enabled together with
the QueryEnvelope, RoutePlan, Routing Analysis, authorized-resource-routing,
knowledge-base snapshot-pinning, Delivery view/SSE, Catalog, fixed compiler and
P3 Primary flags. The composition root rejects an incomplete dependency set.

This is deliberately not a generic Skill router. A chat turn is eligible only
when the server has produced exactly one executable
`knowledge.question_answer` goal, one unexpired ScopeGrant, and one exact
authorized source binding / knowledge base. Multiple or absent bindings are
not auto-selected; validation terminates before the fixed plan is compiled or
executed. The cockpit adapter binds
the frozen QueryEnvelope, shared ContextPacket, RoutePlan request lineage,
ScopeGrant and authorized resource decision before it compiles the reviewed
`knowledge.answer-policy@1.0.0` pin.

The complete enabled path is:

```text
existing chat ingress and RoutePlan
  -> one authorized resource binding
  -> P2 FixedE0SkillPlanCompiler
  -> existing PlanValidator + scope-bound ExecutionPlan
  -> CurrentOrchestrationRuntime -> unique PlanExecutor
  -> Evidence admission/sufficiency -> Analysis verification -> Delivery
  -> existing AnswerView / Citation SSE and cockpit evidence panel
```

No new SSE event is introduced. The existing route event adds only a display
flag (`fixed_e0_primary`, exact Skill ID and version); it grants no permission
and cannot alter execution. The cockpit shows the existing five-layer trace,
AnswerView and Citation UI, plus a read-only `固定知识问答 · E0 只读` marker.

Validation and compilation failure occur before a Tool call. A governed-run
failure is terminal for this branch and never falls back into the legacy Tool
path. Turning the flag off preserves the previous document-chat route and SSE
contract. This batch does not add model-selected Skills, multiple-Skill plans,
PlanAmendment, dynamic loops, write effects, approval/outbox, LangGraph, DSH
runtime, persistent checkpoints or cross-session recovery.

## Rollout and rollback

### P3 ExecutionBatch-first adapter

The P3 macro runtime remains default-off and has no public compile API, new
SSE event, database migration or persistent checkpoint. Its only supported
cockpit exposure is the strictly single-resource, fixed-E0 adapter documented
above; it does not create another chat route. Its primary path is
`P2 sealed compilation -> CurrentFiveLayerRuntime -> existing PlanExecutor ->
ExecutionResultBatch -> Evidence ingress/admission/sufficiency -> V2 Analysis
handoff/verification -> Delivery`.

The adapter does not rebuild a plan or batch from a raw `EvidencePack`.
Evidence insufficiency consumes the fixed one-batch budget and may produce a
limited result, but cannot invoke a Tool or request a delta. P3.5 is the only
future phase permitted to introduce a separately versioned, tightly bounded
read-only amendment proposal.

The P3 positive contract test uses an actual
`CurrentOrchestrationRuntime(PlanExecutor(...))`, not a successful fake. Its
replay projection proves the exact plan revision/hash, Catalog and Skill pin,
ScopeGrant/runtime lineage, one-call budget, invocation fingerprint, policy
proof, result provenance, Evidence sufficiency transition, verified Analysis,
and Delivery citation identity. Authorization and stale-revision rejection
tests assert zero Tool calls. These are internal test facts, not chat cutover or
production-readiness claims.

`TaskProgressViewV1` is a safe read-only projection. It has no API or SSE in
this batch, has no payload/citation/tool parameters, and cannot affect run
state. `FF_V2_SKILL_FIXED_E0_PRIMARY_V1` and
`FF_V2_TASK_PROGRESS_VIEW_V1` are safe-default `false` in example
configuration.

`FF_V2_SKILL_CATALOG_V1` defaults to `false`, is mirrored in `.env`,
`.env.example`, and both application YAML files, and requires an API restart.
Turning it off makes only the P1 management route fail closed; it does not
alter RBAC, ScopeGrant, Evidence, Analysis, Delivery, chat/SSE behavior, or the
existing PlanExecutor path.

`FF_V2_SKILL_FIXED_E0_COMPILATION_V1` also defaults to `false` in safe
configuration mirrors. It is `true` only in the owner's local verification
configuration and requires an API restart when a real composition root begins
constructing the compiler. Turning it off refuses the P2 compile seam before a
plan can be created; it does not alter existing chat, execution, Evidence,
Analysis, Delivery, SSE, RBAC, or ScopeGrant behavior.

The dated P3 prerequisite report separately tracks the real-Bad-Case evidence
gate. Passing synthetic/contract execution tests cannot satisfy that gate.

## P4-A1 governed Effect foundation

Status: `IMPLEMENTED / FOCUSED_GATE_GREEN / REPOSITORY_GATE_GREEN / NO EFFECT TRAFFIC`.

P4-A1 defines sealed `GovernedEffectIntentV1`, target and operation bindings,
one-shot `EffectApprovalRequestV1`/`EffectApprovalReceiptV1`, a descriptive
`DurableEffectRecordV1`, and a pure fail-closed admission decision. It composes
the existing exact request, ExecutionPlan, ScopeGrant and runtime-lineage refs;
it does not create another authorization source or scheduler.

The admission validator returns stable denial codes for prohibited E3,
non-exact versions, request/plan/grant/runtime mismatch, expiry, E1 ownership,
missing budget reservation, idempotency conflict, E2 approval mismatch/expiry
and one-shot replay. Denial has no execution port and therefore produces zero
Tool calls.

This batch adds no route, SSE, database, migration, store, Outbox/Inbox,
provider, Tool, feature flag or chat integration. Existing Skill manifests stay
`E0_READ_ONLY`. A P4-A2 durable-store contract/ADR is now proposed for Owner
review, but no schema or Store has been implemented. P4-A2/P4-A3 and the first
concrete P4-B E1 capability remain separate Owner gates; `admitted` is not
production execution authorization.

Authoritative contract and boundary:
`docs/api/governed_effect_foundation_v1.md` and
`docs/decisions/2026-09-03-governed-effect-foundation-p4-a-v1.md`.
The unimplemented P4-A2 proposal is
`docs/api/governed_effect_persistence_v1_proposal.md`.
