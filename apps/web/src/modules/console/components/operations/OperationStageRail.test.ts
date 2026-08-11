import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./OperationStageRail.vue", import.meta.url)),
  "utf8",
);

describe("OperationStageRail", () => {
  it("renders the contract-owned five layers in a fixed semantic order", () => {
    expect(source).toContain("OPERATION_STAGE_LAYERS");
    expect(source).toContain('v-for="layer in OPERATION_STAGE_LAYERS"');
    expect(source).toContain('aria-label="请求五层运行状态"');
    for (const label of ["查询路由", "执行", "证据", "分析", "交付"]) {
      expect(source).toContain(label);
    }
  });

  it("shows authority and status as text instead of relying on colour", () => {
    for (const authority of ["Primary", "Shadow", "Legacy", "未记录"]) {
      expect(source).toContain(authority);
    }
    expect(source).toContain("authorityLabel(stageByLayer[layer]!.authority)");
    expect(source).toContain("statusLabel(stageByLayer[layer]!.status)");
    expect(source).toContain("reasonSummary(stageByLayer[layer]?.reasonCodes ?? [])");
  });
});
