import { afterEach, describe, expect, it, vi } from "vitest";

import { postChat, streamChat } from "./chat";
import type { ChatEvent } from "@/types/events";

describe("chat api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("adapts a forced JSON response for stream callers", async () => {
    const events: ChatEvent[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            answer: "full answer",
            table: null,
            route: "chat",
            citations: [],
            request_id: "r1",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    await streamChat(
      { message: "hello", session_id: "s1", stream: true },
      { onEvent: (event) => events.push(event) },
    );

    expect(events.map((event) => event.type)).toEqual([
      "start",
      "route",
      "answer_delta",
      "citations",
      "done",
    ]);
    expect(events.find((event) => event.type === "answer_delta")).toMatchObject({
      content: "full answer",
    });
  });

  it("adapts a forced SSE response for non-stream callers", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          [
            'event: start\ndata: {"type":"start","request_id":"r2","session_id":"s1","timestamp":"2026-07-06T00:00:00Z"}',
            'event: route\ndata: {"type":"route","route":"chat","reason":"","flags":{}}',
            'event: answer_delta\ndata: {"type":"answer_delta","content":"hello"}',
            'event: citations\ndata: {"type":"citations","items":[]}',
            'event: done\ndata: {"type":"done","request_id":"r2","latency_ms":1}',
          ].join("\n\n"),
          { status: 200, headers: { "Content-Type": "text/event-stream" } },
        ),
      ),
    );

    const response = await postChat({ message: "hello", session_id: "s1", stream: false });

    expect(response).toMatchObject({
      answer: "hello",
      route: "chat",
      request_id: "r2",
    });
  });
});
