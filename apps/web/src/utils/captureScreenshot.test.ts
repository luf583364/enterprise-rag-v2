import { afterEach, describe, expect, it, vi } from "vitest";
import { captureScreenshot } from "./captureScreenshot";

afterEach(() => { vi.unstubAllGlobals(); });
function fixture() {
  const stop = vi.fn();
  const video = { play: vi.fn().mockResolvedValue(undefined), videoWidth: 800, videoHeight: 600, srcObject: null };
  const canvas = { width: 0, height: 0, getContext: vi.fn(() => ({ drawImage: vi.fn() })),
    toBlob: vi.fn((done: (blob: Blob | null) => void) => done(new Blob(["png"], { type: "image/png" }))) };
  const getDisplayMedia = vi.fn().mockResolvedValue({ getTracks: () => [{ stop }, { stop }] });
  vi.stubGlobal("navigator", { mediaDevices: { getDisplayMedia } });
  vi.stubGlobal("document", { createElement: (tag: string) => tag === "video" ? video : canvas });
  return { stop, video, canvas, getDisplayMedia };
}
describe("single-frame screenshots", () => {
  it("uses the one-shot desktop bridge without requesting browser media permissions", async () => {
    const capture = vi.fn().mockResolvedValue(new Uint8Array([1, 2, 3]));
    vi.stubGlobal("window", { dheScreenCapture: { capture } });
    const file = await captureScreenshot(new AbortController().signal);
    expect(file.type).toBe("image/png");
    expect(file.size).toBe(3);
    expect(capture).toHaveBeenCalledOnce();
  });
  it("treats a dismissed desktop picker as cancellation", async () => {
    vi.stubGlobal("window", { dheScreenCapture: { capture: async () => null } });
    await expect(captureScreenshot(new AbortController().signal)).rejects.toMatchObject({ name: "AbortError" });
  });
  it("returns a PNG and immediately stops every selected track", async () => {
    const f = fixture();
    const file = await captureScreenshot(new AbortController().signal);
    expect(file.type).toBe("image/png");
    expect(file.name).toMatch(/^截图-\d+\.png$/);
    expect(f.getDisplayMedia).toHaveBeenCalledWith({ video: true, audio: false });
    expect(f.stop).toHaveBeenCalledTimes(2);
    expect(f.video.srcObject).toBeNull();
  });
  it("stops tracks when the user changes conversation while choosing a source", async () => {
    const f = fixture(), controller = new AbortController();
    controller.abort();
    await expect(captureScreenshot(controller.signal)).rejects.toMatchObject({ name: "AbortError" });
    expect(f.stop).toHaveBeenCalledTimes(2);
    expect(f.video.play).not.toHaveBeenCalled();
  });
  it("stops tracks if PNG encoding fails", async () => {
    const f = fixture();
    f.canvas.toBlob.mockImplementation(done => done(null));
    await expect(captureScreenshot(new AbortController().signal)).rejects.toThrow("截图保存失败");
    expect(f.stop).toHaveBeenCalledTimes(2);
  });
  it("reports unsupported environments without starting capture", async () => {
    vi.stubGlobal("navigator", {});
    await expect(captureScreenshot(new AbortController().signal)).rejects.toThrow("系统截图后");
  });
});
