import type { ChatEvent, EventType, RouteTerminalStage } from "@/types/events";
import { safeCitationHttpsUrl, isDeliveryCitation } from "@/utils/citationSources";
import { applyDeliveryChunk, requireDeliveryFinal, isGovernedDeliveryValue, type DeliveryDraft } from "./deliveryStream";
import { appendVerifiedSection } from "./verifiedSections";
import { isRouteFailure } from "./chatHistory";
import { executionOperationActors, type VerifiedSectionEvent } from "@shared/events";

// Network-policy preferences are validated by HTTP ingress. An SSE payload
// cannot grant network authority; the existing event vocabulary is unchanged.

const EVENT_TYPES = new Set<EventType>([
  "start",
  "context",
  "route",
  "retrieval",
  "answer_delta",
  "table",
  "citations",
  "answer_view",
  "delivery_chunk",
  "verified_section",
  "report_summary",
  "task_progress",
  "office_skill_run",
  "agent_files",
  "warning",
  "error",
  "done",
]);

const ROUTE_TERMINAL_STAGES = new Set<RouteTerminalStage>([
  "routing",
  "authorization",
  "execution",
  "evidence",
  "analysis",
  "delivery",
]);

export class SseContractError extends Error {
  constructor(message: string, readonly code = "sse_contract_invalid") {
    super(message);
    this.name = "SseContractError";
  }
}

interface ParsedBlock {
  eventName: EventType;
  data: string;
}

export class SseParser {
  private buffer = "";
  private seenAny = false;
  private seenError = false;
  private seenDone = false;
  private seenAnswerView = false;
  private seenReportSummary = false;
  private terminalTaskStatus: "limited" | "refused" | "failed" | null = null;
  private refusalExplanation: "pending" | "received" | null = null;
  private requestId: string | null = null;
  private sessionId: string | null = null;
  private agentFiles: Extract<ChatEvent, { type: "agent_files" }> | null = null;
  private deliveryDraft: DeliveryDraft | null = null;
  private verifiedSections: VerifiedSectionEvent[] = [];
  private sectionFinalTextReceived = false;

  feed(chunk: string): ChatEvent[] {
    this.buffer += chunk;
    const events: ChatEvent[] = [];

    while (true) {
      const separator = this.findBlockSeparator();
      if (separator === -1) {
        return events;
      }

      const rawBlock = this.buffer.slice(0, separator.index);
      this.buffer = this.buffer.slice(separator.index + separator.length);
      if (!rawBlock.trim()) {
        continue;
      }
      const event = this.parseEvent(rawBlock);
      if (event) events.push(event);
    }
  }

  finish(): ChatEvent[] {
    const event = this.buffer.trim() ? this.parseEvent(this.buffer) : null;
    this.buffer = "";
    if (!this.seenDone) {
      throw new SseContractError("回答传输已中断：未收到完成事件。", "stream_incomplete");
    }
    return event ? [event] : [];
  }

  private findBlockSeparator(): { index: number; length: number } | -1 {
    const match = /\r?\n\r?\n/.exec(this.buffer);
    return match ? { index: match.index, length: match[0].length } : -1;
  }

