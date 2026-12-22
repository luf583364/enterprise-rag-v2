# RoutePlan v1 contract design

## Status

Owner-approved on 2026-07-20. Together with `query_envelope_v1.md`, this
document freezes both sides of the Query Routing layer. QR-09 through QR-11
now implement the runtime contract behind reversible feature flags. This does
not approve customer traffic: frozen evaluation, shadow evidence, data-policy
review, and the QR-12 owner gate remain mandatory before a pilot.

## Purpose

`RoutePlan` is the immutable, policy-approved semantic output of Query Routing.
It states whether processing may continue, which atomic user goals must be
satisfied, how those goals depend on one another, what evidence they require,
and which authorized scope is available.

It never chooses tools, SQL, retrieval strategies, connectors, execution mode,
or DAG steps. Those decisions belong exclusively to Execution.

## Replaced semantics

The target contract does not use `doc`, `db`, `hybrid`, or `chat` as formal
top-level routes. Those values prematurely select execution sources and cannot
scale to a modular capability registry.

The formal top-level decision is:

```text
proceed | clarify | reject
```

User meaning is represented by one or more semantic `GoalSpec` values.

## Generation boundary

```text
QueryEnvelope
  -> ContextPacket
  -> LLM UnderstandingCandidate (untrusted)
  -> deterministic slot/entity/time resolver
  -> Goal Registry validation
  -> scope and authorization policy
  -> immutable RoutePlan
```

LLM output is never a formal RoutePlan. The LLM may propose goals, semantic
dependencies, entities, time intent, and delivery intent. It cannot select a
tool/source, grant authorization, create executable input, override protected
business slots, or invent missing identifiers.

## Contract shape

```text
RoutePlan
|- schema_version
|- route_plan_id
|- revision
|- disposition: proceed | clarify | reject
|- request_ref
|  |- request_id
|  |- trace_id
|  |- query_envelope_hash
|  |- context_packet_id
|  `- context_packet_revision
|- query_resolution
|  |- effective_query
|  |- dialogue_act
|  |- conversation_action
|  |- relation_type
|  `- memory_selection_ref
|- goals[]
|- scope
|  |- scope_intent
|  |- authorized_scope_grant_ref
|  |- scope_outcome: full | partial | denied
|  `- limitation_codes[]
|- delivery_intent
|- policy_summary
|- clarification?
|- rejection?
`- lineage
```

The model is frozen and rejects unknown fields.

## GoalSpec

