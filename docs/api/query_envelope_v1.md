# QueryEnvelope v1 contract design

## Status

Owner-approved and implemented behind `FF_V2_QUERY_ENVELOPE_V1` on 2026-07-20.
QR-06 activates only the trusted ingress builder and the compatibility seam to
the existing chat execution chain. It does not activate Goal/RoutePlan cutover.

## Purpose

`QueryEnvelope` is the immutable, server-derived input to Query Routing. It
separates untrusted client preferences from authenticated identity, server-side
conversation history, runtime configuration, and trace provenance.

Customer-specific database, API, ERP, table, and field differences do not
belong in this contract. Every deployment uses the same core contract and
standard business model. Customer adapters map physical interfaces to that
model behind Execution-layer ports.

## Trust boundary

```text
Untrusted client
  -> ChatIngressRequest
  -> authentication/session/resource validation
  -> server runtime snapshot
  -> immutable QueryEnvelope
  -> Query Routing
```

The client may express a desired workspace, resource scope, and delivery mode.
It cannot assert identity, role, authorization, trace identity, connector type,
source binding, runtime version, or executable data-access input.

## External contract: ChatIngressRequest

| Field | Type | Required | Trust/meaning |
|---|---|---:|---|
| `contract_version` | string | yes | Supported ingress contract version |
| `message` | string | yes | Untrusted raw user text; must be bounded and non-empty |
| `conversation_session_id` | string | yes | Requested server-side conversation session |
| `workspace_preference` | `auto \| knowledge \| business` | yes | Preference only; not a route decision |
| `requested_resources` | `RequestedResources` | no | Requested scope only; never an authorization grant |
| `delivery_preference` | `DeliveryPreference` | yes | Desired answer/analysis/report delivery |
| `client_correlation_id` | string | no | Client correlation only; never used as server trace ID |
| `history` | `ChatTurn[]` | deprecated | Compatibility input during server-memory migration |

### RequestedResources

```text
knowledge_base_ids: string[]
document_ids: string[]
attachment_refs: string[]
```

All lists are bounded. A valid identifier is not proof of access. On the
ordinary production chat path, client-supplied `knowledge_base_ids` and
`document_ids` are discarded at the server ingress boundary: they can neither
expand nor shrink the canonical Department/Organization QUERY Grant scope.
Server-owned attachment references remain explicit because their actor and
conversation ownership is checked by the attachment service. Administrative
debugging and offline evaluation use their dedicated trusted contracts rather
than this ordinary-chat compatibility field.

For a server-validated `web_search` answer method, the ingress boundary emits
an empty `RequestedResources(selection_mode=auto)`. Public web search cannot
inherit the ordinary chat `all_authorized` internal-resource scope.

### DeliveryPreference

```text
mode: answer | analysis | report
stream: boolean
export_formats: pdf | xlsx []
```

This object expresses presentation intent. Analysis policy may return a safer
or more limited delivery when evidence or authorization is insufficient.

## Internal contract: QueryEnvelope

`QueryEnvelope` is frozen and rejects unknown fields.

```text
QueryEnvelope
|- schema_version
|- request_context
|  |- request_id
|  |- trace_id
|  |- root_span_id
|  |- received_at
|  `- client_correlation_id?
|- actor_context
|  |- actor_id
|  |- role (compatibility/replay projection only; never an authorization input)
|  |- authorization_revision
|  |- formal_role_keys (server-derived formal assignments; no Capability dump)
|  |- department?
|  |- primary_department_id?
|  |- auth_session_id
|  `- identity_version
|- conversation_context
|  |- conversation_session_id
|  |- message_store_revision
|  `- history_source = server
|- query_input
|  |- raw_query
|  |- locale
|  `- timezone
|- workspace_preference
|- requested_resources
|- delivery_preference
|- runtime_snapshot
|  |- release_id
|  |- configuration_version
|  |- capability_registry_version
|  |- standard_business_model_version
|  |- data_profile_version
|  `- source_binding_version
`- replay_policy
   |- trace_detail_level
   `- restricted_snapshot_enabled
