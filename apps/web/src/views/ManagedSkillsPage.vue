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
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import { formatDateTime24 } from "@/utils/dateTime";
import { officeKindLabels, skillRunLabels } from "@/types/managedSkills";
import type { ManagedSkill, ManagedSkillRun, OfficeSkillKind, SkillGrantInput } from "@/types/managedSkills";
import type { ChatAttachmentItem } from "@/types/chatAttachments";
import "@/styles/floatingDrawer.css";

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
const source = ref<"official" | "github" | "zip">("official");
const officialKind = ref<OfficeSkillKind>("meeting_minutes");
const github = reactive({ repository: "", ref: "main", directory: "" });
const zip = ref<File | null>(null);
const adapterKind = ref<OfficeSkillKind>("meeting_minutes");
const grantDraft = ref<SkillGrantInput[]>([]);
const grantType = ref<SkillGrantInput["subjectType"]>("USER");
const grantSubject = ref(""), grantSearch = ref(""), grantUntil = ref("");
const subjectOptions = ref<Array<{ label: string; value: string; disabled?: boolean }>>([]);
const subjectLabels = reactive<Record<string, string>>({});
const subjectError = ref("");
const trial = reactive({ sessionId: "", message: "【合成测试】会议决定核对样例数据，总量为 200。行动项：复核合计。负责人和完成日期尚未明确。", outputFormat: "docx", attachmentRefs: [] as string[] });
const attachments = ref<ChatAttachmentItem[]>([]);
const trialAnalysis = ref<RequestedAnalysisOutputRefV2 | null>(null);
const trialAnalysisReady = ref(false);
let requestId = 0, detailRequest = 0, subjectRequest = 0;
let returnFocus: HTMLElement | null = null;
const canWrite = computed(() => auth.hasCapability("system.platform.manage"));
const canGrant = computed(() => auth.hasCapability("authorization.grant.manage"));
const selectedVersion = computed(() => selected.value?.versions.find(item => item.version.skill_pin.revision === versionRevision.value));
const visible = computed(() => entries.value.filter(item => {
  const version = item.versions[0]?.version;
  return (!search.value.trim() || `${version?.display_name} ${version?.description} ${item.skill.skill_id}`.toLowerCase().includes(search.value.trim().toLowerCase())) &&
    (filter.value === "all" || (filter.value === "enabled" ? item.skill.enabled : !item.skill.enabled));
}));
const statusLabels = { draft: "草稿", published: "已发布", disabled: "已停用" };
const compatibilityLabels = { unchecked: "待检查", ready: "兼容", needs_adapter: "待适配", unavailable: "环境未就绪", unsupported: "不支持" };
const kindOptions = Object.entries(officeKindLabels).map(([value, label]) => ({ value, label }));
const sessionOptions = computed(() => sessions.sessionsByType("dialogue").map(item => ({ value: item.id, label: item.title })));
const trialPassed = computed(() => runs.value.some(run => run.run_id === selectedVersion.value?.state.trial_run_id && run.status === "succeeded"));

