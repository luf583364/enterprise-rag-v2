import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("SessionAttachmentDrawer", () => {
  const source = readFileSync(
    fileURLToPath(new URL("./SessionAttachmentDrawer.vue", import.meta.url)),
    "utf8",
  );

  it("covers loading, failure, empty, and populated states", () => {
    expect(source).toContain('v-if="loading"');
    expect(source).toContain('v-else-if="error"');
    expect(source).toContain('v-else-if="!items.length"');
    expect(source).toContain('v-for="item in items"');
    expect(source).toContain('role="alert"');
    expect(source).toContain("重新加载");
  });

  it("keeps file actions labelled and confirmation-gated", () => {
    expect(source).toContain("await ask(");
    expect(source).toContain('if (confirmed) emit("remove", item)');
    expect(source).toContain("aria-label");
    expect(source).toContain("查看");
    expect(source).toContain("下载");
    expect(source).toContain("删除");
    expect(source).toContain("@keydown.esc");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
  });

  it("describes the current-session boundary and lifecycle", () => {
    expect(source).toContain("会话附件");
    expect(source).toContain("随会话保留");
    expect(source).toContain("本会话还没有附件");
  });
});
