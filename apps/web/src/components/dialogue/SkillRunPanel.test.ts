import { describe, expect, it, vi } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import SkillRunPanel from "./SkillRunPanel.vue";
import type { ManagedSkillRun } from "@/types/managedSkills";
import { fullCopyVerificationNotice, verifiedFilesNotice, skillRunHasFullCopy, skillRunStatusLabel } from "@/types/managedSkills";

vi.mock("@/api/managedSkills", () => ({ managedSkillsApi: { run: () => new Promise(() => {}) }, skillReason: (code: string) => code }));

describe("workbook completion summary", () => {
  it("does not infer all meeting candidates passed from succeeded, including restored history", async () => {
    const persisted = { run_id: "meeting", session_id: "session", status: "succeeded", attempt: 1,
      skill_pin: { skill_version: "test" }, artifacts: [], error_code: null } as unknown as ManagedSkillRun;
    for (const run of [persisted, JSON.parse(JSON.stringify(persisted))]) {
      const html = await renderToString(createSSRApp(SkillRunPanel, { runId: run.run_id, sessionId: run.session_id, initialRun: run }));
      expect(html).toContain(verifiedFilesNotice);
      expect(html).not.toContain("内容验证已通过");
      expect(html).not.toContain("已交付 4");
    }
  });
  it("keeps cancellation acceptance separate from a confirmed terminal state", async () => {
    const run = { run_id: "stopping", session_id: "session", status: "cancelling", attempt: 1,
      skill_pin: { skill_version: "test" }, artifacts: [], error_code: "skill_cleanup_required" } as unknown as ManagedSkillRun;
    const html = await renderToString(createSSRApp(SkillRunPanel, { runId: run.run_id, sessionId: run.session_id, initialRun: run }));
    expect(html).toContain("终态待确认");
    expect(html).not.toContain("完成后将更新为已取消");
    expect(html).not.toContain("可下载以下文件");
  });
  it.each([0, 3])("shows unresolved issues independently from row counts (%s)", async unresolved => {
    const run = { run_id: "synthetic", session_id: "session", status: "succeeded", attempt: 1, skill_pin: { skill_version: "test" }, artifacts: [],
      workbook_summary: { input_rows: 12, output_rows: 8, matched_count: 6, changed_count: 4, unresolved_count: unresolved },
    } as unknown as ManagedSkillRun;
    const html = await renderToString(createSSRApp(SkillRunPanel, { runId: run.run_id, sessionId: run.session_id, initialRun: run }));
    expect(html.includes("部分完成")).toBe(unresolved > 0);
    expect(html).toContain(`未解决问题 ${unresolved} 条（不代表行数）`);
    expect(html).toContain("选区输入合计 12 行 · 选区结果 8 行");
    expect(html).toContain("匹配关系 6 条 · 修改 4 个单元格");
    expect(html).toContain("不能直接与选区结果行数比较");
    expect(html.includes("具体原因、影响及处理建议")).toBe(unresolved > 0);
  });

  it("separates full-copy scope from selected row counts and exception artifact", async () => {
    const run = { run_id: "copy", session_id: "session", status: "succeeded", attempt: 1, skill_pin: { skill_version: "test" },
      artifacts: [{ artifact_id: "copy", filename: "result-copy-unrecalculated.xlsx" },
        { artifact_id: "selected", filename: "result-selection.xlsx" }],
      workbook_summary: { input_rows: 5, output_rows: 3, matched_count: 2, changed_count: 2, unresolved_count: 1 },
    } as unknown as ManagedSkillRun;
    const html = await renderToString(createSSRApp(SkillRunPanel, { runId: run.run_id, sessionId: run.session_id, initialRun: run }));
    expect(html).toContain("选区结果 3 行");
    expect(html).toContain("完整副本保留原工作簿范围和公式");
    expect(html).toContain("完整副本不添加工作表");
    expect(html).toContain("以上选区行数不代表完整副本总行数");
    expect(html).toContain("获准写入及保留检查已通过；公式未重算、计算结果未验证");
    expect(html).not.toContain("内容验证已通过，可下载以下文件");
  });

  it("retains copy limitations when a completed run is restored from history JSON", async () => {
    const persisted = { run_id: "copy-history", session_id: "session", status: "succeeded", attempt: 1,
      skill_pin: { skill_version: "test" }, artifacts: [{ artifact_id: "full", filename: "result-copy-unrecalculated.xlsx" }],
      workbook_summary: { input_rows: 3, output_rows: 2, matched_count: 1, changed_count: 1, unresolved_count: 1 },
    } as unknown as ManagedSkillRun;
    const restored = JSON.parse(JSON.stringify(persisted)) as ManagedSkillRun;
    expect(skillRunStatusLabel(restored)).toBe("部分完成");
    expect(skillRunHasFullCopy(restored)).toBe(true);
    const html = await renderToString(createSSRApp(SkillRunPanel, { runId: restored.run_id, sessionId: restored.session_id, initialRun: restored }));
    expect(html).toContain(fullCopyVerificationNotice);
    expect(html).not.toContain("下载首页预览（PNG）");
  });
});
