import { IdentityApiError, requestIdentityJson } from "@/api/identity";
import type { RequestedAnalysisOutputRefV2, OfficeWorkbookPlanV1, OfficeWorkbookInputV1, OfficeWorkbookProposalV1 } from "@shared/chat";
import type {
  AvailableManagedSkill, ManagedSkill, ManagedSkillRun, ManagedSkillVersion,
  ManagedSkillVersionState, OfficeSkillKind, SkillGrantInput, SkillPinV1, SkillRunArtifact, SkillModelUseScope,
  TrialReviewCheck,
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
  publish: (skillPin: SkillPinV1, expectedRevision: number, expectedStateRevision: number, modelUseScope?: SkillModelUseScope) => post(`${admin}/publish`, { skillPin, expectedRevision, expectedStateRevision, ...(modelUseScope ? { modelUseScope } : {}) }),
  reviewTrial: (body: { skillPin: SkillPinV1; runId: string; sessionId: string; expectedStateRevision: number; caseId: string; expectedResult: string; decision: 'accepted' | 'rejected'; checks: TrialReviewCheck[] }) => post<ManagedSkillVersionState>(`${admin}/review-trial`, body),
  disable: (id: string, expectedRevision: number) => post(`${admin}/${encodeURIComponent(id)}/disable`, { expectedRevision }),
  grants: (id: string, expectedRevision: number, subjects: SkillGrantInput[]) => requestIdentityJson<ManagedSkill["skill"]>(`${admin}/${encodeURIComponent(id)}/grants`, {
    method: "PUT", body: JSON.stringify({ expectedRevision, subjects }),
  }),
  trial: (body: { skillPin: SkillPinV1; sessionId: string; message: string; attachmentRefs: string[]; outputFormats: string[]; idempotencyKey: string; requestedAnalysisOutputRef?: RequestedAnalysisOutputRefV2; workbookPlan?: OfficeWorkbookPlanV1; workbookProposalRef?: string; workbookProposalRevision?: number }) => post<ManagedSkillRun>(`${admin}/trial`, body),
  prepareWorkbook: (body: { skillPin: SkillPinV1; sessionId: string; message: string; selections: OfficeWorkbookInputV1[]; previousProposalRef?: string }, mode: 'trial' | 'employee', signal?: AbortSignal) => requestIdentityJson<OfficeWorkbookProposalV1>(`${mode === 'trial' ? admin : employee}/prepare-workbook`, { method: 'POST', body: JSON.stringify(body), signal }),
  run: (id: string, sessionId: string, signal?: AbortSignal) => requestIdentityJson<ManagedSkillRun>(runPath(id, sessionId), { signal, cache: "no-store" }),
  cancel: (id: string, sessionId: string) => post<ManagedSkillRun>(`${employee}/runs/${encodeURIComponent(id)}/cancel?${new URLSearchParams({ sessionId })}`, {}),
};

