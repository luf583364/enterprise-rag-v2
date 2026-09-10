import { afterEach, describe, expect, it, vi } from "vitest";
import {
  deleteAttachmentAsset,
  fetchAttachmentAsset,
  getAttachmentCatalogCapability,
  listAttachmentAssets,
} from "./attachmentAssets";

afterEach(() => {
  vi.unstubAllGlobals();
});
const signal = new AbortController().signal;
describe("attachment catalog API", () => {
  it("validates capabilities and scopes escaped query parameters", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ schema_version: "chat-attachment-catalog.v1", enabled: true }),
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            schema_version: "chat-attachment-catalog.v1",
            items: [],
            next_cursor: null,
          }),
        ),
      );
    vi.stubGlobal("fetch", fetch);
    expect(await getAttachmentCatalogCapability(signal)).toBe(true);
    await listAttachmentAssets({ q: "a&b", session_id: "s", cursor: "" }, signal);
    expect(fetch.mock.calls[1][0]).toBe("/api/chat/attachment-assets?q=a%26b&session_id=s");
    expect(fetch.mock.calls[1][1]).toMatchObject({ credentials: "include", signal });
  });
  it("distinguishes deleted from cleanup pending", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(null, { status: 204 }))
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({
              schema_version: "chat-attachment-catalog.v1",
              status: "delete_pending",
            }),
            { status: 202 },
          ),
        ),
    );
    expect(await deleteAttachmentAsset("ref", signal)).toBe(true);
    expect(await deleteAttachmentAsset("ref", signal)).toBe(false);
  });
  it("rejects foreign files and invalid contracts", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(null, { status: 404 }))
        .mockResolvedValueOnce(new Response(JSON.stringify({ enabled: true }))),
    );
    await expect(fetchAttachmentAsset("foreign", signal)).rejects.toMatchObject({ status: 404 });
    await expect(getAttachmentCatalogCapability(signal)).rejects.toThrow("无效响应");
  });
});
