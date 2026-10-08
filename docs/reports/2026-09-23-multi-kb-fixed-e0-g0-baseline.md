# Fixed E0 Multi-KB G0 Baseline — instrumentation checkpoint

Status: **historical exploratory baseline, not a P95 or A/B result**. Date: 2026-09-23. The owner subsequently approved direct local Global implementation; the short-lived private A/B record path described below has been removed. Current one-request results are in [the live diagnostic](2026-09-23-multi-kb-global-live-diagnostic.md). Historical timings remain unchanged.

## Scope and configuration observed

- Formal path remains `Query Routing → Execution (one knowledge_search node per selected KB) → Evidence fusion/admission/sufficiency → Analysis → Delivery`. No new connection flag is present or enabled; `AnswerService` Global strategy is not the comparator for this path.
- Local `.env` has Fixed E0 chat, selected scope and observability enabled. `FF_V2_GLOBAL_KB_RERANK_V1=true` and local profile `rerank_strategy: global` do **not** imply the formal Fixed E0 Tool uses Global: it still calls per-KB `retrieve`. No connection or strategy flag changed; only the later owner-approved, time-bounded private evaluation-record flag was enabled for G0.
- Three-KB evaluation cohort remains `pdf`, `PP`, `policy-v2`. Actual actor authorization, selected route order and published KB Release IDs must be captured with each online sample; none are inferred from configuration alone.
- On 2026-09-23, the local database read-only revision check returned current/head `20260917_0050`. API `/readyz` and Web `/login` returned 200 after launching with migration explicitly skipped. An independent blank visible Chrome was created and the owner logged in via remote assist; service readiness itself is not a latency baseline.
- The owner completed manual login in the isolated browser. A fresh cloud-answer conversation was created through the normal UI. The composer has no fixed-KB picker; ordinary client requests omit resource IDs, while the server applies authorized semantic selection. Selected-KB *count* alone cannot prove the intended three KB identities.

## Trace coverage added without ranking changes

| Observation | Authoritative seam | Status |
| --- | --- | --- |
| Selected KB count and route ordinal, each KB candidate/selected count, dense/lexical/Hybrid, per-KB retrieval wall, CrossEncoder calls/queue/inference and Coverage | `KnowledgeSearchTool` immediately after existing `RetrievalService.retrieve`; payload-free `retrieval.resource` span | Observed in two earlier unverified and three later release-verified requests; ordinals alone do not establish KB identity. |
| Request-level Retrieval wall and Tool calls | Actual sealed `ExecutionResultBatch.started_at/completed_at` and budget usage; `retrieval.request` span | Earlier unverified 20,747 / 20,302 ms; later verified 20,620 / 20,324 / 20,850 ms. |
| Fixed E0 Query Routing wall | `run_chat_stream` from shared context/memory preparation through RoutePlan, authorization and resource selection to the Fixed E0 interlock; `fixed_e0.query_routing` span | Observed across five formal requests; upstream QueryEnvelope construction remains excluded. |
| Old-path Evidence RRF+identity dedup | Caller wall around existing pure `fuse_knowledge_candidates`; `retrieval.evidence_fusion` span | Combined wall observed as 0 ms at integer precision; individual RRF and dedup split `N/A` because the current function interleaves them. |
| Analysis and Delivery macro-stage wall | Actual Fixed E0 `_AnalysisNode` and `_DeliveryNode` executions; `fixed_e0.analysis` / `fixed_e0.delivery` spans | Observed across five formal requests; browser rendering/transport remains excluded. |
| Actual published embedding provider call attempts, cache hits and provider latency | Existing request-local `RequestEmbeddingCache` / `PurposeEmbeddingProxy`; `model.embedding` span | One published provider call per observed formal request; unpublished/legacy provider paths are not claimed covered. |
| Browser first visible content and full answer | Browser clock, not backend spans or SSE `DoneEvent` latency | One earlier unverified and three later release-verified click-to-render observations; credible fixed-cohort P95 remains `N/A`. |
| Cross-stage correlation | Fixed E0 stage/resource/embedding spans share the request trace ID; selected KB/Release identity requires a private run manifest | Request IDs correlate stage spans for all five; only the later three have audited per-ordinal KB/Release mapping. |

No query text, KB ID, document text, raw candidate or credential is allowed in the new span attributes. Per-resource identity is an integer route ordinal; the private run manifest must map it to the selected KB/Release. Existing SSE `RetrievalEvent` still carries placeholder zeros and **must not** be treated as these measurements. Absent fields mean not observed, not zero.

## Verification so far

