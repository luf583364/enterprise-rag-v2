# Primary Cutover and Production Readiness — 2026-09-03

## Decision

`NOT_READY_FOR_PRODUCTION`; `RESOURCE_AUTHORIZATION_ENFORCE_READY` and enabled
in the local full-verification profile.

The local full-verification profile now uses the implemented Primary path for
server session memory and disables passive Skill Resolver observation. The
resource-authorization selector is now `enforce` after the owner confirmed the
Organization and Sales membership semantics and the real V1/V2 comparator
reached zero unexplained differences. Production remains separately blocked by
Release/deployment gates.

## Runtime profile

| Control | Current local value | Decision |
| --- | --- | --- |
| `SERVER_SESSION_MEMORY_MODE` | `primary` | Primary enabled; server owns message history, revision, and idempotency |
| `FF_V2_SKILL_RESOLVER_SHADOW_V1` | `false` | Passive observer disabled; fixed E0 Primary path remains independent |
| reranker shadow selector | `false` | Live configured behavior, no comparison sidecar |
| query rewrite shadow selector | `false` | Stale comparison selector disabled; provider factory remains the runtime authority |
| router LoRA | `enabled=false`, `shadow=false` | Not promoted because no V2 runtime consumer exists; setting a bit would not create a governed Primary path |
| `FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` | `enforce` | V2 is the only local resource truth; rollback is `shadow` plus restart |
| `APP_ENV` | `dev` | Production environment not declared while release gates remain open |

## Authorization and database audit

- Local SQLite schema is at Alembic `20260831_0035`; authorization revision is
  28.
- All three active roles carry the functional capability
  `knowledge.query.execute`.
- The 2026-09-03 exact comparison originally found six `LEGACY_ONLY`
  assignments. On 2026-09-04, the owner confirmed that
  `organization-default` represents all ACTIVE users; V2 now models that
  canonical Organization source. After the confirmed Sales primary-membership
  update, the fresh real-data comparison reports all seven user/resource
  projections as `SAME` and no V1-only or V2-only differences.
- Active grants comprise three department Query grants (`PP`, `pdf`, `xlsx`)
  and one `organization-default` Query grant (`policy-v2`).
- Only `dhe04750`'s ACTIVE Sales primary membership was set to
  `access_enabled=true`; its Logistics secondary membership and every unrelated
  membership remain unchanged.
- Both governed Oracle slots are enabled, complete, read-only, require a
  non-privileged identity, and passed unsandboxed connectivity plus exact schema
  fingerprint validation.
- The five governed 2025 aggregate queries executed successfully; the
  independent sales amount/payable comparison reported zero mismatches.

The Organization semantic is resolved without per-user duplication, and the
confirmed Sales membership change was written through the governed service with
an audit record. Access Review reports `READY`, mode `enforce`, revision 28, and
no blocker codes. No blanket database privilege was granted and no control
plane was bypassed.

## Knowledge-base release closure

Five active knowledge bases (`PP`, `pdf`, `policy-v2`, `xlsx`, and `知识库`)
already point to their latest ready immutable Release, with all required
artifacts ready/approved. Three active legacy catalog entries cannot be moved by
pointer update because they have no Release:

- `kb1`: no governed document record and classification pending;
- `procurement-v2`: one active document and classification pending;
- `xls和xlsx`: one active document and classification pending.

Those three require an owner-approved classify/build/publish decision or an
explicit deactivation decision. Inventing a classification or silently hiding
them would violate the governed release boundary.

## Release gate

- The audit began on `batch/attachment-targeted-retrieval` at `2ecee2d`.
  During verification, another workspace operation switched the shared checkout
  to `main` and created `bd6610d` (`fix(web): align dialogue with server
  memory`). The final frontend gate includes that commit.
- The working tree contains a large multi-batch uncommitted changeset. It must
  be reconciled into reviewable commits before a production release tag.
- The final status scan reported 393 changed/untracked paths and no release tag
  at current `HEAD`.
- Frontend: 95 test files / 430 tests passed; production build passed; lint
  passed with zero errors and nine pre-existing style warnings.
- Backend: 3,923 collected tests completed with zero failures (expected skips
  remained); the four initially exposed contract-sync failures were corrected
  and the full suite reran green.
- The API started successfully from the updated local profile and `/healthz`
  returned `status=ok`, but advertised application version `0.0.0` while both
  release manifests declare `0.4.0`. Updating `app.__version__` also changes the
  parser/artifact identity and therefore must be handled as a governed release
  and index-rebuild decision, not a cosmetic hot edit. The interactive knowledge catalog correctly rejected a
  legacy deployment API key because that surface requires an authenticated user
  session. No user password was guessed, reset, or exposed to manufacture an
  authenticated smoke result.

## Required path to production

1. Classify and publish, or explicitly deactivate, the three release-less
   legacy knowledge-base entries.
2. Reconcile the dirty batch branch, run all gates on the release candidate,
   merge to `main`, update versions/changelog, and cut an annotated release tag.
3. Align the API runtime/artifact version with the release manifests, set the
   deployment environment to production, deploy the reviewed release candidate,
   and run authenticated smoke tests.

Rollback for server memory is `SERVER_SESSION_MEMORY_MODE=shadow` plus restart.
Rollback for the current resource authorization enforce cutover is
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=shadow` plus restart; neither
rollback changes grants or memberships.
