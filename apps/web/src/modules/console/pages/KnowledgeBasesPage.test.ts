import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("KnowledgeBasesPage live runtime", () => {
  it("uses the runtime snapshot and contains none of the old demonstration facts", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./KnowledgeBasesPage.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("getKnowledgeBaseRuntime");
    expect(source).toContain("doc.activeChunkCount");
    expect(source).toContain("doc.storedChunkCount");
    expect(source).toContain("selected.activeCollection");
    expect(source).toContain("selected.ownerDisplayName");
    expect(source).toContain("formatDateTime24");
    expect(source).toContain("pagedKnowledgeBases");
    expect(source).toContain("pagedDocuments");
    expect(source).toContain('class="pager"');
    expect(source).toContain('v-model="knowledgeBasePageSize"');
    expect(source).toContain('v-model="documentPageSize"');
    expect(source).toContain("{ value: 10, label: '10 条/页' }");
    expect(source).toContain("align-items: stretch");
    expect(source).toContain("margin-top:auto");
    expect(source).toContain("未配置：当前知识库注册表没有用途字段");
    expect(source).toContain("历史数据（未记录创建人）");
    expect(source).not.toContain("展示用静态数据");
    expect(source).not.toContain("张三");
    expect(source).not.toContain("12,458");
    expect(source).not.toContain("78.6%");
    expect(source).not.toContain("产品用户手册（v2.3）.pdf");
  });
});
