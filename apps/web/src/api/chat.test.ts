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
            route: "clarify",
            citations: [],
            request_id: "r1",
            clarification: {
              pending_route_state_id: "pending-1",
              resume_token: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
              attempt: 1,
              max_attempts: 2,
              expires_at: "2026-07-22T12:00:00Z",
            },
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
    expect(events.find((event) => event.type === "route")).toMatchObject({
      clarification: { pending_route_state_id: "pending-1" },
    });
  });

  it("adapts a forced SSE response for non-stream callers", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          [
            'event: start\ndata: {"type":"start","request_id":"r2","session_id":"s1","timestamp":"2026-07-06T00:00:00Z"}',
            'event: route\ndata: {"type":"route","route":"clarify","reason":"","flags":{},"clarification":{"pending_route_state_id":"pending-2","resume_token":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","attempt":2,"max_attempts":2,"expires_at":"2026-07-22T12:00:00Z"}}',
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
      route: "clarify",
      request_id: "r2",
      clarification: { pending_route_state_id: "pending-2" },
    });
  });
});