  private parseEvent(rawBlock: string): ChatEvent | null {
    const block = parseBlock(rawBlock);
    if (!block) return null;
    const payload = JSON.parse(block.data) as ChatEvent;

    if (payload.type !== block.eventName) {
      throw new SseContractError(
        `SSE event name ${block.eventName} does not match payload type ${payload.type}`,
      );
    }
    if (payload.type === "table") {
      validateTablePresentation(payload);
      validateTableSource(payload);
    } else if (payload.type === "route") {
      validateRouteTerminalStage(payload);
      validateRouteClarification(payload);
    } else if (payload.type === "retrieval") {
      validateResourceSelection(payload);
    } else if (payload.type === "answer_view") {
      validateAnswerView(payload);
      if (this.deliveryDraft) {
        try { requireDeliveryFinal(this.deliveryDraft, payload.view_model); }
        catch { throw new SseContractError("Final delivery does not match received draft"); }
      }
    } else if (payload.type === "verified_section") {
      try { this.verifiedSections = appendVerifiedSection(this.verifiedSections, payload, this.requestId ?? ""); }
      catch { throw new SseContractError("Invalid verified section event"); }
    } else if (payload.type === "delivery_chunk") {
      try { this.deliveryDraft = applyDeliveryChunk(this.deliveryDraft, payload, this.requestId ?? ""); }
      catch { throw new SseContractError("Invalid delivery stream event"); }
    } else if (payload.type === "report_summary") {
      if (payload.schema_version !== "report-delivery-progress.v1" || payload.view_model?.schema_version !== "answer-view-model.v2" ||
          !payload.view_model.artifacts?.some(item => item.status === "pending") ||
          payload.view_model.artifacts.some(item => item.status === "ready") ||
          payload.view_model.blocks.some(item => item.kind === "actions" && item.actions.some(action => action.enabled))) {
        throw new SseContractError("Invalid pending report summary");
      }
      validateAnswerView({ type: "answer_view", view_model: payload.view_model });
    } else if (payload.type === "task_progress") {
      validateTaskProgress(payload);
      const status = payload.progress.supervisor_state?.delivery_status ?? payload.progress.status;
      if (status === "limited" || status === "refused" || status === "failed") {
        this.terminalTaskStatus = status;
      }
    } else if (payload.type === "office_skill_run") {
      validateOfficeSkillRun(payload);
      if (payload.request_id !== this.requestId) throw new SseContractError("Office task request identity changed");
    } else if (payload.type === "citations") {
      validateLegacyCitationItems(payload.items);
    } else if (payload.type === "agent_files") {
      validateAgentFiles(payload);
      if (payload.session_id !== this.sessionId || this.agentFiles && JSON.stringify(this.agentFiles) !== JSON.stringify(payload)) {
        throw new SseContractError("Agent download identity changed");
      }
      this.agentFiles = payload;
    }
    this.enforceSequence(payload);
    return payload;
  }

  private enforceSequence(event: ChatEvent): void {
    if (this.seenDone) {
      throw new SseContractError("SSE invariant violated: event emitted after done");
    }
    if (!this.seenAny && event.type !== "start" && event.type !== "error") {
      throw new SseContractError("SSE invariant violated: start must be first");
    }
    if (this.seenError && ["answer_delta", "answer_view", "delivery_chunk", "verified_section", "report_summary", "task_progress", "office_skill_run", "agent_files"].includes(event.type)) {
      throw new SseContractError(`SSE invariant violated: ${event.type} emitted after error`);
    }
    if (event.type === "answer_view" && this.seenAnswerView) {
      throw new SseContractError("SSE invariant violated: answer_view emitted more than once");
    }
    if (event.type === "delivery_chunk" && this.seenAnswerView) throw new SseContractError("Delivery draft emitted after final view");
    if (event.type === "verified_section" && this.seenAnswerView) throw new SseContractError("Section emitted after final view");
    if (event.type === "verified_section") this.sectionFinalTextReceived = false;
    if (event.type === "route") {
      this.refusalExplanation = event.terminal_stage && isRouteFailure(event) ? "pending" : null;
    }
    if (event.type === "answer_delta" && this.refusalExplanation === "pending" && event.content.trim()) {
      this.refusalExplanation = "received";
    }
    if (event.type === "answer_delta" && this.verifiedSections.length && event.content.trim()) this.sectionFinalTextReceived = true;
    if (event.type === "done" && this.verifiedSections.length && (!this.seenAnswerView && !this.sectionFinalTextReceived && !this.seenError || event.request_id !== this.requestId)) throw new SseContractError("Verified sections ended without a bound final result", "stream_incomplete");
    if (event.type === "done" && this.deliveryDraft && !this.seenAnswerView && !this.seenError) throw new SseContractError("Delivery draft ended without final view", "stream_incomplete");
    if (event.type === "done" && this.terminalTaskStatus && !this.seenAnswerView && !this.seenError
      && !(this.refusalExplanation === "received" && event.request_id === this.requestId)) {
      throw new SseContractError("Terminal Supervisor progress ended without a final result", "stream_incomplete");
    }
    if (event.type === "done" && this.deliveryDraft && event.request_id !== this.requestId) throw new SseContractError("Delivery completion request identity changed");
    if (event.type === "start" && this.seenAny) throw new SseContractError("Duplicate start event");
    if (event.type === "report_summary") {
      if (this.seenReportSummary || this.seenAnswerView || event.view_model.request_id !== this.requestId) throw new SseContractError("Report summary must bind this request and precede final view exactly once");
      this.seenReportSummary = true;
    }

    this.seenAny = true;
    if (event.type === "start") {
      this.requestId = event.request_id;
      this.sessionId = event.session_id;
    }
    if (event.type === "error") {
      this.seenError = true;
    }
    if (event.type === "done") {
      if (event.message_id != null && (event.request_id !== this.requestId || typeof event.message_id !== "string" || !event.message_id.trim()))
        throw new SseContractError("Invalid persisted message binding on completion");
      this.seenDone = true;
    }
    if (event.type === "answer_view") {
      this.seenAnswerView = true;
    }
  }
}

