import { describe, expect, it } from "vitest";

import source from "./DialogueComposer.vue?raw";

describe("DialogueComposer responsibilities", () => {
  it("keeps workspace selectors out of the input area and exposes busy feedback", () => {
    expect(source).not.toContain("<select");
    expect(source).not.toContain("StreamingOutputToggle");
    expect(source).toContain(':class="{ busy }"');
    expect(source).toContain('busy ? "处理中" : "发送"');
  });
});
