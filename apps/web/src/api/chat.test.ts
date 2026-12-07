import { afterEach, describe, expect, it, vi } from "vitest";

import { postChat, streamChat } from "./chat";
import type { ChatEvent } from "@/types/events";
import type { OfficeSkillRunEventV1 } from "@shared/chat";

describe("chat api", () => {
  it.each([false, true])("negotiates v1 once only after an old server rejects the v2 schema (json=%s)", async json => {
    const rejection = { detail: [{ type: "literal_error", loc: ["body", "delivery_stream_version"], ctx: { expected: "'delivery-stream.v1'" } }] };
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(rejection), { status: 422 }))
      .mockResolvedValueOnce(json ? new Response(JSON.stringify({ request_id: "r", answer: "保留正文", citations: [] }), { headers: { "Content-Type": "application/json" } })
        : new Response('event: start\ndata: {"type":"start","request_id":"r"}\n\nevent: done\ndata: {"type":"done","request_id":"r","latency_ms":1}\n\n', { headers: { "Content-Type": "text/event-stream" } }));
    vi.stubGlobal("fetch", fetcher);
    const events: ChatEvent[] = [];
    const request = { message: "不要生成文件", session_id: "s", attachment_refs: ["a"], delivery_stream_version: "delivery-stream.v2" as const };
    await streamChat(request, { apiKey: "local-test", onEvent: e => events.push(e) });
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({ ...request, stream: true, delivery_stream_version: "delivery-stream.v1" });
    expect(fetcher.mock.calls[1][1].headers).toEqual(fetcher.mock.calls[0][1].headers);
    expect(events[0].type).toBe("start");
    expect(events[1]).toMatchObject({ type: "warning", code: "delivery_stream_legacy" });
    expect(events.at(-1)?.type).toBe("done");
  });

  it.each([401, 422, 503])("never resubmits other request failures (%s)", async status => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ detail: "not a stream-version rejection" }), { status }));
    vi.stubGlobal("fetch", fetcher);
    await expect(streamChat({ message: "test", delivery_stream_version: "delivery-stream.v2" }, { onEvent: () => {} })).rejects.toMatchObject({ status });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("does not renegotiate a canceled request", async () => {
    const controller = new AbortController();
    const fetcher = vi.fn(async () => {
      controller.abort(new Error("canceled"));
      return new Response(JSON.stringify({ detail: [{ type: "literal_error", loc: ["body", "delivery_stream_version"], ctx: { expected: "'delivery-stream.v1'" } }] }), { status: 422 });
    });
    vi.stubGlobal("fetch", fetcher);
    await expect(streamChat({ message: "test", delivery_stream_version: "delivery-stream.v2" }, { signal: controller.signal, onEvent: () => {} })).rejects.toThrow("canceled");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it.each(["run-1", "other-run", null])("binds file delivery to response run identity (%s)", async runId => {
    const manifest = { type: "agent_files", run_id: "run-1", session_id: "session-1",
      files: [{ artifact_id: "file-1", filename: "actions.xlsx", sha256: "a".repeat(64),
        url: "/api/chat/agent-runs/run-1/files/file-1" }] };
    const body = [{ type: "start", request_id: "request-1", session_id: "session-1", timestamp: "now" },
      manifest, { type: "done", request_id: "request-1", latency_ms: 1 }]
      .map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join("");
    const headers = new Headers({ "Content-Type": "text/event-stream" });
    if (runId) headers.set("X-Agent-Run-ID", runId);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { headers })));
    const events: ChatEvent[] = [];
    const result = streamChat({ message: "export", session_id: "session-1" }, { onEvent: event => events.push(event) });
    if (runId === "run-1") {
      await result;
      expect(events.find(event => event.type === "agent_files")).toEqual(manifest);
    } else {
      await expect(result).rejects.toMatchObject({ code: "sse_contract_invalid" });
      expect(events.some(event => event.type === "agent_files")).toBe(false);
    }
  });

  it("observes an owned task without submitting another message and exposes its run identity", async () => {
    const onRun = vi.fn(), fetcher = vi.fn(async () => new Response(
      'event: start\ndata: {"type":"start","request_id":"original"}\n\nevent: done\ndata: {"type":"done","request_id":"original","latency_ms":1}\n\n',
      {headers:{"Content-Type":"text/event-stream","X-Agent-Run-ID":"owned-run"}}));
    vi.stubGlobal("fetch", fetcher);
    await streamChat({message:"",session_id:"owned-session"}, {observeRunId:"owned-run",onRun,onEvent:()=>{}});
    expect(fetcher).toHaveBeenCalledWith("/api/chat/agent-runs/owned-run/events", expect.objectContaining({method:"GET",body:undefined}));
    expect(onRun).toHaveBeenCalledWith("owned-run");
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it.each(["queued", "succeeded"] as const)("preserves %s office task cards when the server returns JSON", async status => {
    const office = officeEvent(status);
    const response = { answer: "任务已提交", table: null, route: "", citations: [], request_id: "office-request", office_skill_run: office };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(response), { headers: { "Content-Type": "application/json" } })));
    const events: ChatEvent[] = [];
    await streamChat({ message: "生成报告", session_id: "office-session" }, { onEvent: event => events.push(event) });
    expect(events.find(event => event.type === "office_skill_run")).toEqual(office);
    expect(events[0]).toMatchObject({ type: "start", request_id: office.request_id });
    expect(events.at(-1)?.type).toBe("done");
    expect((await postChat({ message: "生成报告", session_id: "office-session" })).office_skill_run).toEqual(office);
  });

  it("keeps the latest original office event when buffering a forced SSE response", async () => {
    const queued = officeEvent("queued"), completed = officeEvent("succeeded");
    vi.stubGlobal("fetch", vi.fn(async () => officeStream([queued, completed])));
    const response = await postChat({ message: "生成报告", session_id: "office-session", stream: false });
    expect(response.office_skill_run).toEqual(completed);
    expect(response.request_id).toBe(completed.request_id);
  });

  it.each([
    { request_id: "foreign-request" }, { session_id: "foreign-session" },
    { status: "verifying", artifacts: officeEvent("succeeded").artifacts },
    { skill_pin: { ...officeEvent("queued").skill_pin, content_hash: "not-verified" } },
  ])("rejects mismatched or unverified office JSON before exposing a task: %j", async patch => {
    const response = { answer: "", table: null, route: "", citations: [], request_id: "office-request", office_skill_run: { ...officeEvent("queued"), ...patch } };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(response), { headers: { "Content-Type": "application/json" } })));
    const events: ChatEvent[] = [];
    await expect(streamChat({ message: "报告", session_id: "office-session" }, { onEvent: event => events.push(event) })).rejects.toMatchObject({ code: "sse_contract_invalid" });
    expect(events).toEqual([]);
    await expect(postChat({ message: "报告", session_id: "office-session" })).rejects.toMatchObject({ code: "sse_contract_invalid" });
  });

  it("does not accept an office SSE task from another session in either transport mode", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => officeStream([{ ...officeEvent("queued"), session_id: "foreign-session" }])));
    const events: ChatEvent[] = [];
    await expect(streamChat({ message: "报告", session_id: "office-session" }, { onEvent: event => events.push(event) })).rejects.toMatchObject({ code: "sse_contract_invalid" });
    expect(events.some(event => event.type === "office_skill_run")).toBe(false);
    await expect(postChat({ message: "报告", session_id: "office-session" })).rejects.toMatchObject({ code: "sse_contract_invalid" });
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

  it.each([false, true])("settles on a bounded failure with the connection still open (done in buffer: %s)", async withDone => {
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const cancel = vi.fn();
    const events: ChatEvent[] = [];
    const response = new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        source = controller;
        controller.enqueue(new TextEncoder().encode([
          'event: start\ndata: {"type":"start","request_id":"failed"}\n\n',
          'event: error\ndata: {"type":"error","code":"egress_source_denied","message":"Source denied"}\n\n',
          ...(withDone ? ['event: done\ndata: {"type":"done","request_id":"failed","latency_ms":10}\n\n'] : []),
        ].join("")));
      }, cancel,
    }), { headers: { "Content-Type": "text/event-stream", "X-Agent-Run-ID": "failed-run" } });
    vi.stubGlobal("fetch", vi.fn(async () => response));
    let settled = false;
    const pending = streamChat({ message: "q" }, { onEvent: event => events.push(event) }).then(() => { settled = true; });
    try {
      await vi.waitFor(() => expect(settled).toBe(true));
      expect(events.map(event => event.type)).toEqual(withDone ? ["start", "error", "done"] : ["start", "error"]);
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

  it("forwards received SSE immediately without waiting for animation frames", async () => {
    const animate = vi.fn(() => { throw new Error("SSE must not wait for presentation playback"); });
    vi.stubGlobal("requestAnimationFrame", animate);
    vi.stubGlobal("fetch", vi.fn(async () => bufferedAnswer()));
    const events: ChatEvent[] = [];
    await streamChat({ message: "q" }, { onEvent: event => events.push(event) });
    expect(events.map(event => event.type)).toEqual(["start", "answer_delta", "answer_delta", "done"]);
    expect(animate).not.toHaveBeenCalled();
  });

  it("stops buffered events immediately after the receiving callback aborts", async () => {
    const response = bufferedAnswer();
    vi.stubGlobal("fetch", vi.fn(async () => response));
    const controller = new AbortController();
    const events: ChatEvent[] = [];
    await expect(streamChat({ message: "q" }, {
      signal: controller.signal,
      onEvent(event) {
        events.push(event);
        if (event.type === "answer_delta") controller.abort();
      },
    })).rejects.toMatchObject({ name: "AbortError" });
    expect(events.map(event => event.type)).toEqual(["start", "answer_delta"]);
    expect(response.body?.locked).toBe(false);
  });

  it("decodes real SSE split through every UTF-8 byte without losing Chinese or emoji", async () => {
    const payloads: ChatEvent[] = [
      { type: "start", request_id: "utf8", session_id: "s", timestamp: "now" },
      { type: "answer_delta", content: "销售数据🙂" },
      { type: "done", request_id: "utf8", latency_ms: 1 },
    ];
    const bytes = new TextEncoder().encode(payloads.map(event =>
      `event: ${event.type}\r\ndata: ${JSON.stringify(event)}\r\n\r\n`,
    ).join(""));
    vi.stubGlobal("fetch", vi.fn(async () => new Response(new ReadableStream({ start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    } }), { headers: { "Content-Type": "text/event-stream" } })));
    const events: ChatEvent[] = [];
    await streamChat({ message: "q" }, { onEvent: event => events.push(event) });
    expect(events).toEqual(payloads);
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

function officeEvent(status: "queued" | "succeeded"): OfficeSkillRunEventV1 {
  return { type: "office_skill_run", contract_version: "office-skill-run.v1", request_id: "office-request", session_id: "office-session", run_id: "office-run", status,
    skill_pin: { skill_id: "office.verified-report", revision: 1, skill_version: "1.0.0", content_hash: "a".repeat(64) }, error_code: null,
    artifacts: status === "queued" ? [] : [{ artifact_id: "artifact-1", filename: "合成分析.docx", media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", size_bytes: 1024, sha256: "b".repeat(64), verified_content_hash: "c".repeat(64) }] };
}

function officeStream(events: OfficeSkillRunEventV1[]): Response {
  return new Response([
    { type: "start", request_id: "office-request", session_id: "office-session", timestamp: "2026-10-22T12:00:00Z" },
    ...events,
    { type: "done", request_id: "office-request", latency_ms: 1 },
  ].map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""), { headers: { "Content-Type": "text/event-stream" } });
}
