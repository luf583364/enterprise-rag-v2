// Frontend re-export of the canonical SSE contract.
// report_summary carries one verified V2 view with a pending artifact before final delivery.
// task_progress is opt-in execution-task-progress.v2; it never supplies answer facts.
// Optional operations and measured elapsed time survive history as one complete snapshot.
// office_skill_run binds an explicit task/pin; only succeeded events expose verified artifact IDs.
// agent_files lists server-registered downloads bound to one run and conversation.
// Its optional workbook_summary contains verified counts; unresolved_count is issue count, not row count.
// Canonical source: packages/shared-types/src/events.ts (via @shared alias).
// delivery_chunk is delivery-stream.v1: request-local draft, never persisted as final AnswerView.
// verified_section publishes independent verified facts before full analysis completes; final view replaces them.
// Do not redefine event shapes here — import them, so the contract stays single-source.
export type * from "@shared/events";
export type * from "@shared/chat";
// Network preferences belong to ChatRequest HTTP fields, never to an SSE grant.

// TableEvent.presentation and TableEvent.source are optional for wire compatibility.
// The source object carries only a governed source identity, never connection details.
// RouteEvent.clarification is an ephemeral QR-09 credential and is never persisted as chat data.
// Its optional subject-choice.v1 view is server-issued intent selection, never factual authority.
// RouteEvent.terminal_stage is an optional six-stage terminal projection; missing/null means
// that the route event has no terminal-stage projection.
// AnswerViewEvent version-dispatches AnswerViewModelV1/V2 on schema_version;
// Adaptive V2 findings retain server Claim/Citation IDs; metric grouping uses block visibility.
// AnswerViewModelV2 may include a ReportSnapshotV4-bound inline KPI summary;
// legacy answer_delta stays intact and the SSE event name is unchanged.
// RetrievalEvent.resource_selection is an authorized, payload-free Execution projection.
// Temporary attachment Citations retain CitationItemV2 in final views, sections and CitationsEvent.
// CitationsEvent preserves legacy references and Evidence-owned analytics citations without remapping IDs.
// PDF/DOCX full-revision citations retain Evidence-owned page/table_id/source_span.
