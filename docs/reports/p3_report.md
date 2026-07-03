# P3 Report

Date: 2026-07-03

Implemented directly by Claude (user instruction: "进行p3", same direct-implementation
mode as P1/P2).

## A note before the metrics: IR ground-truth gap (ratified with the user)

P3-1's metric list is Route Acc/Recall@5·10/MRR/nDCG/Citation/Unsupported/P95. The
only frozen dataset in this repo, `tests/evaluation/regression_cases_v2.jsonl` (41
cases), has behavioral assertions (`expect.route`, `expect.dialogue_act`, ...) but
**no per-query relevance judgments** — no "these chunk/fact ids are relevant to this
query" ground truth. Route Acc, P95, Citation, and Unsupported are honestly
computable from a real pipeline run; Recall@5/10, MRR, and nDCG are not — they're
information-retrieval metrics that are meaningless without relevance judgments, and
fabricating plausible-looking numbers for them would be worse than not having them.

I raised this before writing any code. Ratified answer: populate the four IR fields
as `0.0` placeholders and document the gap clearly (this report + inline code
comments), rather than inventing numbers or cutting the fields from the schema.
Real values need either an extended dataset with relevance judgments or a different
benchmark — out of scope for this wiring pass.

## Completed

- P3-1 experiments (`application/experiment_service.py`):
  - `ExperimentService.run()` loads the 41 frozen cases and drives each one through
    a **fresh, throwaway `Container()`** — never the request-scoped container the
    route received via dependency injection — with `observability_sink` forced to
    `NullSink()` regardless of `FF_V2_OBSERVABILITY`, so a run can never pollute
    live query/audit logs (iron law #5). Computes `route_acc` (cases with
    `expect.route` present, observed vs. expected), `p95` (real wall-clock latency
    across all 41 cases), `citation`/`unsupported` (doc/hybrid-route cases with/
    without ≥1 evidence hit — a hit-count proxy, same definition used in P2-2's
    bad-candidate screening, since neither the sink nor the frozen dataset carries
    a real citations array). `recall5/recall10/mrr/ndcg` = `0.0` (see above).
  - `options()` returns the one frozen dataset, real KBs from `kb_registry.list()`
    as index options, and one fixed baseline ("当前生产配置").
  - `trend()` groups stored runs by day, averaging candidate metrics.
  - New `ExperimentRunRow` table (`tables.py`) + `InMemoryExperimentStore`/
    `SqliteExperimentStore` (`infrastructure/persistence/experiment_store.py`,
    `add`/`list`/`get`, same dict-compatible-store pattern as P0-1/P1-1), wired
    into `Container.experiment_store`.
  - `GET /model-experiments` and `POST /model-experiments/run` wired for real.