export function validateAgentFiles(event: Extract<ChatEvent, { type: "agent_files" }>): void {
  const id = (value: unknown) => typeof value === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(value);
  if (!event || event.type !== "agent_files" || !id(event.run_id) || !id(event.session_id) ||
      !Array.isArray(event.files) || !event.files.length || event.files.length > 16 ||
      new Set(event.files.map(item => item?.artifact_id)).size !== event.files.length ||
      event.files.some(item => !item || !id(item.artifact_id) || typeof item.filename !== "string" ||
        !item.filename.trim() || item.filename.length > 255 || /[\\/:\x00-\x1f]/.test(item.filename) || [".", ".."].includes(item.filename) ||
        typeof item.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(item.sha256) ||
        item.url !== `/api/chat/agent-runs/${event.run_id}/files/${item.artifact_id}`)) {
    throw new SseContractError("Invalid agent download manifest");
  }
}

export function validateOfficeSkillRun(event: Extract<ChatEvent, { type: "office_skill_run" }>): void {
  const hash = (value: unknown) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
  const text = (value: unknown): value is string => typeof value === "string" && value.trim().length > 0;
  const pin = event.skill_pin;
  const summary = event.workbook_summary;
  if (summary != null && (event.status !== "succeeded" || typeof summary !== "object" ||
      Object.keys(summary).length !== 5 ||
      ["input_rows", "output_rows", "matched_count", "changed_count", "unresolved_count"].some(key => {
        const value = (summary as unknown as Record<string, unknown>)[key];
        return typeof value !== "number" || !Number.isSafeInteger(value) || value < 0;
      }))) {
    throw new SseContractError("Invalid verified workbook summary");
  }
  if (event.contract_version !== "office-skill-run.v1" || !text(event.request_id) || !text(event.run_id) || !text(event.session_id) ||
      !["queued", "running", "verifying", "succeeded", "failed", "cancelling", "cancelled", "timed_out"].includes(event.status) ||
      !pin || !text(pin.skill_id) || pin.skill_id.split(".").length < 2 || pin.skill_id.split(".").some(part => !part) ||
      !text(pin.skill_version) || pin.skill_version.trim().toLowerCase() === "latest" ||
      !Number.isInteger(pin.revision) || pin.revision < 1 || !hash(pin.content_hash) ||
      !(event.error_code === null || text(event.error_code)) ||
      !Array.isArray(event.artifacts) || event.artifacts.length > 16 ||
      (event.status === "succeeded" ? !event.artifacts.length || event.error_code : event.artifacts.length > 0) ||
      event.artifacts.some(item => !item || !text(item.artifact_id) || !text(item.filename) || /[\\/:\r\n\0]/.test(item.filename) || [".", ".."].includes(item.filename) ||
        !text(item.media_type) || !Number.isInteger(item.size_bytes) || item.size_bytes < 1 || item.size_bytes > 52428800 ||
        !hash(item.sha256) || !hash(item.verified_content_hash))) {
    throw new SseContractError("Invalid office-skill-run.v1 event");
  }
}

