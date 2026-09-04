import { describe, expect, it } from "vitest";

import source from "./DialogueWorkspaceSettings.vue?raw";

describe("DialogueWorkspaceSettings", () => {
  it("keeps routing controls while making authorized knowledge automatic", () => {
    expect(source).toContain('aria-label="处理偏好"');
    expect(source).toContain("后端统一理解");
    expect(source).toContain("订单、运单等业务查询会优先走业务数据");
    expect(source).not.toContain("routingPreference !== 'analytics'");
    expect(source).toContain("按需检索已授权企业知识");
    expect(source).toContain("若要直接检索知识库，请将处理偏好设为“偏好企业知识”。");
    expect(source).not.toContain('aria-label="资源范围模式"');
    expect(source).not.toContain("KnowledgeBaseSummary");
    expect(source).not.toContain("ResourceScopeMode");
    expect(source).not.toContain("selectedResourceIds");
    expect(source).not.toContain("update:resourceScopeMode");
    expect(source).not.toContain("update:selectedResourceIds");
    expect(source).not.toContain("StreamingOutputToggle");
    expect(source).not.toContain("逐字显示");
    expect(source).toContain("SlidersHorizontal");
    expect(source).not.toContain('name="settings"');
    expect(source).toContain("background: #fffefa");
    expect(source).not.toContain("background: rgba(255, 255, 252, 0.8)");
  });
});
