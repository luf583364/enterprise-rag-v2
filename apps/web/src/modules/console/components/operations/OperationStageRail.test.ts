import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import OperationStageRail from "./OperationStageRail.vue";
import type { OperationStageDto } from "@/modules/console/api/types";

const source = readFileSync(
  fileURLToPath(new URL("./OperationStageRail.vue", import.meta.url)),
  "utf8",
);

describe("OperationStageRail", () => {
  it.each([
    ["limited", ["RECORDED_OPERATION_WITHOUT_LAYER_OUTCOME", "COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS"], "兼容回答已记录"],
    ["limited", ["MODEL_NOT_CONFIGURED"], "模型未配置"],
    ["limited", ["RECORDED_OPERATION_WITHOUT_LAYER_OUTCOME"], "记录不完整"],
    ["not_recorded", ["SOURCE_NOT_RECORDED"], "未记录"],
    ["limited", ["COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS", "STEP_OUTCOME_PENDING"], "终态待确认"],
    ["limited", ["COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS", "STAGE_PROJECTION_REJECTED"], "记录不完整"],
    ["failed", ["COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS", "RECORDED_OPERATION_FAILED"], "失败"],
    ["succeeded", ["PLAIN_CHAT_GENERATED"], "成功"],
  ])("distinguishes recorded compatibility from missing outcomes: %s %j", async (status, reasonCodes, label) => {
    const stage = { layer: "analysis", status, authority: "legacy", sourceKinds: ["runtime_span"],
      artifactRefs: [], metrics: [], reasonCodes, durationMs: 0 } as OperationStageDto;
    const html = await renderToString(createSSRApp(OperationStageRail, { stages: [stage] }));
    const analysis = html.match(/<li\b[^>]*>[\s\S]*?<\/li>/g)?.find(item => item.includes("分析"));
    expect(analysis).toContain(label);
    if (label !== "记录不完整") expect(analysis).not.toContain("记录不完整");
    if (status !== "succeeded") expect(analysis).not.toContain("成功");
  });
  it("opens the failed stage and explains its specific reason", async () => {
    const stage = { layer: "analysis", status: "failed", authority: "legacy", sourceKinds: ["query_log"],
      artifactRefs: [], metrics: [], reasonCodes: ["MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED"], durationMs: null } as OperationStageDto;
    const html = await renderToString(createSSRApp(OperationStageRail, { stages: [stage] }));
    expect(html).toContain("附件来源绑定数量超过允许上限");
    expect(html).toMatch(/detail-heading[\s\S]*?<strong[^>]*>分析核验<\/strong>/);
    expect(html).not.toContain("0 ms");
  });
  it.each([
    ["OFFICE_TASK_ACCEPTED", "任务已受理"],
    ["OUTPUT_COMPLETED_WITHOUT_VERIFIED_DELIVERY", "未确认交付"],
    ["REQUEST_OUTCOME_PENDING", "终态待确认"],
  ])("renders %s without implying delivery success", async (reason, label) => {
    const stage = { layer: "delivery", status: "limited", authority: "legacy", sourceKinds: ["runtime_span"],
      artifactRefs: [], metrics: [], reasonCodes: [reason], durationMs: null } as OperationStageDto;
    const html = await renderToString(createSSRApp(OperationStageRail, { stages: [stage] }));
    expect(html).toContain(label);
    expect(html).not.toContain("记录不完整");
  });
  it("renders the contract-owned five layers in a fixed semantic order", () => {
    expect(source).toContain("OPERATION_STAGE_LAYERS");
    expect(source).toContain('v-for="layer in OPERATION_STAGE_LAYERS"');
    expect(source).toContain('aria-label="请求五层运行状态"');
    for (const label of ["请求理解", "任务执行", "证据整理", "分析核验", "结果交付"]) {
      expect(source).toContain(label);
    }
  });

  it("shows authority and status as text instead of relying on colour", () => {
    for (const authority of ["Primary", "Shadow", "Legacy", "未记录"]) {
      expect(source).toContain(authority);
    }
    expect(source).toContain("authorityLabel(selectedStage.authority)");
    expect(source).toContain("statusLabel(stageByLayer[layer]!.status)");
    expect(source).toContain("reasonSummary(selectedStage?.reasonCodes ?? [])");
  });
});
