import { describe, expect, it } from "vitest";

import source from "./ModelConfigPage.vue?raw";

describe("ModelConfigPage capability boundary", () => {
  it("states that the capability is planned and not connected to runtime", () => {
    expect(source).toContain("规划中");
    expect(source).toContain("尚未接入运行时");
    expect(source).toContain("当前运行时不会读取或保存本页面中的任何设置");
    expect(source).toContain('role="status"');
  });

  it("does not present static model inventory or health checks as live state", () => {
    expect(source).not.toContain("const models");
    expect(source).not.toContain("const strategies");
    expect(source).not.toContain("gpt-4o");
    expect(source).not.toContain("sk-***************ay9K");
    expect(source).not.toContain("98.3%");
  });

  it("removes controls that cannot affect runtime", () => {
    expect(source).not.toContain("<button");
    expect(source).not.toContain("<input");
    expect(source).not.toContain("<AppSelect");
    expect(source).not.toContain('class="switch on"');
  });
});
