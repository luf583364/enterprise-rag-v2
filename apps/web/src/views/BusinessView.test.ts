import { describe, expect, it } from "vitest";

import source from "./BusinessView.vue?raw";

describe("BusinessView", () => {
  it("keeps the existing message renderer and composes the Batch 4 analytics states", () => {
    expect(source).toContain('import ChatContainer from "@/components/ChatContainer.vue"');
    expect(source).toContain('<ChatContainer :messages="messages" />');
    expect(source).toContain("<AnalyticsEmptyState");
    expect(source).toContain("<AnalysisMessageCard");
    expect(source).toContain("<AnalyticsErrorState");
  });

  it("submits recommended questions immediately and keeps export as a placeholder", () => {
    expect(source).toContain('@select="sendMessage"');
    expect(source).toContain('exportNotice.value = "导出功能即将支持"');
    expect(source).toContain("await analytics.analyze(content");
  });

  it("does not perform decimal calculations in the page", () => {
    expect(source).not.toContain("parseFloat");
    expect(source).not.toContain("reduce(");
  });
});
