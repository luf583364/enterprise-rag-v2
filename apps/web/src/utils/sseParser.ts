import type { ChatEvent, EventType } from "@/types/events";

const EVENT_TYPES = new Set<EventType>([
  "start",
  "context",
  "route",
  "retrieval",
  "answer_delta",
  "table",
  "citations",
  "warning",
  "error",
  "done",
]);

export class SseContractError extends Error {
  constructor(message: string) {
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
      events.push(this.parseEvent(rawBlock));
    }
  }

  finish(): ChatEvent[] {
    if (!this.buffer.trim()) {
      this.buffer = "";
      return [];
    }
    const event = this.parseEvent(this.buffer);
    this.buffer = "";
    return [event];
  }

  private findBlockSeparator(): { index: number; length: number } | -1 {
    const normalized = this.buffer.replaceAll("\r\n", "\n");
    const index = normalized.indexOf("\n\n");
    if (index === -1) {
      return -1;
    }
    return { index, length: this.buffer.startsWith(normalized) ? 2 : 4 };
  }

  private parseEvent(rawBlock: string): ChatEvent {
    const block = parseBlock(rawBlock);
    const payload = JSON.parse(block.data) as ChatEvent;

    if (payload.type !== block.eventName) {
      throw new SseContractError(
        `SSE event name ${block.eventName} does not match payload type ${payload.type}`,
      );
    }
    if (payload.type === "table") {
      validateTablePresentation(payload);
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
    if (this.seenError && event.type === "answer_delta") {
      throw new SseContractError("SSE invariant violated: answer_delta emitted after error");
    }

    this.seenAny = true;
    if (event.type === "error") {
      this.seenError = true;
    }
    if (event.type === "done") {
      this.seenDone = true;
    }
  }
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

function parseBlock(rawBlock: string): ParsedBlock {
  let eventName: EventType | null = null;
  const dataLines: string[] = [];

  for (const line of rawBlock.replaceAll("\r\n", "\n").split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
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

  if (!eventName) {
    throw new SseContractError("SSE block missing event field");
  }
  if (dataLines.length === 0) {
    throw new SseContractError("SSE block missing data field");
  }

  return { eventName, data: dataLines.join("\n") };
}