export function validateTaskProgress(event: Extract<ChatEvent, { type: "task_progress" }>): void {
  const p = event.progress;
  if (!p || p.schema_version !== "execution-task-progress.v2" ||
      typeof p.request_id !== "string" || !p.request_id ||
      !(p.agent_run_id === null || (typeof p.agent_run_id === "string" && p.agent_run_id)) ||
      !Number.isInteger(p.sequence) || p.sequence < 1 ||
      !Number.isInteger(p.plan_revision) || p.plan_revision < 0 ||
      !["planning", "execution", "evidence", "analysis", "delivery"].includes(p.phase) ||
      !["running", "completed", "limited", "refused", "failed", "cancelled"].includes(p.status) ||
      !Array.isArray(p.nodes) || p.nodes.length > 128 ||
      (p.nodes.length > 0 && (!p.agent_run_id || p.plan_revision < 1)) ||
      p.nodes.some((n, i) => !n || !/^step-[0-9a-f]{16}$/.test(n.node_id) ||
        n.ordinal !== i + 1 ||
        !["pending", "running", "completed", "failed", "cancelled", "blocked"].includes(n.status)) ||
      new Set(p.nodes.map((n) => n.node_id)).size !== p.nodes.length) {
    throw new SseContractError("Invalid execution task progress");
  }
  const hash = (value: unknown) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
  const supervisorPlan = p.supervisor_plan;
  if (supervisorPlan !== undefined && supervisorPlan !== null && (
    supervisorPlan.schema_version !== "supervisor-task-plan-projection.v1" ||
    supervisorPlan.plan_revision !== 1 ||
    !hash(supervisorPlan.plan_hash) ||
    !Array.isArray(supervisorPlan.goals) ||
    supervisorPlan.goals.length > 128 ||
    supervisorPlan.goals.some((goal, index) =>
      !goal ||
      goal.schema_version !== "supervisor-goal-projection.v1" ||
      goal.ordinal !== index + 1 ||
      typeof goal.goal_id !== "string" || !goal.goal_id ||
      typeof goal.requirement_id !== "string" || !goal.requirement_id ||
      typeof goal.goal_type !== "string" || !goal.goal_type ||
      !Array.isArray(goal.depends_on_goal_ids) ||
      goal.depends_on_goal_ids.some((dependency) => typeof dependency !== "string" || !dependency) ||
      goal.depends_on_goal_ids.some((dependency) =>
        !supervisorPlan.goals.some((candidate) => candidate.goal_id === dependency)
      )
    ) ||
    new Set(supervisorPlan.goals.map((goal) => goal.goal_id)).size !== supervisorPlan.goals.length
  )) {
    throw new SseContractError("Invalid Supervisor task plan projection");
  }
  const supervisorState = p.supervisor_state;
  if (supervisorState !== undefined && supervisorState !== null && (
    supervisorState.schema_version !== "supervisor-task-state-projection.v1" ||
    supervisorState.request_id !== p.request_id ||
    supervisorState.agent_run_id !== p.agent_run_id ||
    supervisorState.plan_revision !== p.plan_revision ||
    !Number.isInteger(supervisorState.attempt) || supervisorState.attempt < 0 ||
    !hash(supervisorState.plan_hash) ||
    !hash(supervisorState.content_hash) ||
    !Array.isArray(supervisorState.goals) ||
    supervisorState.goals.length > 128 ||
    supervisorState.goals.some((goal, index) =>
      !goal ||
      goal.schema_version !== "supervisor-goal-state-projection.v1" ||
      goal.ordinal !== index + 1 ||
      typeof goal.goal_id !== "string" || !goal.goal_id ||
      typeof goal.requirement_id !== "string" || !goal.requirement_id ||
      typeof goal.goal_type !== "string" || !goal.goal_type ||
      !Array.isArray(goal.depends_on_goal_ids) ||
      !["pending", "ready", "running", "completed", "empty", "refused", "failed", "cancelled", "blocked"].includes(goal.status) ||
      (goal.result_hash != null && !hash(goal.result_hash)) ||
      (goal.reason_code != null && (typeof goal.reason_code !== "string" || !goal.reason_code))
    ) ||
    new Set(supervisorState.goals.map((goal) => goal.goal_id)).size !== supervisorState.goals.length ||
    !["pending", "running", "completed", "limited", "refused", "failed", "cancelled"].includes(supervisorState.evidence_status) ||
    !["pending", "running", "completed", "limited", "refused", "failed", "cancelled"].includes(supervisorState.analysis_status) ||
    !["pending", "running", "completed", "limited", "refused", "failed", "cancelled"].includes(supervisorState.delivery_status) ||
    (supervisorState.answer_view_hash != null && !hash(supervisorState.answer_view_hash))
  )) {
    throw new SseContractError("Invalid Supervisor task state projection");
  }
  const timestamp = (value: unknown) => value == null || typeof value === "string" &&
    /^\d{4}-\d{2}-\d{2}T.*(?:Z|\+00:00)$/.test(value) && Number.isFinite(Date.parse(value));
  const duration = (value: unknown) => value == null || typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
  const optionalText = (value: unknown, max: number) => value == null || typeof value === "string" && value.trim().length > 0 && value.length <= max;
  const operationId = (value: unknown) => typeof value === "string" && /^op-[0-9a-f]{16}$/.test(value);
  const operations = p.operations;
  if (!timestamp(p.started_at) || !duration(p.elapsed_ms) ||
    p.omitted_operation_count !== undefined && (typeof p.omitted_operation_count !== "number" ||
      !Number.isSafeInteger(p.omitted_operation_count) || p.omitted_operation_count < 0) || operations != null && (
    !Array.isArray(operations) || operations.length > 128 || operations.length > 0 && !p.agent_run_id ||
    new Set(operations.map(op => op?.operation_id)).size !== operations.length ||
    operations.some((op, index) => !op || !operationId(op.operation_id) || op.ordinal !== index + 1 ||
      (op.record_only !== undefined && typeof op.record_only !== "boolean") ||
      (op.observation != null && (op.status !== "completed" ||
        !["orders", "shipments", "matches", "excerpts", "metrics", "monthly_rows"].includes(op.observation.kind) ||
        !Number.isSafeInteger(op.observation.count) || op.observation.count < 0 ||
        (op.observation.kind === "matches"
          ? !Number.isSafeInteger(op.observation.unmatched) || op.observation.unmatched < 0 ||
            !Number.isSafeInteger(op.observation.count + op.observation.unmatched)
          : op.observation.unmatched != null))) ||
      (op.actor != null && !executionOperationActors.includes(op.actor)) ||
      (op.parent_operation_id != null && !operationId(op.parent_operation_id)) ||
      (op.tool_name != null && (typeof op.tool_name !== "string" || !/^[a-z][a-z0-9_]{0,63}$/.test(op.tool_name))) ||
      !["read", "query", "analyze", "verify", "write"].includes(op.kind) ||
      !["pending", "running", "completed", "failed", "cancelled", "blocked"].includes(op.status) ||
      typeof op.label !== "string" || !op.label.trim() || op.label.length > 160 ||
      !optionalText(op.detail, 500) || !optionalText(op.source_ref, 256) || !optionalText(op.source_name, 255) ||
      !optionalText(op.reason_code, 100) || !timestamp(op.started_at) || !timestamp(op.finished_at) || !duration(op.elapsed_ms) ||
      op.started_at && op.finished_at && Date.parse(op.finished_at) < Date.parse(op.started_at))
  )) throw new SseContractError("Invalid execution operation progress");
}

