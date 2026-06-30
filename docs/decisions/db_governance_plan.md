# DB governance — Governed NL2Query work plan (Catalog → Policy → Param exec → Result policy → Audit)

> The mode the owner adopted for V2 DB question-answering: **Governed NL2Query**,
> not free-form Text-to-SQL. The LLM (and the deterministic slot extractor)
> only produce an *intent + slot values*; the program executes a *pre-approved*
> query from a declarative catalog, enforces access policy, binds parameters,
> and masks/limits the result. No model output ever becomes SQL.
>
> This document fixes the staged plan, what shipped in Stage 1, and — critically
> — the **business truths only the owner can fill**. It lives inside V2 **P3**
> (DB QA + routing). Companion runtime view: `../architecture/system_operating_guide.md` §2.2 (db route).

## The core principle (non-negotiable)

**The LLM proposes intent; the program executes only approved queries.** There is
no path where user text or model output is concatenated into SQL. Five rules
override any convenience:

1. **No free-form SQL.** The set of executable queries is the declarative Query
   Catalog (an allowlist). Slot extraction picks an intent → catalog picks a
   query → the builder only binds parameters. (`domain/db/catalog.py`,
   `sql_builder.py`)
2. **Parameterized only, `%s` bound, never interpolated.** Catalog SQL uses
   `:name` placeholders; the builder rewrites them to positional `%s` and
   collects an ordered param tuple. User values are *only* bound params.
   (`sql_builder._bind_catalog_sql`, `infrastructure/db/mysql_executor.py`)
