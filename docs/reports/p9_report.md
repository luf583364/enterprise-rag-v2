# P9 Report - DB governance hardening

Date: 2026-07-04

Implemented by Codex from `docs/decisions/p7_p11_execution_plan.md` P9 only.
Stopped after P9 as requested.

## Completed

1. **SecretProvider wiring (P9-1)**
   - `Container` now exposes `secret_provider`, defaulting to `EnvSecretProvider`.
   - `build_sql_executor()` accepts optional `secret_provider`.
   - DB slot passwords are resolved through the provider before executor
     construction.
   - If the provider returns `None`, the existing config value is used unchanged,
     preserving current `.env` / `${ENV}` expansion behavior.
   - No vault client was added.

2. **Per-role row filters (P9-2)**
   - `QueryCatalogItemConfig` gained optional
     `row_filters: dict[str, str] = {}`.
   - Row-filter fragments are validated with the same discipline as catalog SQL:
     no semicolon, no forbidden mutating verbs, and every placeholder must be
     declared in `required_slots` or `optional_slots`.
   - `build_query(..., role=...)` ANDs the matching role filter into the
     catalog SQL and binds its placeholders through the existing parameter path.
   - Roles without a configured filter keep the previous SQL unchanged.

3. **Role field matrix (P9-3)**
   - `QueryCatalogItemConfig` gained optional
     `role_fields: dict[str, list[str]] = {}`.
   - Catalog build fails loudly when a role references fields outside
     `result_fields`.
   - `result_policy` prunes columns/rows for configured roles.
   - Unconfigured roles keep existing result columns.
   - `application.example.yaml` includes commented owner-reviewed examples for
     `row_filters` and `role_fields`; they do not change runtime config.

4. **Denied-path audit-before-return (P9-4)**
   - P7 already enqueued audit before returning; P9 adds a gate assertion for
     policy-denied DB queries specifically.
   - With outbox plus a broken sink, denied query results return normally and
     the pending audit row is already durable in outbox.

## Contract Changes

- No SSE contract changes; `apps/api/app/schemas/events.py` was not touched.
- No existing `apps/web` files were edited for P9.
- `QueryCatalogItemConfig`: added optional `row_filters` and `role_fields`.
- `build_sql_executor`: added optional keyword-only `secret_provider=None`.
- `Container`: added `secret_provider`.
- `build_query`: added optional keyword-only `role=None`.
- `SqlQuery`: added optional `allowed_fields` list used by result policy.
- `DbService.query` signature is unchanged; existing optional `role` is now
  used for row filters and field pruning.
- `apps/api/config/application.example.yaml`: comment-only examples for
  `row_filters` and `role_fields`.

## Gate Commands

```powershell
cd apps/api
.venv\Scripts\python -m pytest app\tests\test_gate_p9.py -v
```
```text
collected 6 items
app\tests\test_gate_p9.py ......                                         [100%]
6 passed, 2 warnings in 1.18s
```

```powershell
.venv\Scripts\python -m pytest
```
```text
221 passed, 8 skipped, 2 warnings in 6.66s
```

```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
191 files already formatted
All checks passed!
```

Frontend gates (no frontend files were edited by this P9 work):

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
npm run build: succeeded
```

Build warning observed and unchanged in nature:
```text
(!) Some chunks are larger than 500 kB after minification.
dist/assets/ChartPanel-DU8Wo5pf.js 581.39 kB
```

## Manual Validation

Scratch command:
```powershell
cd apps/api
.venv\Scripts\python E:\TraeWorkStation\enterprise-rag-v2\.tmp\p9_manual_script.py
```

Transcript:
```json
{
  "scratch": "E:\\TraeWorkStation\\enterprise-rag-v2\\.tmp\\p9_manual_aa5831be",
  "sales": {
    "columns": [
      "ORDERNUM",
      "REGION",
      "AMOUNT"
    ],
    "rows": [],
    "warnings": [
      "no_rows"
    ]
  },
  "logistics": {
    "columns": [
      "ORDERNUM"
    ],
    "rows": [
      [
        "RD0792504250068"
      ]
    ],
    "warnings": []
  },
  "executed_sql": [
    {
      "sql": "SELECT ORDERNUM, REGION, AMOUNT FROM ORDERS WHERE ORDERNUM = %s AND (TENANT_ORDER = %s)",
      "params": [
        "RD0792504250068",
        "RD0792504250068"
      ]
    },
    {
      "sql": "SELECT ORDERNUM, REGION, AMOUNT FROM ORDERS WHERE ORDERNUM = %s",
      "params": [
        "RD0792504250068"
      ]
    }
  ],
  "audit": [
    {
      "query_id": "manual_role_policy",
      "outcome": "ok",
      "reason": "ok",
      "row_count": 0
    },
    {
      "query_id": "manual_role_policy",
      "outcome": "ok",
      "reason": "ok",
      "row_count": 1
    }
  ],
  "denied": {
    "warnings": [
      "access_denied"
    ],
    "pending_outbox": [
      {
        "id": 1,
        "kind": "audit",
        "payload": {
          "request_id": "3dacb2a0-9e06-4939-ae23-ee581c4d4306",
          "ts": "2026-07-04T03:57:17.153376+00:00",
          "db_slot": "sales_db",
          "query_id": "manual_admin_only",
          "release_id": null,
          "query_type": "sales_order",
          "slot_keys": [
            "order_no"
          ],
          "row_count": 0,
          "outcome": "denied",
          "reason": "access_denied",
          "latency_ms": 0,
          "schema_version": 1
        },
        "attempts": 1,
        "last_error": "manual broken sink"
      }
    ]
  }
}
```

The manual flow used one catalog item with both `row_filters` and
`role_fields`: `sales` added `AND (TENANT_ORDER = %s)` and returned zero rows;
`logistics` used the base SQL, returned one row, and was pruned to `ORDERNUM`.
Both successful role queries wrote audit records. A separate denied query with
outbox and a broken sink returned `access_denied` while leaving the audit row
pending in outbox before return.

## Notes / Gaps

- P9 adds the SecretProvider seam only. It does not integrate any real vault.
- Row filters are SQL fragments supplied by reviewed config. The framework
  validates SQL safety shape and placeholder declaration, but the business
  meaning of role-to-filter mappings remains owner-defined.
- Role field matrices are allowlists over declared `result_fields`; they do not
  rewrite the SELECT list sent to the database in this phase.
- Existing local untracked scratch/browser-profile files remain outside P9.
