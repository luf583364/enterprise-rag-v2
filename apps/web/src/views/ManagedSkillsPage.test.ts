import { describe, expect, it, vi } from "vitest";
import { effectScope, nextTick, reactive, type Ref } from "vue";
import ManagedSkillsPage from "./ManagedSkillsPage.vue";
import type { ManagedSkill, OfficeSkillKind } from "@/types/managedSkills";

vi.mock("vue", async original => ({ ...(await original<typeof import("vue")>()),
  onMounted: vi.fn(), onBeforeUnmount: vi.fn(), useSSRContext: () => ({ modules: new Set() }) }));
const { stores } = vi.hoisted(() => ({ stores: { auth: null as unknown } }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => stores.auth }));
vi.mock("@/stores/sessions", () => ({ useSessionsStore: () => ({ sessionsByType: () => [] }) }));

interface Binding {
  selected: Ref<ManagedSkill | null>;
  versionRevision: Ref<number | null>;
  trial: { message: string; outputFormat: string };
  trialPrompt: Ref<{ message: string; placeholder: string } | undefined>;
}
const skill = (kind: OfficeSkillKind, revision = 1, id: string = kind) => ({
  skill: { skill_id: id }, grants: [], versions: [{ version: { adapter_kind: kind,
    skill_pin: { skill_id: id, revision, content_hash: "same-resource-hash", skill_version: "1.0" } }, state: {} }],
}) as unknown as ManagedSkill;

async function exercise(test: (binding: Binding, auth: { identityRevision: number }, select: (kind: OfficeSkillKind, revision?: number, id?: string) => Promise<void>) => Promise<void>) {
  const auth = reactive({ identityRevision: 1, hasCapability: () => false, user: { user_id: "owner" } });
  stores.auth = auth;
  const scope = effectScope();
  try {
    const binding = scope.run(() => (ManagedSkillsPage as unknown as { setup(props: object, context: object): Binding })
      .setup({}, { expose: () => {} }))!;
    const select = async (kind: OfficeSkillKind, revision = 1, id: string = kind) => {
      binding.selected.value = null; await nextTick();
      binding.selected.value = skill(kind, revision, id); binding.versionRevision.value = revision; await nextTick();
    };
    await test(binding, auth, select);
  } finally { scope.stop(); }
}

describe("managed skill trial instructions", () => {
  it("replaces table defaults with report defaults and the correct placeholder when switching", () => exercise(async (binding, _auth, select) => {
    await select("table_processing");
    expect(binding.trial.message).toContain("处理上传的表格");
    expect(binding.trialPrompt.value?.placeholder).toContain("订单号");
    await select("source_report");
    expect(binding.trial.message).toContain("报告摘录");
    expect(binding.trial.message).not.toContain("表格");
    expect(binding.trialPrompt.value?.placeholder).toContain("需求文档");
    expect(binding.trial.outputFormat).toBe("docx");
  }));
  it("restores each exact skill/version draft including deliberate empty text", () => exercise(async (binding, _auth, select) => {
    await select("source_report"); binding.trial.message = "仅整理需求文档的范围与限制";
    await select("table_processing"); binding.trial.message = "按订单号补物流，只填空白";
    await select("source_report"); expect(binding.trial.message).toBe("仅整理需求文档的范围与限制");
    await select("source_report", 2); expect(binding.trial.message).toContain("报告摘录");
    binding.trial.message = "";
    await select("table_processing"); expect(binding.trial.message).toBe("按订单号补物流，只填空白");
    await select("source_report", 2); expect(binding.trial.message).toBe("");
    await select("source_report", 1, "another-report"); expect(binding.trial.message).toContain("报告摘录");
  }));
  it("does not reset edited text when the same version is refreshed", () => exercise(async (binding, _auth, select) => {
    await select("source_report"); binding.trial.message = "保留我输入的要求";
    binding.selected.value = skill("source_report"); await nextTick();
    expect(binding.trial.message).toBe("保留我输入的要求");
  }));
  it("clears old identity drafts and does not invent sample business facts", () => exercise(async (binding, auth, select) => {
    await select("meeting_minutes");
    expect(binding.trial.message).not.toContain("200");
    binding.trial.message = "上一个账号的私有要求";
    auth.identityRevision++; await nextTick();
    await select("meeting_minutes");
    expect(binding.trial.message).not.toContain("私有要求");
    expect(binding.trial.message).toContain("建议与正式决定");
    await select("policy_comparison"); expect(binding.trial.message).toContain("两份制度");
    await select("verified_report"); expect(binding.trial.message).toContain("已验证分析");
  }));
});