async function load(): Promise<void> {
  const id = ++requestId; loading.value = true; error.value = "";
  try { const result = await api.list(); if (id === requestId) entries.value = result.entries; }
  catch (caught) { if (id === requestId) error.value = skillError(caught); }
  finally { if (id === requestId) loading.value = false; }
}
async function openSkill(id: string, keepRevision = false): Promise<void> {
  const request = ++detailRequest; detailError.value = ""; drawer.value = "detail";
  if (!keepRevision) { selected.value = null; runs.value = []; currentTrial.value = null; activeTab.value = "version"; }
  try {
    const [item, history] = await Promise.all([api.detail(id), api.runs(id)]);
    if (request !== detailRequest) return;
    selected.value = item; runs.value = history.entries;
    if (!keepRevision || !item.versions.some(row => row.version.skill_pin.revision === versionRevision.value)) {
      versionRevision.value = item.versions[0]?.version.skill_pin.revision ?? null;
    }
    grantDraft.value = item.grants.map(grant => ({ subjectType: grant.subject_type, subjectId: grant.subject_id, active: grant.active, validFrom: grant.valid_from, validUntil: grant.valid_until }));
    await nextTick();
    if (request === detailRequest && drawer.value && !drawerRef.value?.contains(document.activeElement)) drawerRef.value?.focus();
  } catch (caught) { if (request === detailRequest) detailError.value = skillError(caught); }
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
async function importSkill(): Promise<void> {
  await perform(async () => {
    const version = source.value === "official" ? await api.register(officialKind.value)
      : source.value === "github" ? await api.importGithub(github)
      : zip.value ? await api.importZip(zip.value) : null;
    if (!version) throw new Error("请选择 ZIP 技能包。");
    await openSkill(version.skill_pin.skill_id);
  }, "技能已登记，可继续检查兼容性与试运行。");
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
    options.forEach(option => { subjectLabels[`${type}:${option.value}`] = option.label; });
  } catch (caught) { if (id === subjectRequest) subjectError.value = skillError(caught); }
}
function addGrant(): void {
  if (!grantSubject.value || grantDraft.value.some(item => item.subjectType === grantType.value && item.subjectId === grantSubject.value)) return;
  grantDraft.value.push({ subjectType: grantType.value, subjectId: grantSubject.value, active: true, validUntil: grantUntil.value ? new Date(grantUntil.value).toISOString() : null });
  grantSubject.value = "";
}
function grantLabel(grant: SkillGrantInput): string {
  return `${{ USER: "人员", ROLE: "角色", DEPARTMENT: "部门" }[grant.subjectType]} · ${subjectLabels[`${grant.subjectType}:${grant.subjectId}`] ?? grant.subjectId}`;
}
async function loadTrialAttachments(): Promise<void> {
  attachments.value = []; trial.attachmentRefs = [];
  if (!trial.sessionId) return;
  const sessionId = trial.sessionId;
  const identity = auth.identityRevision;
  try { const items = await listChatAttachments(sessionId); if (trial.sessionId === sessionId && identity === auth.identityRevision) attachments.value = items; }
  catch (caught) { if (trial.sessionId === sessionId && identity === auth.identityRevision) detailError.value = skillError(caught); }
}
async function startTrial(): Promise<void> {
  if (!selectedVersion.value) return;
  if (selectedVersion.value.version.adapter_kind === "verified_report" && (!trialAnalysisReady.value || !trialAnalysis.value)) return;
  const pin = selectedVersion.value.version.skill_pin;
  const identity = auth.identityRevision;
  const request = { skillPin: pin, sessionId: trial.sessionId, message: trial.message,
    attachmentRefs: [...trial.attachmentRefs], outputFormats: [trial.outputFormat], idempotencyKey: crypto.randomUUID(),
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
}
function closeDrawer(): void { drawer.value = null; ++detailRequest; detailError.value = ""; }
function onDrawerKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") { event.stopPropagation(); closeDrawer(); }
  if (event.key !== "Tab") return;
  const controls = [...(drawerRef.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]') ?? [])].filter(item => item.getClientRects().length);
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
watch(() => selectedVersion.value?.version.skill_pin.content_hash, () => { trialAnalysis.value = null; trialAnalysisReady.value = false; });
watch(() => auth.identityRevision, () => {
  ++requestId; ++detailRequest; ++subjectRequest;
  entries.value = []; selected.value = null; runs.value = []; currentTrial.value = null;
  attachments.value = []; grantDraft.value = []; subjectOptions.value = []; drawer.value = null;
  for (const key of Object.keys(subjectLabels)) delete subjectLabels[key];
  if (auth.hasCapability("system.runtime.read")) void load();
});
onMounted(() => { void load(); void sessions.ensureHydrated().then(() => { trial.sessionId = sessions.activeDialogueSessionId; }); });
onBeforeUnmount(() => { ++requestId; ++detailRequest; ++subjectRequest; });
</script>

<template>
  <div class="managed-skills-page">
    <div :inert="drawer !== null">
      <ConsolePageHeader crumb="平台配置 / 企业技能" title="企业技能" subtitle="管理技能版本、可用范围与运行结果。员工在智能对话中输入 / 选择已授权技能。">
        <template #actions>
          <ConsoleRefreshButton :loading="loading" @refresh="load" />
          <button class="primary" type="button" :disabled="!canWrite" :title="!canWrite ? '需要平台管理权限' : ''" @click="drawer = 'import'; detailError = ''"><Plus :size="16" />导入或登记</button>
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
      <aside ref="drawerRef" class="workspace-drawer skill-drawer" role="dialog" aria-modal="true" aria-labelledby="skill-drawer-title" tabindex="-1" @keydown="onDrawerKeydown">
        <header class="workspace-drawer-header"><div><h2 id="skill-drawer-title">{{ drawer === 'import' ? '导入或登记技能' : selected?.versions[0]?.version.display_name ?? '技能详情' }}</h2><small v-if="selected && drawer === 'detail'">{{ selected.skill.skill_id }}</small></div><button class="workspace-drawer-close" type="button" aria-label="关闭技能详情" @click="closeDrawer"><X :size="18" /></button></header>
        <div class="drawer-body">
          <p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
          <form v-if="drawer === 'import'" class="form" @submit.prevent="importSkill">
            <label>接入方式<AppSelect v-model="source" aria-label="接入方式" :options="[{value:'official',label:'官方办公能力'},{value:'github',label:'GitHub 技能目录'},{value:'zip',label:'ZIP 技能包'}]" /></label>
            <template v-if="source === 'official'"><label>初始办公适配器<AppSelect v-model="officialKind" aria-label="初始办公适配器" :options="kindOptions" /></label><p class="muted">登记企业模板与对应资源。其他技能也可通过 GitHub 或 ZIP 导入，完成适配、兼容检查、试运行和授权后再开放使用。</p></template>
            <template v-else-if="source === 'github'"><label>公开仓库<input v-model="github.repository" required placeholder="owner/repository"></label><label>分支、标签或 Commit<input v-model="github.ref" required></label><label>技能目录<input v-model="github.directory" required placeholder="skills/example-skill"></label><p class="muted">导入会固定到具体 Commit，保存目录资源与许可证。</p></template>
            <template v-else><label class="upload"><FileUp :size="22" /><span>{{ zip?.name ?? '选择 ZIP 技能包' }}</span><input type="file" accept=".zip,application/zip" required @change="zip = ($event.target as HTMLInputElement).files?.[0] ?? null"></label><p class="muted">最多 128 个文件、10 MB。导入时只检查内容，不执行包内脚本。</p></template>
            <button class="primary" type="submit" :disabled="busy">{{ busy ? '正在处理…' : '导入并检查内容' }}</button>
          </form>
          <p v-else-if="!selected" class="empty" role="status">正在读取技能详情…</p>
          <template v-else>
            <nav class="tabs" aria-label="技能详情分区"><button v-for="tab in [{id:'version',label:'版本与操作'},{id:'grants',label:'开放范围'},{id:'runs',label:'运行记录'}]" :key="tab.id" type="button" :aria-pressed="activeTab === tab.id" @click="activeTab = tab.id">{{ tab.label }}</button></nav>
            <section v-if="activeTab === 'version' && selectedVersion" class="form">
              <label>查看版本<AppSelect v-model="versionRevision" :options="selected.versions.map(v => ({value:v.version.skill_pin.revision,label:`${v.version.skill_pin.skill_version} · ${statusLabels[v.state.status]}`}))" /></label>
              <p>{{ selectedVersion.version.description }}</p>
              <div class="badges"><StatusBadge :tone="selectedVersion.state.compatibility === 'ready' ? 'success' : 'warning'">{{ compatibilityLabels[selectedVersion.state.compatibility] }}</StatusBadge><StatusBadge>{{ statusLabels[selectedVersion.state.status] }}</StatusBadge></div>
              <ul v-if="selectedVersion.state.reason_codes.length" class="reasons"><li v-for="code in selectedVersion.state.reason_codes" :key="code">{{ skillReason(code) }}</li></ul>
              <dl class="metadata"><dt>来源</dt><dd>{{ { dsh_official:'官方能力与企业模板', github:'GitHub', zip:'ZIP' }[selectedVersion.version.origin] }}</dd><dt>许可证</dt><dd>{{ selectedVersion.version.inspection.license ?? '未提供' }}</dd><dt>资源</dt><dd>{{ selectedVersion.version.inspection.files.length }} 个文件</dd><dt>试运行</dt><dd>{{ trialPassed ? '已验证成功' : selectedVersion.state.trial_run_id ? '查看运行记录' : '尚未试运行' }}</dd></dl>
              <details><summary>版本与来源标识</summary><dl class="metadata"><dt>内容摘要</dt><dd class="mono">{{ selectedVersion.version.skill_pin.content_hash }}</dd><dt v-if="selectedVersion.version.inspection.source_commit">Commit</dt><dd v-if="selectedVersion.version.inspection.source_commit" class="mono">{{ selectedVersion.version.inspection.source_commit }}</dd><dt>SDK / 运行时</dt><dd>{{ selectedVersion.version.sdk_version ?? '—' }} / {{ selectedVersion.version.runtime_version ?? '—' }}</dd></dl></details>
              <div class="actions"><button type="button" class="ghost" :disabled="busy || !canWrite" @click="perform(() => api.check(selectedVersion!.version.skill_pin, selectedVersion!.state.revision), '兼容检查已更新。')">检查兼容性</button><button type="button" class="primary" :disabled="busy || !canWrite || selectedVersion.state.compatibility !== 'ready' || !trialPassed" @click="perform(() => api.publish(selectedVersion!.version.skill_pin, selected!.skill.revision, selectedVersion!.state.revision), '该版本已发布；员工访问仍以授权范围为准。')">发布此版本</button><button v-if="selected.skill.enabled" type="button" class="ghost" :disabled="busy || !canWrite" @click="perform(() => api.disable(selected!.skill.skill_id, selected!.skill.revision), '技能已停用。')">停用技能</button></div>
              <p v-if="!trialPassed" class="muted">发布需要当前版本兼容且试运行成功。已发布版本的内容不能直接修改。</p>
              <section v-if="selectedVersion.version.adapter_kind === 'unadapted'" class="inset form"><h3>绑定受控能力</h3><AppSelect v-model="adapterKind" :options="kindOptions" /><button class="ghost" type="button" :disabled="!canWrite || busy" @click="perform(() => api.bindAdapter(selectedVersion!.version.skill_pin, adapterKind), '已生成绑定能力的新版本，请重新检查。')">生成适配版本</button></section>
              <form v-else class="inset form" @submit.prevent="startTrial">
                <h3>试运行</h3>
                <label>我的对话会话<AppSelect v-model="trial.sessionId" aria-label="我的对话会话" :disabled="busy" :options="sessionOptions" placeholder="先在智能对话创建会话" /></label>
                <HistoricalAnalysisPicker v-if="selectedVersion.version.adapter_kind === 'verified_report'" :key="selectedVersion.version.skill_pin.content_hash" v-model="trialAnalysis" :disabled="busy" @ready="trialAnalysisReady = $event" />
                <label>测试要求<textarea v-model="trial.message" required rows="4" maxlength="16000" :disabled="busy" /></label>
                <fieldset v-if="attachments.length"><legend>该会话已授权附件</legend><label v-for="file in attachments" :key="file.attachment_ref" class="checkbox"><input v-model="trial.attachmentRefs" type="checkbox" :value="file.attachment_ref">{{ file.file_name }}</label></fieldset>
                <label>输出格式<AppSelect v-model="trial.outputFormat" aria-label="试运行输出格式" :disabled="busy" :options="[{value:'docx',label:'Word · DOCX'},{value:'pptx',label:'演示文稿 · PPTX'},{value:'xlsx',label:'电子表格 · XLSX'}]" /></label>
                <button type="submit" class="ghost" :disabled="busy || !canWrite || !trial.sessionId || selectedVersion.state.compatibility !== 'ready' || (selectedVersion.version.adapter_kind === 'verified_report' && !trialAnalysisReady)">开始试运行</button>
                <p class="muted">首轮请使用明确标记的合成资料。附件可先在所选对话中上传。</p>
              </form>
              <SkillRunPanel v-if="currentTrial" :run-id="currentTrial.run_id" :session-id="currentTrial.session_id" :initial-run="currentTrial" @updated="onTrialUpdated" />
            </section>
            <section v-else-if="activeTab === 'grants'" class="form">
              <h3>谁可以使用</h3><p class="muted">满足任意一条有效授权即可使用该技能；资料访问仍按各自的数据权限检查。</p>
              <p v-if="!canGrant" class="muted">当前账号只有查看权限。</p>
              <ul class="grants"><li v-for="(grant,index) in grantDraft" :key="`${grant.subjectType}:${grant.subjectId}`"><div><strong>{{ grantLabel(grant) }}</strong><small>{{ grant.active ? '已启用' : '未启用' }} · {{ grant.validUntil ? `截止 ${formatDateTime24(grant.validUntil)}` : '长期有效' }}</small></div><button class="icon-btn" type="button" :disabled="!canGrant || busy" :aria-label="`移除授权 ${grantLabel(grant)}`" @click="grantDraft.splice(index,1)"><X :size="16" /></button></li></ul>
              <p v-if="!grantDraft.length" class="muted">尚未授权。发布不会自动向全体员工开放。</p>
              <template v-if="canGrant"><div class="inset form"><label>授权对象<AppSelect v-model="grantType" :options="[{value:'USER',label:'指定人员'},{value:'ROLE',label:'角色'},{value:'DEPARTMENT',label:'部门'}]" /></label><div v-if="grantType === 'USER'" class="search-subject"><input v-model="grantSearch" aria-label="搜索授权人员" placeholder="按姓名、账号或邮箱搜索" @keydown.enter.prevent="loadSubjects"><button type="button" class="ghost" @click="loadSubjects">搜索</button></div><p v-if="subjectError" class="error" role="alert">{{ subjectError }}</p><AppSelect v-model="grantSubject" :options="subjectOptions" placeholder="选择对象" aria-label="选择授权对象" /><label>到期时间（本地时间，可不填）<input v-model="grantUntil" type="datetime-local"></label><button class="ghost" type="button" :disabled="!grantSubject" @click="addGrant">加入授权列表</button></div><button class="primary" type="button" :disabled="busy" @click="perform(() => api.grants(selected!.skill.skill_id, selected!.skill.revision, grantDraft), '技能使用授权已更新。')">保存开放范围</button></template>
            </section>
            <section v-else-if="activeTab === 'runs'" class="form"><div class="section-heading"><h3>最近运行</h3><ConsoleRefreshButton :disabled="busy" :loading="busy" label="刷新记录" @refresh="openSkill(selected.skill.skill_id, true)" /></div><p v-if="!runs.length" class="muted">尚无运行记录。</p><article v-for="run in runs" :key="run.run_id" class="run-summary"><div><strong>{{ run.mode === 'trial' ? '管理员试运行' : '员工执行' }} · {{ run.skill_pin.skill_version }}</strong><small>{{ formatDateTime24(run.created_at) }}</small></div><StatusBadge :tone="run.status === 'succeeded' ? 'success' : run.status === 'failed' || run.status === 'timed_out' ? 'danger' : 'neutral'">{{ skillRunLabels[run.status] }}</StatusBadge><p v-if="run.error_code" class="error">{{ skillReason(run.error_code) }}</p><details><summary>追踪标识</summary><p class="mono">{{ run.trace_id }}</p></details></article></section>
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
.metadata { display:grid; grid-template-columns:100px minmax(0,1fr); gap:9px 12px; margin:0; font-size:var(--text-caption); }dt { color:var(--c-text-muted); }dd { margin:0; overflow-wrap:anywhere; }.mono { font-family:var(--font-mono,monospace); overflow-wrap:anywhere; font-size:var(--text-caption); }summary { cursor:pointer; color:var(--c-brand-link); font-size:var(--text-caption); }details[open] summary { margin-bottom:12px; }.inset { padding:18px; border:1px solid var(--c-border); background:var(--c-surface-2); border-radius:12px; }.upload { display:grid; justify-items:start; border:1px dashed var(--c-border-strong); padding:24px; border-radius:12px; }.upload input { width:100%; }.grants { list-style:none; padding:0; margin:0; }.grants li { display:flex; justify-content:space-between; gap:12px; border-bottom:1px solid var(--c-border); padding:12px 0; }.grants small,.run-summary small { display:block; color:var(--c-text-muted); margin-top:5px; }.search-subject input { flex:1; }.run-summary { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; border:1px solid var(--c-border); border-radius:10px; padding:15px; }.run-summary > p,.run-summary details { width:100%; }.section-heading { justify-content:space-between; }.reasons { margin:0; padding-left:18px; color:var(--c-warning); line-height:1.7; }fieldset { border:1px solid var(--c-border); border-radius:8px; }.form .checkbox { display:flex; align-items:center; gap:8px; margin:7px 0; }
@media(max-width:700px) { .catalog { padding:14px; }.toolbar .search { max-width:none; flex-basis:100%; }.skill-drawer { top:12px; right:10px; bottom:12px; width:calc(100vw - 20px); }.drawer-body { padding:16px; }.metadata { grid-template-columns:86px minmax(0,1fr); } }
</style>
