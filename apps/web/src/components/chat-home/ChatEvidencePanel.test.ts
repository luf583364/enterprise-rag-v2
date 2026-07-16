import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("ChatEvidencePanel compact drawer", () => {
  it("keeps the real processing timeline while hiding duplicate knowledge cards", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./ChatEvidencePanel.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('<section v-if="!compact" class="evidence-card context-card">');
    expect(source).toContain('<section v-if="!compact" class="evidence-card">');
    expect(source).toContain('<section class="evidence-card">\n      <header class="panel-head">\n        <h2>本次检索过程</h2>');
    expect(source).toContain("处理时间");
    expect(source).toContain("isDatabaseRoute.value ? \"数据查询\" : \"检索召回\"");
    expect(source).toContain('step.active ? "处理中" : "等待"');
    expect(source).toContain("props.isStreaming && hasAnswerOutput.value");
  });
});
