import { describe, expect, it } from "vitest";

import source from "./DataDictionaryPage.vue?raw";

describe("DataDictionaryPage capability boundary", () => {
  it("states that the capability is planned and not connected to runtime", () => {
    expect(source).toContain("规划中");
    expect(source).toContain("尚未接入运行时");
    expect(source).toContain('role="status"');
    expect(source).toContain('aria-live="polite"');
  });

  it("does not present static examples as live enterprise dictionary data", () => {
    expect(source).not.toContain("const groups");
    expect(source).not.toContain("const entries");
    expect(source).not.toContain("const enumValues");
    expect(source).not.toContain("CUST_TYPE");
    expect(source).not.toContain('value="8,742"');
  });

  it("removes controls that have no runtime behavior", () => {
    expect(source).not.toContain("<button");
    expect(source).not.toContain("<input");
    expect(source).not.toContain("<AppSelect");
  });
});
