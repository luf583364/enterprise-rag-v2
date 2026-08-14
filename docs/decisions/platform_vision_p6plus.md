# Platform vision → P6–P11 plan (proposal, post-P5)

> **Status: PROPOSAL — pending owner ratification.** Source: the owner's target
> architecture doc "AI 智能客服 / 企业知识与数据问答平台 新架构完整设计说明"
> (2026). That doc is the end-state (Control Plane / Data Plane / Evidence /
> Observability / External Adapters). This file re-bases it onto V2's existing
> P0–P5 numbering, reconciles it with what V2 already shipped, records Claude's
> optimization proposals, and sequences the new work as **P6–P11**. Do this
> **after** V2 P5 (shadow-compare + cut over from V1). No code until then.

> **Superseded rollout note (2026-08-14):** references above or below to live
> shadow, percentage canary, or an automated P5 cutover gate are historical
> proposal context. Those unconnected skeletons were retired in v0.2.4. Current
> promotion uses frozen offline regression gates plus explicit Owner review;
> this proposal does not authorize restoring a comparison or cutover sidecar.

## 0. The one rule that governs everything (from the source doc)

The platform is the **source of truth**; external tools (LangSmith/Phoenix/OTel)
are read-only projections. Dependency direction is one-way:
`Control Plane → Data Plane → Trace/Evidence → external adapters`. Never reverse.
Production reads only an **approved, immutable Pipeline Release**; each request
pins a `release_id`. That is the keystone V2 does not yet have.

## 1. Reconciliation — what V2 already built (extend, don't restart)

