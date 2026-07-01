import type { ChatEvent, ChatRequest, ChatResponse } from "@/types/events";
import { SseParser } from "@/utils/sseParser";

export interface StreamChatOptions {
  apiKey?: string;
  signal?: AbortSignal;
  onEvent: (event: ChatEvent) => void;
}

export async function streamChat(request: ChatRequest, options: StreamChatOptions): Promise<void> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
      ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
    },
    body: JSON.stringify({ ...request, stream: true }),
    signal: options.signal,
  });

  if (!response.ok) {
    throw new Error(await response.text());
  }
  if (!response.body) {
    throw new Error("Chat stream response has no body");
  }

  const parser = new SseParser();
  const decoder = new TextDecoder();
  const reader = response.body.getReader();

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      for (const event of parser.finish()) {
        options.onEvent(event);
      }
      return;
    }
    const chunk = decoder.decode(value, { stream: true });
    for (const event of parser.feed(chunk)) {
      options.onEvent(event);
    }
  }
}

export async function postChat(request: ChatRequest): Promise<ChatResponse> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ...request, stream: false }),
  });

  if (!response.ok) {
    throw new Error(await response.text());
  }
  return (await response.json()) as ChatResponse;
}
