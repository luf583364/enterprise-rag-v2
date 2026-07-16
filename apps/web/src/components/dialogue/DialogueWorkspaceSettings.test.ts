import { describe, expect, it } from "vitest";

import source from "./DialogueWorkspaceSettings.vue?raw";

describe("DialogueWorkspaceSettings", () => {
  it("keeps route, optional knowledge scope, and streaming controls in the side rail", () => {
    expect(source).toContain('aria-label="查询方式"');
    expect(source).toContain("自动判断");
    expect(source).toContain("routingPreference === 'knowledge'");
    expect(source).toContain('aria-label="知识范围"');
    expect(source).toContain("不绑定知识库");
    expect(source).toContain("StreamingOutputToggle");
  });
});
