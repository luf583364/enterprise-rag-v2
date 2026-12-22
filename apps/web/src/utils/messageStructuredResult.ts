import type { ChatMessage } from "@/stores/chat";
import type { TableEvent } from "@/types/events";
import type { MessageStructuredResultDTO, MessageStructuredResultV1DTO } from "@/types/sessions";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { ChatMessageAttachmentsBlockV1 } from "@shared/chat-attachments";
import { validateAgentFiles, validateTaskProgress } from "@/utils/sseParser";
import type {
  SupervisorTaskPlanProjectionV1,
  SupervisorTaskStateProjectionV1,
} from "@shared/events";

/**
 * Persisted structured results are a shared wire contract. Keep their
 * projection independent from whichever Pinia store renders a chat surface.
 */
export function structuredResultFromMessage(
  message: Pick<ChatMessage, "answerView" | "table" | "attachmentRefs" | "officeSkillRun" | "agentFiles" | "executionProgress" | "shipmentFollowup" | "supervisorPlan" | "supervisorState">,
): MessageStructuredResultDTO | null {
  if (message.answerView) {
    return {
      version: "message-structured-result.v2",
      answer_view_model: message.answerView,
      ...(message.shipmentFollowup ? { shipment_followup: message.shipmentFollowup } : {}),
      ...(message.officeSkillRun ? { office_skill_run: message.officeSkillRun } : {}),
      ...(message.agentFiles ? { agent_files: message.agentFiles } : {}),
      ...(message.executionProgress ? { execution_progress: message.executionProgress } : {}),
      ...(message.supervisorPlan ? { supervisor_plan: message.supervisorPlan } : {}),
      ...(message.supervisorState ? { supervisor_state: message.supervisorState } : {}),
    };
  }
  const blocks: MessageStructuredResultV1DTO["blocks"] = [];
  if (message.attachmentRefs?.length) {
    const block: ChatMessageAttachmentsBlockV1 = { kind: "attachments", payload: { attachment_refs: [...message.attachmentRefs] } };
    blocks.push(block);
  }
  if (message.table) {
    blocks.push({ kind: "table", payload: message.table });
  }
  return blocks.length || message.officeSkillRun || message.agentFiles || message.executionProgress ||
    message.supervisorPlan || message.supervisorState
    ? {
        version: "message-structured-result.v1",
        blocks,
        ...(message.officeSkillRun ? { office_skill_run: message.officeSkillRun } : {}),
        ...(message.agentFiles ? { agent_files: message.agentFiles } : {}),
        ...(message.executionProgress ? { execution_progress: message.executionProgress } : {}),
        ...(message.supervisorPlan ? { supervisor_plan: message.supervisorPlan } : {}),
        ...(message.supervisorState ? { supervisor_state: message.supervisorState } : {}),
      }
    : null;
}

export function executionProgressFromStructuredResult(result: MessageStructuredResultDTO | null | undefined, requestId: string | null | undefined) {
  const progress = result?.execution_progress;
  if (!progress || !requestId || progress.request_id !== requestId) return undefined;
  try { validateTaskProgress({ type: "task_progress", progress }); return progress; }
  catch { return undefined; }
}

export function supervisorProjectionsFromStructuredResult(
  result: MessageStructuredResultDTO | null | undefined,
  requestId?: string | null,
): {
  supervisorPlan?: SupervisorTaskPlanProjectionV1;
  supervisorState?: SupervisorTaskStateProjectionV1;
} {
  const plan = result?.supervisor_plan ?? undefined;
  const state = result?.supervisor_state ?? undefined;
  if (!plan && !state) return {};

  if (requestId && state && state.request_id !== requestId) return {};
  const syntheticProgress = {
    ...(result?.execution_progress ?? {
      schema_version: "execution-task-progress.v2" as const,
      request_id: state?.request_id ?? "history",
      agent_run_id: state?.agent_run_id ?? null,
      sequence: 1,
      plan_revision: state?.plan_revision ?? plan?.plan_revision ?? 0,
      phase: "planning" as const,
      status: "running" as const,
      nodes: [],
    }),
    ...(plan ? { supervisor_plan: plan } : {}),
    ...(state ? { supervisor_state: state } : {}),
  };
  try {
    validateTaskProgress({ type: "task_progress", progress: syntheticProgress });
    if (plan && state && plan.plan_hash !== state.plan_hash) return {};
    return { supervisorPlan: plan, supervisorState: state };
  } catch {
    return {};
  }
}

export function agentFilesFromStructuredResult(result: MessageStructuredResultDTO | null | undefined, sessionId: string) {
  const event = result?.agent_files;
  if (!event || event.session_id !== sessionId) return undefined;
  try { validateAgentFiles(event); return event; }
  catch { return undefined; } // Invalid history must never become a clickable download.
}

export function attachmentRefsFromStructuredResult(result: MessageStructuredResultDTO | null | undefined): string[] {
  if (result?.version !== "message-structured-result.v1") return [];
  const block = result.blocks.find(item => item.kind === "attachments");
  const refs = (block?.payload as Partial<ChatMessageAttachmentsBlockV1["payload"]> | undefined)?.attachment_refs;
  return Array.isArray(refs) && refs.length <= 32 && refs.every(ref => typeof ref === "string" && ref.length > 0 && ref.length <= 128)
    ? [...new Set(refs)] : [];
}

export function answerViewFromStructuredResult(
  result: MessageStructuredResultDTO | null | undefined,
): AnswerViewModel | null {
  if (result?.version !== "message-structured-result.v2") {
    return null;
  }
  const view = result.answer_view_model;
  return view.schema_version === "answer-view-model.v1" ||
    view.schema_version === "answer-view-model.v2"
    ? view
    : null;
}

export function tableFromStructuredResult(
  result: MessageStructuredResultDTO | null | undefined,
): TableEvent | null {
  if (!result || result.version !== "message-structured-result.v1") {
    return null;
  }
  const tableBlock = result.blocks.find((block) => block.kind === "table");
  return tableEventFromPayload(tableBlock?.payload);
}

function tableEventFromPayload(payload: unknown): TableEvent | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const record = payload as Record<string, unknown>;
  if (
    record.type !== "table" ||
    !Array.isArray(record.columns) ||
    !record.columns.every((column) => typeof column === "string") ||
    !Array.isArray(record.rows) ||
    !record.rows.every(Array.isArray)
  ) {
    return null;
  }
  const tableName =
    typeof record.table_name === "string" || record.table_name === null
      ? record.table_name
      : undefined;
  return {
    type: "table",
    columns: record.columns,
    rows: record.rows,
    table_name: tableName,
    presentation: tablePresentationFromPayload(record.presentation),
  };
}

function tablePresentationFromPayload(payload: unknown): TableEvent["presentation"] {
  if (!payload || typeof payload !== "object") {
    return undefined;
  }
  const record = payload as Record<string, unknown>;
  if (
    record.version !== "table-presentation.v1" ||
    typeof record.progressive_reveal !== "boolean" ||
    !Number.isInteger(record.row_batch_size)
  ) {
    return undefined;
  }
  return {
    version: "table-presentation.v1",
    progressive_reveal: record.progressive_reveal,
    row_batch_size: record.row_batch_size as number,
  };
}
