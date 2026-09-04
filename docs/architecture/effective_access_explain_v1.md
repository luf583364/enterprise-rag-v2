# Effective Access Explain V1

Effective Access Explain is an administrator-only read projection. It does not
create an authorization decision, ScopeGrant, Grant, Membership, or runtime
mode change. Authorization Decision remains the sole security truth; Explain
projects existing Capability, membership, V1/V2 resource-authorization and KB
availability results. Access Review separately scans the same control-plane
facts for governance findings.

The V1 request is restricted to `KNOWLEDGE_BASE` and `QUERY`. It reports account
state, required functional capability and providing roles, memberships,
authorization sources, V1 and V2 decisions, effective runtime decision source,
availability, reason codes and authorization revision. `legacy` and `shadow`
take V1 as the effective source; `enforce` takes V2.

The configured canonical Organization represents all ACTIVE, enabled users.
Explain reports its V2 source as `ORGANIZATION_GRANT`; it does not map that
source to a Department or fabricate memberships. Non-canonical Organization
IDs and inactive users remain denied.