```text
GoalSpec
|- goal_id
|- ordinal
|- domain: knowledge | business | conversation
|- goal_type
|- objective
|- standalone_query
|- attachment_order_question? (attachment-order-question.v1)
|- entity_refs[]
|- resolved_slot_refs[]
|- evidence_requirements[]
|- depends_on_goal_ids[]
|- confidence
`- reason_codes[]
```

### Optional order calculation intent

Only the standalone, single-file full-text attachment goal can bind this
internal field, mutually exclusive with `attachment_sales_question`. It is
omitted when absent. Older plans without it remain readable. Routing checks
the full server-selected question. The proposal grants no authority. A
validated replacement uses the P6 projection and ignores the hint.

With the existing order calculation switch and a selected attachment, both
V2 prompts advertise the same optional internal `order_intent` shape.
In native single-attachment semantic task classification the first decision
is the source, encoded by the existing `goal_type`. The model sees the
intersection of registered goals with full attachment analysis, targeted
attachment lookup and an independent shipment lookup paired with attachment
analysis. The requested operation (including comparison) does not change
the selected source. Other sources, cancellation and uncertainty keep their
unmapped dispositions. All original spans, delivery constraints, protected
slots and server-side checks still apply. This catalog projection has no
authority to move a refused request to a different source. Other contexts
keep their existing semantic menu.

Only the compact selected-attachment prompt may ask a single native attachment
requirement to refer to the entire user input with `span="whole_input"`.
The input adapter expands this explicit marker to the full Unicode range
before validating the existing task candidate. The marker never refers to
file content. Multiple requirements, shared constraints, a different goal,
a disabled switch or an ordinary query cannot use it. Numeric spans, including
out-of-range spans, still go through the existing checks. No invalid offset
is clamped and no missing condition is synthesized. The executable contract
continues to carry validated numeric boundaries.

Routing splits the original question at supported operand boundaries.
All intervening text, punctuation and whitespace stay in order. The server
alone supplies the indexed fragments and marks recognized operand types as
hints. Both passes must classify the remaining text, including potential row
restrictions. A comparison verb must not absorb its target month. A verb
without a verified comparison basis cannot turn into a sum.
At most 512 original characters and
32 nonempty fragments are eligible. Joining them must recover the input exactly.

* `row_scope` is `all`, `filtered`, `uncertain` or `unsupported`.
* `roles` has exactly one label per fragment in order. Labels are `period`,
  `metric`, `mom`, `yoy`, `unit`, `source`, `request` and `condition`.
  An all-row projection needs one target and one measure. Each comparison
  can occur once. A condition blocks that projection.
* Both current prompts require a closed `semantics` object with `source`
  (selected_attachment or other), `measure` (sales_amount_cny or other),
  `operation` (sum, compare or other), and two arrays `filters` and
  `unresolved`. Each entry references an original fragment by one-based
  integer index. A filtered request must identify the condition fragments.
  Neither a condition, a filter nor an unresolved requirement may enter
  whole-file calculation. Missing semantics on all-row role arrays requires
  clarification. The older verbatim response cannot supply this proof.
* Routing reconstructs the proposal from original slices. It binds a single
  measure and target, verifies the stated calendar period and each comparison
  independently, and rejects additional operands or conflicting values.
  Independent scope evidence is mandatory. If the original input alone
  projects to identical complete calculation terms without any model hint,
  those terms suffice. The parser cannot change a model-declared filter or
  supply a missing semantic field.
* For independently projectable input **without** an explicit all-rows
  declaration, the remaining review attempt may check one of two candidate
  errors. Either the role sequence omits only punctuation fragments while
  retaining all other roles and the correct operation, or all roles match
  and a sum with requested order details or payable amounts was labelled
  `other`. Both errors together are ineligible. The first proposal must
  identify the selected attachment, sales amount and all rows, with no
  conditions, filters or unresolved requirements. The independent reviewer
  receives the original question, no prior reply or file contents. Only
  a fresh complete classification that binds to the same strict projection
  permits calculation. Neither missing labels nor operations are filled
  in locally. Disagreement, failed review or an exhausted repair budget
  requires clarification. No extra attempt or replay format is introduced.
* Otherwise the user must explicitly declare all rows. A standalone field
  `全部订单` or `所有订单`, separated by punctuation or line breaks, can
  provide that declaration. Embedded substrings do not count. Scope
  confirmation does not resolve a different unsupported parameter.
  The independent review must agree on every role, the operation, the
  source, the measure, the row scope and both arrays. It receives the original
  question only, without the previous decision or file contents. Reviewed
  declarations bind the full query, segments and semantic object into the
  replay digest. Neither the live binding nor its replay applies the old
  request-phrase dictionary to explicitly confirmed role arrays.
  Two judgments from the same model can still miss a conflicting condition.
* A scope ambiguity or a missing or conflicting second label proof for an
  eligible segmented review yields `attachment_order_scope` before execution.
  The clarification asks for the complete request with the file selected
  and explains how to state all rows on a separate line.
  A short answer alone cannot import the earlier request. Explicitly filtered
  or unsupported candidates retain the ordinary attachment path without an
  all-row calculation. Scope is relative to the requested periods. A
  `filtered` verdict must locate a `condition` in a complete label sequence.
  An ungrounded filter triggers clarification even when the strict parser
  could otherwise compute an aggregate. Disabling the switch suppresses the
  order-specific prompt and review.

For compatibility, older internal proposals with verbatim period and metric,
operation (`sum` or `compare`) and comparisons remain readable. Such a
proposal can carry `row_scope` (`all`, `filtered` or
`uncertain`), `constraints` (up to eight quoted exclusions, filters or other
unresolved requirements), and `phrasing` (up to two verbatim request fragments).
An explicit filter, uncertain scope or unresolved constraint disqualifies
the whole-period calculation. Framing is usable only with explicit `all`,
unique original quotes, supported boundaries and matching business operands.
Routing checks the remaining business text, retains the original goal and
rechecks the projection on replay. Missing new fields keep the strict path.
These fields never become formula inputs.

With an explicit all-row proposal, a condition can repeat a verified display
unit or the selected attachment. The former must resolve solely to the same
CNY display scale in the question, the latter must be a verbatim source
description. Neither consumes any text or resolves another condition. An
unrecognized modifier, contradictory unit, additional source restriction,
filter or uncertain row set still prevents whole-period calculation.
An optional framing annotation cannot invalidate valid period and measure
evidence just because the annotation includes an already recognized source.

After the strict projection declines a selected single attachment, a first
proposal with explicit all-row scope and independently grounded operands may
use one remaining semantic attempt for review. Both V2 adapters share the
two-attempt ceiling. A format repair consumes that opportunity. The window
belongs to this request alone and cannot be used on replay, replacements,
disabled paths, or a denied or unbound resource. The original question and
a fixed schema prompt are the only inputs. The reviewer never receives the
first proposal, history, file or output rows.

For older verbatim proposals, the live adapter disallows masking phrases
without a standalone scope declaration. It can still accept a complete
independent projection of the original input without removing those phrases.
Retain the older stored proof checks while such plans remain replayable.
For older candidates, `OrderFramingDecision` contains a verdict, a complete
matching order intent or null, and optional ordered segments. A restricted
or uncertain review requests clarification. A failed legacy unsegmented
review otherwise preserves ordinary attachment analysis. A legacy verdict
cannot satisfy the independent review of a role array. Permission denials
propagate.

* `framing_only` retains the narrow compatibility path. Both proposals must
  agree on the same unique, non-overlapping, independently delimited request
  clauses and business operands. This verdict cannot authorize inline or
  missing annotations. Segments must be empty.
* `whole_period` requires agreement on verbatim target period and measure,
  operation, comparison sequence and all-row scope. The reviewer must
  explicitly return empty constraints and provide no framing annotations.
  Only the first proposal can carry redundant, independently resolved
  conditions. This review does not require preselected polite phrases.
  Up to 32 nonempty segments must reconstruct the entire original question
  (at most 512 characters) exactly, including punctuation. Each segment has
  a `role` and a verbatim `text`. One period and one metric must match the
  original quotes. Source, unit and comparison basis segments must bind to
  supported operands. Consecutive request fragments must be grouped.
  Request text cannot take the place of an operand. Opaque selectors,
  conflicting dates or units, grouping, row filters and extra deliverables
  cannot be authorized by this verdict. If the original proposal also
  contains segments, both partitions must match. An unresolved segment on
  that review path requests clarification.

The server-side `framing_review_sha256` binds the exact input and initial
proposal to the accepted review for local revalidation. For a complete review
the digest also binds `scope_partition`, the ordered roles and exclusive end
positions in the original string. Replay checks the boundaries and projects
the original question again without a model call. The digest is a consistency
check, not a signature or access grant. Neither model can submit these two
server fields. They are omitted on the strict path and never enter calculation
terms. Older plans retain their original digest format. Before rolling back a
reader, drain reviewed plans or replan from authorized original input. Do not
strip verification fields to make a plan compatible.

For comparisons, `period` quotes the target month even when a reference
month appears first. Routing identifies explicit reference spans before
removing the target. If the first complete period is a reference, or two
explicit reference months are given, require a unique verbatim target outside
those spans, `row_scope=all`, no unresolved conditions, and matching measure,
operation and comparisons. Each reference must independently resolve to the
preceding calendar month or the same month one year earlier. Reject duplicate,
future or unsupported bases for this calculation. Two explicit bases must
match the proposal in source order. An explicit continuous interval keeps its
own endpoints even when a candidate incorrectly proposes a comparison.

For two separately stated months, or a target month and one relative
reference, the model can bind the comparison without a fixed verb template.
This requires an explicit request for change, a unique quoted target, a
verified metric, an all-row compare proposal and a single matching basis.
The server checks the calendar distance or the relative date. A list of
months alone, a second reference in this form or a conflicting direction
does not qualify. A comparison never gives access to a different source.

For a quoted sum period outside the native period grammar, an entire
year-qualified quarter or half-year may resolve through the shared calendar
parser under the same scope and grounding requirements. The remaining text
still has to support a total. Missing months retain the existing incomplete
coverage behavior. A rejected projection does not authorize a new data source,
a retry or a new formula. The unchanged question remains available to the
ordinary attachment route.

The normalized measure is `sales_amount_cny`, aggregation is `sum`, and the
display unit is 万元. The date fields are first-of-month `month` and optional
inclusive `through`. Other operands are `comparisons`, `dimension`, `direction`,
`payable`, `details`, `churn` and `causes`. Routing retains `replacement` and the
optional validated `proposal` only for consistency checks. Revalidating an
inconsistent goal raises `ATTACHMENT_ORDER_INTENT_MISMATCH`. The internal
field grants no read, model or export permissions.

### Goal invariants

1. A Goal describes an atomic user outcome, not a tool call or execution step.
2. `goal_type` comes from a versioned Goal Registry and is distinct from an
   Execution capability ID.
3. `depends_on_goal_ids` describes business-semantic dependency only. It cannot
   declare scheduling order, tool order, or implementation steps.
4. Goal dependencies must be acyclic and must reference Goals in the same
   RoutePlan revision.
5. Deterministically resolved business identifiers and slots outrank model
   candidates.
6. Tool IDs, connector types, SQL, physical tables/fields, top-k, model names,
   retrieval weights, and execution parameters are forbidden.

### Governed Goal Registry validation

Before a RoutePlan can cross into Execution, the pure QR-07 validator applies
the customer-independent registry loaded from
`apps/api/config/goal_registry.example.yaml`:

- `policy_summary.goal_registry_version` must exactly match the loaded registry;
- every Goal type must be registered and its `domain` must match the definition;
- evidence kinds must be allowed and every registry-required kind must have a
  `required=true` EvidenceRequirement;
- ordinals are contiguous from 1 and form a stable topological order, so every
  dependency precedes its dependent Goal;
- a governed blocking slot is resolved only by an opaque typed reference with
  shape `slot:<slot_type>:<reference>`. Query text or model output alone is not
  proof that a deterministic slot was resolved;
- unresolved blocking slots require `clarify` and must be present in
  `PolicySummary.missing_requirements`; they cannot enter a `proceed` plan.

The registry contains no capability/tool IDs, SQL, physical schemas, customer
names, source bindings, connectors, model choices, or retrieval parameters.
Those remain downstream or in the mandatory control plane.

Registry revision `2026-09-10.1` closes the approved record-source binding
contract without changing RoutePlan/ScopeGrant DTO schema versions.
`business.order.lookup` permits the two existing Evidence kinds, with
`required_evidence_kinds: [business_record]` for a database source and the
optional registry configuration `structured_file_evidence_kinds:
[governed_document]` for the original authorized file source. This source
profile is allowed only for that Goal and those exact kinds; it contains no
physical source IDs, tool IDs, or database mappings. Other Goal definitions
retain an empty file profile and their original evidence requirements.

The server constructs the first formal RoutePlan after the ScopeGrant has
fixed its source. File binding is read from the same original grant used by
Execution, never from model output or client KB parameters. A file record Goal
must require exactly `governed_document`; a database record Goal must require
exactly `business_record`. Both preserve the deterministic business identifier,
Goal identity, subjects/time scope, authorization hash, and citation obligations.
The pure validator receives the original grant, checks its reference against
the plan, and rejects substitutions, mixtures, missing required kinds, or a
missing/mismatched grant for executable source-profile Goals. A non-executable
plan with a grant follows the same source rule; without a grant it cannot claim
the file variant. `clarify`/`reject` cannot become a source-kind bypass.

Evidence adapters do not rewrite the requirement kind, requirement ID, or an
already-issued plan. Native attachment Goals still require
`temporary_attachment`; this profile does not replace their separate semantics.

Example semantic types:

```text
business.shipment.status
knowledge.policy.interpretation
business.anomaly.assessment
conversation.social_reply
conversation.history_recall
```

These are not capability IDs. Execution may satisfy the same Goal type with a
different registered capability or customer adapter without changing this
contract.

## EvidenceRequirement

```text
EvidenceRequirement
|- requirement_id
|- evidence_kind
|  |- business_record
|  |- governed_document
|  |- aggregate_metric
|  |- comparison_baseline
|  `- conversation_context
|- subject_refs[]
|- time_scope?
|- freshness_requirement?
|- granularity?
|- required
`- must_cite
```

An evidence requirement describes what must be proven, not how to retrieve it.
Knowledge-base IDs, source bindings, tool IDs, queries, and physical fields do
not belong here.

## ScopeIntent and AuthorizedScopeGrant

### ScopeIntent

```text
ScopeIntent
|- requested_resource_refs
|  |- knowledge_base_ids[]
|  |- document_ids[]
|  `- attachment_refs[]
|- inferred_entity_refs[]
|- time_scope?
|- metadata_filter_candidates[]
`- derivation: explicit_user_selection | deterministic_slot | llm_candidate
```

`ScopeIntent` remains untrusted semantic intent.

### AuthorizedScopeGrant

The control plane creates an immutable, request-scoped grant:

```text
AuthorizedScopeGrant
|- grant_id
|- grant_version
|- grant_hash
|- request_id / trace_id
|- actor_id / role / workspace
|- capability_registry_version
|- data_profile_version
|- source_binding_version
|- requested_goal_types[]
|- authorized_goal_types[]
|- authorized_capability_ids[]
|- authorized_source_ids[]
|- authorized_entity_ids[]
|- knowledge_base_ids[] / document_ids[] / attachment_refs[]
|- row_policy_refs[]
|- field_policy_refs[]
|- scope_outcome: full | partial | denied
|- limitation_codes[]
|- denied_reason_codes[]
|- issued_at / expires_at
`- parent_grant_hash?
```