function validateResourceSelection(event: Extract<ChatEvent, { type: "retrieval" }>): void {
  const selection = event.resource_selection;
  if (selection === null || selection === undefined) return;
  const selectedIds = selection.selected_resources.map((item) => item.resource_id);
  if (
    selection.schema_version !== "resource-selection-trace.v1" ||
    !["auto", "scoped", "all_authorized"].includes(selection.selection_mode) ||
    !["selected", "no_candidate"].includes(selection.outcome) ||
    typeof selection.selector_version !== "string" ||
    !selection.selector_version ||
    typeof selection.catalog_hash !== "string" ||
    !/^[0-9a-f]{64}$/.test(selection.catalog_hash) ||
    !Number.isInteger(selection.candidate_count) ||
    selection.candidate_count < 0 ||
    !Number.isInteger(selection.selected_count) ||
    selection.selected_count < 0 ||
    selection.selected_count !== selection.selected_resources.length ||
    selectedIds.length !== new Set(selectedIds).size ||
    selection.selected_resources.some(
      (item) =>
        typeof item.resource_id !== "string" ||
        !item.resource_id ||
        typeof item.name !== "string" ||
        !item.name,
    ) ||
    !Array.isArray(selection.searched_resource_ids) ||
    !Array.isArray(selection.hit_resource_ids) ||
    !Array.isArray(selection.failed_resource_ids) ||
    !Array.isArray(selection.reason_codes) ||
    !Number.isInteger(selection.duration_ms) ||
    selection.duration_ms < 0
  ) {
    throw new SseContractError("Invalid resource selection trace");
  }
}

