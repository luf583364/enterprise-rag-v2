import { afterEach, describe, expect, it, vi } from "vitest";

import {
  deleteChatAttachment,
  fetchChatAttachment,
  listChatAttachments,
} from "./chatAttachments";

describe("session attachment management api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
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
});