- Targeted Execution/Evidence/Tool/selected-scope and model-scope tests: 96 passed after initial instrumentation; a later selected-scope/trace/model-scope run with sink-failure and failure-status assertions: 76 passed. A subsequent Fixed E0 routing/stage regression selection passed 71 tests. Broader chat/retrieval/observability regression selection also passed. All runs used isolated `--basetemp` paths.
- A further G0 live-preparation run covering five trace/Fixed E0/routing/model suites passed 112 tests with isolated temp and pytest cache disabled while local API/Web remained healthy.
- Exact Task 2 trace and Fixed E0 contract suites were rerun on 2026-09-23 with an isolated `--basetemp` and pytest cache disabled: 19 passed in 2.35 s.
- After the owner-approved private scope record was implemented, eight affected backend suites passed together with isolated pytest temp and cache disabled: private scope/audit/expiry, selected scope, observability conversation reads, Fixed E0 Trace/contract, application config, retention and container wiring. `ruff check`, tracked diff whitespace and new-file trailing-whitespace checks passed. The local run was then exercised through the authenticated UI; this is not a full repository test or formal A/B.
- `ruff check` passed for modified Python files; `git diff --check` passed for edited tracked files. Pytest reported a non-fatal repository `.pytest_cache` permission warning and Starlette/httpx deprecation warning.
- Tests prove telemetry sink failure does not change governed answer/citations; a failed KB remains a whole-request refusal and emits error-status resource/request traces; typed span validation rejects KB IDs and a forged stage/name.

## First live diagnostic probe — excluded from browser P95

`介绍一下东华能源` was submitted from the fresh authenticated cloud-answer UI. Request `80b4c4d7-6dba-47dd-8181-781ad38282cc` completed over `/api/chat` with HTTP 200, `route=doc`, `query_type=fixed_e0_skill_primary`, and two visible governed citation sources. The page-local submit observer did not fire, so **first visible content and full browser answer are N/A** for this probe. Its backend query-log duration of **50,655 ms is one request, not a P95 baseline**.

| Stage or metric | Observed value |
| --- | ---: |
| Fixed E0 Query Routing | 1,734 ms |
| Retrieval request wall, three per-KB nodes | 20,747 ms |
| Per-resource wall, route ordinals 0 / 1 / 2 | 20,000 / 13,780 / 9,422 ms |
| Per-resource dense | 1,858 / 1,657 / 1,234 ms |
| Per-resource lexical | 1,516 / 327 / 30 ms |
| Per-resource Hybrid | 3,827 / 2,907 / 1,265 ms |
| Candidates recalled / selected per resource | 30 / 10 each |
| CrossEncoder calls per request | 3 (one per resource) |
| Per-resource CrossEncoder queue wait | 8,672 / 6,125 / 0 ms |
| Per-resource CrossEncoder inference | 6,219 / 4,359 / 8,062 ms |
| Actual published embedding provider calls / cache hits / provider latency | 1 / 3 / 547 ms |
| Evidence RRF + identity dedup (combined, integer precision) | 0 ms; separate split N/A |
| Analysis / Delivery | 27,937 / 0 ms |

The three resource spans carry ordinal and count but deliberately omit KB IDs. The current UI retrieval event also omits `resource_selection`; therefore exact selected KBs, their per-ordinal mapping and KB Release IDs are **unverified**. This probe demonstrates Per-KB rerank and already-working request-scoped published embedding reuse, but cannot establish the fixed-cohort baseline or a quality judgment. The backend-stage sum must not be substituted for browser-visible completion.

A second fresh cloud-answer conversation asked the same question after a page-local observer was dry-run with an empty disabled form. Request `d37dc38c-dc28-457c-baf5-cc070d14c95f` captured a real UI click: **52,029 ms to first answer content** and **52,038 ms to fully rendered answer**. The matching backend query-log duration was 50,797 ms; Retrieval wall was 20,302 ms, Query Routing 1,765 ms, Analysis 28,515 ms, CrossEncoder calls 3 and embedding provider calls 1 (670 ms). The first/full browser values are one valid *diagnostic* timing observation, not P50/P95. The response's `resource_selection` field was confirmed `null` by a local boolean-only projection of its SSE; neither network headers nor answer body were printed. Its exact selected KB/Release identities remain unproven, so it is excluded from the fixed-cohort baseline.

The second request's ordinal 0/1/2 resource wall times were 19,515/13,343/9,046 ms. Dense times were 1,827/2,094/969 ms, lexical 1,563/375/30 ms, and Hybrid 4,266/3,157/1,000 ms. Each resource recalled 30 and selected 10 candidates and invoked CrossEncoder once. Queue wait was 8,000/5,530/0 ms; inference was 6,187/4,281/7,968 ms; per-resource Coverage was 0 ms at integer precision. The separate `model.embedding` span recorded one provider call, three cache hits, and 670 ms provider latency. These are per-resource timings, not additive request wall time.