function validateAnswerView(event: Extract<ChatEvent, { type: "answer_view" }>): void {
  const view = event.view_model;
  if (
    !view ||
    typeof view.request_id !== "string" ||
    !view.request_id ||
    typeof view.content_hash !== "string" ||
    !/^[0-9a-f]{64}$/.test(view.content_hash) ||
    !Array.isArray(view.blocks) ||
    !Array.isArray(view.citations)
  ) {
    throw new SseContractError("Invalid answer view model");
  }
  if (view.schema_version === "answer-view-model.v1") {
    validateCitationItems(view.citations);
    return;
  }
  if (view.schema_version === "answer-view-model.v2") {
    validateAnswerViewV2(view);
    return;
  }
  throw new SseContractError("Unsupported answer view model version");
}

const LEGACY_CITATION_SOURCE_TYPES = new Set(["table_fact", "chunk", "db_row", "public_web"]);
// Full-revision PDF/DOCX locators stay opaque; preserve page/table_id/source_span as received.

function invalidPublicWebCitation(citation: Record<string, unknown>): boolean {
  return (
    citation.source_type === "public_web" &&
    (typeof citation.file_name !== "string" ||
      !citation.file_name.trim() ||
      typeof citation.source_span !== "string" ||
      !safeCitationHttpsUrl(citation.source_span))
  );
}

function validateLegacyCitationItems(items: unknown): void {
  if (
    !Array.isArray(items) ||
    items.some((value) => {
      if (!value || typeof value !== "object") return true;
      const citation = value as Record<string, unknown>;
      if ("schema_version" in citation) {
        if (citation.schema_version === "citation-item.v2") return !isDeliveryCitation(citation, "answer-view-model.v1");
        if (citation.schema_version === "evidence-safe-citation.v2") return !isDeliveryCitation(citation, "answer-view-model.v2");
        return true;
      }
      return (
        typeof citation.citation_id !== "string" ||
        !citation.citation_id ||
        typeof citation.source_type !== "string" ||
        !LEGACY_CITATION_SOURCE_TYPES.has(citation.source_type) ||
        (citation.shipment_number != null && (citation.source_type !== "db_row"
          || typeof citation.shipment_number !== "string" || !/^[A-Za-z0-9_-]{1,100}$/.test(citation.shipment_number))) ||
        invalidPublicWebCitation(citation)
      );
    })
  ) {
    throw new SseContractError("Invalid legacy Citation item");
  }
}

function validateCitationItems(items: unknown[]): void {
  const invalid = items.some(value => !isDeliveryCitation(value, "answer-view-model.v1"));
  if (invalid) {
    throw new SseContractError("Invalid Citation item");
  }
}

const V2_BLOCK_KINDS = new Set([
  // Adaptive Delivery reuses these existing kinds; facts stay server-verified.
  "summary",
  "key_findings",
  "metric_grid",
  "data_table",
  "chart",
  "limitations",
  "citations",
  "artifact",
  "actions",
  "refusal",
]);

function validateAnswerViewV2(
  view: Extract<ChatEvent, { type: "answer_view" }>["view_model"],
): void {
  if (view.schema_version !== "answer-view-model.v2") {
    throw new SseContractError("Invalid AnswerViewModelV2 dispatch");
  }
  const planRef = view.delivery_plan_ref;
  if (
    !Number.isInteger(view.revision) ||
    view.revision < 1 ||
    !planRef ||
    planRef.schema_version !== "versioned-artifact-ref.v1" ||
    planRef.artifact_schema_version !== "delivery-plan.v2" ||
    typeof planRef.artifact_hash !== "string" ||
    !/^[0-9a-f]{64}$/.test(planRef.artifact_hash) ||
    !Array.isArray(view.reason_codes) ||
    !Array.isArray(view.artifacts) ||
    !Array.isArray(view.capabilities) ||
    view.blocks.length === 0 ||
    view.blocks.some((block) => !V2_BLOCK_KINDS.has(block.kind)) ||
    view.citations.some(
      (citation) =>
        !isDeliveryCitation(citation, "answer-view-model.v2"),
    )
  ) {
    throw new SseContractError("Invalid AnswerViewModelV2");
  }
  validateInlineReportSummary(view);

  for (const block of view.blocks) {
    if (block.kind === "metric_grid") {
      for (const item of block.items) {
        validateGovernedValue(item.value, item.value_type);
      }
    } else if (block.kind === "data_table") {
      for (const row of block.rows) {
        for (const cell of row.cells) {
          validateGovernedValue(cell.value, cell.value_type);
        }
      }
    } else if (block.kind === "chart") {
      for (const series of block.series) {
        for (const value of series.values) {
          validateGovernedValue(value, series.value_type);
        }
      }
    }
  }
}