| Target module (doc) | V2 today | Real gap |
|---|---|---|
| Governed DB query (doc P4) | ✅ Query Catalog + Policy(role) + Result Policy(mask/limit/enum) + params + Oracle exec + Audit + require_non_root | DataSource Registry / **SecretProvider**, **row-level** policy, role→**field** matrix |
| Evidence Pack | 🟡 `EvidencePack` DTO in-flight; `CitationItem` whitelist | **persistent** Evidence Store + content/result hash |
| Trace / observability (doc P1) | 🟡 QueryLog/Audit records + JsonlSink + bad-case isolation gate + read API | **Outbox+worker** reliability, Trace Core/Restricted split, **Span** model |
| KB versioning (doc P2) | 🟡 registry CRUD + ingestion state machine + CHUNK_METADATA_SCHEMA_VERSION + mapping registry | Corpus/Document/Chunk/**Index Version** objects, **index-versioned collections** |
| 5 routes | ✅ doc/db/hybrid/chat/clarify + reason_codes | — |
| **PipelineRelease** (doc keystone) | ❌ live config (app_config/local.yaml), no immutable release/manifest_hash | **the biggest gap** |

## 2. Optimization proposals (Claude — owner ratifies)

1. **Continue V2 numbering (P6–P11), don't restart at doc P0.** Same-number/
   different-meaning collision otherwise.
2. **Reproducibility spine first (80/20).** Before any release state machine,
   stamp every Trace with `config_manifest_hash + git_commit + index_version +
   prompt_version + all component versions`. That buys ~80% of reproducibility.
3. **Keep Release light in the solo phase.** Auto-snapshot "dev release"
   (config snapshot + hash on each run); defer the approval/shadow/canary state
   machine to multi-operator / real-traffic time. (Honors the source doc §19.)
4. **Outbox only for the must-not-lose class** (DB audit, policy deny, release/
   rollback, admin ops, external export), write-before-return. Chat query-log
   stays fire-and-forget. Don't push every span through a transactional outbox.
5. **Index-versioned collections = small change, big win.** `collection =
   kb_{kb_id}_{index_version}`, never overwrite — unlocks "why did recall change
   after rebuild". Do it early.
6. **Define data classification early, adapters last.** Tag data
   (public/internal/confidential/restricted + export policy) at creation
   (orders/customers/logistics default `external_export_forbidden`); build the
   LangSmith/Phoenix adapters in the final phase.
7. **Don't hardcode MySQL/Chroma.** Control-plane metadata → the configured
   persistence backend (V2 has a seam); real DBs are Oracle, not the doc's MySQL.
8. **External-export hashing = HMAC/tokenize, not bare SHA256** (fixed-format
   order#/phone# are brute-forceable). Record as a security law.

## 3. Proposed phases P6–P11 (after V2 P5)

| Phase | Name | Deliverables (doc mapping) | Reuse |
|---|---|---|---|
| **P6** | Reproducibility spine | minimal PipelineRelease (config snapshot + manifest_hash + git_commit), RequestContext pins release_id, Trace Schema v3 (stamp all versions), index-versioned collections | extend observability records |
| **P7** | Reliable Trace / Evidence / Audit | Trace Outbox + worker (must-lose class), persistent Evidence Store (content/result hash), Trace Core vs Restricted split + retention | extend JsonlSink / AuditRecord |
| **P8** | KB / index versioning | Corpus/Document/Chunk/Index Version + Index Build Job + Validation Report | ingestion + mapping registry |
| **P9** | DB governance hardening | DataSource Registry + SecretProvider, row-level policy injection, role→field matrix, audit-before-return | most already built; deltas only |
| **P10** | Experiment & release governance | Dataset Registry (versioned), Experiment Run (frozen set→metrics), Release validate/approve/shadow/canary/rollback, full metric suite | frozen-eval + flywheel isolation |
| **P11** | External observability adapters | Trace Export Projector (classify/redact/HMAC/sample) + LangSmith/Phoenix/OTel adapters + health | enhancement, not required |
| cross-cut | define early | data classification taxonomy, Span model, OTel-compatible naming | from P6 on |

**Sequencing law:** finish V2 P5 (shadow-compare, cut over from V1, resolve the
`v1_config` runtime coupling) **before** P6. The immutable-release model in P6
naturally forces "config is self-contained, no V1 reads".

## 4. P6 keystone contract sketch (concrete, to make it real)

```yaml
# minimal Pipeline Release (dev-snapshot form; the full state machine is P10)
release_id: dev-2026-08-01-r01
git_commit: <sha>
config_manifest_hash: sha256:<hash of the resolved runtime config>
index_map: { kb_product_manual: kb-index-v6 }
prompt_version: qa-v3
model: { llm: glm-4-flash, embedding: embedding-3, reranker: none }
created_at: <utc>
```

```
RequestContext (immutable per request): request_id, trace_id, session_id,
  user_id, role_ids, tenant_id, selected_kb_id, pipeline_release_id, request_time
→ every Trace/Audit/Evidence record carries release_id + config_manifest_hash.
```

## 5. Division of labor & what NOT to do now

- **Claude** = object model / DTO / service boundaries / seams / migration
  scripts / test skeletons / docs. **Codex** = implementation within contracts.
- **Do not now build** (source doc §19 + here): full Release state machine,
  multi-tenant RBAC, Kafka/ClickHouse, multi-agent, unbacked eval frameworks.

## 6. Ratification (owner decided 2026-07-01)

1. **Numbering: P6–P11**, continuing after V2's existing phases. ✅ ratified.
2. **P6 Release: light auto-snapshot** (config snapshot + manifest_hash), not the
   full state machine. ✅ ratified.
3. **Start after P5.** ✅ ratified. Immediate order: **finish P4 → run P5**, then P6.
4. **P11 external platform: none yet** — owner will pick a similar platform to
   fork/customize (二开) later; the Trace Export Projector + adapter interface is
   built platform-agnostic so the target can be chosen at P11 time.
5. Still owner-only business truths: role→query/field matrix, per-source data
   classification, secret storage choice.

## 7. Reconciliation update (Claude, 2026-07-03, before starting P6)

Between this doc (2026-07-01) and now, the user redirected priority to a
**separate P0–P4 alignment plan** (`p0_p4_alignment_plan.md`) that reused the
same phase numbers for different scope (make the already-built frontend
actually work end to end) — P6–P11 stayed parked per the user's own
instruction at the time. That plan is now fully shipped (all gates green, all
phases live-validated and committed — see `docs/reports/p0_report.md` through
`p4_report.md`). Before writing any P6 code, re-verified the three things this
doc's sequencing law and keystone section assumed:

**a) "Finish V2 P5 first" — the former gray-release and shadow-comparison
skeletons were never connected to a live route and were retired in v0.2.4.**
The independent authenticated release smoke test remains available at
`scripts/maintenance/smoke_test.py`; current promotion decisions use the
governed offline regression gates and explicit Owner review instead of mirrored
traffic sidecars.
The reason the sequencing law wanted P5 done first was specifically to force
**"config is self-contained, no V1 reads"** before building an immutable-release
model on top of it. Checked that directly: `app/infrastructure/v1_config.py`
(`load_v1_section`/`load_v1_env`, read V1's YAML/`.env` at runtime) has **zero
call sites anywhere in the app** — not imported by anything, not even its own
tests exist. It's dead code. `app/core/config_autofill.py` reads V1's config
tree too, but only from its own test and its own docstring says so: *"This is a
migration helper, not runtime coupling. Runtime still reads only the unified V2
application config."* **Conclusion: the coupling the sequencing law was
protecting against doesn't exist in the running app.** V2's config is already
self-contained. Nothing blocks P6 on this axis. (`v1_config.py` being fully dead
is worth deleting as small housekeeping, tracked as a note in P6's report, not a
prerequisite.)

**b) P6's keystone ("PipelineRelease": config snapshot + manifest_hash) is
half-built already, via P3-3, not from P6 — same underlying gap, different name.**
P3-3 (`scripts/release/snapshot.py` + `GET /api/admin/releases`) already produces
exactly the "auto-snapshot dev release" this doc's §2 proposal 3 asked for:
`release_id`, `created_at`, a `config_hash` (config minus secrets), a
`catalog_hash`, an `index_fingerprint`, a combined `manifest_hash`, and an
`active` flag with "exactly one active" enforced. Field-by-field against this
doc's §4 sketch:

| Sketch field | P3-3 has it? | Gap |
|---|---|---|
| `release_id` | ✅ (different id format, cosmetic) | — |
| `created_at` | ✅ | — |
| `config_manifest_hash` | 🟡 as `config_hash`, scoped narrower (excludes `databases` deliberately) | rename/document, not a real gap |
| `git_commit` | ❌ | real gap — add |
| `index_map: {kb_id: index_version}` | 🟡 as one opaque combined `index_fingerprint` over all KBs | real gap — needs a per-KB breakdown; see (c) |
| `prompt_version` | ❌ (no prompt-versioning concept exists anywhere in V2 yet) | real gap — add as a single config-driven string, not a real versioning system (that's out of scope) |
| `model: {llm, embedding, reranker}` | ❌ (baked into `config_hash` opaquely, not surfaced) | real gap — surface explicitly (`settings.embedding_zhipu_model`, the LLM generator's configured model, `"none"` for reranker — `NoopReranker` is genuinely the only reranker wired up today, so say so honestly) |
| **Stamping `release_id` onto every Trace/Audit record** (§4 `RequestContext`) | ❌ — P3-3 is a pure offline snapshot, never touched by the live request path | **this is the actual core of "reproducibility spine," not the manifest file itself** |

The real, non-duplicative P6 work is: (1) extend the manifest with the four
missing fields above, (2) add a `current_release_id()` accessor the live
request path can cheaply read, (3) stamp it onto `QueryLogRecord`/`AuditRecord`
as a new optional field (additive — doesn't touch the frozen SSE contract,
same precedent as every field P1/P2 already added to those two models).
(1) alone without (2)+(3) would just be "a nicer file nobody reads."

**c) "Index-versioned collections" is bigger than "small change" — the
prerequisite it assumes doesn't exist yet, so it doesn't belong in a *light* P6.**
Checked `domain/knowledge_base/registry.py`: a `KnowledgeBase` already declares
`collection_name = f"kb_{kb_id}"` — looks like per-KB collections were the
original intent. But `application/container.py` never uses it: ingestion and
retrieval both hardcode a single shared `_COLLECTION = "kb_default"` for every
KB, differentiated only by a `kb_id` metadata filter at query time. So
"index-versioned collections" is actually two gaps stacked: the base per-KB
routing was never wired, and there's no version identifier to append even if it
were. Properly fixing this touches the ingestion pipeline, `RetrievalPlanner`,
and the `VectorStore` protocol — real, valuable, but not "light," and it's
already correctly slotted as P8's job ("KB / index versioning") in this doc's
own §3 table. **Recommendation: leave it to P8; P6's `index_map` field uses a
lightweight proxy (per-KB vector-count hash, not a real index_version) and says
so in its own field description, so it's honest about being a placeholder for
what P8 will make real** — same honesty pattern as P3's Recall/MRR/nDCG
placeholders.

### Updated P6 scope (supersedes §3's P6 row for this pass)

1. Extend the release manifest (`scripts/release/snapshot.py` +
   `application/release_service.py` + `ReleaseInfo` schema): add `git_commit`,
   `prompt_version`, `model {llm, embedding, reranker}`, reshape
   `index_fingerprint` → `index_map: {kb_id: hash}` (still a placeholder proxy,
   documented as such — real per-KB index versioning is P8).
2. `current_release_id()` — reads the active manifest (cached, cheap), used by
   the live request path.
3. Stamp `release_id` onto `QueryLogRecord` and `AuditRecord` (new optional
   field, additive, mirrors iron law #2's mirror checklist — TS types + gate
   tests updated together). SSE wire contract untouched.
4. Delete the dead `app/infrastructure/v1_config.py` (zero call sites, confirmed
   above) as housekeeping — noted in the P6 report, not hidden in an unrelated
   diff.
5. **Not doing in P6** (unchanged from this doc's §5): full Release state
   machine, index-versioned collections (→ P8), Trace Outbox/Span model (→ P7),
   anything requiring the "run P5 live shadow-compare" gate (shown above to be
   moot for this specific keystone).

Pending owner confirmation before writing code (same protocol as every prior
phase kickoff this project has used).
