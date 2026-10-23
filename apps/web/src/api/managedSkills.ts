import { IdentityApiError, requestIdentityJson } from "@/api/identity";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import type {
  AvailableManagedSkill, ManagedSkill, ManagedSkillRun, ManagedSkillVersion,
  ManagedSkillVersionState, OfficeSkillKind, SkillGrantInput, SkillPinV1, SkillRunArtifact,
} from "@/types/managedSkills";

const admin = "/api/admin/managed-skills";
const employee = "/api/chat/managed-skills";
const post = <T>(path: string, body: unknown) => requestIdentityJson<T>(path, { method: "POST", body: JSON.stringify(body) });
const runPath = (runId: string, sessionId: string) => `${employee}/runs/${encodeURIComponent(runId)}?${new URLSearchParams({ sessionId })}`;

export const managedSkillsApi = {
  list: () => requestIdentityJson<{ contractVersion: "managed-skills.v1"; entries: ManagedSkill[] }>(admin),
  detail: (id: string) => requestIdentityJson<ManagedSkill>(`${admin}/${encodeURIComponent(id)}`),
  runs: (skillId: string) => requestIdentityJson<{ entries: ManagedSkillRun[] }>(`${admin}/runs?${new URLSearchParams({ skillId })}`),
  register: (kind: OfficeSkillKind) => post<ManagedSkillVersion>(`${admin}/register-official`, { kind }),
  importGithub: (body: { repository: string; ref: string; directory: string }) => post<ManagedSkillVersion>(`${admin}/import-github`, body),
  importZip: (file: File) => {
    const body = new FormData(); body.append("file", file);
    return requestIdentityJson<ManagedSkillVersion>(`${admin}/import-zip`, { method: "POST", body });
  },
  bindAdapter: (skillPin: SkillPinV1, kind: OfficeSkillKind) => post<ManagedSkillVersion>(`${admin}/bind-adapter`, { skillPin, kind }),
  check: (skillPin: SkillPinV1, expectedRevision: number) => post<ManagedSkillVersionState>(`${admin}/check`, { skillPin, expectedRevision }),
  publish: (skillPin: SkillPinV1, expectedRevision: number, expectedStateRevision: number) => post(`${admin}/publish`, { skillPin, expectedRevision, expectedStateRevision }),
  disable: (id: string, expectedRevision: number) => post(`${admin}/${encodeURIComponent(id)}/disable`, { expectedRevision }),
  grants: (id: string, expectedRevision: number, subjects: SkillGrantInput[]) => requestIdentityJson(`${admin}/${encodeURIComponent(id)}/grants`, {
    method: "PUT", body: JSON.stringify({ expectedRevision, subjects }),
  }),
  trial: (body: { skillPin: SkillPinV1; sessionId: string; message: string; attachmentRefs: string[]; outputFormats: string[]; idempotencyKey: string; requestedAnalysisOutputRef?: RequestedAnalysisOutputRefV2 }) => post<ManagedSkillRun>(`${admin}/trial`, body),
  run: (id: string, sessionId: string, signal?: AbortSignal) => requestIdentityJson<ManagedSkillRun>(runPath(id, sessionId), { signal, cache: "no-store" }),
  cancel: (id: string, sessionId: string) => post<ManagedSkillRun>(`${employee}/runs/${encodeURIComponent(id)}/cancel?${new URLSearchParams({ sessionId })}`, {}),
};

export async function availableManagedSkills(signal?: AbortSignal): Promise<AvailableManagedSkill[]> {
  try {
    const result = await requestIdentityJson<{ contractVersion: string; entries: AvailableManagedSkill[] }>(employee, { signal, cache: "no-store" });
    if (result?.contractVersion !== "available-managed-skills.v1" || !Array.isArray(result.entries) || result.entries.some(item =>
      !item || typeof item.skillPin?.skill_id !== "string" || !item.skillPin.skill_id ||
      !Number.isInteger(item.skillPin.revision) || item.skillPin.revision < 1 ||
      typeof item.skillPin.skill_version !== "string" || !item.skillPin.skill_version ||
      typeof item.skillPin.content_hash !== "string" || !/^[a-f0-9]{64}$/.test(item.skillPin.content_hash) ||
      typeof item.displayName !== "string" || !item.displayName || typeof item.safeDescription !== "string" ||
      !["meeting_minutes", "policy_comparison", "verified_report"].includes(item.adapterKind) ||
      typeof item.available !== "boolean" || !Array.isArray(item.reasonCodes) || item.reasonCodes.some(code => typeof code !== "string"))) {
      throw new Error("技能列表格式不正确，请重试");
    }
    return result.entries;
  } catch (error) {
    if (error instanceof IdentityApiError && error.status === 404 && error.code === "managed_skills_disabled") return [];
    throw error;
  }
}

export async function downloadSkillArtifact(run: ManagedSkillRun, artifact: SkillRunArtifact, output?: "pdf" | "png"): Promise<void> {
  const query = new URLSearchParams({ sessionId: run.session_id, ...(output ? { output } : {}) });
  const path = `${employee}/runs/${encodeURIComponent(run.run_id)}/artifacts/${encodeURIComponent(artifact.artifact_id)}?${query}`;
  const response = await fetch(path, { credentials: "include", cache: "no-store" });
  const failure = output === "png" ? "首页预览生成失败，请重试。" : output === "pdf" ? "PDF 导出失败，请重试。" : "文件下载失败，请重试。";
  if (!response.ok) throw new Error(response.status === 403 || response.status === 404 ? "文件不可用或访问权限已变更，请刷新任务。" : failure);
  if (output && !response.headers.get("Content-Type")?.toLowerCase().startsWith(output === "png" ? "image/png" : "application/pdf")) throw new Error(failure);
  const blob = await response.blob();
  if (!blob.size) throw new Error(failure);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = output ? `${artifact.filename.replace(/\.[^.]+$/, "")}${output === "png" ? "-首页" : ""}.${output}` : artifact.filename; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const reasons: Record<string, string> = {
  managed_skills_disabled: "企业技能尚未开放。",
  skill_execution_unavailable: "执行环境尚未准备完成。",
  skill_adapter_not_bound: "该技能尚未绑定受控执行能力。",
  skill_package_requires_code_adapter: "该技能包含需要单独适配的代码。",
  skill_plugin_bundle_not_executable: "这是插件包，不能作为普通技能运行。",
  skill_not_available: "技能已停用或当前账号无使用权限。",
  skill_trial_required: "发布前需要完成一次成功的试运行。",
  skill_trial_not_succeeded: "试运行尚未成功，暂不能发布。",
  skill_revision_conflict: "内容已更新，请刷新后重试。",
  skill_pin_mismatch: "技能版本已变更，请重新选择。",
  skill_package_limit_exceeded: "技能包超过文件数量或大小限制。",
  skill_official_resources_unavailable: "官方办公资源尚未准备完成。",
};
export function skillReason(code: string): string {
  return reasons[code] ?? `当前无法继续（${code}）`;
}
export function skillError(error: unknown): string {
  if (error instanceof IdentityApiError) {
    if (error.code) return skillReason(error.code);
    if (error.status === 401 || error.status === 403) return "当前账号无权执行此操作，请确认登录与权限。";
    if (error.status === 409) return "状态已变化，请刷新后重试。";
  }
  return error instanceof Error ? error.message : "操作失败，请重试。";
}
