# AGENTS.md

> Governance for the **enterprise-rag-v2** repository. Read this before any change.
> Authoritative plan lives in Obsidian: `东华能源智能客服与知识库管理系统/V2版本_1.md`（最终版整合计划与三方分工）+ `V2版本_2.md`（实战问题统计 + 8 修复包）。

## Project scope

This repository is **V2** of the enterprise RAG assistant. V1 lives at
`E:/TraeWorkStation/AICustomerService/demo` and is **frozen** (tag `v1-baseline`):
it must not be modified from this repository. V2 is built clean — we migrate
**raw assets** (documents, MySQL schema/data, bad cases, prompts) and **rebuild
every derived index** (vectors, chunks, table-fact index, caches).

## Three-way division of labor

- **Claude Code** — deterministic, reviewable output: directory skeleton, DTOs /
  schemas, service boundaries, migration scripts, test skeletons, docs. Does
  **not** invent business semantics; when a meaning/field is unclear, it stops
  and asks. Each PR ≈ 300–500 lines, one module.
- **Codex** — local, bounded output: patches against agreed contracts, SSE event
  adaptation, type tightening, frontend component refactors, dead-code cleanup.
  Must stay inside the boundaries Claude Code generated; no new cross-layer
  responsibilities.
- **Human (owner)** — the four things that cannot be delegated: (1) define true
  business semantics; (2) review key patches (routing priority, table isolation,
  DB field mapping, citation correspondence); (3) decide feature boundaries;
  (4) gate the regression thresholds — if a phase gate is not green, no next
  phase and no traffic cutover.

## Source of truth

- API / event contracts: `docs/api/` + `packages/shared-types/`
- Architecture decisions: `docs/decisions/`
- Migration checklist: `docs/migration/`
- V1 call chain & risk register: `docs/architecture/v1_call_chain.md`,
  `docs/migration/v1_risk_register.md`
- Reference projects / technique-to-fix-package mapping / deep-audit prompt
  templates: `docs/decisions/github_solution_mapping.md` (mirrors the Obsidian
  fix-package catalogue so Codex has it without vault access)
- Table mapping pipeline (auto-infer → confidence gate → review-once →
  registry; supersedes "human writes mappings"): `docs/decisions/table_mapping_pipeline_plan.md`
- Ingestion current-state audit + P2.5 "Text-First Ingestion" ground truth
  (PDF text parser, table-to-text fallback, the chunk-before-preprocess trap,
  the placeholder upload API): `docs/architecture/ingestion_textfirst_audit.md`
- **V1→V2 capability ledger** (the single "is V2 a V1 superset?" checklist,
  audited along real V1 call chains): `docs/migration/v1_v2_capability_ledger.md`
- Experimentable RAG boundaries (limited pluggability for the future data
  platform — model/param/eval swaps): `docs/architecture/experimentable_rag_boundaries.md`
- **System operating guide** (the owner's "how it actually works" manual —
  real runtime data flow for ingestion + query, every decision point, what's
  live vs stub/seam): `docs/architecture/system_operating_guide.md`
- **Five-layer runtime + independent Delivery boundary** (**current architecture
  authority**; owner-approved runtime decomposition and adjacent-layer direction):
  `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- **Historical four-layer runtime + RAGFlow capability alignment** (superseded
  for runtime decomposition and Delivery ownership; its Query Routing,
  Execution, Evidence, control-plane, adapter, failure, and rollout decisions
  remain applicable where the five-layer ADR does not replace them):
  `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- **QueryEnvelope v1 contract** (approved client/server trust boundary,
  authoritative server memory, requested-resource semantics, and trace/replay
  requirements): `docs/api/query_envelope_v1.md`
- **QueryEnvelope v1 runtime decision** (QR-06 builder/provider/legacy-adapter
  boundary, fail-closed prerequisites, replay projection, and rollback):
  `docs/decisions/2026-07-20-query-envelope-runtime-v1.md`
- **RoutePlan v1 contract** (approved disposition/Goal semantics, deterministic
  validation, authorized scope, bounded clarification, and routing trace):
  `docs/api/route_plan_v1.md`
- **Restricted Replay v1** (authorization-before-encryption, AES-GCM storage,
  capability-gated reads, mandatory audit, retention, and rollback):
  `docs/decisions/2026-07-20-restricted-replay-v1.md`

## Five-layer modular runtime architecture

The owner-approved and current authoritative runtime architecture is one
five-layer main chain:

`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`