RoutePlan carries a safe reference and outcome, not credentials, physical
schema, or executable policy. Execution resolves and verifies `grant_id +
grant_hash`. Retry and delta replan may only preserve or narrow the grant.

QR-08 constructs this grant by intersecting trusted role policy, the independent
Goal-to-capability policy map, enabled source/entity bindings, requested
resources, and row/field policy references. The model cannot populate any grant
field. A denied grant clears every authorized resource dimension and exposes
only the generic `SCOPE_NOT_AVAILABLE` code.

### Partial-scope behavior

- A partially authorized request may proceed with only permitted resources.
- Final delivery must disclose that the analysis used a limited authorized
  scope.
- User-facing output cannot reveal whether a denied resource exists or why a
  particular hidden resource was denied.
- If no requested resource is authorized, the disposition is `reject` with a
  safe generic reason code.

## PolicySummary

```text
PolicySummary
|- semantic_confidence
|- deterministic_rule_hits[]
|- candidate_conflicts[]
|- missing_requirements[]
|- authorization_reason_codes[]
|- goal_registry_version
|- slot_schema_version
`- policy_snapshot_version
```

Ordinary trace stores safe reason codes, rule names, field names, counts, and
confidence. Candidate contents and restricted interpretation snapshots belong
in the Replay Store.

## Disposition invariants

### proceed

`proceed` requires:

- at least one valid Goal;
- an acyclic semantic dependency graph;
- registered Goal types;
- complete blocking slots/requirements;
- `scope_outcome` equal to `full` or `partial`;
- a valid AuthorizedScopeGrant reference;
- no clarification or rejection payload.

Only a `proceed` RoutePlan can enter Execution.

### clarify

`clarify` requires:

- a `ClarificationRequest`;
- a server-side PendingRouteState;
- at least one blocking missing requirement;
- no ExecutionPlan or data-tool invocation.

For an explicit attachment-only source restriction without a selected file,
the multi-goal entry returns the validated question with the blocking
requirement `attachment_selection`. The chat stream uses the existing
clarification event. The user selects or uploads a file and resends the
question. A pending token grants no access to a file or alternate source.
The selected attachment must pass the normal current-session authorization.

### reject

`reject` requires a safe `RejectionDecision`. It cannot produce an
ExecutionPlan or reveal denied resource existence.

```text
RejectionDecision
|- rejection_code
|- safe_message_key
|- retryable
|- audit_ref
`- internal_reason_ref
```

