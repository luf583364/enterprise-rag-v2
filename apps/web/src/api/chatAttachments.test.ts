import { afterEach, describe, expect, it, vi } from "vitest";

import {
  cancelChatAttachmentJob,
  createChatAttachmentJob,
  deleteChatAttachment,
  fetchChatAttachment,
  getChatAttachmentCapability,
  getChatAttachmentJob,
  listChatAttachments,
  uploadChatAttachmentOriginal,
  processChatAttachmentOriginal,
  uploadChatAttachment,
} from "./chatAttachments";

describe("session attachment management api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(["sync", "job", "original"])("settles a pre-cancelled %s upload without depending on XHR abort events", async (mode) => {
    const send = vi.fn();
    const abort = vi.fn();
    class UnsentXhr {
      upload = { addEventListener: vi.fn() };
      open = vi.fn();
      setRequestHeader = vi.fn();
      addEventListener = vi.fn();
      abort = abort; // An unsent XHR need not dispatch an abort event.
      send = send;
    }
    vi.stubGlobal("XMLHttpRequest", UnsentXhr);
    const controller = new AbortController();
    controller.abort();
    const file = Object.assign(new Blob(["file"]), { name: "a.txt" }) as File;
    const options = { signal: controller.signal };
    const request = mode === "sync" ? uploadChatAttachment("A", file, options)
      : mode === "job" ? createChatAttachmentJob("A", file, "request-a", options)
        : uploadChatAttachmentOriginal("A", file, options);
    let outcome: unknown = "pending";
    void request.then(() => { outcome = "fulfilled"; }, (error: unknown) => { outcome = error; });
    await Promise.resolve();
    expect(outcome).toMatchObject({ name: "AbortError" });
    expect(send).not.toHaveBeenCalled();
    expect(abort).not.toHaveBeenCalled();
  });

  it("keeps list requests scoped to the active session and authenticated browser", async () => {
    const payload = [
      {
        attachment_ref: "att_123",
        file_name: "制度说明.docx",
        content_type:
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes: 2048,
        source_type: "document",
        status: "ready",
        content_truncated: false,
        created_at: "2026-09-03T01:02:03+00:00",
      },
    ];
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(listChatAttachments("session a", "api-key")).resolves.toEqual(payload);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/chat/attachments?session_id=session%20a",
      {
        headers: { Accept: "application/json", "X-API-Key": "api-key" },
        credentials: "include",
      },
    );
  });

  it("uses the same session boundary for content and deletion", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("file", { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(fetchChatAttachment("session-a", "att_a")).resolves.toBeInstanceOf(Blob);
    await expect(deleteChatAttachment("session-a", "att_a")).resolves.toBeUndefined();

    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/chat/attachments/att_a/content?session_id=session-a",
    );
    expect(fetchMock.mock.calls[1]).toEqual([
      "/api/chat/attachments/att_a?session_id=session-a",
      {
        method: "DELETE",
        headers: { Accept: "application/json" },
        credentials: "include",
      },
    ]);
  });

  it("discovers and polls the async job path within the same session", async () => {
    const job = {
      schema_version: "chat-attachment-job.v1",
      job_id: "attjob_a",
      session_id: "session-a",
      status: "processing",
      stage: "parsing",
      progress: 60,
      attachment_ref: null,
      error_code: null,
      created_at: "2026-09-08T00:00:00+00:00",
      updated_at: "2026-09-08T00:00:01+00:00",
      expires_at: "2026-09-09T00:00:00+00:00",
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ mode: "async_job_v1" }))
      .mockResolvedValueOnce(Response.json(job))
      .mockResolvedValueOnce(Response.json({ ...job, status: "failed", stage: "failed" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(getChatAttachmentCapability("session-a")).resolves.toEqual({
      mode: "async_job_v1",
    });
    await expect(getChatAttachmentJob("session-a", "attjob_a")).resolves.toEqual(job);
    await expect(cancelChatAttachmentJob("session-a", "attjob_a")).resolves.toMatchObject({
      status: "failed",
    });

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/chat/attachments/capability?session_id=session-a",
      "/api/chat/attachments/jobs/attjob_a?session_id=session-a",
      "/api/chat/attachments/jobs/attjob_a?session_id=session-a",
    ]);
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({ method: "DELETE" });
  });

  it("caps byte upload at 99 and accepts a queued job without an attachment ref", async () => {
    const listeners = new Map<string, () => void>();
    let progressListener: ((event: ProgressEvent) => void) | undefined;
    class FakeXhr {
      status = 202;
      responseText = JSON.stringify({
        schema_version: "chat-attachment-job.v1",
        job_id: "attjob-a",
        session_id: "session-a",
        status: "queued",
        stage: "queued",
        progress: 0,
        attachment_ref: null,
        error_code: null,
        created_at: "2026-09-08T00:00:00Z",
        updated_at: "2026-09-08T00:00:00Z",
        expires_at: "2026-09-09T00:00:00Z",
      });
      withCredentials = false;
      upload = {
        addEventListener: (_name: string, listener: (event: ProgressEvent) => void) => {
          progressListener = listener;
        },
      };
      open() {}
      setRequestHeader() {}
      addEventListener(name: string, listener: () => void) {
        listeners.set(name, listener);
      }
      abort() {
        listeners.get("abort")?.();
      }
      send() {
        progressListener?.({ lengthComputable: true, loaded: 10, total: 10 } as ProgressEvent);
        listeners.get("load")?.();
      }
    }
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const file = Object.assign(new Blob(["hello"], { type: "text/plain" }), {
      name: "note.txt",
      lastModified: 0,
    }) as File;
    const progress: number[] = [];

    const job = await createChatAttachmentJob("session-a", file, "request-a", {
      onProgress: (value) => progress.push(value),
    });

    expect(job).toMatchObject({ status: "queued", attachment_ref: null });
    expect(progress).toEqual([99]);
  });

  it("stores only the original in multipart before a separately authorized processing request", async () => {
    const open = vi.fn();
    const send = vi.fn();
    const listeners = new Map<string, () => void>();
    const original = { schema_version: "chat-attachment-original.v1", attachment_ref: "raw/a", session_id: "A", status: "uploaded", source_version: { content_sha256: "server-file-hash" } };
    class FakeXhr {
      status = 201;
      responseText = JSON.stringify(original);
      withCredentials = false;
      upload = { addEventListener: vi.fn() };
      open = open;
      setRequestHeader = vi.fn();
      addEventListener(name: string, listener: () => void) { listeners.set(name, listener); }
      send(body: FormData) { send(body); listeners.get("load")?.(); }
    }
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const file = Object.assign(new Blob(["original"], { type: "text/plain" }), { name: "a.txt" }) as File;
    await expect(uploadChatAttachmentOriginal("A", file)).resolves.toEqual(original);
    expect(open).toHaveBeenCalledWith("POST", "/api/chat/attachments/originals");
    const body = send.mock.calls[0]?.[0] as FormData;
    expect(body.get("session_id")).toBe("A");
    expect(body.get("file")).toBeInstanceOf(Blob);
    expect(body.has("client_correlation_id")).toBe(false);

    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ schema_version: "chat-attachment-job.v1", session_id: "A", job_id: "job-a", status: "queued", attachment_ref: null }));
    vi.stubGlobal("fetch", fetchMock);
    const request = { schema_version: "chat-attachment-process.v1", session_id: "A", client_correlation_id: "process-a", expected_network_binding_revision: 7 } as const;
    await expect(processChatAttachmentOriginal("raw/a", request, { apiKey: "key" })).resolves.toMatchObject({ status: "queued", attachment_ref: null });
    expect(fetchMock).toHaveBeenCalledWith("/api/chat/attachments/originals/raw%2Fa/jobs", {
      method: "POST", credentials: "include", signal: undefined,
      headers: { Accept: "application/json", "Content-Type": "application/json", "X-API-Key": "key" }, body: JSON.stringify(request),
    });
  });

  it.each([409, 403])("does not automatically resend a rejected processing request (%s)", async (status) => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ detail: { message: "处理请求被拒绝" } }, { status }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(processChatAttachmentOriginal("raw-a", { schema_version: "chat-attachment-process.v1", session_id: "A", client_correlation_id: "request", expected_network_binding_revision: 1 })).rejects.toMatchObject({ status, message: "处理请求被拒绝" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("presents code-only source permission errors without exposing backend details", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ detail: { code: "egress_source_denied" } }, { status: 403 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(processChatAttachmentOriginal("raw-a", { schema_version: "chat-attachment-process.v1", session_id: "A", client_correlation_id: "request", expected_network_binding_revision: 1 })).rejects.toMatchObject({ status: 403, message: "等待管理员授权" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
