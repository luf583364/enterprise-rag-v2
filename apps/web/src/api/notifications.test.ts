import { afterEach, describe, expect, it, vi } from "vitest";
import { notificationApi } from "./notifications";
afterEach(() => { vi.unstubAllGlobals(); });
describe("notification API compatibility", () => {
  it("recognizes a missing capability endpoint on older backends without treating outages as disabled", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response("", { status: 404 }))
      .mockResolvedValueOnce(new Response("", { status: 503 }));
    vi.stubGlobal("fetch", fetcher);
    expect(await notificationApi.capability()).toEqual({ enabled: false });
    await expect(notificationApi.capability()).rejects.toThrow("通知服务暂时不可用");
  });
  it("does not treat a withdrawn announcement as a disabled module", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 404 })));
    await expect(notificationApi.announcement("withdrawn")).rejects.toThrow("通知已撤回");
  });
});
