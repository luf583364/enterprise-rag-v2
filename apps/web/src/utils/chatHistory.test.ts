import { describe, expect, it } from "vitest";
import { chatMessageStatus } from "./chatHistory";

describe("chat history Supervisor terminal status", () => {
  it.each(["refused", "failed"] as const)("keeps %s history out of the success state", (status) => {
    expect(chatMessageStatus("complete", undefined, status)).toBe("error");
  });

  it("keeps a limited result renderable", () => {
    expect(chatMessageStatus("complete", undefined, "limited")).toBe("complete");
  });
});