The 2026-07-26 five-layer ADR supersedes the earlier four-layer decomposition
and the old placement of Delivery inside Analysis. Capability rollout status is
tracked separately: a path may still be compatibility-only, disabled, or not
yet fully cut over without changing the five-layer architecture authority.
Frontend is a consumer outside the five runtime layers, not a sixth layer.

Do not confuse these runtime responsibility layers with source-code dependency
layers or directory names such as API/Application/Domain/Infrastructure. Those
are implementation-organization concepts and do not redefine the runtime chain.

This is a mandatory boundary for all new runtime capabilities. Existing code
may be migrated incrementally behind feature flags, but no new feature may add
a second orchestration chain or silently couple two layers together. RAG,
business lookup, descriptive analytics, report generation, and future tools
must join the same main chain through typed extension points.

### Layer ownership

1. **Query Routing layer（用户 Query 路由层）**
   - Owns request normalization, the single shared short-term-memory read,
     semantic understanding, deterministic slot resolution, clarification,
     intent classification, and top-level route selection.
   - Produces a typed route/request plan; it does not retrieve documents,
     execute SQL, call business tools, assemble evidence, or generate the
     final answer.
   - Short-term memory is used once here. Retrieval and downstream analysis
     modules must consume the resulting context packet and must not maintain a
     second independent conversation-memory mechanism.
   - LLMs may interpret natural-language queries, but deterministic business
     slots, authorization results, and governed bindings cannot be overridden
     by model output.

2. **Execution layer（中间执行层）**
   - Owns single-versus-composite planning, DAG/step dependencies, execution
     budgets, plan validation, scheduling, timeouts, retries, cancellation, and
     invocation of registered capabilities/tools.
   - RAG retrieval, governed business lookup, descriptive analytics, and other
     data operations are execution capabilities, not alternate top-level
     pipelines.
   - Produces typed `ToolResultEnvelope`-style results with provenance and
     policy outcomes. It must not compose final narrative answers or fabricate
     citations.
   - A tool may access only the scope granted to that call. A retry or delta
     replan may change the method or query but must never broaden tenant, role,
     source, entity, row, or field scope.

3. **Evidence layer（Evidence 证据层）**
   - Owns normalization of tool results, deduplication, provenance retention,
     source/version binding, conflict detection, coverage calculation,
     evidence sufficiency, limitations, and evidence-safe citation references.
   - Converts heterogeneous tool output into one governed evidence contract;
     raw backend rows, unrestricted metadata, credentials, and internal policy
     details must not leak into answer-facing DTOs.
   - Produces an evidence bundle plus a typed sufficiency decision. It does not
     write the final management interpretation or report.
   - If evidence is insufficient, it may issue a bounded typed requirement to
     the Execution layer; it may not call a tool directly or expand data scope.

4. **Analysis layer（最终分析层）**
   - Owns calculations over approved evidence, candidate claims, claim-to-
     evidence verification, interpretation, limitations, and deliverability
     decisions.
   - Every factual claim and material number must resolve to evidence IDs or be
     removed/refused. The layer must distinguish facts, calculations,
     inferences, and recommendations.
   - It consumes evidence and cannot query a database, vector store, or tool
     directly. Missing evidence returns a typed replan/refusal outcome through
     the orchestrator rather than creating a hidden retrieval path.
   - Its formal output is a versioned verified analysis result. It does not own
     Vue components, CSS, HTML, Markdown layout, export implementations, or
     transport effects.

5. **Delivery layer（交付层）**
   - Owns deterministic reading order, delivery sections and blocks, Chat /
     Artifact / Report / Export surfaces, locale/timezone formatting, preview,
     explicit presentation degradation, and controlled delivery shapes.
   - It consumes verified Analysis output and Evidence-owned citation identity.
     It may select and present existing Claim, Calculation, Limitation,
     Evidence, and Citation IDs, but cannot create or change facts, numbers,
     scope, permissions, or citations.
   - It cannot retrieve, execute SQL/tools, perform hidden analysis, or request
     broader evidence. Frontend renders its typed view model and does not infer
     business structure from free-form text.

### Cross-cutting control plane（不可插拔绕过的数据控制面）

Authentication, RBAC, capability allowlists, source/entity bindings, row and
field policies, read-only database enforcement, runtime-data-profile isolation,
execution budgets, audit, trace, release/index provenance, and evidence verification are
cross-cutting mandatory controls. They are not optional plugins and no feature
flag may bypass them. Every layer transition must preserve `request_id`,
`trace_id`, actor/workspace identity, runtime data-profile binding, authorized
scope, and `release_id` or equivalent version provenance.

### Contract-first extension points

