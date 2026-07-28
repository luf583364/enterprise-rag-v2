# Analysis Handoff v2

Status: EA-01 contracts and EA-02 pure service, state projector, and
current-runtime adapter are implemented. The adapter is not registered or
invoked by the authoritative main chain.

## 1. Boundary

The formal Evidence → Analysis boundary is:

```text
Evidence Bundle
+ Sufficiency Decision
+ Routing Analysis Directive Decision
+ Analysis Directive
+ Analysis Budget
-> self-verifying Handoff Request
-> typed Handoff Decision and Result
-> checkpoint-safe State Projection
```

It decides whether already-governed Evidence may enter Analysis. It does not
retrieve data, execute SQL, call tools or models, compose an answer, render a
report, or emit frontend events.

## 2. AnalysisDirectiveDecisionRef

```text
schema_version = analysis-directive-decision-ref.v1
decision_id
decision_hash
route_plan_id
route_plan_revision
directive_ref
```

The ref proves which Routing decision authorized the Directive and which
RoutePlan revision that decision belonged to. The embedded Directive ref lets
downstream contracts verify that authority without loading the full Routing
decision into graph state.

## 3. AnalysisHandoffRequestV2

```text
schema_version = analysis-handoff-request.v2
handoff_request_id
idempotency_key
evidence
sufficiency_decision
directive_decision
directive
budget
limitations[]
handoff_at
content_hash
```

`create(...)` computes `content_hash` over the complete payload excluding
`schema_version` and `content_hash`. Deserialization recomputes and verifies
the hash. `to_ref()` returns revision 1 of the Request artifact.

Validation rules:

1. The Sufficiency Decision points to the embedded Bundle revision and hash.
2. The Routing decision outcome is `ready`.
3. The Routing decision RoutePlan ID/revision matches the Bundle PlanRef.
4. The Routing decision DirectiveRef matches the embedded Directive.
5. `handoff_at` is timezone-aware and not earlier than sufficiency assessment.
6. Limitations are unique.
7. The content hash matches the complete payload.

## 4. AnalysisHandoffDecisionV2

```text
schema_version = analysis-handoff-decision.v2
handoff_decision_id
handoff_request_ref
request_ref
plan_ref
scope_grant_ref
runtime_ref
directive_decision_ref
directive_ref
evidence_bundle_ref
sufficiency_decision_ref
analysis_input_ref?
outcome
reason_codes[]
decided_at
```

Accepted outcomes require exactly one Analysis Input ref. Terminal outcomes
forbid it. The Directive Decision ref must bind to the same RoutePlan as the
Decision.

## 5. AnalysisHandoffResultV2

```text
schema_version = analysis-handoff-result.v2
handoff_result_id
idempotency_key
handoff_request_ref
decision
analysis_input?
content_hash
```

The Result uses a complete Handoff Request ArtifactRef instead of the v1 naked
`request_hash`. It verifies that the Decision and optional
`AnalysisInputV1` agree on:

- Handoff Request;
- Request and Plan;
- ScopeGrant and Runtime Data Profile;
- Routing Directive Decision and Directive;
- Evidence Bundle and Sufficiency Decision; and
- Analysis Input identity and content hash.

`create(...)` and deserialization both verify the Result payload hash.
`to_ref()` returns revision 1 of the Result artifact.

## 6. AnalysisHandoffStateProjectionV2

```text
schema_version = analysis-handoff-state-projection.v2
idempotency_key
handoff_request_ref
handoff_result_ref
target_lifecycle
next_action
evidence_bundle_ref
sufficiency_decision_ref
directive_decision_ref
analysis_input_ref?
reason_codes[]
```

The projection deliberately excludes full Evidence, Directive, Decision, and
Analysis Input payloads. It is safe to map into a future graph checkpoint.

Lifecycle mapping remains:

| lifecycle | allowed next action |
|---|---|
| `ready_for_analysis` | `continue_to_analysis`, `continue_to_analysis_limited` |
| `delta_required` | `request_bounded_delta` |
| `refused` | `refuse` |

## 7. V1 compatibility

V1 remains valid for the current Shadow-compatible implementation. EA-01 does
not alter `AnalysisHandoffRequestV1`, `AnalysisHandoffResultV1`,
`AnalysisHandoffStateProjectionV1`, or `AnalysisInputV1`.

EA-02 provides:

- `AnalysisHandoffServiceV2`, implementing the replaceable
  `AnalysisHandoffPortV2`;
- `project_analysis_handoff_state_v2`, producing refs-only reducer input; and
- `ExecutionEvidenceAnalysisAdapterV2`, converting one current
  Execution/Evidence result plus an already-authorized Routing decision into a
  v2 Request.

The adapter cannot create, rewrite, or broaden the Routing decision. It is not
registered in the container and is not called by the chat path. No consumer
should infer that importing these components enables a new runtime path.

The first batch that registers or invokes the adapter must add the complete
default-off feature-flag configuration, enabled/disabled tests, trace fields,
and Legacy rollback required by repository governance.

## 8. Security and persistence

- Full Request/Result payloads are request-local or Restricted Replay data.
- Ordinary Trace and future checkpoints store refs, lifecycle, reason codes,
  and safe metrics only.
- Analysis receives no database, vector, retrieval, tool, credential, or
  provider object.
- V2 cannot broaden the authorized scope carried by the Evidence Bundle.
- Authorization, evidence verification, and citation correspondence are never
  bypassed by a feature flag.
