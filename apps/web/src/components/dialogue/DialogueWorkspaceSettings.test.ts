import { describe, expect, it } from "vitest";

import source from "./DialogueWorkspaceSettings.vue?raw";

describe("DialogueWorkspaceSettings", () => {
  it("keeps route, governed resource scope, and streaming controls in the side rail", () => {
    expect(source).toContain('aria-label="查询方式"');
    expect(source).toContain("自动判断");
    expect(source).toContain("routingPreference !== 'analytics'");
    expect(source).toContain('aria-label="资源范围模式"');
    expect(source).toContain("自动选择（推荐）");
    expect(source).toContain("指定业务范围");
    expect(source).toContain("全部授权资源");
    expect(source).not.toContain("knowledgeBaseId");
    expect(source).toContain("StreamingOutputToggle");
  });
});