- Layers communicate only through typed DTOs/protocols published in the
  repository contract sources. They must not import another layer's concrete
  infrastructure implementation or reach into its database/session/global
  state.
- The canonical boundary concepts are: query/request envelope -> route plan ->
  execution plan -> tool result envelopes -> evidence bundle and sufficiency
  decision -> verified analysis result -> delivery plan/view model. Exact
  schemas and versions belong in `docs/api/`, `packages/shared-types/`, and an
  ADR under `docs/decisions/`.
- Every extension point must define: stable capability ID, owning layer,
  interface version, typed input/output, dependencies, data-access scope,
  timeout/budget, failure semantics, observability fields, feature flag, and
  rollback behavior.
- Implementations are selected through a registry/factory or dependency
  injection behind a protocol. Core orchestration depends on the protocol,
  never on a provider-specific implementation.
- A new branch capability must attach at one declared extension point. If it
  needs to change two layer contracts, the change requires an ADR and explicit
  owner review; hidden cross-layer callbacks and circular dependencies are
  forbidden.
- Optional-module failure must be explicit and deterministic: fail closed for
  authorization/data-control/evidence-verification failures; otherwise use the
  documented fallback or return a typed degraded/refusal outcome. Silent
  fallback is forbidden.
- RAG is intentionally decomposed across the five layers: query understanding
  belongs to Query Routing, retrieval belongs to Execution, retrieval results
  are governed in Evidence, grounded claims and interpretation belong to
  Analysis, and presentation/export/transport belong to Delivery. Do not
  rebuild a monolithic RAG service that owns all five stages.

### Modularity acceptance gate

A runtime capability is not complete until it has:

1. An owner-approved layer assignment and one declared extension point.
2. Versioned typed contracts and contract/compatibility tests.
3. Unit tests with adjacent layers replaced by fakes, proving that the module
   can be changed or disabled without changing unrelated modules.
4. Enabled-path, disabled-path, timeout/failure, rollback, audit, and data-
   isolation tests; composite capabilities also require DAG partial-failure
   tests.
5. No hidden memory store, direct cross-layer database access, unbounded retry,
   provider-specific DTO leakage, or duplicate citation mapping.
6. A real runtime feature-flag boundary following the mandatory configuration
   standard below. Adding code without the complete `.env` and mirror
   configuration is incomplete.
7. Updated operating-guide and architecture-decision documentation showing
   where the module attaches, which contracts it consumes/emits, and how it is
   safely removed or replaced.

## The 10 iron laws (inherited from V1, paid for in real incidents)

1. **Fix the pattern, not the instance.** A weird input first becomes a tracked
   bad-case in the flywheel; only once it is a *systemic* defect (multiple
   query_types / paths hit) do we touch core code. No special-case `if`.
2. **Defense in depth + single source of truth.** Guards may stack across layers,
   but the deciding token/regex is one constant (cf. V1 `_PP_TERM_RE`,
   `ASPECT_TOKENS`). Never fork the predicate.
3. **Frozen eval is immutable; train/eval strictly isolated.** A/B runs the same
   frozen eval; new data entering `train` must pass isolation check (exact /
   normalized overlap + literal Jaccard ≥ 0.8 = BLOCK).
4. **The offline flywheel never touches the live path.** Only human-approved
   labels enter train / golden sets.
5. **Determinism / business slots outrank model output.** The LoRA router is
   always shadow, switched only behind a feature flag; order numbers
   (`RD\d{8,16}`) and business slots always escape and are never overridden.
6. **Time slot has a single source.** The time guard returns `missing_slots`
   only — it never rewrites the route.
7. **Verify prompt formatting reproduces the offline score before wiring a new
   model.** (A wrong template cost ~15 points in V1.)
8. **Migrate raw assets, rebuild every derived artifact.** Vectors / chunks /
   table-facts / caches are always rebuilt, never copied.
9. **Citations are a single source of truth end-to-end.** One `CitationItem[]`
   from retrieval to the frontend — no field loss, no second mapping in the UI.
10. **A silent contract change is forbidden.** Any SSE event / DTO field change
    must update, in the same PR: `apps/api/app/schemas/events.py` +
    `packages/shared-types/` + `apps/web/src/types/events.ts` +
    `apps/web/src/utils/sseParser.ts` + the regression cases.

## Allowed / forbidden

- Edit under `apps/`, `packages/`, `scripts/`, `tests/`, `docs/`.
- Do **not** modify `data/legacy_backup/`.
- Do **not** hardcode secrets/tokens. Secrets only via `.env` (never committed).
- No deletion of rollback scripts. No DB schema change without an Alembic revision.

