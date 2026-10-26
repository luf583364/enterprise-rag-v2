<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Check, ChevronRight, FileUp, Plus, Search, X } from "@lucide/vue";
import { managedSkillsApi as api, skillError, skillReason } from "@/api/managedSkills";
import { identityApi } from "@/api/identity";
import { authorizationApi } from "@/api/authorization";
import { listChatAttachments } from "@/api/chatAttachments";
import AppSelect from "@/components/ui/AppSelect.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import SkillRunPanel from "@/components/dialogue/SkillRunPanel.vue";
import HistoricalAnalysisPicker from "@/components/dialogue/HistoricalAnalysisPicker.vue";
import WorkbookPlanEditor from "@/components/dialogue/WorkbookPlanEditor.vue";
import TrialTableUpload from "@/components/dialogue/TrialTableUpload.vue";
import type { WorkbookSuggestions, SheetSuggestion } from "@/utils/workbookStructure";
import type { OfficeWorkbookPlanV1, RequestedAnalysisOutputRefV2 } from "@shared/chat";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import { formatDateTime24 } from "@/utils/dateTime";
import { officeKindLabels, fullCopyVerificationNotice, verifiedFilesNotice, skillRunHasFullCopy, skillRunStatusLabel } from "@/types/managedSkills";
import type { ManagedSkill, ManagedSkillRun, OfficeSkillKind, SkillGrantInput, SkillModelUseScope, TrialReviewCheck, SkillTrialReviewV1 } from "@/types/managedSkills";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import "@/styles/floatingDrawer.css";
import { parseSkillGithubSource } from "@/utils/skillGithubSource";

const auth = useAuthStore();
const sessions = useSessionsStore();
const entries = ref<ManagedSkill[]>([]);
const loading = ref(false), busy = ref(false), error = ref(""), notice = ref("");
const search = ref(""), filter = ref("all");
const selected = ref<ManagedSkill | null>(null);
const versionRevision = ref<number | null>(null);
const drawer = ref<"detail" | "import" | null>(null);
const drawerRef = ref<HTMLElement | null>(null);
const activeTab = ref("version");
const detailError = ref("");
const runs = ref<ManagedSkillRun[]>([]);
const currentTrial = ref<ManagedSkillRun | null>(null);
const trialFormOpen = ref(false);
const reviewDraft = reactive({ caseId: "", expectedResult: "", checks: [] as TrialReviewCheck[] });
const reviewCheckOptions: { value: TrialReviewCheck; label: string }[] = [
  { value: "goal", label: "处理目标、基准和范围符合预期" }, { value: "values", label: "实际文件的数据、行数和修改内容正确" },
  { value: "exceptions", label: "未匹配、冲突及限制已如实说明" }, { value: "readability", label: "已打开文件检查，内容完整可读" },
];
const caseLabels: Record<string, string> = { document: "文档效果", "concat:new_values": "同类表拼接", "enrich:new_values": "按编号补充资料", "reconcile:new_values": "两表对账", "enrich:baseline_copy": "完整副本补填" };
const source = ref<"official" | "github" | "zip">("official");
const officialKind = ref<OfficeSkillKind>("meeting_minutes");
const github = reactive({ repository: "", ref: "main", directory: "" });
const githubUrl = ref(""), githubError = ref("");
const githubManual = ref(false), onboarding = ref(false);
const activationMessage = ref("");
const importedSkillId = ref("");
const modelUseScope = ref<SkillModelUseScope>("intranet_only");
const zip = ref<File | null>(null);
const adapterKind = ref<OfficeSkillKind>("meeting_minutes");
const grantDraft = ref<SkillGrantInput[]>([]);
const grantType = ref<SkillGrantInput["subjectType"]>("USER");
const grantSubject = ref(""), grantSearch = ref(""), grantUntil = ref("");
const subjectOptions = ref<Array<{ label: string; value: string; disabled?: boolean }>>([]);
const departmentOptions = ref<Array<{ label: string; value: string }>>([]);
const subjectLabels = reactive<Record<string, string>>({});
const subjectError = ref("");
const trialPrompts: Record<OfficeSkillKind, { message: string; placeholder: string }> = {
  meeting_minutes: { message: "整理本次会议资料中的事项、决定和行动项，保留原文依据；区分建议与正式决定，未明确的负责人和日期标为未明确。", placeholder: "说明要整理的会议内容，以及需要保留的事项、负责人和日期。" },
  policy_comparison: { message: "对比本次选中的两份制度资料，列出原文变化，保留数字、单位及双方出处；未明确的内容不要推断。", placeholder: "说明要比较的两份资料及关注条款。" },
  source_report: { message: "根据本次选中的资料整理带来源的报告摘录，保留原文中的数字、单位和出处；不新增事实、计算或分析结论。", placeholder: "例如：整理所选需求文档中的背景、明确需求和限制，保留原文出处。" },
  verified_report: { message: "根据本次选中的已验证分析结果制作报告，保留已验证的结论、数字、来源与限制，不新增计算或扩大结论。", placeholder: "说明希望如何呈现已验证的分析结果。" },
  table_processing: { message: "按已确认的范围和对应关系处理上传的表格，保留原始记录，不自动去重。", placeholder: "例如：按订单号，把物流表的承运商和发货日期补到销售表，只填空白，另存结果。" },
};
const trialMessages = new Map<string, string>();
const trial = reactive({ sessionId: "", message: "", outputFormat: "docx", attachmentRefs: [] as string[] });
const attachments = ref<ChatAttachmentItem[]>([]);
const tableUploading = ref(false), attachmentsLoading = ref(false);
const workbookSuggestions = ref<WorkbookSuggestions>({});
let attachmentRequest = 0;
function onTableUploaded(file: ChatAttachmentItem, suggestions: SheetSuggestion[]) {
  attachments.value = [...attachments.value.filter(item => item.attachment_ref !== file.attachment_ref), file];
  trial.attachmentRefs = [...new Set([...trial.attachmentRefs, file.attachment_ref])];
  workbookSuggestions.value = { ...workbookSuggestions.value, [file.attachment_ref]: suggestions };
}
const trialAnalysis = ref<RequestedAnalysisOutputRefV2 | null>(null);
const trialAnalysisReady = ref(false);
const trialWorkbookPlan = ref<OfficeWorkbookPlanV1 | null>(null);
const trialWorkbookProposal = ref<{ ref: string; revision: number } | null>(null);
let requestId = 0, detailRequest = 0, subjectRequest = 0;
let returnFocus: HTMLElement | null = null;
const canWrite = computed(() => auth.hasCapability("system.platform.manage"));
const canGrant = computed(() => auth.hasCapability("authorization.grant.manage"));
const canAuthorizeModelUse = computed(() => auth.hasCapability("network.egress_grant.manage"));
const selectedVersion = computed(() => selected.value?.versions.find(item => item.version.skill_pin.revision === versionRevision.value));
const trialPrompt = computed(() => trialPrompts[selectedVersion.value?.version.adapter_kind as OfficeSkillKind]);
const ownVersionRuns = computed(() => runs.value.filter(run => run.actor_id === auth.user?.user_id && run.skill_pin.content_hash === selectedVersion.value?.version.skill_pin.content_hash));
const reviewByCase = computed(() => new Map<string, SkillTrialReviewV1>((selectedVersion.value?.state.trial_reviews ?? []).map(review => [review.case_kind, review])));
const acceptancePassed = computed(() => !selectedVersion.value?.acceptanceRequired || Boolean(selectedVersion.value.requiredAcceptanceCases?.length && selectedVersion.value.requiredAcceptanceCases.every(kind => reviewByCase.value.get(kind)?.decision === "accepted")));
const visible = computed(() => entries.value.filter(item => {
  const version = item.versions[0]?.version;
  return (!search.value.trim() || `${version?.display_name} ${version?.description} ${item.skill.skill_id}`.toLowerCase().includes(search.value.trim().toLowerCase())) &&
    (filter.value === "all" || (filter.value === "enabled" ? item.skill.enabled : !item.skill.enabled));
}));
const statusLabels = { draft: "草稿", published: "已发布", disabled: "已停用" };
const compatibilityLabels = { unchecked: "待检查", ready: "兼容", needs_adapter: "待适配", unavailable: "环境未就绪", unsupported: "不支持" };
const kindOptions = Object.entries(officeKindLabels).map(([value, label]) => ({ value, label }));
const sessionOptions = computed(() => sessions.sessionsByType("dialogue").map(item => ({ value: item.id, label: item.title })));
const trialPassed = computed(() => runs.value.some(run => run.run_id === selectedVersion.value?.state.trial_run_id && run.status === "succeeded" && run.skill_pin.skill_id === selected.value?.skill.skill_id && run.skill_pin.content_hash === selectedVersion.value?.version.skill_pin.content_hash && run.skill_pin.revision === versionRevision.value));
const isInstruction = computed(() => selectedVersion.value?.version.adapter_kind === "instruction");
const instructionCheck = computed(() => isInstruction.value && selectedVersion.value?.publicationPolicy === "instruction_check");
const checkPassed = computed(() => canWrite.value && (instructionCheck.value || (!isInstruction.value && trialPassed.value && acceptancePassed.value)) && selectedVersion.value?.state.compatibility === "ready");
const canActivate = computed(() => checkPassed.value && (!instructionCheck.value || modelUseScope.value === "intranet_only" || canAuthorizeModelUse.value));

