import { afterEach, describe, expect, it, vi } from "vitest";

import { postChat, streamChat } from "./chat";
import type { ChatEvent } from "@/types/events";

describe("chat api", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("settles on done without waiting for the HTTP connection to close", async () => {
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const cancel = vi.fn();
    const response = new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        source = controller;
        controller.enqueue(new TextEncoder().encode([
          'event: start\ndata: {"type":"start","request_id":"terminal"}\n\n',
          'event: done\ndata: {"type":"done","request_id":"terminal","latency_ms":10}\n\n',
        ].join("")));
      }, cancel,
    }), { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    let settled = false;
    const pending = streamChat({ message: "q" }, { onEvent: () => {} }).then(() => { settled = true; });
    try {
      await vi.waitFor(() => expect(settled).toBe(true));
      expect(cancel).toHaveBeenCalledOnce();
      expect(response.body?.locked).toBe(false);
    } finally {
      if (!cancel.mock.calls.length) source.close();
      await pending;
    }
  });

  it("bounds a silent stream, cancels its reader, and releases the connection", async () => {
    vi.useFakeTimers();
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const cancel = vi.fn();
    const response = new Response(new ReadableStream<Uint8Array>({ start(controller) { source = controller; }, cancel }),
      { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    let failure: unknown;
    const pending = streamChat({ message: "q" }, { onEvent: () => {} }).catch(error => { failure = error; });
    try {
      await vi.advanceTimersByTimeAsync(90_000);
      expect(failure).toMatchObject({ code: "stream_timeout" });
      expect(cancel).toHaveBeenCalledOnce();
      expect(response.body?.locked).toBe(false);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      if (!cancel.mock.calls.length) source.close();
      await pending;
    }
  });

  it("allows slow work that keeps the stream alive and clears the timer on done", async () => {
    vi.useFakeTimers();
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const response = new Response(new ReadableStream<Uint8Array>({ start(controller) { source = controller; } }),
      { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const events: ChatEvent[] = [];
    const pending = streamChat({ message: "q" }, { onEvent: event => events.push(event) });
    source.enqueue(new TextEncoder().encode('event: start\ndata: {"type":"start","request_id":"slow"}\n\n'));
    await vi.advanceTimersByTimeAsync(60_000);
    source.enqueue(new TextEncoder().encode('\n\n'));
    await vi.advanceTimersByTimeAsync(60_000);
    source.enqueue(new TextEncoder().encode('event: done\ndata: {"type":"done","request_id":"slow","latency_ms":120000}\n\n'));
    source.close();
    await pending;
    expect(events.map(event => event.type)).toEqual(["start", "done"]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("bounds waiting for response headers without resending the request", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
    }));
    vi.stubGlobal("fetch", fetchMock);
    const pending = streamChat({ message: "q" }, { onEvent: () => {} }).catch(error => error);
    await vi.advanceTimersByTimeAsync(90_000);
    expect(await pending).toMatchObject({ code: "stream_timeout" });
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("honors a user stop during a pending read and releases its timer and reader", async () => {
    vi.useFakeTimers();
    const cancel = vi.fn();
    const response = new Response(new ReadableStream<Uint8Array>({ cancel }),
      { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const controller = new AbortController();
    const pending = streamChat({ message: "q" }, { signal: controller.signal, onEvent: () => {} }).catch(error => error);
    await vi.advanceTimersByTimeAsync(1);
    expect(response.body?.locked).toBe(true);
    controller.abort();
    expect(await pending).toMatchObject({ name: "AbortError" });
    expect(cancel).toHaveBeenCalledOnce();
    expect(response.body?.locked).toBe(false);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("keeps a forced SSE failure when buffering a non-stream request", async () => {
    const events = [
      { type: "start", request_id: "failed-request", session_id: "session", timestamp: "now" },
      { type: "answer_delta", content: "unfinished" },
      { type: "error", code: "egress_source_denied", message: "资料用途许可不足" },
      { type: "done", request_id: "failed-request", latency_ms: 1 },
    ];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      events.map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""),
      { headers: { "Content-Type": "text/event-stream" } },
    )));
    await expect(postChat({ message: "question" })).rejects.toMatchObject({
      code: "egress_source_denied", message: "资料用途许可不足",
    });
  });

  function bufferedAnswer() {
    return new Response([
      { type: "start", request_id: "paint-1", session_id: "session", timestamp: "now" },
      { type: "answer_delta", content: "甲".repeat(64) },
      { type: "answer_delta", content: "乙".repeat(64) },
      { type: "done", request_id: "paint-1", latency_ms: 1 },
    ].map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""),
    { headers: { "Content-Type": "text/event-stream" } });
  }

  function frameScheduler() {
    const document = Object.assign(new EventTarget(), { visibilityState: "visible" });
    const frames = new Map<number, FrameRequestCallback>();
    let sequence = 0;
    vi.stubGlobal("document", document);
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      frames.set(++sequence, callback);
      return sequence;
    });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
    return {
      document,
      frames,
      tick() {
        const entry = [...frames.entries()][0];
        if (!entry) throw new Error("expected a pending browser frame");
        frames.delete(entry[0]);
        entry[1](0);
      },
      paint() {
        // A normal 64-character burst receives sixteen browser frames.
        for (let index = 0; index < 16; index++) this.tick();
      },
    };
  }

  it("renders real buffered deltas before consuming the next delta and done", async () => {
    const scheduler = frameScheduler();
    vi.stubGlobal("fetch", vi.fn(async () => bufferedAnswer()));
    const events: ChatEvent[] = [];
    const completed = streamChat({ message: "q" }, { onEvent: (event) => events.push(event) });
    await vi.waitFor(() => expect(events.map((event) => event.type)).toEqual(["start", "answer_delta"]));
    for (let index = 0; index < 15; index++) scheduler.tick();
    expect(events).toHaveLength(2);
    scheduler.tick();
    await vi.waitFor(() => expect(events).toHaveLength(3));
    expect(events.at(-1)?.type).toBe("answer_delta");
    scheduler.paint();
    await completed;
    expect(events.map((event) => event.type)).toEqual(["start", "answer_delta", "answer_delta", "done"]);
    expect(scheduler.frames.size).toBe(0);
  });

  it("cancels a pending paint and retains only the deltas actually delivered", async () => {
    const scheduler = frameScheduler();
    const response = bufferedAnswer();
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const controller = new AbortController();
    const events: ChatEvent[] = [];
    const completed = streamChat({ message: "q" }, {
      signal: controller.signal, onEvent: (event) => events.push(event),
    });
    await vi.waitFor(() => expect(events).toHaveLength(2));
    controller.abort();
    await expect(completed).rejects.toMatchObject({ name: "AbortError" });
    expect(events.map((event) => event.type)).toEqual(["start", "answer_delta"]);
    expect(scheduler.frames.size).toBe(0);
    expect(response.body?.locked).toBe(false);
  });

  it("keeps the paint batch across separate ready network reads", async () => {
    const scheduler = frameScheduler();
    const events: ChatEvent[] = [];
    const encoder = new TextEncoder();
    const response = new Response(new ReadableStream({ start(controller) {
      const payloads = [
        { type: "start", request_id: "paint-2", session_id: "session", timestamp: "now" },
        ...Array.from({ length: 4 }, () => ({ type: "answer_delta", content: "甲".repeat(32) })),
        { type: "done", request_id: "paint-2", latency_ms: 1 },
      ];
      for (const event of payloads) {
        controller.enqueue(encoder.encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
      }
      controller.close();
    } }), { headers: { "Content-Type": "text/event-stream" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const completed = streamChat({ message: "q" }, { onEvent: (event) => events.push(event) });
    await vi.waitFor(() => expect(events).toHaveLength(3));
    scheduler.paint();
    await vi.waitFor(() => expect(events).toHaveLength(5));
    expect(events.at(-1)?.type).toBe("answer_delta");
    scheduler.paint();
    await completed;
    expect(events.at(-1)?.type).toBe("done");
    expect(scheduler.frames.size).toBe(0);
  });

  it("does not stall the SSE reader when the page becomes hidden", async () => {
    const scheduler = frameScheduler();
    vi.stubGlobal("fetch", vi.fn(async () => bufferedAnswer()));
    const events: ChatEvent[] = [];
    const completed = streamChat({ message: "q" }, { onEvent: (event) => events.push(event) });
    await vi.waitFor(() => expect(events).toHaveLength(2));
    scheduler.document.visibilityState = "hidden";
    scheduler.document.dispatchEvent(new Event("visibilitychange"));
    await completed;
    expect(events.at(-1)?.type).toBe("done");
    expect(scheduler.frames.size).toBe(0);
  });

  it("increases the render batch for a long buffered answer without changing its events", async () => {
    const scheduler = frameScheduler();
    const payloads: ChatEvent[] = [
      { type: "start", request_id: "long", session_id: "session", timestamp: "now" },
      ...Array.from({ length: 200 }, () => ({ type: "answer_delta" as const, content: "甲".repeat(64) })),
      { type: "done", request_id: "long", latency_ms: 1 },
    ];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(payloads.map(event =>
      `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`,
    ).join(""), { headers: { "Content-Type": "text/event-stream" } })));
    const events: ChatEvent[] = [];
    const completed = streamChat({ message: "q" }, { onEvent: event => events.push(event) });
    await vi.waitFor(() => expect(scheduler.frames.size).toBe(1));
    expect(events.filter(event => event.type === "answer_delta")).toHaveLength(4);
    let paints = 0;
    while (events.at(-1)?.type !== "done") {
      if (scheduler.frames.size) { scheduler.tick(); paints++; }
      await new Promise(resolve => setTimeout(resolve, 0));
      expect(paints).toBeLessThan(200);
    }
    await completed;
    expect(events).toEqual(payloads);
    expect(scheduler.frames.size).toBe(0);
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
