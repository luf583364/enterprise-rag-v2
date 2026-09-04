import { describe, expect, it, vi } from "vitest";

import { copyPlainText } from "./copyPlainText";

describe("copyPlainText", () => {
  it("copies the original question or answer without transforming it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);

    expect(await copyPlainText("**结论**\n原始内容", { writeText })).toBe(true);
    expect(writeText).toHaveBeenCalledWith("**结论**\n原始内容");
  });

  it("uses a page-level copy fallback when Clipboard API access is unavailable", async () => {
    const appendChild = vi.fn();
    const setAttribute = vi.fn();
    const select = vi.fn();
    const remove = vi.fn();
    const textarea = {
      value: "",
      setAttribute,
      select,
      remove,
      style: {},
    } as unknown as HTMLTextAreaElement;
    const fallbackDocument = {
      body: { appendChild },
      createElement: vi.fn(() => textarea),
      execCommand: vi.fn(() => true),
    };

    expect(await copyPlainText("回答", undefined, fallbackDocument)).toBe(true);
    expect(textarea.value).toBe("回答");
    expect(appendChild).toHaveBeenCalledWith(textarea);
    expect(select).toHaveBeenCalledOnce();
    expect(fallbackDocument.execCommand).toHaveBeenCalledWith("copy");
    expect(remove).toHaveBeenCalledOnce();
  });

  it("falls back after Clipboard API permission is rejected", async () => {
    const textarea = {
      value: "",
      setAttribute: vi.fn(),
      select: vi.fn(),
      remove: vi.fn(),
      style: {},
    } as unknown as HTMLTextAreaElement;
    const fallbackDocument = {
      body: { appendChild: vi.fn() },
      createElement: vi.fn(() => textarea),
      execCommand: vi.fn(() => true),
    };

    expect(
      await copyPlainText(
        "回答",
        { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
        fallbackDocument,
      ),
    ).toBe(true);
  });

  it("fails only when every copy option is unavailable", async () => {
    expect(await copyPlainText("回答", undefined, undefined)).toBe(false);
    expect(await copyPlainText("   ", { writeText: vi.fn() })).toBe(false);
  });
});
