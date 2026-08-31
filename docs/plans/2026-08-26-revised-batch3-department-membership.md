# Revised Batch 3 — Department / Membership Hardening

## 1. Overview

Implement the Department and DepartmentMembership organizational control plane without changing the existing Department-to-Knowledge-Base QUERY Grant V1 behavior. This is an in-place hardening of the established authority, not Resource Authorization V2.

## 2. Scope and non-goals

Included: Department tree and lifecycle; PRIMARY/SECONDARY memberships; membership validity and future authorization-source eligibility; authorization revision and audit; capability-gated administrative API and frontend organization management.

Excluded: Resource Grant subject/action model, any `ScopeGrant` change, owner/shared cleanup, data policy, access explanation, authorization audits, and Batch 4+ work. No commit is part of this work.

## 3. Compatibility contract

The existing V1 knowledge-scope reader remains unchanged. Its active-primary semantics are intentionally preserved. New secondary memberships and `access_enabled` must never grant knowledge-base access in this batch. The UI describes `access_enabled` as future eligibility, never as current access.

## 4. Design

- Upgrade the existing tables through one Alembic revision.
- Keep `is_primary` as the legacy V1 projection and add an explicit membership type kept consistent by the management service.
- Effective organizational membership requires active user, active department, active membership, and a current validity window. This computed context is distinct from the frozen V1 reader.
- Parent changes are cycle-checked and authorization-revisioned; disable affects the named department only.
- Security-relevant mutations are audited and revisioned atomically. Display-only mutations remain revision-neutral.

## 5. Verification plan

Test migration upgrade/downgrade/re-upgrade, tree cycle protection, concurrent primary reconciliation, secondary non-grant behavior, validity/lifecycle effective context, authorization revision/audit atomicity, capability guards, UI states, and regression suites. Stop after the Batch 3 handoff.
