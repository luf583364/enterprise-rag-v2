# ADR: Document Primary is the only online data path

- Status: Superseded
- Date: 2026-08-20
- Decision owner: repository owner
- Superseded by: `2026-08-20-governed-capability-mainline-v1.md`

## Historical decision

This ADR briefly selected Document Primary as the only online data path. It is
retained as decision history because the implementation was committed and then
superseded before the `v0.3.0` release. The superseding ADR restores the existing
governed business capabilities while keeping their compatibility limitations
explicit.

The original decision removed executable business lookup, descriptive analytics,
hybrid execution, workspace routing, and on-demand report generation from the
online application. It kept only `knowledge.question_answer`, resource-free
conversation, and access to already-created report snapshots.

## Reason for supersession

The owner chose to consolidate all active branch capabilities on `main` for
`v0.3.0`. The restored paths remain behind the unified chat ingress and existing
authorization controls, but they do not all yet provide the complete typed
Execution -> Evidence -> Analysis -> Delivery closure used by Document RAG.

This history must not be interpreted as permission to bypass RBAC, ScopeGrant,
read-only database enforcement, evidence verification, or release provenance.
