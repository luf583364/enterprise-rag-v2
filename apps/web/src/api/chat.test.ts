import { afterEach, describe, expect, it, vi } from "vitest";

import { postChat, streamChat } from "./chat";
import type { ChatEvent } from "@/types/events";

describe("chat api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("rejects EOF without done, delivers the final partial block, and releases the reader", async () => {
    const response = new Response('event: start\r\ndata: {"type":"start"}\r\n\r\nevent: answer_delta\r\ndata: {"type":"answer_delta","content":"partial"}', { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const events: ChatEvent[] = [];
    await expect(streamChat({ message: "q" }, { onEvent: (event) => events.push(event) })).rejects.toMatchObject({ code: "stream_incomplete" });
    expect(events.at(-1)).toMatchObject({ type: "answer_delta", content: "partial" });
    expect(response.body?.locked).toBe(false);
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

  it("posts only the ordinary-chat payload", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          answer: "ok",
          table: null,
          route: "knowledge",
          citations: [],
          request_id: "r3",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await postChat({
      message: "hello",
      session_id: "s1",
      // Simulate a stale untyped caller: these fields must not cross the wire.
      kb_id: "kb-1",
      resource_ids: ["kb-2"],
      resource_scope_mode: "scoped",
      collection_name: "legacy-collection",
    } as unknown as Parameters<typeof postChat>[0]);

    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const body = JSON.parse(String(init.body)) as Record<string, unknown>;
    expect(body).toMatchObject({ message: "hello", session_id: "s1", stream: false });
    expect(body).not.toHaveProperty("kb_id");
    expect(body).not.toHaveProperty("resource_ids");
    expect(body).not.toHaveProperty("resource_scope_mode");
    expect(body).not.toHaveProperty("collection_name");
  });
});
