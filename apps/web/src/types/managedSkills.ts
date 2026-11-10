export type OfficeSkillKind = "meeting_minutes" | "policy_comparison" | "source_report" | "verified_report" | "table_processing";
export type ManagedSkillKind = OfficeSkillKind | "instruction";
export type SkillModelUseScope = "intranet_only" | "configured_models";
export type OfficeFormat = "docx" | "pptx" | "xlsx";
import type { OfficeSkillPinV1, OfficeWorkbookSummaryV1 } from "@shared/chat";
import type { SkillTrialReviewV1 } from "@shared/managed-skills";
export type { SkillTrialReviewV1, TrialReviewCheck } from "@shared/managed-skills";
export type SkillPinV1 = OfficeSkillPinV1;
export type { OfficeSkillSelectionV1 as OfficeSkillSelection } from "@shared/chat";
export interface AvailableManagedSkill {
  skillPin: SkillPinV1;
  displayName: string;
  safeDescription: string;
  adapterKind: ManagedSkillKind;
  available: boolean;
  userInvocable?: boolean;
  modelInvocable?: boolean;
  reasonCodes: string[];
}
export interface ManagedSkillVersion {
  skill_pin: SkillPinV1;
  display_name: string;
  description: string;
  adapter_kind: ManagedSkillKind | "unadapted";
  origin: "dsh_official" | "github" | "zip";
  sdk_version: string | null;
  runtime_version: string | null;
  resource_hashes: Record<string, string>;
  inspection: {
    name: string;
    license: string | null;
    source_repository: string | null;
    source_commit: string | null;
    files: Array<{ path: string; size: number; sha256: string }>;
  };
  created_at: string;
}
export interface ManagedSkillVersionState {
  skill_id: string;
  version_revision: number;
  status: "draft" | "published" | "disabled";
  compatibility: "unchecked" | "ready" | "needs_adapter" | "unavailable" | "unsupported";
  reason_codes: string[];
  trial_run_id: string | null;
  trial_reviews?: SkillTrialReviewV1[];
  model_use_scope?: SkillModelUseScope | null;
  revision: number;
}
export interface SkillGrant {
  grant_id: string;
  subject_type: "USER" | "ROLE" | "DEPARTMENT";
  subject_id: string;
  active: boolean;
  valid_from: string | null;
  valid_until: string | null;
}
export interface SkillGrantInput {
  subjectType: SkillGrant["subject_type"];
  subjectId: string;
  active: boolean;
  validFrom?: string | null;
  validUntil?: string | null;
}
export interface ManagedSkill {
  skill: { skill_id: string; active_revision: number | null; enabled: boolean; revision: number; updated_at: string };
  versions: Array<{ version: ManagedSkillVersion; state: ManagedSkillVersionState; publicationPolicy?: "instruction_check" | "office_trial"; acceptanceRequired?: boolean; requiredAcceptanceCases?: string[] }>;
  grants: SkillGrant[];
}
export type SkillRunStatus = "queued" | "running" | "verifying" | "succeeded" | "failed" | "cancelling" | "cancelled" | "timed_out";
export interface SkillRunArtifact {
  artifact_id: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  verified_content_hash: string;
}
export interface ManagedSkillRun {
  run_id: string;
  actor_id: string;
  session_id: string;
  skill_pin: SkillPinV1;
  mode: "trial" | "employee";
  status: SkillRunStatus;
  attempt: number;
  trace_id: string;
  artifacts: SkillRunArtifact[];
  error_code: string | null;
  workbook_summary?: OfficeWorkbookSummaryV1 | null;
  revision: number;
  created_at: string;
  updated_at: string;
}
export const skillRunLabels: Record<SkillRunStatus, string> = {
  queued: "等待执行", running: "执行中", verifying: "验证结果", succeeded: "已完成",
  failed: "执行失败", cancelling: "正在取消", cancelled: "已取消", timed_out: "执行超时",
};
export const fullCopyVerificationNotice = "获准写入及保留检查已通过；公式未重算、计算结果未验证。选区文件中的保留公式以表达式文本列示，不代表计算结果。";
export const verifiedFilesNotice = "已核验的结果文件可下载；已交付范围及未通过事项请查看文件内说明。";
export function skillRunHasFullCopy(run: ManagedSkillRun | null | undefined): boolean {
  return run?.artifacts.some(a => a.filename.startsWith("result-copy-unrecalculated.")) ?? false;
}
export function skillRunStatusLabel(run: ManagedSkillRun): string {
  return run.status === "succeeded" && (run.workbook_summary?.unresolved_count ?? 0) > 0
    ? "部分完成" : skillRunLabels[run.status];
}
export const officeKindLabels: Record<OfficeSkillKind, string> = {
  meeting_minutes: "会议纪要", policy_comparison: "制度对比", source_report: "资料报告", verified_report: "历史分析报告", table_processing: "处理表格",
};
export function skillRunTerminal(status: SkillRunStatus): boolean {
  return ["succeeded", "failed", "cancelled", "timed_out"].includes(status);
}
