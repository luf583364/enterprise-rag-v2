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