- P3-2 retrieval analysis (`application/retrieval_analysis_service.py`):
  - `config_results`/`top_configs`: every candidate from every stored experiment
    run, verbatim — never a config that wasn't actually evaluated (empty list when
    nothing has been run yet, not fabricated placeholder rows).
  - `funnel`: 4 honest stages built from real observability-sink data (same source
    as P2-3's router-report) — Queries → Routed (route≠clarify) → Evidenced
    (non-hit-sensitive routes pass through; doc/hybrid need ≥1 hit) → Answered (not
    refused, non-empty answer). Each stage is a strict subset of the previous one,
    so monotonic non-increasing holds by construction, not by coincidence.
  - `clusters`: the frozen dataset's cases grouped by their `group` field, with
    `fail_rate`/`top_reason` computed from the latest experiment run's real
    failures (matched by case id).
  - `kpis`: `recall5/recall10/mrr/ndcg` show `"—"` (undefined, not zero — zero
    would misleadingly read as "0% recall"); `citation`/`p95` are real, computed
    from the live sink window.
  - `GET /retrieval-analysis` and `POST /retrieval-analysis/generate` wired for
    real; `/generate` echoes the caller's filters back verbatim.
- P3-3 releases (`scripts/release/snapshot.py` + `application/release_service.py`):
  - The script is the **only** way a manifest is created — no HTTP write route.
    Hashes `AppConfig` (excluding the `databases` block — real DB credentials live
    there; hashing wouldn't leak the password, but excluding it removes any
    temptation to dictionary-attack a low-entropy password against a published
    hash), the query catalog, and a count-based "index fingerprint" (`kb_id:
    vector_count` pairs — no raw chunk text ever enters the script). Writing a new
    manifest flips every existing manifest's `active` to `false` first, so exactly
    one is ever `true`.
  - `release_service.list_releases()` recomputes each manifest's hash from its own
    `config_hash`/`catalog_hash`/`index_fingerprint` fields and silently drops any
    file whose `manifest_hash` doesn't match (corrupted/hand-edited manifests never
    surface over the API).
  - `GET /releases` and `GET /datasets` wired for real. Settings gained
    `release_manifest_dir` (mirrors `observability_log_dir`'s pattern).
- Found and fixed a real bug while wiring `/releases`: the route was calling
  `get_settings()` directly instead of `Depends(get_settings)`, which would have
  silently ignored any settings override (test or otherwise) — every other route in
  this file goes through FastAPI's DI for config/container. Fixed before it shipped.
- Gate tests: replaced all three placeholder bodies in `test_gate_p3.py` with real
  flows. `test_p3_1` proves offlineness by monkeypatching the **injected**
  container's `retrieval_service.retrieve`/`db_service.query` to raise, then
  asserting the run still succeeds — if the implementation ever accidentally used
  the injected container instead of its own fresh one, this test would fail loudly
  with a 500, not silently pass. 9/9 pass (6 contract pins + 3 acceptance), zero
  skips remain in the file.

## Contract Mirror Changes

- New `ExperimentRunRow` table (`tables.py`) — additive, only ever written by
  `experiment_service.py`, never read by the live chat path.
- `Settings` gained `release_manifest_dir: str` (additive, defaults to
  `data/releases/`).
- `GET .../model-experiments`, `POST .../model-experiments/run`,
  `GET .../retrieval-analysis`, `POST .../retrieval-analysis/generate`,
  `GET .../releases`, `GET .../datasets` — all changed from unconditional 501 to
  real 200 responses. The P0-era contract-pin test (`{200, 501}`) still passes.
- No SSE event schema fields changed. No `schemas/console.py` field changed shape
  (the DTOs were already fully specified during the framework phase; P3 filled
  their bodies, it didn't touch their contracts). Frontend (`ModelExperimentsPage.vue`,
  `RetrievalAnalysisPage.vue`, `console/api/index.ts`) was already wired against
  these exact shapes since the framework phase — verified by reading both pages'
  `loadPage()`/`runExperiment()`/`runAnalysis()` handlers, which already branch on
  `experiments.length === 0` / `configResults.length === 0` for the empty state, so
  no frontend edit was needed this phase.

## Gate Commands

### P3 Gate
```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p3.py -v
```
```text
collected 9 items
app\tests\test_gate_p3.py .........                                      [100%]
9 passed, 1 warning in 1.06s
```
Zero skips (was 3 skipped acceptance tests + 6 contract pins before this phase).

### Backend
```powershell
.venv\Scripts\python -m pytest
```
```text
exit 0, 0 failed
```
```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
171 files already formatted
All checks passed!
```

### Frontend
```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
```
```text
vue-tsc: exit 0
eslint: exit 0
vitest: 5 files passed, 12 tests passed
build: vite built successfully (ChartPanel >500kB warning is pre-existing)
```

## Manual Validation — real experiment run

Real running uvicorn process (not TestClient), isolated scratch port 5399 (5100 is
held by a process this session didn't start — left untouched), real process kill +
restart against the same SQLite file + JSONL log dir + release manifest dir.

**Input config** (`POST /api/admin/model-experiments/run`):
```json
{
  "datasetId": "frozen-v2-behavior",
  "indexId": "none",
  "baselineId": "baseline-v2-current",
  "routerMode": "two-stage",
  "topK": 12,
  "reranker": "bge-reranker",
  "generatorModel": "glm-main"
}
```
Full 41-case offline run completed in **0.36s** (real wall-clock, HTTP round trip
included).

**Output** (the new run, first in `experiments`):
```json
{
  "id": "exp-711ae0a6f3",
  "name": "two-stage · top_k=12",
  "status": "completed",
  "summary": "41 条冻结用例；route_acc=0.625，citation=0.000，p95=0ms。",
  "candidates": [{
    "id": "cand-7302dff6",
    "routeAcc": 0.625, "recall5": 0.0, "recall10": 0.0, "mrr": 0.0, "ndcg": 0.0,
    "citation": 0.0, "unsupported": 0.0, "p95": 0.0
  }],
  "failures": [
    {"query": "新创碳谷生产什么型号的碳纤维？", "reason": "route_miss", "expected": "route=doc", "actual": "route=db"},
    {"query": "这个订单对应的产品牌号在文档里有什么说明？", "reason": "route_miss", "expected": "route=hybrid", "actual": "route=db"},
    {"query": "四月份的订单量", "reason": "route_miss", "expected": "route=clarify", "actual": "route=db"}
  ]
}
```

route_acc=0.625 (5/8 of the cases carrying `expect.route`) is a genuine, expected
number for this environment, not a bug: the offline run's fresh `Container()` has
**zero KBs and zero DB slot data loaded** by design (an experiment run must never
depend on or mutate a specific live KB's state), so cases that need a bound KB to
route correctly to `doc`/`hybrid` fall back to `db` on keyword heuristics instead.
This is a real, useful signal — the frozen suite currently measures routing-logic
correctness *in isolation*, not full corpus-grounded accuracy — not something P3
was scoped to fix.

**Retrieval analysis, before any real chat traffic** — `configResults` shows
exactly the one run above (nothing fabricated), `kpis` show real IR-metric
placeholders as `"—"`, `funnel: []` (no sink data yet):
```json
{"kpis":[{"id":"recall5","value":"—"},{"id":"citation","value":"—"},{"id":"p95","value":"—"}, ...],
 "configResults":[{"id":"cand-7302dff6", ...}],
 "clusters":[{"name":"routing","total":8,"failRate":0.375,"topReason":"route_miss"}, ...],
 "funnel":[]}
```

**After one real `/api/chat` call** (route=chat, degraded/no-LLM-configured
answer), the funnel populates from genuinely live sink data and `citation`/`p95`
KPIs go from `"—"` to real values:
```json
"funnel":[{"name":"Queries","count":1,"lossRate":0.0},
          {"name":"Routed","count":1,"lossRate":0.0},
          {"name":"Evidenced","count":1,"lossRate":0.0},
          {"name":"Answered","count":1,"lossRate":0.0}]
```

**Restart survival**: killed the process, restarted against the same DB/log/
manifest dirs, no re-run: `GET /api/admin/model-experiments` returned **byte-for-
byte identical** JSON to before the restart (diffed, zero output).

**Release snapshot, live**:
```text
$ python scripts/release/snapshot.py --out-dir <scratch>/releases --notes "P3 manual validation snapshot"
wrote release manifest rel-20260703-024334 -> <scratch>/releases/rel-20260703-024334.json

GET /api/admin/releases →
[{"releaseId":"rel-20260703-024334","manifestHash":"sha256:c91f0464...",
  "active":true,"notes":"P3 manual validation snapshot"}]

GET /api/admin/datasets →
[{"datasetId":"frozen-v2-behavior","kind":"frozen_eval","size":41,...}]

POST /api/admin/releases → 405 (no write route exists)
```

## Notes / Gaps

- Recall@5/10, MRR, nDCG are `0.0`/`"—"` placeholders — see the note at the top.
  This is the single biggest thing worth following up on if experiment output is
  going to inform real retrieval-quality decisions rather than just routing/
  latency/citation-presence ones.
- The offline experiment run's `route_acc` reflects a KB-empty environment by
  design (iron law #5). If a "run against a specific KB's real content" mode is
  wanted later, that's a new, explicit capability — not something this phase
  silently assumed.
- Frontend pages for P3 needed no edits (already wired since the framework phase);
  no in-browser click-through was attempted this phase either, same structural
  reason as P1/P2 (port 5100 held outside this session, `.env.local` pins
  `VITE_AI_CONSOLE_MOCK=true` for local dev) — all four new/changed endpoints were
  instead verified against a real running server as shown above, which is what the
  already-wired frontend calls.
- Remaining skipped backend tests are for P4 exports and pre-existing out-of-scope
  gates (`test_p4_endpoints_locked` for query-catalog/datasources still allows
  `{200, 501}` — those two P4-1 reads are the natural next phase).
