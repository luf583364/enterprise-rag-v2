import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./EvaluationCenterPage.vue", import.meta.url)), "utf-8");

describe("EvaluationCenterPage", () => {
  it("在一个入口中合并两个真实评测能力", () => {
    expect(source).toContain("RetrievalAnalysisPage");
    expect(source).toContain("ModelExperimentsPage");
    expect(source).toContain("检索质量");
    expect(source).toContain("模型实验");
  });

  it("使用客户端路由切换而不是刷新整个页面", () => {
    expect(source).toContain("router.replace");
    expect(source).not.toContain("window.location");
  });
});