Read-only inspection found no audit rows for either earlier diagnostic request. The persisted authorized-catalog lineage records only a snapshot hash/ref and a catalog count of four, while the public retrieval spans record three selected ordinals without KB IDs. The Fixed E0 request packet's selected scope is held in request-local artifacts, so neither earlier request can be retroactively certified as the exact `pdf`/`PP`/`policy-v2` cohort. At the time of those probes no private scope record was enabled; the later owner-approved record does not backfill them.

## First request-time Release-verified fixed-cohort diagnostic

After owner approval, the separate private `scope.v1` evaluation record was enabled for local run `g0-20260923-0542`, expiring 2026-09-23 09:42:32 UTC. It is an observability-only switch; the formal path stayed `legacy_nodes` / `per_resource`. The API was restarted without database migration, the authenticated Web session was reused, and a new empty cloud-answer conversation submitted “介绍一下东华能源”. Request `3943535c-2d8a-47b6-96f0-9051bc5be703` has a same-request private selection record for ordered `pdf`, `PP`, `policy-v2` and pinned Releases `release-17784424f9d447e4b5a584732ce29954`, `release-eef8846a1b2c412aa9b64057d4b0f2de`, `release-7266cd1415e84d339281f71ad0a2acde`. This record includes selected/attempted KBs even if a KB yields no evidence; it does not prove answer correctness. The public Span/SSE contracts still omit KB IDs.

| Metric | Observed value |
| --- | ---: |
| Browser click to first visible answer / complete rendered answer | 50,446 / 50,446 ms |
| Backend query-log full request | 47,592 ms |
| Query Routing / Retrieval wall / Analysis / Delivery | 1,733 / 20,620 / 24,984 / 15 ms |
| Per-KB retrieval wall in selected order (`pdf` / `PP` / `policy-v2`) | 19,562 / 13,344 / 9,047 ms |
| Per-KB dense / lexical / Hybrid | 1,859/1,030/3,921; 687/452/1,780; 1,000/32/1,032 ms |
| Candidates recalled / selected per KB | 30 / 10 each |
| CrossEncoder invocations / queue wait / inference | 3 total; 8,328/6,906/0 ms; 6,202/4,297/7,937 ms |
| Per-KB Coverage | 15 / 0 / 0 ms (integer precision) |
| Published embedding provider calls / cache hits / provider latency | 1 / 3 / 562 ms |
| Evidence RRF + identity dedup | 0 ms combined at integer precision; separate split `N/A` |

The backend terminal record says `disposition=proceed`, `terminal_stage=delivery`, `refused=false`, with Retrieval and Execution invoked. An authorized `system.audit.read` browser-session GET returned the same request/run and KB order; durable audit recorded `credential_kind=auth_session`, `outcome=ok` and the run ID before return. The browser value is one valid, release-verified diagnostic measurement, **not** a P50/P95 distribution or an A/B result. No Global benefit or quality pass is inferred. The earlier two probes remain excluded because their selected KB/Release identities cannot be reconstructed.

## Controlled same-question diagnostic distribution (exploratory only)

The owner-authenticated browser ran the same question in three separate fresh cloud-answer sessions, under the same API process, selected scope and three pinned Releases. All three reached formal Fixed E0 Delivery without refusal. Every request's private scope was read through the `system.audit.read` endpoint and has a corresponding durable allowed-read audit row. Git HEAD was `df349ae678c7`, but the worktree had uncommitted G0 instrumentation/observability changes; this is **not** a frozen code revision for later A/B. The first sample followed the API restart; the next two were later same-process runs, not a controlled cache cold/warm experiment.

| Request | Browser first/full (ms) | Backend full (ms) | Query Routing / Retrieval / Analysis / Delivery (ms) | CE calls | Embedding calls / provider latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `3943535c-2d8a-47b6-96f0-9051bc5be703` | 50,446 / 50,446 | 47,592 | 1,733 / 20,620 / 24,984 / 15 | 3 | 1 / 562 |
| `d680ac31-3dc2-42df-b73b-e045a25c49af` | 57,379 / 57,379 | 54,984 | 1,655 / 20,324 / 32,780 / 16 | 3 | 1 / 531 |
| `f3449017-6b61-47ef-845e-3c9be8fe7e6a` | 54,443 / 54,443 | 51,937 | 1,655 / 20,850 / 29,187 / 15 | 3 | 1 / 547 |