async function load(): Promise<void> {
  const id = ++requestId; loading.value = true; error.value = "";
  try { const result = await api.list(); if (id === requestId) entries.value = result.entries; }
  catch (caught) { if (id === requestId) error.value = skillError(caught); }
  finally { if (id === requestId) loading.value = false; }
}
async function openSkill(id: string, keepRevision = false): Promise<boolean> {
  const request = ++detailRequest; detailError.value = ""; drawer.value = "detail";
  if (!keepRevision) { onboarding.value = false; selected.value = null; runs.value = []; currentTrial.value = null; activeTab.value = "version"; }
  try {
    const [item, history] = await Promise.all([api.detail(id), api.runs(id)]);
    if (request !== detailRequest) return false;
    selected.value = item; runs.value = history.entries;
    if (!keepRevision && !item.skill.enabled) { onboarding.value = true; activationMessage.value = ""; grantSubject.value = ""; grantType.value = "DEPARTMENT"; }
    if (!keepRevision || !item.versions.some(row => row.version.skill_pin.revision === versionRevision.value)) {
      versionRevision.value = item.versions[0]?.version.skill_pin.revision ?? null;
    }
    if (!currentTrial.value || currentTrial.value.skill_pin.content_hash !== selectedVersion.value?.version.skill_pin.content_hash) {
      currentTrial.value = ownVersionRuns.value.find(run => run.mode === "trial") ?? null;
    }
    grantDraft.value = item.grants.map(grant => ({ subjectType: grant.subject_type, subjectId: grant.subject_id, active: grant.active, validFrom: grant.valid_from, validUntil: grant.valid_until }));
    await nextTick();
    if (request === detailRequest && drawer.value && !drawerRef.value?.contains(document.activeElement)) drawerRef.value?.focus();
    return request === detailRequest;
  } catch (caught) { if (request === detailRequest) detailError.value = skillError(caught); return false; }
}
async function perform(action: () => Promise<unknown>, success: string): Promise<void> {
  if (busy.value) return;
  const identity = auth.identityRevision;
  busy.value = true; detailError.value = ""; notice.value = "";
  try {
    await action(); if (identity !== auth.identityRevision) return; notice.value = success;
    await load();
    if (drawer.value === "detail" && selected.value) await openSkill(selected.value.skill.skill_id, true);
  } catch (caught) { if (identity === auth.identityRevision) detailError.value = skillError(caught); }
  finally { busy.value = false; }
}
function beginImport(): void {
  if (busy.value) return;
  onboarding.value = true; drawer.value = "import"; detailError.value = ""; activationMessage.value = "";
  importedSkillId.value = "";
  selected.value = null; currentTrial.value = null; runs.value = []; activeTab.value = "version";
  grantSubject.value = ""; grantType.value = "DEPARTMENT";
}
function readGithubLink(): void {
  githubError.value = "";
  try { Object.assign(github, parseSkillGithubSource(githubUrl.value)); }
  catch (caught) { github.repository = ""; github.directory = ""; githubError.value = (caught as Error).message; }
}
async function importSkill(): Promise<void> {
  if (busy.value || !canWrite.value) return;
  if (source.value === "github" && !githubManual.value) { readGithubLink(); if (githubError.value) return; }
  const identity = auth.identityRevision;
  busy.value = true; detailError.value = ""; notice.value = "";
  let imported = false;
  try {
    const version = source.value === "official" ? await api.register(officialKind.value)
      : source.value === "github" ? await api.importGithub(github)
      : zip.value ? await api.importZip(zip.value) : null;
    if (!version) throw new Error("请选择 ZIP 技能包。");
    if (identity !== auth.identityRevision) return;
    imported = true; importedSkillId.value = version.skill_pin.skill_id; versionRevision.value = version.skill_pin.revision;
    if (!await openSkill(version.skill_pin.skill_id, true)) return;
    if (identity !== auth.identityRevision || !selectedVersion.value) return;
    await api.check(version.skill_pin, selectedVersion.value.state.revision);
    if (identity !== auth.identityRevision) return;
    if (!await openSkill(version.skill_pin.skill_id, true)) return;
    notice.value = "技能已保存，兼容检查已完成。尚未发布或改变使用范围。";
    await load();
  } catch (caught) {
    if (identity === auth.identityRevision) detailError.value = `${imported ? "技能内容已保存，后续检查未完成；请重试检查，无需重复导入。" : ""}${skillError(caught)}`;
  } finally { busy.value = false; }
}
async function activateImportedSkill(): Promise<void> {
  if (busy.value || !canActivate.value || !selected.value || !selectedVersion.value) return;
  const skill = selected.value, version = selectedVersion.value;
  const identity = auth.identityRevision;
  const subjects = grantDraft.value.map(grant => ({ ...grant }));
  busy.value = true; detailError.value = ""; activationMessage.value = "";
  let scopeSaved = false, published = false;
  try {
    let revision = skill.skill.revision;
    // An enabled skill shares grants across versions; never change its live audience as part of an import.
    if (!skill.skill.enabled && canGrant.value) {
      const saved = await api.grants(skill.skill.skill_id, revision, subjects); scopeSaved = true;
      if (identity !== auth.identityRevision) return;
      const refreshed = await api.detail(skill.skill.skill_id);
      if (identity !== auth.identityRevision) return;
      if (!Number.isInteger(saved.revision) || saved.skill_id !== skill.skill.skill_id || saved.revision !== refreshed.skill.revision) throw new Error("使用范围已发生并发变更，请刷新核对。");
      if (refreshed.skill.enabled) throw new Error("技能已被其他操作启用，请刷新后核对使用范围。");
      revision = refreshed.skill.revision;
    }
    if (identity !== auth.identityRevision) return;
    await api.publish(version.version.skill_pin, revision, version.state.revision, instructionCheck.value ? modelUseScope.value : undefined); published = true;
    if (identity !== auth.identityRevision) return;
    activationMessage.value = "版本已发布；员工仅能在已有资料权限与所设技能范围内使用。";
    await openSkill(skill.skill.skill_id, true); await load();
  } catch (caught) {
    if (identity === auth.identityRevision) detailError.value = `${published ? "发布已确认，读取最新状态失败。" : scopeSaved ? "使用范围已保存，发布结果未确认。请刷新核对，不会自动重试发布。" : "操作未完成，请刷新核对当前状态。"}${skillError(caught)}`;
  } finally { busy.value = false; }
}
async function bindImportedAdapter(): Promise<void> {
  if (busy.value || !canWrite.value || !selectedVersion.value) return;
  const identity = auth.identityRevision;
  await perform(async () => {
    const version = await api.bindAdapter(selectedVersion.value!.version.skill_pin, adapterKind.value);
    if (identity !== auth.identityRevision) return;
    versionRevision.value = version.skill_pin.revision; currentTrial.value = null;
    if (!await openSkill(version.skill_pin.skill_id, true)) throw new Error("适配版本已保存，读取状态失败，请重新打开后检查。");
    if (identity !== auth.identityRevision || !selectedVersion.value) return;
    await api.check(version.skill_pin, selectedVersion.value.state.revision);
  }, "适配版本已生成并检查，仍需针对新版本完成试运行。");
}
async function loadSubjects(): Promise<void> {
  const id = ++subjectRequest, type = grantType.value;
  subjectError.value = ""; subjectOptions.value = []; grantSubject.value = "";
  try {
    const options = type === "USER"
      ? (await identityApi.listUsers({ status: "ACTIVE", query: grantSearch.value, pageSize: 50 })).items.map(user => ({ value: user.user_id, label: `${user.display_name} · @${user.username}` }))
      : type === "ROLE" ? (await authorizationApi.listRoles()).items.filter(role => role.status === "ACTIVE").map(role => ({ value: role.key, label: role.name }))
      : (await identityApi.listDepartments()).filter(dept => dept.status === "ACTIVE").map(dept => ({ value: dept.department_id, label: dept.display_name }));
    if (id !== subjectRequest) return;
    subjectOptions.value = options;
    if (type === "DEPARTMENT") departmentOptions.value = options;
    options.forEach(option => { subjectLabels[`${type}:${option.value}`] = option.label; });
  } catch (caught) { if (id === subjectRequest) subjectError.value = skillError(caught); }
}
function addGrant(): void {
  if (!grantSubject.value || grantDraft.value.some(item => item.subjectType === grantType.value && item.subjectId === grantSubject.value)) return;
  grantDraft.value.push({ subjectType: grantType.value, subjectId: grantSubject.value, active: true, validUntil: grantUntil.value ? new Date(grantUntil.value).toISOString() : null });
  grantSubject.value = "";
}
function toggleDepartment(id: string, active: boolean): void {
  if (busy.value || !canGrant.value) return;
  const existing = grantDraft.value.find(grant => grant.subjectType === "DEPARTMENT" && grant.subjectId === id);
  if (active) {
    if (existing) existing.active = true;
    else grantDraft.value.push({ subjectType: "DEPARTMENT", subjectId: id, active: true });
  } else grantDraft.value = grantDraft.value.filter(grant => grant !== existing);
}
function grantLabel(grant: SkillGrantInput): string {
  return `${{ USER: "人员", ROLE: "角色", DEPARTMENT: "部门" }[grant.subjectType]} · ${subjectLabels[`${grant.subjectType}:${grant.subjectId}`] ?? grant.subjectId}`;
}
async function loadTrialAttachments(): Promise<void> {
  const request = ++attachmentRequest;
  attachmentsLoading.value = false; workbookSuggestions.value = {}; trialWorkbookPlan.value = null;
  attachments.value = []; trial.attachmentRefs = [];
  if (!trial.sessionId) return;
  attachmentsLoading.value = true;
  const sessionId = trial.sessionId;
  const identity = auth.identityRevision;
  try { const items = await listChatAttachments(sessionId); if (request === attachmentRequest && trial.sessionId === sessionId && identity === auth.identityRevision) attachments.value = items; }
  catch (caught) { if (request === attachmentRequest && trial.sessionId === sessionId && identity === auth.identityRevision) detailError.value = skillError(caught); }
  finally { if (request === attachmentRequest) attachmentsLoading.value = false; }
}
async function startTrial(): Promise<void> {
  if (tableUploading.value || attachmentsLoading.value) return;
  if (!selectedVersion.value || isInstruction.value) return;
  if (selectedVersion.value.version.adapter_kind === "verified_report" && (!trialAnalysisReady.value || !trialAnalysis.value)) return;
  if (selectedVersion.value.version.adapter_kind === "table_processing" && !trialWorkbookPlan.value) return;
  const pin = selectedVersion.value.version.skill_pin;
  const identity = auth.identityRevision;
  const request = { skillPin: pin, sessionId: trial.sessionId, message: trial.message,
    attachmentRefs: [...trial.attachmentRefs], outputFormats: [selectedVersion.value.version.adapter_kind === "table_processing" ? "xlsx" : trial.outputFormat], idempotencyKey: crypto.randomUUID(),
    ...(selectedVersion.value.version.adapter_kind === "table_processing" && trialWorkbookPlan.value ? { workbookPlan: trialWorkbookPlan.value } : {}),
    ...(selectedVersion.value.version.adapter_kind === "table_processing" && trialWorkbookProposal.value ? { workbookProposalRef: trialWorkbookProposal.value.ref, workbookProposalRevision: trialWorkbookProposal.value.revision } : {}),
    ...(selectedVersion.value.version.adapter_kind === "verified_report" && trialAnalysis.value ? { requestedAnalysisOutputRef: { ...trialAnalysis.value } } : {}) };
  await perform(async () => {
    if (!await sessions.ensurePersistedSession(request.sessionId)) throw new Error("会话尚未保存，请先在智能对话中打开该会话。");
    if (identity !== auth.identityRevision) return;
    const result = await api.trial(request);
    if (identity === auth.identityRevision) currentTrial.value = result;
  }, "试运行已提交，只有结果验证成功后才可发布。");
}
function onTrialUpdated(run: ManagedSkillRun): void {
  currentTrial.value = run;
  const existing = runs.value.findIndex(item => item.run_id === run.run_id);
  if (existing >= 0) runs.value[existing] = run; else runs.value.unshift(run);
  if (run.status === "succeeded" && run.skill_pin.content_hash === selectedVersion.value?.version.skill_pin.content_hash && selectedVersion.value.state.trial_run_id !== run.run_id) void refreshTrialState(run);
}
async function reviewTrial(decision: "accepted" | "rejected"): Promise<void> {
  if (!selectedVersion.value || !currentTrial.value || !reviewDraft.caseId.trim() || !reviewDraft.expectedResult.trim()) return;
  const result = currentTrial.value;
  await perform(() => api.reviewTrial({ skillPin: selectedVersion.value!.version.skill_pin, runId: result.run_id, sessionId: result.session_id,
    expectedStateRevision: selectedVersion.value!.state.revision, caseId: reviewDraft.caseId, expectedResult: reviewDraft.expectedResult,
    decision, checks: [...reviewDraft.checks] }), decision === "accepted" ? "本次效果验收已记录；是否可以发布仍取决于该版本的全部必验范围。" : "已记录不符合预期，请调整目标、范围或规则后重新试运行。");
}
let trialStateLoading = false;
async function refreshTrialState(run: ManagedSkillRun): Promise<void> {
  if (trialStateLoading) return;
  trialStateLoading = true;
  const identity = auth.identityRevision, request = detailRequest;
  try {
    const result = await api.detail(run.skill_pin.skill_id);
    if (identity === auth.identityRevision && request === detailRequest && selectedVersion.value?.version.skill_pin.content_hash === run.skill_pin.content_hash) selected.value = result;
  } catch (caught) { if (identity === auth.identityRevision && request === detailRequest) detailError.value = `验证状态读取失败，请刷新任务重试。${skillError(caught)}`; }
  finally { trialStateLoading = false; }
}
function closeDrawer(): void { if (busy.value) return; drawer.value = null; ++detailRequest; detailError.value = ""; }
function onDrawerKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") { event.stopPropagation(); closeDrawer(); }
  if (event.key !== "Tab") return;
