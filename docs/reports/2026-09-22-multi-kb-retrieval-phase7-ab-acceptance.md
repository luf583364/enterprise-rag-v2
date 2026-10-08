# Phase 7 — Multi-KB Retrieval Online A/B Acceptance

## Decision

**PHASE7_BLOCKED.** Do not promote `global` as the accepted default and do not remove `per_resource`. No valid online A/B samples were collected. The authenticated production-style chat path currently does not invoke the multi-KB strategy boundary being compared. A successful chat request cannot be counted as a `global` retrieval sample merely because the global flag is on.

This is an acceptance blocker, not evidence that `global` is slower or lower quality. No retrieval algorithm, model, weight, budget, RRF constant, safety control, SSE contract, or frontend code was changed in Phase 7.

## Authenticated preflight (2026-09-23)

The owner logged in interactively through the ordinary UI. The same browser session received HTTP 200 from `/api/auth/me`, `/api/auth/me/access-context`, `/api/knowledge-bases/accessible`, and the formal `/api/chat`. No deployment key, synthetic principal, token export, or direct service call was used for the online probe.

| Field | Observed value |
| --- | --- |
| Actor | `a4f9c3e4-20e7-4566-9387-b8da765db119` |
| Role / department | `admin` / `IT` |
| Auth session | Valid; `/api/auth/me` returned 200 before and after API restart |
| Authorization revision | `44` |
| Readable, release-ready KBs | `PP`, `pdf`, `policy-v2`, `xlsx`, `知识库` (5) |
| Intended 3-KB scope | `pdf`, `PP`, `policy-v2` |
| `pdf` release | `release-17784424f9d447e4b5a584732ce29954` |
| `PP` release | `release-eef8846a1b2c412aa9b64057d4b0f2de` |
| `policy-v2` release | `release-7266cd1415e84d339281f71ad0a2acde` |
| Model-access release | `101ef13da0684092ac7970e078338ddd`; published Embedding-3 and GLM-5.1 shown by the authenticated availability API |
| Code revision | `df349ae678c78ee334337310f7526cdd091c744a`; worktree dirty before this phase |
| Runtime switches | `FF_V2_GLOBAL_KB_RERANK_V1=true`, `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=true`, `FF_V2_DOCUMENT_RAG_PRIMARY_V1=true`, `FF_V2_NETWORK_MODES_V1=true` |
| Multi-KB profile | `global`, per-KB recall 20, global rerank 30; RRF `k=60` unchanged |

The manifest is **not frozen**: the actual online path cannot expose or exercise the A/B strategy, and the `retrieval` SSE event for Fixed E0 does not project a `ResourceSelectionTrace`. A/B equality of actual searched KBs and release snapshots therefore cannot be established from the public request record. The authenticated accessible catalog and `scope.authorized` span demonstrate that the authorization controls ran; they do not substitute for an A/B scope-equality proof.

## Formal chat probe and call-chain finding

The clean, UI-created cloud-bound conversation sent `介绍一下东华能源` to `/api/chat` with an explicit three-KB scope. Request `146c08c3-2846-4af9-a1ed-c455fc1e69b7` returned a complete answer and a citation event over the formal SSE endpoint; citation count and accuracy were not adjudicated. Its query log reported `route=doc`, `query_type=fixed_e0_skill_primary`, `execution_invoked=true`, `retrieval_invoked=true`, and `terminal_stage=delivery`; trace contained `scope.authorized` and `resource.catalog.snapshot.bound`.

The request's `retrieval` event had `planner=fixed_e0_execution_plan.v1`, `resource_selection=null`, and zero vector/rerank counters. The query log also recorded zero retrieval diagnostic counters despite `retrieval_invoked=true`. No `chat.retrieval` span with per-KB or global rerank diagnostics was present for this request. Its approximately 49-second end-to-end duration, observed while the backend suite was running, is **not** a Retrieval latency measurement and is excluded from A/B statistics.

The code path explains the mismatch:

1. `chat_service.run_chat_stream` takes the enabled Fixed E0 interlock and calls `FixedE0ChatPrimary` before the document RAG compatibility branch.
2. `KnowledgeSearchTool.execute` invokes `RetrievalService.retrieve(query, knowledge_base_id, ...)` once for each execution node/KB.
3. `RetrievalService.retrieve` is the single-KB path; it does not inspect `multi_kb_rerank_strategy` or call `finalize_multi_kb`.
4. The `global` vs `per_resource` switch is consumed by `AnswerService` when it calls either `retrieve_raw` + `finalize_multi_kb` or per-KB `retrieve` + `merge_evidence_packs`. Fixed E0 does not invoke this `AnswerService` multi-KB orchestration.

Changing only `rerank_strategy` on the currently enabled formal chat path therefore cannot compare `Per-KB Rerank → RRF` against `Hybrid → RRF → Dedup → Global Rerank → Coverage`. Disabling Fixed E0, changing another feature flag, or calling `RetrievalService` directly would break the specified one-variable online A/B contract, so none was done.

