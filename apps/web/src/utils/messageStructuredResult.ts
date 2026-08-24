import type { ChatMessage } from "@/stores/chat";
import type { TableEvent } from "@/types/events";
import type { MessageStructuredResultDTO, MessageStructuredResultV1DTO } from "@/types/sessions";
import type { AnswerViewModel } from "@shared/answer-view-model";

/**
 * Persisted structured results are a shared wire contract. Keep their
 * projection independent from whichever Pinia store renders a chat surface.
 */
export function structuredResultFromMessage(
  message: Pick<ChatMessage, "answerView" | "table">,
): MessageStructuredResultDTO | null {
  if (message.answerView) {
    return {
      version: "message-structured-result.v2",
      answer_view_model: message.answerView,
    };
  }
  const blocks: MessageStructuredResultV1DTO["blocks"] = [];
  if (message.table) {
    blocks.push({ kind: "table", payload: message.table });
  }
  return blocks.length
    ? {
        version: "message-structured-result.v1",
        blocks,
      }
    : null;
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
