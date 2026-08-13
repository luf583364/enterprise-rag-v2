import { describe, expect, it } from "vitest";

import source from "./DialogueWorkspaceSettings.vue?raw";

describe("DialogueWorkspaceSettings", () => {
  it("keeps backend-owned routing preference, governed resource scope, and streaming controls", () => {
    expect(source).toContain('aria-label="处理偏好"');
    expect(source).toContain("后端统一理解");
    expect(source).toContain("页面不会在提交前拦截问题");
    expect(source).not.toContain("routingPreference !== 'analytics'");
    expect(source).toContain("仅当后端将本题路由为企业知识时生效");
    expect(source).toContain('aria-label="资源范围模式"');
    expect(source).toContain("自动选择（推荐）");
    expect(source).toContain("指定业务范围");
    expect(source).toContain("全部授权资源");
    expect(source).not.toContain("knowledgeBaseId");
    expect(source).toContain("StreamingOutputToggle");
  });
});