## Coding rules

- 在完成功能的前提下，以精简并删除历史冗余代码为荣，以堆砌重复实现、维持历史冗余为耻。
- Backend: Python ≥ 3.11, FastAPI, Pydantic v2, SQLAlchemy/Alembic. Prefer pure
  functions for Context Resolution and the Retrieval Planner.
- Frontend: Vue 3, TypeScript, Pinia, Vite. Keep modules small and typed.
- Every new route ships with schema + tests. Every new SSE event updates all
  five files listed in iron law #10.

## Review gates (before proposing a merge)

1. Backend tests pass (`pytest`).
2. Frontend tests pass (`vitest`).
3. Regression suite for affected modules passes (`tests/evaluation/`).
4. Docs updated if any contract changed.

Phase gates (P0→P5) are defined in `docs/migration/execution_plan.md` (file-level
tasks + gate per phase). A phase advances only when its regression gate is green
— this is the human's call, not the AI's.

## Feature flags

### Mandatory configuration standard for every new capability

Every agent **must read this section before implementing or enabling a new
runtime capability**. A capability is not complete merely because its code and
tests exist; its rollout configuration must be complete and auditable too.

For every new runtime capability:

1. Add a typed, default-`False` field to `FeatureFlags` in
   `apps/api/app/core/config.py`. Use an `FF_V2_*` environment variable name.
2. Add the switch to the repository-root `.env`, set it to the locally intended
   state (the owner's current full-verification environment uses `true`), and
   place a clear **Chinese comment immediately above it** explaining its purpose,
   dependencies, data-access boundary, and rollback effect. `.env` is the
   runtime source of truth; do not rely on an invisible code default.
3. Add the same switch to `.env.example` with a Chinese purpose/dependency
   comment and a safe default of `false`. Never put credentials or customer
   connection values in `.env.example`.
4. Mirror the complete switch set in both
   `apps/api/config/application.local.yaml` (local verification intent) and
   `apps/api/config/application.example.yaml` (safe defaults). YAML is an audit
   mirror only; changing it alone must not silently enable a capability.
5. Wire the switch into a real runtime boundary. A flag that is only displayed
   by `/health`, or exists only in configuration without guarding behavior, is
   incomplete. Turning it off must preserve the previous working path, logs,
   SSE contracts, and data controls.
6. Add tests covering at least: default-off, intended local-on configuration,
   enabled behavior, and disabled rollback/compatibility behavior. Verify that
   the flag names in `FeatureFlags`, `.env.example`, and both YAML mirrors stay
   synchronized.
7. In the completion handoff, state the switch name, current `.env` value,
   prerequisites, restart requirement, rollback method, and tests run.

Do not use feature flags to bypass RBAC, source/entity bindings, row/field
policies, read-only database enforcement, evidence verification, or any other
data-control boundary. Old behavior is not removed until the rollout checklist
completes and the human owner approves cutover.

## Branching & release strategy

**Trunk-based.** `main` is always deployable — every commit on it must pass the
review gates above before landing (this has been the de facto practice since
P0; this section makes it explicit). There is no long-lived `develop` branch.

- **Everyday work** (bug fixes, single-module features, doc updates): commit
  directly to `main`, following the review gates.
- **Larger or riskier changesets** (a new subsystem, a multi-file architecture
  pass): work on a short-lived branch — `feature/<name>` or, for a staged
  multi-part effort like the answer-budget architecture, `batch/<name>` — with
  a decision doc under `docs/decisions/` as the spec. Merge to `main` (fast-
  forward or squash) once the review gates pass, then delete the branch. Don't
  let one live more than a few days; rebase on `main` if it does.
- **Releases are tags, not branches.** Cut `vMAJOR.MINOR.PATCH` (SemVer;
  pre-1.0 minor bumps may carry breaking changes) as an **annotated** tag on
  `main` once `CHANGELOG.md` and the two `version` fields
  (`apps/api/pyproject.toml`, `apps/web/package.json`, kept in lockstep) are
  updated. No dedicated `release/*` branch is needed at this stage — introduce
  one only if two versions must be patched in parallel.
- **Hotfixes** against an already-tagged release: branch from the tag
  (`hotfix/<name>`), fix, tag a new patch version, then merge the branch back
  into `main` so the fix isn't lost on the next release.
- Delete merged branches promptly — a stray branch with an unmerged fix is
  exactly the kind of thing that gets lost (see `git branch -a` before cutting
  a release and reconcile anything dangling).
