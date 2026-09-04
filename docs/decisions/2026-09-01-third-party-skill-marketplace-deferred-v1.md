# Third-Party Skill Marketplace Deferred V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-10`)

## Context

The first-release Skill Runtime supports only curated built-in E0 declarations.
Dynamic Plugin/MCP discovery, filesystem scanning, package installation, or hot
reload would make unreviewed code, credentials, dependencies, and network effects
part of the production control plane.

## Decision

1. The current product does not provide a third-party Skill or MCP marketplace,
   runtime installation, automatic discovery, hot reload, or user-directory scan.
2. Server-side code must not execute repository `.agents/skills/*/SKILL.md` files
   or treat development/Codex Skills as production runtime plugins.
3. Future non-built-in Providers require a separately approved supply-chain and
   Provider lifecycle boundary. A Skill Catalog entry alone never installs code,
   grants authority, or supplies credentials.
4. Before any external Provider traffic, the owner must approve publisher identity,
   signature and immutable digest verification, SBOM and dependency lock review,
   SAST/SCA/license/secret scanning, controlled credential brokerage, egress
   allowlists, isolation limits, quarantine, revocation/kill switch, audit,
   compatibility, and rollback semantics.
5. Even after those controls exist, every Provider capability remains subject to
   the accepted ExecutionPlan/PlanExecutor, ScopeGrant, effect-class, Evidence,
   Analysis, and Delivery boundaries. A marketplace cannot add an alternate Tool
   executor or authorization authority.

## Consequences

- The repository's development Skills remain offline/incubation material only.
- First-release releases are reproducible because all executable declarations and
  adapters are built-in, reviewed, version-pinned, and independently deployable.
- P6 may later admit explicitly enterprise-approved Providers; it does not imply
  an open public marketplace or unsupervised MCP connectivity.

## Verification

- No current production code dynamically scans, imports, or executes `SKILL.md`,
  MCP manifests, or third-party Provider packages.
- A future Provider proposal must have positive and negative supply-chain tests,
  revocation drills, egress/credential isolation tests, audit/replay tests, and a
  default-disabled rollback path before it can receive production traffic.

## References

- `docs/decisions/2026-09-01-dsh-structure-adaptation-boundary-v1.md`
- `docs/decisions/2026-09-01-skill-capability-tool-separation-v1.md`
- `docs/decisions/2026-09-01-effect-class-boundary-v1.md`
- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