export async function availableManagedSkills(signal?: AbortSignal): Promise<AvailableManagedSkill[]> {
  const result = await requestIdentityJson<{ contractVersion: string; entries: AvailableManagedSkill[] }>(employee, { signal, cache: "no-store" });
  if (result?.contractVersion !== "available-managed-skills.v1" || !Array.isArray(result.entries) || result.entries.some(item =>
    !item || typeof item.skillPin?.skill_id !== "string" || !item.skillPin.skill_id ||
    !Number.isInteger(item.skillPin.revision) || item.skillPin.revision < 1 ||
    typeof item.skillPin.skill_version !== "string" || !item.skillPin.skill_version ||
    typeof item.skillPin.content_hash !== "string" || !/^[a-f0-9]{64}$/.test(item.skillPin.content_hash) ||
    typeof item.displayName !== "string" || !item.displayName || typeof item.safeDescription !== "string" ||
    !["meeting_minutes", "policy_comparison", "verified_report", "source_report", "table_processing", "instruction"].includes(item.adapterKind) ||
    typeof item.available !== "boolean" || (item.userInvocable !== undefined && typeof item.userInvocable !== "boolean") ||
    (item.modelInvocable !== undefined && typeof item.modelInvocable !== "boolean") ||
    !Array.isArray(item.reasonCodes) || item.reasonCodes.some(code => typeof code !== "string"))) {
    throw new Error("技能列表格式不正确，请重试");
  }
  return result.entries;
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
  skill_workbook_preparation_disabled: "当前服务尚未开放自然语言计划准备，可先明确选择目标并填写范围。",
  skill_workbook_goal_unreadable: "这次要求未能整理成可靠计划，请明确基准文件、匹配键、补充字段和已有内容处理方式。",
  skill_workbook_preparation_failed: "表格结构或计划核验未通过，请核对工作表与选区，不会自动执行。",
  skill_workbook_preparation_timeout: "整理计划超时，本次没有执行文件处理，请保留要求稍后重试。",
  skill_workbook_proposal_unavailable: "候选计划已过期或不属于当前会话，请重新整理并确认。",
  skill_workbook_proposal_changed: "要求、文件版本或计划已变化，请重新整理并确认。",
  skill_workbook_preparation_budget: "本次计划准备预算已用尽，尚未执行文件处理。",
  skill_acceptance_disabled: "当前服务尚未加载管理员效果验收，请先完成服务加载核对。",
  skill_acceptance_required: "当前版本的效果验收尚未完整通过，请检查各操作的试运行结果。",
  skill_acceptance_stale: "文件或处理计划与验收记录不一致，请重新核对本次结果。",
  skill_acceptance_history_full: "本版本验收记录已达上限，请保留记录并登记新版本。",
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
  skill_input_limit_exceeded: "办公任务资料超出限制，请减少附件或缩短内容后重试。",
  skill_input_unavailable: "原始资料当前不可用，已停止执行或下载。请确认附件仍可访问，并重新上传资料、确认参数后提交。",
  skill_input_changed: "原始资料与任务记录不一致，已拒绝使用旧结果。请重新选择当前资料并提交任务。",
  skill_conversion_content_changed: "转换后的内容与已验证原件不一致，暂不提供该转换文件。可下载已验证原件，并联系管理员检查排版或转换差异。",
  skill_primary_refused: "生成结果未通过内容或来源核验，本次未提供成功文件。请核对资料与任务要求，并联系管理员查看具体核验原因。",
  skill_meeting_review_required: "会议内容尚待核对，当前没有可确认交付的事项；这不表示没有行动项。请核对原始资料中的负责人、日期、决定状态及上下文冲突，再提交明确材料。",
  skill_run_timeout: "本次任务等待执行或模型响应超时，未生成可下载结果。请联系管理员检查具体耗时；系统不会自动延长预算或反复重试。",
  skill_table_processing_disabled: "当前环境尚未开放表格处理，请联系管理员核对能力配置。",
  skill_workbook_plan_required: "请先填写表格操作、工作表与完整选区，以及所需的匹配键和列对应关系。",
  skill_workbook_plan_invalid: "表格处理参数不完整或不一致，请核对选区、匹配键和列对应关系。",
  skill_workbook_input_invalid: "无法读取所选表格，请核对文件内容、工作表名称、表头与数据选区。",
  skill_workbook_format_unsupported: "当前表格任务仅支持 XLSX 或 UTF-8 逗号分隔的 CSV，请核对文件格式。",
  skill_workbook_scope_invalid: "表格处理范围与本次已授权附件不一致，请重新选择附件并确认选区。",
  skill_workbook_copy_disabled: "当前技能环境尚未开放完整副本。可先选择新建选区结果表，或请管理员完成固定副本执行环境验收。",
  skill_workbook_copy_xlsx_required: "完整副本需要 XLSX 基准文件；CSV 请使用新建选区结果表。",
  skill_copy_preview_unavailable: "该完整副本未重算，计算结果未验证。预览可能触发未授权公式求值，当前只提供原格式下载及单独选区结果预览。",
  skill_workbook_plan_not_applicable: "本次技能不支持表格处理参数，请选择“处理表格”或移除这些参数。",
  skill_run_budget_exceeded: "本次办公任务已达到模型调用次数上限，未生成可下载文件。请减少任务内容或拆分为多个任务。",
  skill_official_resources_unavailable: "官方办公资源尚未准备完成。",
  skill_instruction_disabled: "当前环境尚未开放指令技能，请联系管理员。",
  skill_instruction_resources_unsupported: "技能包含当前无法使用的资源文件，请查看包内容；文件已保留，不会执行其中的代码。",
  skill_instruction_dependencies_unsupported: "该技能需要当前未支持的工具或依赖，暂不能启用。",
  skill_instruction_content_too_large: "技能说明与参考资料超过可用长度，请缩减后导入新版本。",
  skill_instruction_encoding_invalid: "技能说明或参考资料不是有效的 UTF-8 文本，请修正后导入。",
  skill_instruction_model_scope_required: "请明确选择技能说明与参考资料的模型使用范围。",
  skill_instruction_trial_in_chat: "指令技能请在智能对话中验证效果，无需填写办公任务试运行表单。",
  skill_instruction_empty: "SKILL.md 没有技能正文，请补充操作说明后重新导入。",
  skill_instruction_reference_missing: "技能链接的参考文件不在包内，请补齐文件或修正链接后重新导入。",
  skill_instruction_reference_invalid: "参考链接指向了不支持的位置，请改为包内 references 目录中的相对链接。",
  skill_instruction_reference_cycle: "参考文件存在循环引用或引用层级过深，请整理链接后重新导入。",
  skill_instruction_chat_api_required: "对话入口尚未开放，请联系管理员检查运行配置。",
  skill_instruction_model_access_v1_required: "模型访问控制尚未就绪，请联系管理员检查运行配置。",
  skill_instruction_query_envelope_v1_required: "统一请求校验尚未就绪，请联系管理员检查运行配置。",
  skill_instruction_network_modes_v1_required: "模型网络模式控制尚未就绪，请联系管理员检查运行配置。",
  skill_instruction_shared_context_tool_required: "共享请求上下文尚未就绪，请联系管理员检查运行配置。",
  skill_instruction_primary_memory_required: "服务端会话上下文尚未就绪，请联系管理员检查运行配置。",
  skill_instruction_route_plan_required: "统一路由规划尚未就绪，请联系管理员检查运行配置。",
  skill_authorization_unavailable: "技能授权检查尚未就绪，请联系管理员检查权限服务。",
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