3. **Fail closed on missing slots.** `has_valid_slot` False → `no_db_slots`
   refusal, never an unfiltered scan (V1's `db_query_guard`). A catalog query
   whose required slot is absent returns nothing. (`db_service`, `sql_builder`)
4. **Catalog is validated at load.** SELECT-only, no `;`, no DML/DDL verbs, no
   `SELECT *`, must declare `result_fields`, must contain every required-slot
   placeholder — or it raises at construction. (`catalog._validate_catalog_sql`)
5. **Result is governed, not raw.** Row-limit (`max_rows` → `result_truncated`)
   and sensitive-field masking (`***`) happen after execution, before the
   answer layer ever sees rows. Missing requested fields go to `missing_fields`,
   never fabricated (E1). (`result_policy.py`, `result_formatter.py`)

## The pipeline (mapped to the repo)

```
user text
  → extract_slots (regex: RD\d{8,16} order, 牌号/型号 brand)      domain/db/slots.py
  → QueryCatalog.match(query_type) → approved QueryCatalogItem    domain/db/catalog.py
  → enforce_query_policy(role)  ── access_denied if role ∉ roles  domain/db/policy.py
  → build_query → SqlQuery(%s, ordered params, columns, limits)   domain/db/sql_builder.py
  → SqlExecutor.execute (RoutingSqlExecutor → MySql | InMemory)   domain/db/executor.py
                                                                  infrastructure/db/
  → format_result (dedupe, missing_fields)                        domain/db/result_formatter.py
  → apply_result_policy (row limit + sensitive mask)              domain/db/result_policy.py
  → DbResultDTO → chat_service → TableEvent
```

Config seam: the catalog + DB connection slots are declared in
`apps/api/config/application.example.yaml` (safe, no secrets), loaded by
`app/core/app_config.py`. Runtime overrides via `application.local.yaml` or
`V2_CONFIG_FILE`; secrets via `${ENV}` expansion only. **Runtime never reads
V1's `database.yaml`** — DB connections come solely from the unified V2 config
(`infrastructure/db/factory.py`).

## Staged plan

### Stage 1 — Declarative Catalog + Result Policy + connection seam  ✅ shipped (this batch)

- `domain/db/catalog.py` — `QueryCatalogItem` (id / query_type / db_slot /
  required_slots / optional_slots / roles / max_rows / sql / result_fields /
  sensitive_fields) + load-time SQL validation.
- `domain/db/result_policy.py` — row limit + sensitive masking, stamps
  `query_id`/`db_slot`/`result_limit` into `query_meta`.
- `domain/db/policy.py` — `enforce_query_policy` access-policy **seam** (role ∉
  `roles` → `access_denied`, evaluated *before* the executor runs).
- `core/app_config.py` + `config/application.example.yaml` — unified YAML config
  (databases + governed_query catalog), env-expansion, example/local merge.
- `infrastructure/db/mysql_executor.py` + `factory.py` — real MySQL adapter
  (SQLAlchemy, `require_non_root`, positional `%s`), DB-slot routing executor;
  test env → deterministic `InMemorySqlExecutor`.
- Wired through `application/container.py` → `DbService(catalog, default_role)`.
- Tests: `test_db_catalog_policy.py`, `test_app_config.py`,
  `test_mysql_executor.py`, `test_db_executor_factory.py` (+ existing
  `test_db_and_routing.py`). Backend 122 green.

### Stage 2 — Access Policy becomes load-bearing (role → permission)  ⏳ needs auth + owner truth

The policy seam exists but is **not yet enforced from real identity**:
`chat_service` calls `db_service.query(query)` with no role, so every query runs
as `default_role` ("system"), which the seed catalog grants. To make Stage 2
real we need: (a) authenticated user → role on the request (depends on P4 auth),
(b) owner-defined role→permission matrix, (c) thread `role` from request through
`run_chat_stream` → `_run_db_answer`. Empty `roles: []` on a catalog item = open
to all — owner must decide per query.

### Stage 3 — Audit trail  ⏳ ride with P4 observability

Every governed query attempt (who / role / query_id / slots / row count /
allowed-or-denied / latency) emits a structured audit record. Deferred to land
with the P4 observability flywheel so audit, trace, and bad-case capture share
one sink rather than a bespoke DB-only logger.

### Stage 4 — Controlled Text-to-SQL  ⛔ not now (explicitly out of scope)

A future, *bounded* generated-SQL path (schema-constrained, validated against
the same allowlist invariants, human-approved before promotion) is recorded
here only so the staged catalog isn't mistaken for the ceiling. We do **not**
build it until the catalog proves insufficient and the owner asks. The current
design's whole point is that we never need free-form SQL on the live path.

## ⚠️ Business truths only the owner can fill (the catalog is seed-only)

The shipped catalog is seeded from V1 `testlink`/`products` templates **purely
to exercise the machinery**. Every entry is **待 owner 确认**. None of the
following can be delegated to Claude/Codex — they are real business semantics:

| Truth | Where it lives | Current seed (placeholder) |
|---|---|---|
| **Which queries are allowed** | `governed_query.catalog[].id`/`description` | `order_detail`, `product_info`, `orders_by_brand` |
| **Required slots per query** | `catalog[].required_slots` | `order_no` / `brand_number` |
| **Row-count ceiling per query** | `catalog[].max_rows` | 1 / 10 / 10 |
| **Sensitive fields to mask** | `catalog[].sensitive_fields` | **empty — nothing masked yet** |
| **Exposed columns (no `SELECT *`)** | `catalog[].sql` + `result_fields` | V1 column names (`订单号`,`销售价格`,`客户名称`…) |
| **Role → permission matrix** | `catalog[].roles` + `default_role` | all of `system/admin/sales/logistics` |
| **DB schema registry** (which tables/columns may be exposed) | `catalog[].sql` `FROM`/columns + `databases.*` | `testlink`, `products` on `business_db_1` |
| **Real DB connection** | `databases.business_db_*` (env) | `enabled: false`, `${ENV}` unset |

### Owner decisions recorded 2026-06-29

Grounded against V1's real behavior (`demo/db_qa.py:127-393`, `database.yaml`):
V1 ran the same 3 templates **plus** a flexible mode (dynamic field selection,
`客户名称 LIKE` fuzzy customer search, customer+tonnage aggregation); V1 did
**no** masking and had **no** role concept; V1 used `testdb`/`testlink`/`products`
with `require_non_root: false`.

| Question | Owner decision | Action |
|---|---|---|
| **Sensitive fields** | Mask **客户名称 (PII)** + **销售价格 (commercial)** | `sensitive_fields` to be set on the queries exposing them (order_detail: both; product_info: 销售价格; orders_by_brand: 客户名称), once the catalog file settles — see collision note below |
| **Roles** | **Keep all-open, defer to P4 auth** | No change; Stage 2 stays a built-but-not-load-bearing seam |
| **Real DB schema** | **Resolved 2026-06-30**: real DBs are **Oracle 11.2** — sales `DISSUSER.OR_ORDER` (order# `RD…`), express `EXPUSER.EP_EXPRESSORDER` (运单# `EP…`). Not the old testlink/products. | Curated exposable columns + real Oracle Query Catalog seed + Codex build list in **[db_governance_schema_grounding.md](db_governance_schema_grounding.md)**. Status-enum labels + role matrix still owner-TBD |
| **V1 flexible queries** | **Record in capability ledger, defer** | Logged in `../migration/v1_v2_capability_ledger.md` (DB 柔性查询 row); must be re-expressed as parameterized catalog entries before the P5 shadow comparison or V2 is not a superset |

> ⚠️ **Config-file collision (2026-06-29):** a parallel V1→V2 config-unification
> batch (`config_autofill.py`, `fill_v2_config_from_v1.py`, embedding/llm factory
> refactor) is actively rewriting `apps/api/config/application.example.yaml` —
> it restructured the file and is re-genericizing catalog columns/table names
> toward placeholders (matching the "real schema differs" decision). The
> sensitive-field decision above must land wherever that batch settles the
> catalog; it was **not** applied to the live YAML here to avoid racing the
> concurrent writer. Reconcile when that batch is committed: the catalog must not
> be silently dropped, and `sensitive_fields` for 客户名称/销售价格 must be present.

> Maintenance: when Stage 2/3 land, update §5 (live/stub table) of
> `system_operating_guide.md` and the staged-plan checkboxes above.
