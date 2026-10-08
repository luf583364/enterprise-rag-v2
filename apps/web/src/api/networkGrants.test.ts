import { afterEach, describe, expect, it, vi } from "vitest";
import { networkGrantsApi } from "./networkGrants";

describe("file egress grants API", () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it("uses the exact source version, recipient revision and purpose without optimistic permission", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ items: [], next_cursor: null }))
      .mockResolvedValueOnce(Response.json({ grant_id: "g1", revision: 1 }))
      .mockResolvedValueOnce(Response.json({ grant_id: "g1", revision: 2, status: "REVOKED" }));
    vi.stubGlobal("fetch", fetchMock);
    await networkGrantsApi.list("attachment", "original:raw/a");
    const input = { source_kind: "attachment", source_id: "original:raw/a", source_version: "file-1", content_hash: "hash", destination_id: "cloud", destination_revision: 3, purpose: "ocr", reason: "处理当前文件" } as const;
    await networkGrantsApi.create(input);
    await networkGrantsApi.setStatus("g1", { expected_revision: 1, status: "REVOKED" });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/admin/network-policy/egress-grants?source_kind=attachment&source_id=original%3Araw%2Fa&limit=100");
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({ credentials: "include", method: "POST", body: JSON.stringify(input) });
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({ credentials: "include", method: "PATCH", body: JSON.stringify({ expected_revision: 1, status: "REVOKED" }) });
  });

  it("does not retry a stale revocation or permission refusal", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ detail: { code: "revision_conflict" } }, { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(networkGrantsApi.setStatus("g/a", { expected_revision: 1, status: "REVOKED" })).rejects.toMatchObject({ status: 409, code: "revision_conflict" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/admin/network-policy/egress-grants/g%2Fa");
  });

  it("discovers metadata and resolves only the selected file version through separate reads", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ items: [], next_cursor: null }))
      .mockResolvedValueOnce(Response.json({ source: { source_id: "original:raw/a" } }))
      .mockResolvedValueOnce(Response.json({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);
    await networkGrantsApi.sources({ source_kind: "attachment", status: "uploaded", limit: "20" });
    await networkGrantsApi.source("attachment", "original:raw/a");
    await networkGrantsApi.recipients();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/admin/network-policy/egress-grants/sources?source_kind=attachment&status=uploaded&limit=20",
      "/api/admin/network-policy/egress-grants/source?source_kind=attachment&source_id=original%3Araw%2Fa",
      "/api/admin/network-policy/egress-grants/recipients",
    ]);
    for (const [, options] of fetchMock.mock.calls) {
      expect(options.credentials).toBe("include");
      expect(options.body).toBeUndefined();
    }
  });
});