```

### Required invariants

1. `request_id == trace_id` during the compatibility period with the current
   SSE and observability contracts.
2. IDs, timestamps, identity, roles, runtime versions, and replay policy are
   server-derived.
3. `raw_query` is immutable and is never overwritten by a rewrite.
4. `history_source` is `server` on the new path. Client `history[]` is accepted
   only by the compatibility adapter and never silently merged with the server
   history.
5. `requested_resources` remains an untrusted request. `AuthorizedScopeGrant`
   is created later by the control plane and is not part of this envelope.
6. Customer adapter type, connection information, physical schema, field
   mapping, SQL, and credentials are forbidden.
7. The envelope does not contain derived routing fields such as
   `effective_query`, goals, resolved slots, clarification, or route.

### Knowledge authorization binding

`actor_context.primary_department_id` is resolved from the current canonical
`UserDepartmentMembership`; legacy free-text `department` is display-only and
never becomes an authorization subject. The server resolves the request scope
as the stable, sorted union of:

- ACTIVE QUERY Grants for the actor's one ACTIVE primary Department; and
- ACTIVE QUERY Grants for the configured canonical Organization.

No primary Department means that only Organization Grants are considered.
Inactive Departments, inactive Grants, stale or revoked sessions, formal
authorization-revision drift, and corrupt multiple-primary state fail closed.
KB ownership and platform-management Capability do
not create ordinary-chat access. Classification, deletion/emergency state,
Release readiness, Profile readiness and Snapshot eligibility are later
runtime gates and are deliberately not authorization predicates.

The resulting authorization fingerprint includes logical identity,
Department membership revisions and Grant identities/revisions, but excludes
timestamps and database row order. It participates in
`runtime_snapshot.source_binding_version`; `AuthorizedScopeGrant` is produced
from that exact request-pinned registry snapshot. The real-time access guard
reopens current identity, primary Department and Grants at backend read,
Evidence ingress and Delivery, so a mid-request revocation is fail-closed.

### Entity Registry version binding

Entity Registry v1 does not add a new field to `QueryEnvelope`. The envelope
continues to bind the complete server-derived `runtime_snapshot.source_binding_version`:

- the value is a canonical hash of the logical source catalogue and the
  published entity projection plus QUERY-Grant authorization projection
  visible to this exact actor/session, formal authorization revision, primary
  Department and workspace;
- editable entity drafts never participate in the hash or runtime resolution;
- `entity_content_version` is an entity-release audit token and cannot replace
  the complete `source_binding_version`;
- `EntityRegistryRelease.release_id` identifies an entity snapshot, while
  `RuntimeSnapshot.release_id` identifies the system release manifest; the two
  IDs are different concepts and cannot be substituted;
- switching the active entity release affects only subsequently frozen
  requests. Entity matching, ScopeGrant, LegacyExecutionIntent and any invoked
  Execution entity-filter compiler use the version already fixed on the
  request;
- if the complete version cannot be restored after cache eviction, restart or
  source-catalogue change, routing returns
  `SOURCE_BINDING_VERSION_UNAVAILABLE`. It must not relabel the current
  catalogue as the historical version.

This is a clarification of the existing `source_binding_version` invariant,
not a QueryEnvelope or SSE schema change. With
`FF_V2_ENTITY_REGISTRY_V1=false`, the server derives the same field from the
legacy YAML/dynamic-source registry and never reads entity drafts.

## Output separation

The following are Query Routing outputs, not ingress fields:

```text
ContextPacket
UnderstandingCandidate
ResolvedSlots
Goal[]
ScopeIntent
ClarificationDecision
RouteDecision
RoutePlan
```

This prevents LLM-derived or client-derived interpretation from being confused
with original input and server identity.

### ContextPacket version and revision

`ContextPacket` is the single short-term-memory result produced inside Query
Routing. Its `schema_version` is the fixed literal `context-packet.v1`, while
`context_packet_id` identifies one assembled packet. `selection_mode` and
`relevance_reason` explain how its bounded turns were selected.

`conversation_context.message_store_revision` has a separate meaning: it is the
server-owned conversation data revision captured by `QueryEnvelope`. It may be
carried into route and execution lineage, but it does not replace the packet's
schema version or packet ID.

The primary server-memory path obtains one atomic pre-request history snapshot
from `begin_turn` and builds one packet from it. Shadow mode reads one server
snapshot only for comparison and keeps the compatibility request history
unchanged. Downstream routing, execution, evidence, analysis, delivery, and RAG
compatibility adapters consume the packet or a pure projection; they do not
read the session store again.

## Trace and replay requirements

Envelope creation records the following spans under one root trace:

```text
request.received
identity.resolved
session.validated
runtime.snapshot.bound
query.envelope.created
```

Runtime Trace stores the complete operation graph but only safe metadata and
references:

```text
trace_id / span_id / parent_span_id
input_snapshot_ref / input_hash
output_snapshot_ref / output_hash
schema_version / status / reason_codes / duration_ms
release/configuration/source-binding versions
```

Actual permission-filtered snapshots live in a restricted Replay Store. Raw
customer database rows, credentials, connection strings, unauthorized fields,
and executable secrets never enter ordinary trace records. Reading a replay
snapshot is itself an audited action.

## Validation and failure semantics

The system fails before LLM/routing execution for:

- unauthenticated or inactive identity;
- conversation session ownership mismatch or missing session;
- unsupported contract version;
- blank/oversized query;
- excessive resource or attachment references;
- missing attachment reference;
- failure to freeze a consistent runtime snapshot.

Each failure produces a typed error, a failed root span, and an Audit record.
Authorization and session failures fail closed.

## Compatibility and migration

Existing contracts are adapted, not removed in place:

- `ChatRequest.message` maps to `ChatIngressRequest.message`.
- `ChatRequest.session_id` maps to `conversation_session_id`.
- `ChatRequest.kb_id` becomes one requested knowledge-base reference.
- `ChatRequest.history` remains behind a compatibility adapter while server
  memory is validated in shadow and rollback tests.
- Existing API-key access maps to an auditable compatibility principal; it
  cannot inject actor fields into `QueryEnvelope`.
- Client-provided routing correlation remains a correlation/reference only and
  cannot become the root trace identity without server validation.

The target migration is:

```text
client history source
  -> server/client shadow comparison
  -> server SessionMessageStore primary with compatibility fallback
  -> server SessionMessageStore only
