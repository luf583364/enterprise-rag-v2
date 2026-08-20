import { describe, expect, it } from "vitest";

import source from "./DialogueWorkspaceSettings.vue?raw";

describe("DialogueWorkspaceSettings", () => {
  it("keeps routing and streaming controls while making authorized knowledge automatic", () => {
    expect(source).toContain('aria-label="处理偏好"');
    expect(source).toContain("后端统一理解");
    expect(source).toContain("页面不会在提交前拦截问题");
    expect(source).not.toContain("routingPreference !== 'analytics'");
    expect(source).toContain("自动检索已授权企业知识");
    expect(source).toContain("系统将依据当前账号权限自动确定可查询范围");
    expect(source).not.toContain('aria-label="资源范围模式"');
    expect(source).not.toContain("KnowledgeBaseSummary");
    expect(source).not.toContain("ResourceScopeMode");
    expect(source).not.toContain("selectedResourceIds");
    expect(source).not.toContain("update:resourceScopeMode");
    expect(source).not.toContain("update:selectedResourceIds");
    expect(source).toContain("StreamingOutputToggle");
  });
});