For these **three observations only**, browser full-answer median/range was 54,443 / 50,446–57,379 ms; Retrieval wall median/range 20,620 / 20,324–20,850 ms; Analysis median/range 29,187 / 24,984–32,780 ms. These descriptive medians are **not accepted P50/P95 estimates**. Each request recalled 30 and selected 10 candidates per KB, performed one CrossEncoder call per KB (three total), and made one published Embedding provider call with three request-local cache hits. The first/full browser timestamps happened to coincide for this rendered answer shape; no general streaming claim follows. The old Evidence RRF/identity-dedup combined timer remained 0 ms at integer precision, and its separate components remain `N/A`.

Two additional *different* cross-topic prompts were attempted from separate sessions and are excluded from this Fixed E0 distribution: request `2c947d5d-eb09-4f40-bd7e-a868e3b87fd9` clarified at Query Routing (`REPORT_SCOPE_UNRESOLVED`, no Execution/Retrieval; browser 2,878 ms), while `24cea5c0-17bd-44fe-988b-1e7daad37d32` entered the legacy document path and refused after backend 69,500 ms (browser 72,712 ms). Neither had a `scope.v1` record. They are reported as one routing clarification and one full-request refusal among five diagnostic attempts, **not** as Fixed E0 retrieval failures. They expose route-mix risk for future Gold/A/B, but Query Routing and Analysis remain outside this performance Batch.

## Historical Task 2 observability change, now removed

- At this checkpoint, a private scope/run DTO, capability-gated read, observability-only flag and eval-only pruning branch temporarily existed. They were subsequently removed under the owner's simplified direct-implementation instruction; this paragraph records historical measurement provenance, not the current runtime or a rollback recipe. The five-layer call chain, Tool result, ranking, Coverage, Citation and SSE were not changed by the temporary addition.
- Runtime switch `FF_V2_MULTI_KB_EVAL_RECORD_V1=true` in local `.env` for run `g0-20260923-0542`, expires 2026-09-23 09:42:32 UTC; `FF_V2_OBSERVABILITY` and selected-scope Fixed E0 are prerequisites. The safe `.env.example` and example YAML remain false. A restart was required and performed; set this flag false and restart to stop private writes/reads immediately without code rollback. An expired run is inert even if the flag is left on.
- Scope-write failure does not affect user answers but makes the sample unusable. Audit-write/read-store failures deny the private read; unauthorized or API-key callers are denied. Typed eval-only cleanup passed isolated tests but has **not** been run against the active real file while the service may append; actual post-expiry cleanup proof is still required before formal A/B. No new Candidate `candidate.v1` ranking record exists yet.

## Missing gate evidence and next action

Two earlier authenticated probes lack exact KB/Release identity and remain excluded. Three newer same-question requests now have request-time three-KB/Release proof, successful terminal Trace and valid browser timing, but this is a tiny, single-question diagnostic rather than a credible question-mix or site-wide distribution. Fixed-cohort browser full-answer P95, Retrieval P50/P95, full-site P95, formal failure rate and quality deltas remain **N/A**, not passing. The earlier single ~49-second observation is excluded. G0 cannot be marked green until a controlled fixed-question mix and credible distribution are obtained, the RRF/dedup split is resolved or explicitly accepted as inseparable for the old algorithm, and the owner reviews the diagnostic baseline. The frozen `pdf`-only set is not multi-KB Gold; the seven-case candidate set still awaits owner business review/freeze. No strategy or default switch is approved by this checkpoint.

After this checkpoint, two independent fresh cloud-answer sessions tried the draft MK06 cross-KB question and a knowledge-base-specific rephrase. Both ended at Query Routing with `REPORT_SCOPE_UNRESOLVED`, without Execution, Retrieval or a private selected-scope record: request `b594b583-049a-4e53-8a4e-7311c37d2c4a` took 2,870 ms browser / 92 ms backend; `0d9d93dd-ea5d-4bca-be1c-f6a58f5ce853` took 2,881 ms browser / 94 ms backend. Across the seven diagnostic attempts after private-record enablement, three are same-question Fixed E0 successes, three are routing clarifications and one is a legacy-path refusal; these are **route-mix diagnostics**, not a controlled success/failure rate or P95 denominator. The owner then directed that representative manual questions and Gold business review follow the structural repair; the agent remains responsible for executing the controlled baseline and subsequent A/B. No more pre-repair live questions are counted toward G0; implementation may proceed only with the new connection disabled and deterministic tests, while G0/G1/G2 acceptance and default cutover remain pending.