const controls = [...(drawerRef.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, a[href], [tabindex="0"]') ?? [])].filter(item => item.getClientRects().length);
  const first = controls[0], last = controls.at(-1);
  if (event.shiftKey && (document.activeElement === first || document.activeElement === drawerRef.value)) { event.preventDefault(); last?.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
}
watch(drawer, async (value, old) => {
  if (value && !old) returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  await nextTick();
  if (value) drawerRef.value?.focus(); else returnFocus?.focus();
});
watch(grantType, () => { if (activeTab.value === "grants") void loadSubjects(); });
watch(activeTab, tab => { if (tab === "grants" && canGrant.value) void loadSubjects(); });
watch(() => trial.sessionId, loadTrialAttachments);
watch(() => currentTrial.value?.run_id, () => { reviewDraft.caseId = ""; reviewDraft.expectedResult = ""; reviewDraft.checks = []; });
watch(versionRevision, () => { if (currentTrial.value?.skill_pin.content_hash !== selectedVersion.value?.version.skill_pin.content_hash) currentTrial.value = ownVersionRuns.value.find(run => run.mode === "trial") ?? null; });
watch(() => {
  const pin = selectedVersion.value?.version.skill_pin;
  return pin ? `${auth.identityRevision}:${pin.skill_id}:${pin.revision}:${pin.content_hash}` : null;
}, (key, previousKey) => {
  if (previousKey) trialMessages.set(previousKey, trial.message);
  trial.message = key ? trialMessages.get(key) ?? trialPrompt.value?.message ?? "" : "";
  trialAnalysis.value = null; trialAnalysisReady.value = false; trialWorkbookPlan.value = null;
  trial.outputFormat = selectedVersion.value?.version.adapter_kind === "table_processing" ? "xlsx" : "docx";
  modelUseScope.value = selectedVersion.value?.state.model_use_scope ?? "intranet_only";
});
watch(() => auth.identityRevision, () => {
  ++requestId; ++detailRequest; ++subjectRequest; ++attachmentRequest;
  workbookSuggestions.value = {}; trial.attachmentRefs = []; trialWorkbookPlan.value = null;
  trialMessages.clear(); trial.message = "";
  entries.value = []; selected.value = null; runs.value = []; currentTrial.value = null;
  attachments.value = []; grantDraft.value = []; subjectOptions.value = []; departmentOptions.value = []; importedSkillId.value = ""; drawer.value = null;
  for (const key of Object.keys(subjectLabels)) delete subjectLabels[key];
  if (auth.hasCapability("system.runtime.read")) void load();
});
onMounted(() => { void load(); void sessions.ensureHydrated().then(() => { trial.sessionId = sessions.activeDialogueSessionId; }); });
onBeforeUnmount(() => { ++requestId; ++detailRequest; ++subjectRequest; ++attachmentRequest; });
</script>

<template>
  <div class="managed-skills-page">
    <div :inert="drawer !== null">
      <ConsolePageHeader crumb="平台配置 / 企业技能" title="企业技能" subtitle="管理技能版本、可用范围与运行结果。员工在智能对话中输入 / 选择已授权技能。">
        <template #actions>
          <ConsoleRefreshButton :loading="loading" @refresh="load" />
          <button class="primary" type="button" :disabled="!canWrite" :title="!canWrite ? '需要平台管理权限' : ''" @click="beginImport"><Plus :size="16" />添加技能</button>
        </template>
      </ConsolePageHeader>
      <p v-if="notice" class="notice" role="status"><Check :size="16" />{{ notice }}</p>
      <p v-if="error" class="error" role="alert">{{ error }}<ConsoleRefreshButton :loading="loading" label="重试" @refresh="load" /></p>
      <section class="catalog" :aria-busy="loading">
        <div class="toolbar">
          <label class="search"><Search :size="17" /><input v-model="search" aria-label="搜索技能" placeholder="搜索名称、用途或技能标识"></label>
          <AppSelect v-model="filter" aria-label="发布状态" :options="[{ value: 'all', label: '全部技能' }, { value: 'enabled', label: '使用中' }, { value: 'disabled', label: '未开放' }]" />
          <span>{{ visible.length }} 项技能</span>
        </div>
        <p v-if="loading && !entries.length" class="empty" role="status">正在加载技能目录…</p>
        <div v-else-if="!visible.length" class="empty"><strong>{{ search ? '没有匹配的技能' : '还没有企业技能' }}</strong><p>先登记官方办公能力，或导入带有 SKILL.md 的技能包。</p></div>
        <div v-else class="table-scroll">
          <table>
            <thead><tr><th>技能与用途</th><th>当前版本</th><th>兼容状态</th><th>发布状态</th><th>开放范围</th><th>更新时间</th><th><span class="sr-only">详情</span></th></tr></thead>
            <tbody>
              <tr v-for="item in visible" :key="item.skill.skill_id">
                <td><button class="name" type="button" @click="openSkill(item.skill.skill_id)">{{ item.versions[0]?.version.display_name }}</button><small>{{ item.versions[0]?.version.description }}</small></td>
                <td>{{ item.skill.active_revision ? item.versions.find(v => v.version.skill_pin.revision === item.skill.active_revision)?.version.skill_pin.skill_version : '尚未发布' }}</td>
                <td><StatusBadge :tone="item.versions[0]?.state.compatibility === 'ready' ? 'success' : 'warning'">{{ compatibilityLabels[item.versions[0]?.state.compatibility ?? 'unchecked'] }}</StatusBadge></td>
                <td><StatusBadge :tone="item.skill.enabled ? 'success' : 'neutral'">{{ item.skill.enabled ? '使用中' : '未开放' }}</StatusBadge></td>
                <td>{{ item.grants.filter(grant => grant.active).length }} 条授权</td><td>{{ formatDateTime24(item.skill.updated_at) }}</td>
                <td><button class="icon-btn" type="button" :aria-label="`查看 ${item.versions[0]?.version.display_name}`" @click="openSkill(item.skill.skill_id)"><ChevronRight :size="18" /></button></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <template v-if="drawer">
      <div class="workspace-drawer-backdrop" aria-hidden="true" @click="closeDrawer" />
      <aside ref="drawerRef" class="workspace-drawer skill-drawer" :class="{ 'onboarding-drawer': onboarding }" role="dialog" aria-modal="true" aria-labelledby="skill-drawer-title" tabindex="-1" @keydown="onDrawerKeydown">
        <header class="workspace-drawer-header"><div><h2 id="skill-drawer-title">{{ onboarding ? '添加企业技能' : selectedVersion?.version.display_name ?? '技能详情' }}</h2><small v-if="onboarding">提供来源，检查通过后再决定开放给谁。</small><small v-else-if="selected">{{ selected.skill.skill_id }}</small></div><button class="workspace-drawer-close" type="button" aria-label="关闭技能详情" :disabled="busy" @click="closeDrawer"><X :size="18" /></button></header>
        <div class="drawer-body">
          <ol v-if="onboarding" class="import-steps" aria-label="添加技能进度"><li :class="{ current: drawer === 'import' }">01 提供来源</li><li :class="{ current: drawer === 'detail' && activeTab === 'version' }">02 自动检查</li><li :class="{ current: drawer === 'detail' && activeTab === 'grants' }">03 确认使用</li></ol>
          <p v-if="detailError" class="error" role="alert">{{ detailError }}<ConsoleRefreshButton v-if="onboarding && drawer === 'detail' && (selected || importedSkillId)" :disabled="busy" :loading="busy" label="刷新状态" @refresh="openSkill(selected?.skill.skill_id ?? importedSkillId, true)" /></p>
          <form v-if="drawer === 'import'" class="form import-form" @submit.prevent="importSkill">
            <h3>把技能放进来</h3><p class="muted">名称、用途和版本由系统读取，不需要重复填写。</p>
            <fieldset class="source-picker" :disabled="busy"><legend class="sr-only">技能来源</legend><label v-for="option in [{value:'official',label:'系统内置'},{value:'github',label:'GitHub 链接'},{value:'zip',label:'ZIP 技能包'}]" :key="option.value"><input v-model="source" type="radio" :value="option.value">{{ option.label }}</label></fieldset>
            <template v-if="source === 'official'"><label>选择能力<AppSelect v-model="officialKind" aria-label="选择能力" :disabled="busy" :options="kindOptions" /></label><p v-if="officialKind === 'source_report'" class="muted">从已授权资料整理带来源的摘录，不新增分析结论。</p><p v-else-if="officialKind === 'verified_report'" class="muted">使用已验证的历史分析结果，仍需满足原结果的访问与模型使用授权。</p><p class="muted">使用系统已有执行能力。添加后自动检查当前环境，验证通过后才能发布。</p></template>
            <template v-else-if="source === 'github'">
              <label v-if="!githubManual">技能文件夹链接<input v-model="githubUrl" :disabled="busy" required type="url" placeholder="https://github.com/owner/repo/tree/main/skills/example" @input="readGithubLink"></label>
              <p v-if="githubError && !githubManual" class="error" role="alert">{{ githubError }}</p>
              <p v-if="!githubManual && github.repository" class="muted">仓库 {{ github.repository }} · 版本 {{ github.ref }} · 目录 {{ github.directory }}</p>
              <label class="checkbox"><input v-model="githubManual" :disabled="busy" type="checkbox">手动填写或调整版本与目录</label>
              <div v-if="githubManual" class="form"><label>公开仓库<input v-model="github.repository" :disabled="busy" required placeholder="owner/repository"></label><label>分支、标签或 Commit<input v-model="github.ref" :disabled="busy" required></label><label>技能目录<input v-model="github.directory" :disabled="busy" required placeholder="skills/example-skill"></label></div>
              <p class="muted">导入时固定到具体 Commit。请核对解析结果；分支名含 / 时需手动确认版本与目录。</p>
            </template>
            <template v-else><label class="upload"><FileUp :size="26" /><span>{{ zip?.name ?? '选择 ZIP 技能包' }}</span><input type="file" :disabled="busy" accept=".zip,application/zip" required @change="zip = ($event.target as HTMLInputElement).files?.[0] ?? null"></label><p class="muted">最多 128 个文件、10 MB。导入时只检查内容，不执行包内脚本。</p></template>
            <button class="primary" type="submit" :disabled="busy || !canWrite">{{ busy ? '正在读取并检查…' : '识别并检查' }}</button>
          </form>
          <p v-else-if="!selected" class="empty" role="status">正在读取技能详情…</p>
          <template v-else>
            <nav v-if="!onboarding" class="tabs" aria-label="技能详情分区"><button v-for="tab in [{id:'version',label:'版本与操作'},{id:'grants',label:'开放范围'},{id:'runs',label:'运行记录'}]" :key="tab.id" type="button" :aria-pressed="activeTab === tab.id" @click="activeTab = tab.id">{{ tab.label }}</button></nav>
            <fieldset v-if="instructionCheck && ((!onboarding && activeTab === 'version') || (onboarding && activeTab === 'grants'))" class="model-scope form" :disabled="busy || !canWrite"><legend>技能说明与参考资料可用于哪些模型</legend><label class="checkbox"><input v-model="modelUseScope" type="radio" value="intranet_only">仅内网模型</label><label class="checkbox"><input v-model="modelUseScope" :disabled="!canAuthorizeModelUse" type="radio" value="configured_models">允许使用账号已获准的配置模型（可能包含云端）</label><p v-if="!canAuthorizeModelUse" class="muted">当前账号无外发授权管理权限，只能确认内网模型使用。</p><p class="muted">该选择只限定本技能内容的使用范围，不授予模型或资料访问权限。更新版本需重新确认。</p></fieldset>
            <section v-if="activeTab === 'version' && selectedVersion" class="form">
              <h3 v-if="onboarding">{{ selectedVersion.version.display_name }}</h3><label v-else>查看版本<AppSelect v-model="versionRevision" :options="selected.versions.map(v => ({value:v.version.skill_pin.revision,label:`${v.version.skill_pin.skill_version} · ${statusLabels[v.state.status]}`}))" /></label>
              <p>{{ selectedVersion.version.description }}</p>
              <div class="badges"><StatusBadge :tone="selectedVersion.state.compatibility === 'ready' ? 'success' : 'warning'">{{ compatibilityLabels[selectedVersion.state.compatibility] }}</StatusBadge><StatusBadge>{{ statusLabels[selectedVersion.state.status] }}</StatusBadge></div>
              <ul v-if="selectedVersion.state.reason_codes.length" class="reasons"><li v-for="code in selectedVersion.state.reason_codes" :key="code">{{ skillReason(code) }}</li></ul>
              <p v-if="isInstruction" class="muted">根据技能说明处理本次输入的文字。安装不需要填写任务参数；当前不读取附件、知识库或数据库，也不生成文件。</p>
              <details :open="!onboarding"><summary>来源与检查详情</summary><dl class="metadata"><dt>来源</dt><dd>{{ { dsh_official:'官方能力与企业模板', github:'GitHub', zip:'ZIP' }[selectedVersion.version.origin] }}</dd><dt>许可证</dt><dd>{{ selectedVersion.version.inspection.license ?? '未提供' }}</dd><dt>资源</dt><dd>{{ selectedVersion.version.inspection.files.length }} 个文件</dd><template v-if="isInstruction"><dt>参考资料</dt><dd>仅从 SKILL.md 的 Markdown 链接开始加载包内 references 引用链，不读取未引用文件或外部链接。</dd></template><dt>{{ isInstruction ? '效果验证' : '试运行' }}</dt><dd>{{ isInstruction ? '安装检查不代表业务效果已验证，可在智能对话中验证。' : trialPassed ? '自动核验通过，请检查实际文件效果' : selectedVersion.state.trial_run_id ? '查看运行记录' : '尚未试运行' }}</dd></dl></details>
              <details><summary>版本与来源标识</summary><dl class="metadata"><dt>内容摘要</dt><dd class="mono">{{ selectedVersion.version.skill_pin.content_hash }}</dd><dt v-if="selectedVersion.version.inspection.source_commit">Commit</dt><dd v-if="selectedVersion.version.inspection.source_commit" class="mono">{{ selectedVersion.version.inspection.source_commit }}</dd><dt>SDK / 运行时</dt><dd>{{ selectedVersion.version.sdk_version ?? '—' }} / {{ selectedVersion.version.runtime_version ?? '—' }}</dd></dl></details>
              <div class="actions"><button v-if="!onboarding || selectedVersion.state.compatibility !== 'ready'" type="button" class="ghost" :disabled="busy || !canWrite" @click="perform(() => api.check(selectedVersion!.version.skill_pin, selectedVersion!.state.revision), '兼容检查已更新。')">{{ onboarding ? '重新检查' : '检查兼容性' }}</button><button v-if="!onboarding" type="button" class="primary" :disabled="busy || !canActivate" @click="perform(() => api.publish(selectedVersion!.version.skill_pin, selected!.skill.revision, selectedVersion!.state.revision, instructionCheck ? modelUseScope : undefined), '该版本已发布；员工访问仍以授权范围为准。')">发布此版本</button><button v-if="selected.skill.enabled && !onboarding" type="button" class="ghost" :disabled="busy || !canWrite" @click="perform(() => api.disable(selected!.skill.skill_id, selected!.skill.revision), '技能已停用。')">停用技能</button></div>
              <p v-if="isInstruction && !instructionCheck" class="muted">当前服务尚未确认该版本的启用条件，请刷新检查；不会按办公任务试运行来代替。</p><p v-else-if="!isInstruction && !trialPassed" class="muted">此办公能力发布前需要当前版本兼容且试运行成功。已发布版本的内容不能直接修改。</p>
              <section v-if="selectedVersion.version.adapter_kind === 'unadapted'" class="form needs-adapter"><h3>内容已导入，暂不能直接启用</h3><p class="muted">请由技术人员确认执行适配，普通管理员无需猜选。导入不会自动执行包内代码。</p><details><summary>高级适配 · 技术人员</summary><div class="form"><label>已有受控能力<AppSelect v-model="adapterKind" :options="kindOptions" /></label><button class="ghost" type="button" :disabled="!canWrite || busy" @click="bindImportedAdapter">生成适配版本并检查</button></div></details></section>
              <form v-else-if="!isInstruction && (!onboarding || !trialPassed || trialFormOpen)" class="inset form" @submit.prevent="startTrial">
                <h3>试运行</h3><p v-if="onboarding" class="muted">请使用合成资料完成验证；可能调用模型并产生 API 费用。提交后不会自动发布。</p>
                <p v-if="selectedVersion.version.adapter_kind === 'source_report'" class="muted">资料报告使用本次已授权附件；未选附件时使用输入文字。输出为带来源的摘录，不生成新的分析结论。</p>
                <label>我的对话会话<AppSelect v-model="trial.sessionId" aria-label="我的对话会话" :disabled="busy" :options="sessionOptions" placeholder="先在智能对话创建会话" /></label>
                <TrialTableUpload v-if="selectedVersion.version.adapter_kind === 'table_processing'" :key="`${auth.identityRevision}:${selectedVersion.version.skill_pin.content_hash}`" :session-id="trial.sessionId" :count="trial.attachmentRefs.length" :disabled="busy || attachmentsLoading || !canWrite" @uploaded="onTableUploaded" @busy="tableUploading = $event" />
                <HistoricalAnalysisPicker v-if="selectedVersion.version.adapter_kind === 'verified_report'" :key="selectedVersion.version.skill_pin.content_hash" v-model="trialAnalysis" :disabled="busy" @ready="trialAnalysisReady = $event" />
                <fieldset v-if="attachments.length" :disabled="busy || tableUploading"><legend>本次使用的会话附件（新上传文件自动选中）</legend><label v-for="file in attachments" :key="file.attachment_ref" class="checkbox"><input v-model="trial.attachmentRefs" type="checkbox" :value="file.attachment_ref">{{ file.file_name }}</label></fieldset>
                <label>{{ selectedVersion.version.adapter_kind === 'table_processing' ? '2. 说明希望得到的结果' : '测试要求' }}<textarea v-model="trial.message" required rows="3" maxlength="16000" :disabled="busy" :placeholder="trialPrompt?.placeholder ?? '说明本次试运行希望得到的结果。'" /></label>
                <WorkbookPlanEditor v-if="selectedVersion.version.adapter_kind === 'table_processing'" :key="`${trial.sessionId}:${selectedVersion.version.skill_pin.content_hash}`" :files="attachments.filter(file => trial.attachmentRefs.includes(file.attachment_ref)).map(file => ({sourceId:file.attachment_ref,label:file.file_name}))" :suggestions="workbookSuggestions" :skill-pin="selectedVersion.version.skill_pin" :session-id="trial.sessionId" :instruction="trial.message" mode="trial" require-confirmation :disabled="busy || tableUploading" @change="trialWorkbookPlan = $event" @proposal="trialWorkbookProposal = $event" />
                <label>输出格式<AppSelect v-model="trial.outputFormat" aria-label="试运行输出格式" :disabled="busy" :options="selectedVersion.version.adapter_kind === 'table_processing' ? [{value:'xlsx',label:'电子表格 · XLSX'}] : [{value:'docx',label:'Word · DOCX'},{value:'pptx',label:'演示文稿 · PPTX'},{value:'xlsx',label:'电子表格 · XLSX'}]" /></label>
                <button type="submit" class="ghost" :disabled="busy || tableUploading || attachmentsLoading || !canWrite || !trial.sessionId || selectedVersion.state.compatibility !== 'ready' || (selectedVersion.version.adapter_kind === 'verified_report' && !trialAnalysisReady) || (selectedVersion.version.adapter_kind === 'table_processing' && !trialWorkbookPlan)">开始试运行</button>
                <p class="muted">首轮请使用明确标记的合成资料。{{ selectedVersion.version.adapter_kind === 'table_processing' ? '上传后请核对工作表、表头与数据范围，再确认试运行。' : '附件可先在所选对话中上传。' }}</p>
              </form>
              <section v-if="currentTrial || ownVersionRuns.length" class="form" aria-label="本版本试运行结果">
                <h3>查看结果与文件</h3>
                <p class="muted">自动核验只证明文件符合本次处理计划。请下载并对照预期效果检查；一次操作成功不代表全部表格能力已验收。</p>
                <label v-if="ownVersionRuns.length">选择本人的运行记录<AppSelect :model-value="currentTrial?.run_id ?? ''" aria-label="选择试运行结果" :options="ownVersionRuns.map(run => ({value:run.run_id,label:`${formatDateTime24(run.created_at)} · ${skillRunStatusLabel(run)}`}))" @update:model-value="currentTrial = ownVersionRuns.find(run => run.run_id === $event) ?? null" /></label>
                <SkillRunPanel v-if="currentTrial" :key="currentTrial.run_id" :run-id="currentTrial.run_id" :session-id="currentTrial.session_id" :initial-run="currentTrial" @updated="onTrialUpdated" />
                <section v-if="selectedVersion.acceptanceRequired && currentTrial" class="inset form" aria-label="管理员效果验收">
                  <h3>管理员效果验收</h3><p class="muted">对照预期检查本次实际文件。正确保留的未匹配结果可以符合预期；技术成功不自动等于效果合格。</p>
                  <label>案例标识<input v-model="reviewDraft.caseId" maxlength="128" placeholder="例如：销售表补物流"></label>
                  <label>预期结果或不符合原因<textarea v-model="reviewDraft.expectedResult" maxlength="2000" rows="3" placeholder="例如：保留销售4行，补入3条物流；未匹配订单留空，不覆盖已有内容。"></textarea></label>
                  <label v-for="check in reviewCheckOptions" :key="check.value" class="checkbox"><input v-model="reviewDraft.checks" type="checkbox" :value="check.value">{{ check.label }}</label>
                  <div class="actions"><button type="button" class="primary" :disabled="busy || currentTrial.status !== 'succeeded' || reviewDraft.checks.length !== 4 || !reviewDraft.caseId.trim() || !reviewDraft.expectedResult.trim()" @click="reviewTrial('accepted')">本次结果符合预期</button><button type="button" class="ghost" :disabled="busy || !reviewDraft.caseId.trim() || !reviewDraft.expectedResult.trim()" @click="reviewTrial('rejected')">不符合预期，记录原因</button></div>
                </section>
              </section>
              <section v-if="selectedVersion.acceptanceRequired" class="inset form" aria-label="版本验收范围">
                <h3>本版本仍需分别验收</h3>
                <p v-for="kind in selectedVersion.requiredAcceptanceCases" :key="kind">{{ caseLabels[kind] ?? kind }}：{{ reviewByCase.get(kind)?.decision === 'accepted' ? '已记录符合预期' : reviewByCase.get(kind)?.decision === 'rejected' ? '不符合预期' : '待管理员验收' }}</p>
                <p class="muted">各分支验收齐全后才可继续发布；不会因一份文件成功就认定全部能力通过。</p>
              </section>
              <button v-if="!isInstruction && trialPassed && onboarding" type="button" class="ghost" @click="trialFormOpen = !trialFormOpen">{{ trialFormOpen ? '收起试运行配置' : '更换操作或资料，再次试运行' }}</button>
              <div v-if="onboarding" class="onboarding-footer"><button class="ghost" type="button" :disabled="busy" @click="closeDrawer">保留草稿，稍后继续</button><button class="primary" type="button" :disabled="busy || !checkPassed" @click="activeTab = 'grants'">继续：设置使用范围</button></div>
            </section>
            <section v-else-if="activeTab === 'grants'" class="form">
              <h3>谁可以使用</h3><p class="muted">满足任意一条有效授权即可使用该技能；资料访问仍按各自的数据权限检查。</p>
              <p v-if="!canGrant" class="muted">当前账号不能修改授权，将保留已有使用范围。</p><p v-if="onboarding && selected.skill.enabled" class="muted">此技能已有版本在使用。本次更新沿用现有开放范围；如需调整，请在更新完成后单独管理授权。</p><p v-if="activationMessage" class="notice" role="status">{{ activationMessage }}</p>
              <ul class="grants"><li v-for="(grant,index) in grantDraft" :key="`${grant.subjectType}:${grant.subjectId}`"><div><strong>{{ grantLabel(grant) }}</strong><small>{{ grant.active ? '已启用' : '未启用' }} · {{ grant.validUntil ? `截止 ${formatDateTime24(grant.validUntil)}` : '长期有效' }}</small></div><button class="icon-btn" type="button" :disabled="!canGrant || busy || (onboarding && selected.skill.enabled)" :aria-label="`移除授权 ${grantLabel(grant)}`" @click="grantDraft.splice(index,1)"><X :size="16" /></button></li></ul>
              <p v-if="!grantDraft.length" class="muted">尚未授权。发布不会自动向全体员工开放。</p>
              <template v-if="canGrant && (!onboarding || !selected.skill.enabled)">
                <div v-if="onboarding" class="department-choices" role="group" aria-label="选择开放部门"><label v-for="department in departmentOptions" :key="department.value"><input type="checkbox" :disabled="busy" :checked="grantDraft.some(grant => grant.subjectType === 'DEPARTMENT' && grant.subjectId === department.value && grant.active)" @change="toggleDepartment(department.value, ($event.target as HTMLInputElement).checked)">{{ department.label }}</label><p v-if="!departmentOptions.length" class="muted">部门列表尚未加载或暂无可选部门，可展开下方指定对象。</p></div>
                <details :open="!onboarding"><summary>指定人员、角色或设置有效期</summary><div class="inset form"><label>授权对象<AppSelect v-model="grantType" :options="[{value:'USER',label:'指定人员'},{value:'ROLE',label:'角色'},{value:'DEPARTMENT',label:'部门'}]" /></label><div v-if="grantType === 'USER'" class="search-subject"><input v-model="grantSearch" aria-label="搜索授权人员" placeholder="按姓名、账号或邮箱搜索" @keydown.enter.prevent="loadSubjects"><button type="button" class="ghost" @click="loadSubjects">搜索</button></div><p v-if="subjectError" class="error" role="alert">{{ subjectError }}</p><AppSelect v-model="grantSubject" :options="subjectOptions" placeholder="选择对象" aria-label="选择授权对象" /><label>到期时间（本地时间，可不填）<input v-model="grantUntil" type="datetime-local"></label><button class="ghost" type="button" :disabled="!grantSubject" @click="addGrant">加入授权列表</button></div></details><button v-if="!onboarding" class="primary" type="button" :disabled="busy" @click="perform(() => api.grants(selected!.skill.skill_id, selected!.skill.revision, grantDraft), '技能使用授权已更新。')">保存开放范围</button></template>
              <div v-if="onboarding" class="onboarding-footer"><button class="ghost" type="button" :disabled="busy" @click="activeTab = 'version'">返回验证</button><button v-if="!activationMessage" class="primary" type="button" :disabled="busy || !canActivate || Boolean(grantSubject)" @click="activateImportedSkill">{{ busy ? '正在保存并发布…' : selected.skill.enabled ? '按现有范围发布新版本' : '保存范围并启用' }}</button><button v-else class="primary" type="button" @click="closeDrawer">完成</button></div><p v-if="onboarding && grantSubject" class="muted">请先将所选对象加入授权列表，或清空选择。</p>
            </section>
            <section v-else-if="activeTab === 'runs'" class="form"><div class="section-heading"><h3>最近运行</h3><ConsoleRefreshButton :disabled="busy" :loading="busy" label="刷新记录" @refresh="openSkill(selected.skill.skill_id, true)" /></div><p v-if="!runs.length" class="muted">尚无运行记录。</p><article v-for="run in runs" :key="run.run_id" class="run-summary"><div><strong>{{ run.mode === 'trial' ? '管理员试运行' : '员工执行' }} · {{ run.skill_pin.skill_version }}</strong><small>{{ formatDateTime24(run.created_at) }}</small></div><StatusBadge :tone="run.status === 'succeeded' ? 'success' : run.status === 'failed' || run.status === 'timed_out' ? 'danger' : 'neutral'">{{ skillRunStatusLabel(run) }}</StatusBadge><p v-if="skillRunHasFullCopy(run)" class="muted">{{ fullCopyVerificationNotice }}</p><p v-else-if="run.status === 'succeeded'" class="muted">{{ verifiedFilesNotice }}</p><p v-if="run.error_code" class="error">{{ skillReason(run.error_code) }}</p><button v-if="run.actor_id === auth.user?.user_id" type="button" class="ghost" @click="versionRevision = run.skill_pin.revision; currentTrial = run; activeTab = 'version'">查看结果与文件</button><details><summary>追踪标识</summary><p class="mono">{{ run.trace_id }}</p></details></article></section>
          </template>
        </div>
      </aside>
    </template>
  </div>
</template>

<style scoped>
.managed-skills-page { display: grid; gap: 16px; min-width:0; }
.managed-skills-page > div,.catalog { min-width:0; }
.table-scroll { position:relative; }
.catalog { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 14px; padding: 20px; }
.toolbar,.actions,.badges,.section-heading,.search-subject { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
.toolbar { margin-bottom:18px; }.toolbar > span { margin-left:auto; color:var(--c-text-muted); font-size:var(--text-caption); }
.search { display:flex; align-items:center; gap:8px; flex:1; max-width:470px; color:var(--c-text-muted); border:1px solid var(--c-border); border-radius:9px; padding:0 12px; }
.search input { border:0; padding-left:0; width:100%; background:transparent; }
.toolbar > :deep(.app-select) { flex:0 0 170px; width:170px; }
input,textarea { min-width:0; border:1px solid var(--c-border); border-radius:8px; background:var(--c-surface); color:var(--c-text); padding:9px 11px; font:inherit; }
textarea { resize:vertical; }.toolbar > :deep(.app-select) { min-width:150px; }
.primary,.ghost { padding:8px 13px; display:inline-flex; align-items:center; justify-content:center; gap:7px; cursor:pointer; border:1px solid var(--c-border); border-radius:8px; color:var(--c-text); background:var(--c-surface); font:inherit; }
.primary { background:var(--c-brand); color:var(--c-on-brand); border-color:var(--c-brand); }button:disabled { opacity:.5; cursor:not-allowed; }
button:focus-visible,input:focus-visible,textarea:focus-visible { outline:2px solid var(--c-brand); outline-offset:3px; }
.table-scroll { overflow:auto; }table { border-collapse:collapse; width:100%; min-width:940px; }th { color:var(--c-text-sub); background:var(--c-surface-2); text-align:left; padding:12px; }td { padding:17px 12px; border-bottom:1px solid var(--c-border); }tr:last-child td { border-bottom:0; }td:first-child { width:34%; min-width:270px; }.name { border:0; padding:0; background:none; color:var(--c-text); font:inherit; font-weight:600; cursor:pointer; text-align:left; }.name:hover { color:var(--c-brand-link); }td small { display:block; color:var(--c-text-muted); margin-top:5px; line-height:1.6; }
.empty { padding:45px 20px; text-align:center; color:var(--c-text-muted); }.notice { display:flex; gap:8px; color:var(--c-success); }.error { color:var(--c-danger); background:var(--c-danger-soft); padding:10px 12px; border-radius:8px; overflow-wrap:anywhere; }.error button { margin-left:12px; }.muted { color:var(--c-text-muted); line-height:1.7; font-size:var(--text-caption); }.icon-btn { border:0; background:none; color:var(--c-text-muted); padding:7px; cursor:pointer; display:inline-flex; }
.skill-drawer { width:min(610px,calc(100vw - 40px)); }.workspace-drawer-header h2 { margin:0; font-size:var(--text-heading); }.workspace-drawer-header small { display:block; margin-top:5px; color:var(--c-text-muted); }.drawer-body { padding:22px; overflow:auto; min-height:0; }.form { display:grid; gap:16px; }.form p,.form h3 { margin:0; }.form label { display:grid; gap:7px; font-size:var(--text-label); }.form > .primary,.form > .ghost { justify-self:start; }.tabs { display:flex; gap:6px; margin-bottom:22px; border-bottom:1px solid var(--c-border); }.tabs button { border:0; background:none; padding:10px; cursor:pointer; color:var(--c-text-muted); border-bottom:2px solid transparent; font:inherit; }.tabs button[aria-pressed=true] { color:var(--c-brand-link); border-bottom-color:var(--c-brand); font-weight:600; }
.department-choices { display:flex; flex-wrap:wrap; gap:12px; }.form .department-choices label { display:flex; gap:8px; align-items:center; padding:10px 18px; border:1px solid var(--c-border); border-radius:8px; cursor:pointer; background:var(--c-surface); }.department-choices input { accent-color:var(--c-brand); }.department-choices label:has(input:checked) { background:var(--c-brand-soft); border-color:var(--c-brand); }
.onboarding-drawer { width:min(720px,calc(100vw - 48px)); bottom:auto; max-height:calc(100dvh - 104px); }.onboarding-drawer .drawer-body { padding:22px 24px; }.import-steps { display:flex; gap:32px; list-style:none; padding:0 0 20px; margin:0 0 28px; border-bottom:1px solid var(--c-border); color:var(--c-text-muted); font-size:var(--text-caption); }.import-steps .current { color:var(--c-brand-link); font-weight:600; }.import-form { max-width:680px; margin:20px auto 38px; gap:24px; }.import-form h3 { font-size:var(--text-heading); }.form .source-picker { border:0; border-bottom:1px solid var(--c-border); border-radius:0; padding:0 0 16px; margin:0; display:flex; flex-wrap:wrap; gap:26px; }.form .source-picker label { display:flex; align-items:center; gap:8px; cursor:pointer; }.source-picker input { width:auto; accent-color:var(--c-brand); }.import-form .upload { padding:36px; background:var(--c-surface); }.onboarding-drawer .inset { background:transparent; padding:20px 0; border:0; border-top:1px solid var(--c-border); border-radius:0; }.onboarding-footer { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:16px; padding-top:22px; margin-top:10px; border-top:1px solid var(--c-border); }.needs-adapter { border-left:3px solid var(--c-warning); padding:12px 20px; }.needs-adapter details .form { margin-top:16px; }.onboarding-drawer .actions:empty { display:none; }
.metadata { display:grid; grid-template-columns:100px minmax(0,1fr); gap:9px 12px; margin:0; font-size:var(--text-caption); }dt { color:var(--c-text-muted); }dd { margin:0; overflow-wrap:anywhere; }.mono { font-family:var(--font-mono,monospace); overflow-wrap:anywhere; font-size:var(--text-caption); }summary { cursor:pointer; color:var(--c-brand-link); font-size:var(--text-caption); }details[open] summary { margin-bottom:12px; }.inset { padding:18px; border:1px solid var(--c-border); background:var(--c-surface-2); border-radius:12px; }.upload { display:grid; justify-items:start; border:1px dashed var(--c-border-strong); padding:24px; border-radius:12px; }.upload input { width:100%; }.grants { list-style:none; padding:0; margin:0; }.grants li { display:flex; justify-content:space-between; gap:12px; border-bottom:1px solid var(--c-border); padding:12px 0; }.grants small,.run-summary small { display:block; color:var(--c-text-muted); margin-top:5px; }.search-subject input { flex:1; }.run-summary { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; border:1px solid var(--c-border); border-radius:10px; padding:15px; }.run-summary > p,.run-summary details { width:100%; }.section-heading { justify-content:space-between; }.reasons { margin:0; padding-left:18px; color:var(--c-warning); line-height:1.7; }fieldset { border:1px solid var(--c-border); border-radius:8px; }.form .checkbox { display:flex; align-items:center; gap:8px; margin:7px 0; }
@media(max-height:600px) { .onboarding-drawer { max-height:calc(100dvh - 32px); } }
@media(max-width:700px) { .skill-drawer.onboarding-drawer { bottom:auto; max-height:calc(100dvh - 24px); }.onboarding-drawer .drawer-body { padding:16px; }.import-steps { gap:12px; flex-wrap:wrap; } .catalog { padding:14px; }.toolbar .search { max-width:none; flex-basis:100%; }.skill-drawer { top:12px; right:10px; bottom:12px; width:calc(100vw - 20px); }.drawer-body { padding:16px; }.metadata { grid-template-columns:86px minmax(0,1fr); } }
</style>