Internal details remain in restricted Audit/Replay storage.

## Clarification and resume

```text
ClarificationRequest
|- clarification_id
|- pending_route_state_ref
|- missing_requirements[]
|- safe_question
|- safe_options[]
|- attempt
|- max_attempts
|- expires_at
`- resume_token
```

`missing_requirements` is the complete policy-derived blocker set for that
revision. `safe_question` asks about exactly one deterministic focus selected
from that set. Its wording comes from a server-owned closed template; model
free text cannot add, remove, reorder, phrase, or change required fields.

Server-side state:

```text
PendingRouteState
|- pending_state_id
|- actor_id
|- conversation_session_id
|- original_request_id / original_trace_id
|- route_plan_id / revision
|- unresolved_goals[]
|- resolved_slots
|- missing_requirements[]
|- scope_intent
|- authorized_scope_grant_ref
|- created_at / expires_at
`- state_hash
```

A clarification response creates a new QueryEnvelope and a new immutable
RoutePlan revision. It revalidates slots and authorization. It never mutates
the earlier revision. The customer-pilot default is at most three clarification
rounds so object, time and comparison-basis blockers can be resolved in order;
expiration, a genuinely new question, or exhausted attempts closes the pending
state.

The immediate route response exposes a one-time continuation credential:

```text
RouteEvent.clarification / ChatResponse.clarification
|- pending_route_state_id
|- resume_token
|- attempt / max_attempts
`- expires_at
```

A terminal `RouteEvent` may additionally carry `terminal_stage` with one of
`routing | authorization | execution | evidence | analysis | delivery`. The
field is the typed, server-owned failure projection used by observability and
the frontend; clients must not infer a stage from free-form error text or from
provider-specific reason-code substrings.

The next untrusted `ChatRequest` may return only
`clarification_resume { pending_route_state_id, resume_token }`. Query Routing
binds that credential to the trusted QueryEnvelope actor/session and compares
only the token hash. Actor/session text heuristics alone never resume a pending
chain. Missing, expired, closed, cross-actor/session, or tampered credentials
share the same fail-closed outcome.

Each successful continuation appends a new PendingRouteState with a new state
ID and a `previous_pending_state_id`; the earlier `state_json` and `state_hash`
remain unchanged. Lifecycle columns may mark the earlier row resumed, closed,
or expired without rewriting its issued snapshot.

Cross-request causality is preserved with:

```text
caused_by_trace_id
resumes_pending_state_id
previous_route_plan_id
previous_route_plan_revision
```

## LLM failure and confidence policy

- A high-confidence deterministic path may produce `proceed` when the LLM is
  unavailable or malformed.
- Without high-confidence deterministic evidence, the disposition is
  `clarify`.
- Explicit authorization/policy denial produces `reject`.
- Permanent fallback to guessed `doc/db/hybrid` routing is forbidden.
- The legacy router may remain behind migration/shadow flags only until the
  rollout gate is approved.

## Immutability and versioning

- RoutePlan is immutable.
- Clarification creates a new revision.
- Shadow output creates a separate comparison record and never overwrites the
  formal RoutePlan.
- Each revision preserves its QueryEnvelope hash, ContextPacket reference,
  policy/registry/slot versions, ScopeGrant hash, and lineage.
- Execution verifies both the RoutePlan hash and ScopeGrant hash.

## Trace requirements

The following spans are required under the request trace:

```text
context.packet.loaded
semantic.candidate.created
deterministic.slots.resolved
candidate.conflict.detected (when applicable)
goals.built
goals.validated
goal.dependencies.validated
scope.intent.created
scope.authorization.completed
route.policy.decided
route.plan.created
route.plan.approved | route.plan.clarified | route.plan.rejected
```

Every span has input/output snapshot references and hashes, status, reason
codes, schema/config/release versions, and parent/child causality. Restricted
payloads remain in Replay Store; replay reads are audited.

## Migration and shadow comparison

The current router continues serving the old path until the owner approves
cutover. RoutePlan v1 first runs in shadow:

```text
legacy formal result + RoutePlan v1 shadow result -> RouterComparisonRecord
```

The comparison record may map new semantic Goals to old route labels for
evaluation only. Old route labels never enter the RoutePlan contract.

Cutover must preserve existing RAG behavior, business-slot priority, logs,
citations, SSE contracts, and rollback.

## Runtime flags

These names are implemented in the typed settings, root `.env`, safe template,
both YAML audit mirrors, runtime boundaries, and rollback tests:

```text
FF_V2_ROUTE_PLAN_V1
FF_V2_GOAL_ROUTING_V1
FF_V2_AUTHORIZED_SCOPE_GRANT
FF_V2_PENDING_ROUTE_STATE
```

The safe code/template default is `false`; the owner's local verification
profile may set them to `true`. `FF_V2_ROUTE_PLAN_V1=false` restores the legacy
router as authoritative.

## Required tests before rollout

- all three dispositions enforce their invariants;
- formal RoutePlan rejects tool/source/execution fields;
- Goal types are registry-validated and dependencies are acyclic;
- deterministic slots outrank conflicting model candidates;
- LLM failure proceeds only on a high-confidence deterministic path;
- requested resources cannot expand AuthorizedScopeGrant;
- partial grants disclose safe limitations without resource-existence leakage;
- full denial never invokes Execution;
- grant/hash/expiry mismatch fails closed;
- clarification is actor/session-bound, expires, and creates a new revision;
- clarification rounds are bounded;
- shadow comparison cannot mutate or control the formal route;
- trace/replay/audit causality is complete and restricted payloads are absent
  from ordinary spans;
- all five feature flags cover default-off, local-on, enabled, disabled, and
  rollback behavior.

## Existing types to reuse or adapt

- `apps/api/app/domain/agent_run/models.py::ContextPacket`
- `apps/api/app/domain/agent_run/understanding.py::UnderstandingCandidate`
- `apps/api/app/domain/agent_run/policy.py::UnderstandingPolicyDecision`
- `apps/api/app/domain/context/query_plan.py::QueryPlan`
- `apps/api/app/domain/routing/router.py::RouteDecision` (legacy adapter only)
- `apps/api/app/domain/observability/span.py::SpanRecord`
- `apps/api/app/domain/observability/models.py::AuditRecord`

## Related contracts

### Subject clarification continuation (2026-10-14)

Owner-approved extension: `docs/decisions/2026-10-13-subject-clarification-continuation-v1.md`.
`FF_V2_SUBJECT_CLARIFICATION_V1` defaults off. Evidence may return a sealed
`subject-clarification-evidence.v1` after authorized retrieval. Query Routing
opens `pending-route-state.v6` in the existing store; encrypted original context
retains the original Goal/Requirement, scope ceiling and candidate provenance.
V1–V5 retain their original semantics; V5 document selection is not company selection.

`RouteClarificationEvent.subject_choice?` is `subject-choice.v1`:
`question`, `options[{option_id,label}]` (at most 16), optional `all_option_id`
(only when at least two candidates exist). An empty options list requests a
full name without inventing candidates. SSE and non-stream responses share this view.
`PendingRouteResume.selected_option_id?` is an opaque selection, never authority.
The server rechecks identity/session, token, TTL, revision, network binding,
encrypted proof and current grant before CAS consumption and a fresh plan.
Known full-name text and option clicks resolve identically; all-selection changes
only the selected Goal's subject mentions, retaining the original factual requirement.

Ambiguous replies rotate credentials within the original TTL/attempt budget.
Independent questions close old pending state. Disabling the flag rejects old V6
continuations explicitly and restores prior evidence refusal; it does not silently
reinterpret a selection. No raw candidate body or resume token belongs in ordinary logs.
Subject selection is not fact verification: missing facts, conflicts, time limitations,
permission refusal and existing partial-delivery policy remain enforced downstream.

- `docs/api/query_envelope_v1.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`（当前五层架构权威）
- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`（历史基础；层级与 Delivery 归属已被取代）

