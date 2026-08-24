# LF Analytics Ordinary-Chat Runtime Design

## Decision

The LF analytics capability joins the existing ordinary-chat path at the
already-governed `business.descriptive_analysis` branch. QueryEnvelope,
GoalRouting, RoutePlan, ScopeGrant and AnalysisDirective remain the routing
authority. A deterministic server parser recognizes only the five approved
metrics, a complete year or complete month, and optional monthly grouping. It
does not emit SQL, physical names, artifact paths, or connection data.

For an approved request, ChatService calls a production LF application service.
That service resolves the exact Profile/Binding/Gate closure and live Oracle
schema fingerprint, compiles QuerySpecV2 plus ExecutionInputV2, seeds
AgentRunStateV4, and invokes the one `CurrentFiveLayerRuntime`. Unlike the
internal ValidationRunner, the chat service runs through Delivery and obtains
the request-local AnswerViewModelV2, but it does not add an Outbox, background
recovery, report persistence, or another runtime. Any authorization, artifact,
fingerprint, catalog, Oracle, Evidence, or projection mismatch terminates the
governed branch. It never falls through to BusinessService, OR_ORDER,
EP_EXPRESSORDER, or a SQLite analytics snapshot.

The existing `answer_view` SSE event becomes an explicit V1/V2 union. V1 stays
the document-RAG representation; V2 is the LF analytics representation. A
compatible text projection, when emitted, is derived deterministically from the
same V2 blocks. The web parser dispatches by `schema_version`; the ordinary
dialogue renderer supports only MetricGrid, DataTable, LineChart, Limitations,
and Citations. Decimal values remain strings in application state and event
payloads. Chart display formatting may use a temporary display conversion, but
the authoritative series and tables retain their original strings.

Existing `structured_result_json` is reused only if its current opaque JSON
contract safely round-trips V2 without schema changes. Otherwise this batch is
realtime-only and refresh recovery is reported as unsupported.

## Verification

Focused tests cover deterministic routing, exact source authorization,
fail-closed runtime selection, V1/V3 compatibility, V2 SSE parsing/rendering,
Decimal preservation, the five annual values, two twelve-point trends, and
unsupported-metric refusal. Final verification uses real readonly LF Oracle
data through `/api/chat` and the ordinary dialogue page; DA-9 is excluded.