function validateInlineReportSummary(
  view: Extract<ChatEvent, { type: "answer_view" }>["view_model"],
): void {
  if (view.schema_version !== "answer-view-model.v2" || view.report_summary == null) return;
  const summary = view.report_summary;
  const ref = summary.snapshot_ref;
  const metricIds = Array.isArray(summary.kpis)
    ? summary.kpis.map((item) => item?.metric_id)
    : [];
  const limitationIds = Array.isArray(summary.limitations)
    ? summary.limitations.map((item) => item?.limitation_id)
    : [];
  const artifact = view.artifacts.find((item) => item.artifact_id === ref?.artifact_id);
  if (
    summary.schema_version !== "report-inline-summary.v1" ||
    !ref ||
    ref.schema_version !== "versioned-artifact-ref.v1" ||
    ref.artifact_schema_version !== "report-snapshot.v4" ||
    !Number.isInteger(ref.revision) ||
    ref.revision < 1 ||
    typeof ref.artifact_hash !== "string" ||
    !/^[0-9a-f]{64}$/.test(ref.artifact_hash) ||
    !["sales_standard_v1", "logistics_standard_v1", "ad_hoc"].includes(
      summary.report_family,
    ) ||
    typeof summary.period_label !== "string" ||
    !summary.period_label ||
    !["complete", "limited"].includes(summary.quality) ||
    !Array.isArray(summary.kpis) ||
    summary.kpis.length === 0 ||
    summary.kpis.length > 32 ||
    metricIds.length !== new Set(metricIds).size ||
    summary.kpis.some(
      (item) =>
        !item ||
        typeof item.metric_id !== "string" ||
        !item.metric_id ||
        typeof item.label !== "string" ||
        !item.label ||
        typeof item.display_value !== "string" ||
        !item.display_value ||
        !(item.raw_decimal_string == null || typeof item.raw_decimal_string === "string") ||
        !(item.unit == null || typeof item.unit === "string") ||
        !["ready", "limited"].includes(item.status),
    ) ||
    !Array.isArray(summary.limitations) ||
    summary.limitations.length > 64 ||
    limitationIds.length !== new Set(limitationIds).size ||
    summary.limitations.some(
      (item) =>
        !item ||
        item.schema_version !== "analysis-limitation.v1" ||
        typeof item.limitation_id !== "string" ||
        !item.limitation_id ||
        typeof item.code !== "string" ||
        !item.code ||
        typeof item.message !== "string" ||
        !item.message ||
        !["info", "warning", "blocking"].includes(item.severity) ||
        !Array.isArray(item.related_claim_ids) ||
        !Array.isArray(item.related_data_view_ids) ||
        !Array.isArray(item.evidence_ids),
    ) ||
    !artifact ||
    artifact.version !== ref.artifact_schema_version ||
    artifact.snapshot_ref.revision !== ref.revision ||
    artifact.snapshot_ref.artifact_hash !== ref.artifact_hash
  ) {
    throw new SseContractError("Invalid inline report summary");
  }
}

function validateGovernedValue(value: unknown, valueType: string): void {
  if (!isGovernedDeliveryValue(value, valueType)) {
    throw new SseContractError("Invalid exact AnswerViewModelV2 value");
  }
}

function validateRouteTerminalStage(event: Extract<ChatEvent, { type: "route" }>): void {
  const terminalStage = event.terminal_stage;
  if (terminalStage === null || terminalStage === undefined) return;
  if (typeof terminalStage !== "string" || !ROUTE_TERMINAL_STAGES.has(terminalStage)) {
    throw new SseContractError("Invalid route terminal stage");
  }
}