## 主体续答入口补充（2026-10-14）

有效 V6 的手动回复先校验既有 pending 权限与版本，再在当前消息来源范围内判断补充主体/不完整补充/其他问题。
前两种生成既有 QueryPlan，省去普通历史依赖预检；其他问题继续原历史选择。模型不可决定主体事实、授权或范围。
预检不消费 pending，原路由恢复时重验并 CAS 消费。路由前错误不能让客户端删除尚未消费的续答凭据。
无公开合同字段变更；模型异常仍为显式失败，不当作用户已确认或主体不完整。
主体回复分类规范输出为只有 `kind` 字段的对象，值仅限 `subject`、`incomplete`、`other`。
兼容同一闭集的完整 JSON 字符串/裸枚举及单层代码围栏；拒绝额外字段、解释文本、未知值或截断输出。
失败通过既有 ErrorEvent 返回 `QUERY_SUBJECT_REPLY_SELECTION_UNAVAILABLE`，随后 Done；
与普通历史预检 `QUERY_HISTORY_SELECTION_UNAVAILABLE` 区分，pending 不被消费。


## 2026-12-18 逐目标分析绑定

v1 不接收新版绑定。逐目标 LF 计划使用独立版本门禁，旧计划缺省省略新增字段。详见 [RoutePlan v6](route_plan_v6.md)。


H8 在澄清事件上增加可选展示引用，在续答上增加可选渲染回执。仅用于 [RoutePlan v6 的经营回顾建议](route_plan_v6.md#h8-经营回顾建议与续答)，不改变 v1 执行字段。
