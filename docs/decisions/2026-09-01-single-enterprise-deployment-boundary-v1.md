# Single-Enterprise Deployment Boundary V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-11`)

## Context

The enterprise Skill Runtime design originally treated multi-tenant SaaS as a
possible future phase. The owner has now fixed the product boundary: this system
will be deployed and used inside one enterprise only.

The application still needs strong internal authorization and data isolation
across users, departments, roles, knowledge bases, sources, entities, documents,
rows, fields, and connectors. Those controls already belong to the existing RBAC,
capability, ScopeGrant, source/entity binding, row/field policy, credential, audit,
and release control plane. They do not require a SaaS tenant model.

## Decision

1. `enterprise-rag-v2` is a single-enterprise deployment. Multi-tenant SaaS is
   explicitly `OUT_OF_SCOPE`, not a deferred roadmap item.
2. The project will not introduce an authoritative `tenant_id`, tenant-owned
   Catalog, tenant quota, tenant secret, tenant cache/index partition, tenant
   object-storage namespace, or tenant-specific runtime branch.
3. `workspace`, department, role, or organization labels must not be redefined as
   a tenant surrogate.
4. Enterprise-internal authorization remains mandatory for users, departments,
   roles, functional permissions, knowledge bases, sources, entities, documents,
   attachments, rows, fields, connectors, credentials, budgets, releases, and
   audit access.
5. A future change to a multi-tenant commercial model would require a new owner
   decision, a superseding ADR, schema and storage migration, cache/index/object
   isolation design, credential separation, idempotency ownership changes, and
   full cross-tenant security testing. No dormant multi-tenant path is approved.

## Consequences

### Positive

- Avoids premature tenant abstractions, database keys, indexes, branches, and
  operational complexity that provide no value to the current product.
- Keeps the Skill Runtime focused on governed autonomy, internal RBAC, data scope,
  evidence quality, progress, effects, and operational reliability.
- Simplifies Catalog, provider, credential, quota, audit, and deployment ownership.

### Negative

- The system cannot later be marketed as multi-tenant SaaS without a substantial
  architecture and migration program.
- External customer isolation cannot be inferred from current `workspace` or role
  structures.

### Neutral

- Approved internal or external Skill Providers may still be used inside the one
  enterprise, but they remain subject to signature, egress, credential, policy,
  audit, and revoke controls.
- Department and role boundaries remain business authorization concepts, not
  infrastructure tenants.

## Alternatives Considered

### Keep multi-tenancy as a deferred future phase

Rejected because it encourages speculative tenant fields and abstractions in the
current implementation, increasing cost and ambiguity without an approved product
need.

### Treat `workspace` as the tenant identifier

Rejected because `workspace` has an existing application meaning and does not by
itself provide authoritative isolation across storage, caches, indexes, secrets,
idempotency, audit, and provider execution.

## Verification

- New Skill Runtime contracts and migrations contain no tenant field unless this
  ADR is explicitly superseded.
- Authorization tests continue to cover user, role, department, resource,
  knowledge-base, source/entity, row, and field boundaries.
- Roadmaps and product copy do not claim multi-tenant SaaS capability.
- Provider governance is enterprise-scoped and does not introduce hidden
  tenant-specific execution branches.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/plans/2026-09-01-enterprise-skill-runtime-post-v0.1-upgrade-roadmap.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/architecture/rbac_role_model_v1.md`
- `docs/architecture/scope_grant_v2_runtime_cutover.md`
