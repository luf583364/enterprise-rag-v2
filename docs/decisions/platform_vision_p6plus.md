# Platform vision → P6–P11 plan (proposal, post-P5)

> **Status: PROPOSAL — pending owner ratification.** Source: the owner's target
> architecture doc "AI 智能客服 / 企业知识与数据问答平台 新架构完整设计说明"
> (2026). That doc is the end-state (Control Plane / Data Plane / Evidence /
> Observability / External Adapters). This file re-bases it onto V2's existing
> P0–P5 numbering, reconciles it with what V2 already shipped, records Claude's
> optimization proposals, and sequences the new work as **P6–P11**. Do this
> **after** V2 P5 (shadow-compare + cut over from V1). No code until then.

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