```

No phase may break existing RAG answers, citations, logs, or SSE events.

## Runtime flags

The implemented rollout dependencies are:

```text
FF_V2_QUERY_ENVELOPE_V1
FF_V2_SERVER_SESSION_MEMORY
FF_V2_TRACE_LINEAGE
FF_V2_RESTRICTED_REPLAY
```

`FF_V2_QUERY_ENVELOPE_V1=false` bypasses the builder and preserves the existing
`ChatRequest` path, RAG behavior, logs, citations, and SSE contract. Enabling it
requires an authenticated principal, SQLite actor-owned session state, an
existing owned session, an active hash-verified release manifest, and non-empty
capability/source registries. Any missing prerequisite fails before routing;
the implementation never invents a release or falls back to an unowned session.

The complete envelope is recoverable only from the encrypted restricted Replay
Store when the capture policy explicitly includes `query_envelope`. Permission
to capture/read an effective query alone does not grant access to envelope
identity, session, resource-intent, or runtime-version fields. Ordinary Trace
stores only the envelope hash and a bounded reference.

## Required tests before rollout

- external request rejects server-owned fields;
- envelope is immutable and rejects unknown fields;
- actor and runtime versions are server-derived;
- session ownership mismatch fails closed;
- requested resources cannot expand authorized scope;
- server history is authoritative on the enabled path;
- legacy history rollback preserves current RAG behavior and logs;
- trace IDs and parent/child spans remain connected;
- ordinary trace excludes restricted payloads;
- replay access requires authorization and writes Audit;
- all four feature flags have default-off, local-on, and rollback coverage.

## Existing types to reuse or adapt

- `apps/api/app/schemas/chat.py::ChatRequest`
- `apps/api/app/domain/identity/models.py::IdentityPrincipal`
- `apps/api/app/domain/agent_run/models.py::AgentRunEnvelope`
- `apps/api/app/domain/agent_run/models.py::ContextPacket`
- `apps/api/app/domain/context/session_store.py::SessionMessageStore`
- `apps/api/app/domain/observability/span.py::SpanRecord`
- `apps/api/app/domain/observability/models.py::AuditRecord`

## Downstream contract

Subject continuation adds optional `selected_option_id` to the existing
`clarification_resume` request. The client sends only an opaque option identifier
with the existing pending ID/token; company labels, entity IDs or resource
scope supplied by the client never create bindings or permissions. The server
restores the original factual requirement from its actor/session-bound encrypted
pending context, validates current authorization and emits a fresh route revision.
Text input uses the same resolution boundary. A resume token alone does not force
an independent new question to inherit the pending subject. Credentials remain
frontend memory only, are not persisted in message history, and cannot be reused
after consumption/expiry or transferred across sessions.

- `docs/api/route_plan_v1.md`