function validateRouteClarification(event: Extract<ChatEvent, { type: "route" }>): void {
  const clarification = event.clarification;
  if (clarification === null || clarification === undefined) return;
  const { proposal_ref: proposal, metric_choice_ref: choiceRef } = clarification;
  const ref = choiceRef !== undefined ? choiceRef : proposal;
  if (
    (choiceRef !== undefined && proposal !== undefined) ||
    (ref !== undefined && (
      event.route !== "clarify" || clarification.subject_choice != null ||
      typeof ref !== "string" || !/^[0-9a-f]{64}$/.test(ref)
    )) ||
    typeof clarification.pending_route_state_id !== "string" ||
    !clarification.pending_route_state_id ||
    typeof clarification.resume_token !== "string" ||
    clarification.resume_token.length < 24 ||
    !Number.isInteger(clarification.attempt) ||
    !Number.isInteger(clarification.max_attempts) ||
    clarification.attempt < 1 ||
    clarification.attempt > clarification.max_attempts ||
    typeof clarification.expires_at !== "string" ||
    Number.isNaN(Date.parse(clarification.expires_at))
  ) {
    throw new SseContractError("Invalid route clarification credential");
  }
  const choice = clarification.subject_choice;
  if (choice != null && (
    choice.schema_version !== "subject-choice.v1" || typeof choice.question !== "string" || !choice.question.trim() ||
    !Array.isArray(choice.options) || choice.options.length > 16 ||
    choice.options.some(o => !o || typeof o.option_id !== "string" || !o.option_id || typeof o.label !== "string" || !o.label.trim() || o.label.length > 256) ||
    new Set(choice.options.map(o => o.option_id)).size !== choice.options.length ||
    (choice.all_option_id != null && (typeof choice.all_option_id !== "string" || !choice.all_option_id || choice.options.length < 2 || choice.options.some(o => o.option_id === choice.all_option_id)))
  )) throw new SseContractError("Invalid subject choice");
}

function validateTablePresentation(event: Extract<ChatEvent, { type: "table" }>): void {
  const meta = event.presentation;
  if (meta === null || meta === undefined) return;
  if (meta.version !== "table-presentation.v1") {
    throw new SseContractError(`Unsupported table presentation version: ${meta.version}`);
  }
  if (
    typeof meta.progressive_reveal !== "boolean" ||
    !Number.isInteger(meta.row_batch_size) ||
    meta.row_batch_size < 1 ||
    meta.row_batch_size > 100
  ) {
    throw new SseContractError("Invalid table presentation metadata");
  }
}

function validateTableSource(event: Extract<ChatEvent, { type: "table" }>): void {
  const source = event.source;
  if (source === null || source === undefined) return;
  if (
    source.version !== "table-source.v1" ||
    !["database", "analytics"].includes(source.source_kind) ||
    !["smoke", "validation_snapshot", "production"].includes(source.source_profile) ||
    typeof source.source_id !== "string" ||
    !source.source_id ||
    source.source_id.length > 128 ||
    (source.source_name !== null &&
      source.source_name !== undefined &&
      (typeof source.source_name !== "string" || source.source_name.length > 256))
  ) {
    throw new SseContractError("Invalid table source metadata");
  }
}

function parseBlock(rawBlock: string): ParsedBlock | null {
  let eventName: EventType | null = null;
  const dataLines: string[] = [];
  let hasField = false;

  for (const line of rawBlock.replaceAll("\r\n", "\n").split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    hasField = true;
    const separator = line.indexOf(":");
    const field = separator === -1 ? line : line.slice(0, separator);
    const value = separator === -1 ? "" : line.slice(separator + 1).trimStart();

    if (field === "event") {
      if (!EVENT_TYPES.has(value as EventType)) {
        throw new SseContractError(`Unknown SSE event type: ${value}`);
      }
      eventName = value as EventType;
    } else if (field === "data") {
      dataLines.push(value);
    }
  }

  if (!hasField) return null;
  if (!eventName) {
    throw new SseContractError("SSE block missing event field");
  }
  if (dataLines.length === 0) {
    throw new SseContractError("SSE block missing data field");
  }

  return { eventName, data: dataLines.join("\n") };
}