Two failed preflight calls are excluded: an unbound legacy conversation ended in `KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE`; an old cloud-bound conversation ended in the expected `egress_source_denied` because its historical input/source authorization was not reusable. A fresh UI-created cloud-bound conversation succeeded without weakening those controls.

## Frozen evaluation coverage

`tests/evaluation/retrieval_cases_v1.jsonl` has 10 existing, unmodified document-level gold cases: five `report_market`, five `benchmark_spec`, all scoped to `pdf`, with `relevant_files` labels. It does not contain labeled multi-KB, policy, overview, source-coverage, temporal, or insufficient-evidence cases. Those categories cannot be invented or counted as passing. The current formal chat output also does not expose the complete ranked retrieval list needed to apply the repository's existing document-level Recall/MRR/nDCG implementation to the online run.

## A/B result table

`N/A` means **not evaluated**, not zero, equality, or absence of regressions.

| Metric | `per_resource` | `global` | Delta / reason |
| --- | ---: | ---: | --- |
| Recall@5 | N/A | N/A | No strategy-distinct online ranked lists |
| Recall@10 | N/A | N/A | Same; no multi-KB gold |
| MRR | N/A | N/A | Same |
| nDCG@10 | N/A | N/A | Same |
| Evidence Coverage | N/A | N/A | No matched A/B evidence set |
| Source Coverage | N/A | N/A | No labeled multi-KB source requirements |
| Citation Accuracy | N/A | N/A | No matched A/B and no applicable gold adjudication |
| Answer Correctness | N/A | N/A | No reliable gold/evaluator; manual review required |
| CrossEncoder calls/request | N/A | N/A | Fixed E0 does not report multi-KB strategy counters |
| Embedding provider calls/request | N/A | N/A | Fixed E0 does not report this counter |
| Retrieval P50 / P95 | N/A | N/A | No valid strategy-distinct Retrieval samples |
| Rerank inference P50 / P95 | N/A | N/A | Same |
| Rerank queue-wait P95 | N/A | N/A | Same |
| Improved / regressed / unchanged cases | N/A | N/A | Zero cases evaluated; regression status unknown |

Required per-KB dense/lexical/hybrid timings, parallel recall, RRF/dedup/coverage timings and candidate counts are likewise unavailable for the current Fixed E0 online path. No 7–12-second or P50 <10-second claim is made. The earlier ContextVar single-flight already limited the old path's actual embedding provider call count; no `3 → 1` provider-call gain is claimed.

## Regression and safety review

No A/B regression classification was possible. In particular, Policy, Numeric, Temporal, Multi-KB, Source Coverage, and Evidence-insufficient gates remain **NOT VERIFIED**. The fresh request showed the ordinary auth, ScopeGrant, release-snapshot, Evidence, Analysis, Citation and Delivery machinery still running; it did **not** prove their A/B equivalence. The two preflight denials demonstrate fail-closed behavior and were not treated as retrieval quality failures.

## Backend gate

Full scoped suite command: `apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests tests --basetemp=.pytest_tmp/phase7_backend_module_20260923`. **Passed: 5909 passed, 39 skipped, 0 failed**, exit code 0, in 3084.30 seconds (51:24). There were 1841 warnings, mostly SQLAlchemy/Python 3.12 deprecations plus a pytest cache-directory permission warning; the cache warning did not affect collection or the test exit code. The plain `pytest` entrypoint initially hit a collection import issue for `test_activate_knowledge_analysis_egress.py`; direct `python -m pytest apps/api/app/tests/test_activate_knowledge_analysis_egress.py` passed 2 tests, and the full suite was run with `python -m pytest` rather than excluding that test. No `data/verification` historical-log collection was requested.

## Decision and unblock conditions

Do **not** change the default, cut traffic, or delete `per_resource`. First obtain owner-approved integration of the existing multi-KB `AnswerService` strategy boundary into the current Fixed E0 execution capability (or another declared official strategy-aware entrypoint) without bypassing ScopeGrant, Release, Evidence, Coverage or Citation controls. Then expose request-level strategy, actual selected KB/snapshot identities, raw ranking and required stage timings through an approved governance-safe trace, and obtain frozen multi-KB/policy/temporal/source gold labels. Only then freeze a one-variable manifest and run alternating, repeated, authenticated A/B requests on the same code/data/model/authorization revisions. This is a subsequent implementation/acceptance task, not a Phase 7 algorithm change.

Current rollback remains available: set the `RetrievalProfile` strategy to `per_resource` or turn `FF_V2_GLOBAL_KB_RERANK_V1=false` and restart the API. The active Fixed E0 path is unaffected by that switch today; the compatibility multi-KB path is the one it controls.
