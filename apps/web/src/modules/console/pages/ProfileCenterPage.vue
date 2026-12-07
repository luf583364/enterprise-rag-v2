<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { RouterLink } from "vue-router";

import { adminApi } from "@/api/admin";
import { identityApi, IdentityApiError } from "@/api/identity";
import NavigationIcon from "@/components/ui/NavigationIcon.vue";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import RoleBadgeList from "@/modules/console/components/authorization/RoleBadgeList.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { primaryNavigationForCapabilities } from "@/navigation/registry";
import { useAuthStore } from "@/stores/auth";
import type { AdminKb } from "@/types/admin";
import type {
  IdentitySession,
  IdentityUser,
  UserActivity,
  UserPreferences,
} from "@/types/identity";

const auth = useAuthStore();
const ownerRevision = auth.identityRevision;
let disposed = false;
function ownsPage(): boolean {
  return !disposed && auth.isAuthenticated && auth.identityRevision === ownerRevision;
}
const user = ref<IdentityUser | null>(null);
const canQueryKnowledge = computed(() => auth.hasCapability("knowledge.kb.read") && auth.hasCapability("knowledge.query.execute"));
const sections = [
  { id: "capabilities", label: "我的能力", icon: "layers" },
  { id: "profile", label: "资料与偏好", icon: "users" },
  { id: "security", label: "账号安全", icon: "shield" },
  { id: "activity", label: "操作记录", icon: "scroll" },
] as const;
const activeSection = ref<(typeof sections)[number]["id"]>("capabilities");
const capabilityDescriptions = computed<Record<string, string>>(() => ({
  dialogue: canQueryKnowledge.value
    ? auth.hasCapability("business.analytics.execute") ? "围绕企业知识与业务数据提问，查看回答和来源。" : "围绕已授权的企业知识提问，查看回答和来源。"
    : "查询已授权的业务数据，查看分析与结果。",
  knowledge: "浏览知识资源，查看文档与已发布内容。",
  "sales-bi": "查看销售指标、趋势与月度明细。",
  "logistics-bi": "查看物流指标与运输业务分析。",
  "foreign-trade": "查看外贸业务数据与分析结果。",
  exports: auth.hasCapability("report.export") ? "查看报告任务，下载已生成的报告。" : "预览已生成的报告，回看历史版本。",
  "report-schedules": "管理报告计划与执行时间。",
  "report-notifications": "查看报告生成结果与通知。",
  "data-services": "查看数据服务、资源状态与映射关系。",
  operations: "查看运行情况，跟踪请求与问题。",
  organization: "查看人员、角色与资源授权。",
  platform: "查看数据源、查询规则与模型配置。",
}));
const accessReady = computed(() =>
  Boolean(user.value && auth.user?.user_id === user.value.user_id &&
    auth.user.status === "ACTIVE" && auth.accessContext?.status === "ACTIVE" &&
    auth.accessContext.user_id === user.value.user_id),
);
const capabilityGroups = computed(() => {
  if (!accessReady.value) return [];
  return primaryNavigationForCapabilities(auth.capabilities).map((group) => ({
    ...group,
    items: group.items.filter((item) => {
      if (item.id === "home") return false;
      if (item.id === "dialogue") return canQueryKnowledge.value || auth.hasCapability("business.analytics.execute");
      if (item.id === "knowledge") return auth.hasCapability("knowledge.kb.read");
      return true;
    }),
  })).filter((group) => group.items.length > 0);
});

function navigateSection(event: KeyboardEvent, index: number): void {
  let next = index;
  if (event.key === "ArrowRight") next = (index + 1) % sections.length;
  else if (event.key === "ArrowLeft") next = (index + sections.length - 1) % sections.length;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = sections.length - 1;
  else return;
  event.preventDefault();
  activeSection.value = sections[next].id;
  document.getElementById(`profile-tab-${sections[next].id}`)?.focus();
}

const loading = ref(true);
const loadError = ref("");

const profileForm = reactive({
  display_name: "",
  email: "",
  phone: "",
  position: "",
  timezone: "Asia/Shanghai",
  language: "zh-CN",
});
const savingProfile = ref(false);
const profileMessage = ref("");
const profileError = ref("");

const ACTIVITY_PAGE_SIZE = 10;
const ACTIVITY_FETCH_LIMIT = 200;
const activity = ref<UserActivity[]>([]);
const activityPage = ref(1);
const activityError = ref("");

const preferences = ref<UserPreferences | null>(null);
const knowledgeBases = ref<AdminKb[]>([]);
const savingPreference = ref("");
const preferencesError = ref("");

const sessions = ref<IdentitySession[]>([]);
const sessionsError = ref("");
const sessionBusy = ref("");

const passwordForm = reactive({ current: "", next: "", confirm: "" });
const changingPassword = ref(false);
const passwordMessage = ref("");
const passwordError = ref("");
const passwordOpen = ref(false);

const accountStatus = computed(() => {
  if (!user.value) return { text: "-", ok: false };
  if (!user.value.is_active) return { text: "已停用", ok: false };
  if (user.value.locked_until) return { text: "临时锁定", ok: false };
  return { text: "正常", ok: true };
});
const profileDirty = computed(
  () =>
    Boolean(user.value) &&
    (profileForm.display_name !== (user.value?.display_name ?? "") ||
      profileForm.email !== (user.value?.email ?? "") ||
      profileForm.phone !== (user.value?.phone ?? "") ||
      profileForm.position !== (user.value?.position ?? "") ||
      profileForm.timezone !== (user.value?.timezone ?? "Asia/Shanghai") ||
      profileForm.language !== (user.value?.language ?? "zh-CN")),
);
const displayTimezone = computed(() => profileForm.timezone || user.value?.timezone || "Asia/Shanghai");
const otherSessionCount = computed(() => sessions.value.filter((item) => !item.is_current).length);
const canSubmitPassword = computed(
  () =>
    passwordForm.current.length > 0 &&
    passwordForm.next.length >= 10 &&
    passwordForm.next === passwordForm.confirm,
);
const activityTotalPages = computed(() =>
  Math.max(1, Math.ceil(activity.value.length / ACTIVITY_PAGE_SIZE)),
);
const pagedActivity = computed(() => {
  const start = (activityPage.value - 1) * ACTIVITY_PAGE_SIZE;
  return activity.value.slice(start, start + ACTIVITY_PAGE_SIZE);
});

function clearPersonalState(): void {
  user.value = null;
  sessions.value = []; activity.value = []; preferences.value = null; knowledgeBases.value = [];
  Object.assign(profileForm, { display_name: "", email: "", phone: "", position: "", timezone: "Asia/Shanghai", language: "zh-CN" });
  Object.assign(passwordForm, { current: "", next: "", confirm: "" });
  loadError.value = ""; activityError.value = ""; preferencesError.value = ""; sessionsError.value = "";
  profileMessage.value = ""; profileError.value = ""; passwordMessage.value = ""; passwordError.value = "";
  loading.value = false; savingProfile.value = false; changingPassword.value = false;
  savingPreference.value = ""; sessionBusy.value = ""; passwordOpen.value = false;
}
watch(() => auth.identityRevision, clearPersonalState, { flush: "sync" });
onBeforeUnmount(() => { disposed = true; clearPersonalState(); });
onMounted(load);

async function load(): Promise<void> {
  if (!ownsPage()) return;
  loading.value = true;
  loadError.value = "";
  try {
    const current = await identityApi.me();
    if (!ownsPage()) return;
    applyUser(current);
    await Promise.all([loadSessions(), loadPreferences(), loadKnowledgeBases(), loadActivity()]);
  } catch (error) {
    if (!ownsPage()) return;
    loadError.value = error instanceof Error ? error.message : "加载账号信息失败。";
  } finally {
    if (ownsPage()) loading.value = false;
  }
}

async function loadActivity(): Promise<void> {
  if (!ownsPage()) return;
  activityError.value = "";
  try {
    const result = await identityApi.listOwnActivity(ACTIVITY_FETCH_LIMIT);
    if (!ownsPage()) return;
    activity.value = result;
    activityPage.value = 1;
  } catch (error) {
    if (!ownsPage()) return;
    activity.value = [];
    activityPage.value = 1;
    activityError.value = error instanceof Error ? error.message : "加载操作记录失败。";
  }
}

async function loadPreferences(): Promise<void> {
  if (!ownsPage()) return;
  preferencesError.value = "";
  try {
    const result = await identityApi.getOwnPreferences();
    if (ownsPage()) preferences.value = result;
  } catch (error) {
    if (!ownsPage()) return;
    preferencesError.value = error instanceof Error ? error.message : "加载偏好设置失败。";
  }
}

async function loadKnowledgeBases(): Promise<void> {
  if (!ownsPage()) return;
  // The default-KB picker needs real options; an empty list degrades the select
  // to "不设置" rather than inventing knowledge bases that do not exist.
  try {
    const result = await adminApi.listKbs(auth.normalizedApiKey);
    if (ownsPage()) knowledgeBases.value = result;
  } catch {
    if (ownsPage()) knowledgeBases.value = [];
  }
}

async function savePreference(field: string, value: unknown): Promise<void> {
  if (!ownsPage() || savingPreference.value) return;
  savingPreference.value = field;
  preferencesError.value = "";
  try {
    const result = await identityApi.updateOwnPreferences({ [field]: value });
    if (!ownsPage()) return;
    preferences.value = result;
    await loadActivity();
  } catch (error) {
    if (!ownsPage()) return;
    preferencesError.value = error instanceof Error ? error.message : "保存偏好设置失败。";
    await loadPreferences();
  } finally {
    if (ownsPage()) savingPreference.value = "";
  }
}

async function loadSessions(): Promise<void> {
  if (!ownsPage()) return;
  sessionsError.value = "";
  try {
    const result = await identityApi.listOwnSessions();
    if (ownsPage()) sessions.value = result;
  } catch (error) {
    if (!ownsPage()) return;
    sessions.value = [];
    sessionsError.value = error instanceof Error ? error.message : "加载登录会话失败。";
  }
}

async function revokeSession(session: IdentitySession): Promise<void> {
  if (!ownsPage() || sessionBusy.value) return;
  sessionBusy.value = session.session_id;
  try {
    await identityApi.revokeOwnSession(session.session_id);
    if (!ownsPage()) return;
    if (session.is_current) {
      auth.clearSession();
      return;
    }
    await loadSessions();
  } catch (error) {
    if (!ownsPage()) return;
    sessionsError.value = error instanceof Error ? error.message : "注销会话失败。";
  } finally {
    if (ownsPage()) sessionBusy.value = "";
  }
}

async function revokeOtherSessions(): Promise<void> {
  if (!ownsPage() || sessionBusy.value || otherSessionCount.value === 0) return;
  sessionBusy.value = "others";
  try {
    await identityApi.revokeOtherSessions();
    await loadSessions();
  } catch (error) {
    if (!ownsPage()) return;
    sessionsError.value = error instanceof Error ? error.message : "注销其他会话失败。";
  } finally {
    if (ownsPage()) sessionBusy.value = "";
  }
}

function applyUser(next: IdentityUser): void {
  user.value = next;
  profileForm.display_name = next.display_name;
  profileForm.email = next.email ?? "";
  profileForm.phone = next.phone ?? "";
  profileForm.position = next.position ?? "";
  profileForm.timezone = next.timezone;
  profileForm.language = next.language;
}

async function saveProfile(): Promise<void> {
  if (!ownsPage() || !profileDirty.value || savingProfile.value) return;
  savingProfile.value = true;
  profileMessage.value = "";
  profileError.value = "";
  try {
    const updated = await identityApi.updateOwnProfile({
      display_name: profileForm.display_name.trim(),
      email: profileForm.email.trim() || null,
      phone: profileForm.phone.trim() || null,
      position: profileForm.position.trim() || null,
      timezone: profileForm.timezone,
      language: profileForm.language,
    });
    if (!ownsPage()) return;
    applyUser(updated);
    await auth.initialize(true);
    if (!ownsPage()) return;
    await loadActivity();
    if (!ownsPage()) return;
    profileMessage.value = "资料已保存。";
  } catch (error) {
    if (!ownsPage()) return;
    profileError.value =
      error instanceof IdentityApiError && error.status === 403
        ? "该字段不允许自助修改，请联系管理员。"
        : error instanceof Error
          ? error.message
          : "保存失败。";
  } finally {
    if (ownsPage()) savingProfile.value = false;
  }
}

function resetProfile(): void {
  if (user.value) applyUser(user.value);
  profileMessage.value = "";
  profileError.value = "";
}

function changeActivityPage(delta: number): void {
  activityPage.value = Math.min(
    activityTotalPages.value,
    Math.max(1, activityPage.value + delta),
  );
}

function togglePasswordForm(): void {
  passwordOpen.value = !passwordOpen.value;
  passwordMessage.value = "";
  passwordError.value = "";
  passwordForm.current = "";
  passwordForm.next = "";
  passwordForm.confirm = "";
}

async function submitPassword(): Promise<void> {
  if (!ownsPage() || !canSubmitPassword.value || changingPassword.value) return;
  changingPassword.value = true;
  passwordMessage.value = "";
  passwordError.value = "";
  try {
    await identityApi.changePassword(passwordForm.current, passwordForm.next);
    if (!ownsPage()) return;
    // The backend revokes every session on success, so this tab is signed out
    // too — tell the user before the next request 401s on them.
    passwordMessage.value = "密码已修改，所有会话已失效，请重新登录。";
    passwordForm.current = "";
    passwordForm.next = "";
    passwordForm.confirm = "";
    auth.clearSession();
  } catch (error) {
    if (!ownsPage()) return;
    passwordError.value =
      error instanceof IdentityApiError && error.status === 401
        ? "当前密码不正确。"
        : error instanceof Error
          ? error.message
          : "修改密码失败。";
  } finally {
    if (ownsPage()) changingPassword.value = false;
  }
}

function formatTime(value: string | null): string {
  if (!value) return "从未登录";
  const normalized = value.includes("T") ? value : value.replace(" ", "T");
  const source = /(Z|[+-]\d{2}:\d{2})$/i.test(normalized) ? normalized : `${normalized}Z`;
  const date = new Date(source);
  if (Number.isNaN(date.getTime())) return value.slice(0, 19).replace("T", " ");

  try {
    return formatDateParts(date, displayTimezone.value);
  } catch {
    return formatDateParts(date, "Asia/Shanghai");
  }
}

function formatDateParts(date: Date, timeZone: string): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("zh-CN", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(date)
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, part.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`;
}
</script>

<template>
  <div class="profile-page">
    <ConsolePageHeader
      title="个人中心"
      subtitle="了解你的工作能力，管理个人资料与账号安全。"
    />

    <section v-if="loading" class="state-panel">加载账号信息...</section>
    <section v-else-if="loadError" class="state-panel error">
      <strong>账号信息加载失败</strong>
      <span>{{ loadError }}</span>
      <ConsoleRefreshButton :loading="loading" label="重试" @refresh="load" />
    </section>

    <template v-else-if="user">
      <section
        v-if="user.must_change_password"
        class="state-panel warn"
      >
        <strong>请尽快修改初始密码</strong>
        <span>该账号仍在使用管理员设置的初始密码，修改后方可保障账号安全。</span>
        <button class="ghost-btn" type="button" @click="activeSection = 'security'; passwordOpen = true">前往修改密码</button>
      </section>

      <section class="profile-hero">
        <div class="avatar-block">
          <div class="avatar" aria-hidden="true">{{ (user.display_name || user.username).slice(0, 1).toUpperCase() }}</div>
        </div>
        <div class="profile-copy">
          <div class="identity-heading">
            <h2>{{ user.display_name || user.username }}</h2>
            <RoleBadgeList v-if="accessReady" :roles="auth.accessContext?.roles ?? []" />
            <StatusBadge :tone="accountStatus.ok ? 'success' : 'warning'">{{ accountStatus.text }}</StatusBadge>
          </div>
          <p class="identity-caption">@{{ user.username }}<span v-if="user.position"> · {{ user.position }}</span></p>
          <dl>
            <div>
              <dt>部门</dt>
              <dd v-if="user.primary_department" class="department-summary">
                <span>{{ user.primary_department.display_name }}</span>
                <small>{{ user.primary_department.department_code }} · {{ user.primary_department.status === "ACTIVE" ? "使用中" : "已停用" }}</small>
              </dd>
              <dd v-else>未分配</dd>
            </div>
            <div><dt>邮箱</dt><dd>{{ user.email || "未设置邮箱" }}</dd></div>
            <div><dt>最后登录时间</dt><dd>{{ formatTime(user.last_login_at) }}</dd></div>
          </dl>
        </div>
        <button class="ghost-btn" type="button" @click="activeSection = 'profile'">编辑资料</button>
      </section>

      <div class="profile-tabs" role="tablist" aria-label="个人中心分区">
        <button
          v-for="(section, index) in sections" :id="`profile-tab-${section.id}`" :key="section.id"
          type="button" role="tab" :aria-selected="activeSection === section.id"
          :aria-controls="`profile-panel-${section.id}`" :tabindex="activeSection === section.id ? 0 : -1"
          @click="activeSection = section.id" @keydown="navigateSection($event, index)"
        >
          <ConsoleIcon :name="section.icon" :size="17" />{{ section.label }}
        </button>
      </div>

      <section v-show="activeSection === 'capabilities'" id="profile-panel-capabilities" class="capabilities-panel" role="tabpanel" aria-labelledby="profile-tab-capabilities" tabindex="0">
        <header class="section-heading">
          <div><h3>你的工作能力</h3><p>从已授权的功能开始，进入对应工作空间。</p></div>
          <span class="scope-note"><ConsoleIcon name="shield-check" :size="15" />具体数据范围以资源授权为准</span>
        </header>
        <div v-if="!accessReady" class="state-panel" role="status">
          <strong>暂时无法确认可用能力</strong>
          <span>权限信息尚未就绪，请重试。</span>
          <ConsoleRefreshButton :disabled="auth.loading" :loading="auth.loading" label="重新加载权限" @refresh="auth.initialize(true)" />
        </div>
        <template v-else>
          <section v-for="group in capabilityGroups" :key="group.id" class="capability-group" :aria-label="group.title">
            <div class="capability-group-heading"><h4>{{ group.title }}</h4><span>{{ group.items.length }} 个入口</span></div>
            <div class="capability-list">
              <article v-for="item in group.items" :key="item.id" class="capability-item">
                <RouterLink :to="item.to" class="capability-link">
                  <span class="capability-icon"><NavigationIcon :icon="item.icon" :active="true" :playing="false" /></span>
                  <span class="capability-copy"><strong>{{ item.label }}</strong><span>{{ capabilityDescriptions[item.id] }}</span></span>
                  <ConsoleIcon class="capability-arrow" name="chevron-right" :size="16" />
                </RouterLink>
                <div v-if="item.children" class="capability-children">
                  <RouterLink v-for="child in item.children" :key="child.id" :to="child.to">{{ child.label }}</RouterLink>
                </div>
              </article>
            </div>
          </section>
          <div v-if="!capabilityGroups.length" class="state-panel"><strong>暂未开通工作能力</strong><span>请联系管理员确认角色与资源授权；个人资料和安全设置仍可使用。</span></div>
        </template>
      </section>

      <section v-show="activeSection === 'profile'" id="profile-panel-profile" class="settings-grid" role="tabpanel" aria-labelledby="profile-tab-profile" tabindex="0">
        <article class="settings-card profile-form">
          <header class="section-heading"><div><h3>基本资料</h3><p>更新联系信息，方便团队认识你。</p></div></header>
          <div class="profile-fields">
            <label><span>用户名</span><input :value="user.username" disabled></label>
            <label><span>角色</span><input :value="accessReady ? auth.accessContext?.roles.map(role => role.name).join('、') || '无有效角色' : '权限信息未就绪'" disabled></label>
            <label><span>姓名</span><input v-model="profileForm.display_name" maxlength="128"></label>
            <label><span>手机号</span><input v-model="profileForm.phone" maxlength="32" placeholder="13800000000"></label>
            <label><span>邮箱</span><input v-model="profileForm.email" type="email" maxlength="254" placeholder="name@company.com"></label>
            <label><span>职位</span><input v-model="profileForm.position" maxlength="128" placeholder="平台负责人"></label>
            <label>
              <span>部门</span>
              <input
                :value="user.primary_department ? `${user.primary_department.department_code} · ${user.primary_department.display_name}` : '未分配'"
                disabled
              >
            </label>
            <label>
              <span>时区</span>
              <AppSelect
                v-model="profileForm.timezone"
                :options="[
                  { value: 'Asia/Shanghai', label: '(UTC+08:00) 北京 / 上海' },
                  { value: 'Asia/Tokyo', label: '(UTC+09:00) 东京、首尔' },
                  { value: 'Asia/Singapore', label: '(UTC+08:00) 新加坡' },
                  { value: 'Europe/London', label: '(UTC+00:00) 伦敦' },
                  { value: 'America/New_York', label: '(UTC-05:00) 纽约' },
                  { value: 'UTC', label: '(UTC+00:00) 协调世界时' },
                ]"
                aria-label="时区"
              />
            </label>
            <label>
              <span>语言</span>
              <AppSelect
                v-model="profileForm.language"
                :options="[
                  { value: 'zh-CN', label: '简体中文' },
                  { value: 'en-US', label: 'English' },
                ]"
                aria-label="语言"
              />
            </label>
          </div>
          <p class="form-hint">用户名、角色与部门由管理员维护，如需变更请联系管理员。</p>
          <p v-if="profileMessage" class="form-ok" role="status">{{ profileMessage }}</p>
          <p v-if="profileError" class="form-error" role="alert">{{ profileError }}</p>
          <div class="form-actions">
            <button
              v-if="profileDirty"
              class="ghost-btn"
              type="button"
              :disabled="savingProfile"
              @click="resetProfile"
            >
              撤销
            </button>
            <button
              class="save-btn"
              type="button"
              :disabled="!profileDirty || savingProfile"
              @click="saveProfile"
            >
              {{ savingProfile ? "保存中..." : "保存更改" }}
            </button>
          </div>
        </article>

        <article class="settings-card preferences-card">
          <header class="section-heading"><div><h3>偏好设置</h3><p>每项修改单独保存到当前账号。</p></div></header>
          <template v-if="preferences">
            <label><span>默认知识库</span><AppSelect :model-value="preferences.default_kb_id ?? ''" :options="[{ value: '', label: '不设置' }, ...knowledgeBases.map((kb) => ({ value: kb.kb_id, label: kb.name }))]" :disabled="savingPreference !== ''" aria-label="默认知识库" @update:model-value="savePreference('default_kb_id', String($event) || null)" /></label>
            <label><span>每页显示数量</span><AppSelect :model-value="preferences.page_size" :options="[10, 20, 50, 100].map((size) => ({ value: size, label: `${size} 条` }))" :disabled="savingPreference !== ''" aria-label="每页显示数量" @update:model-value="savePreference('page_size', Number($event))" /></label>
            <div class="setting-row">
              <div><strong>逐步显示回答</strong><p>保存对话流式输出偏好。</p></div>
              <button class="switch-btn" type="button" role="switch" aria-label="SSE 流式输出" :aria-checked="preferences.streaming_output" :disabled="savingPreference !== ''" @click="savePreference('streaming_output', !preferences.streaming_output)"><span class="switch" :class="{ on: preferences.streaming_output }" aria-hidden="true" /></button>
            </div>
            <p v-if="preferences.updated_at" class="form-hint">上次保存 {{ formatTime(preferences.updated_at) }}</p>
            <p v-else class="form-hint">当前为系统默认偏好。</p>
          </template>
          <div v-if="preferencesError" class="preference-error" role="alert"><p class="form-error">{{ preferencesError }}</p><ConsoleRefreshButton v-if="!preferences" label="重试" @refresh="loadPreferences" /></div>
        </article>
      </section>

      <section v-show="activeSection === 'security'" id="profile-panel-security" role="tabpanel" aria-labelledby="profile-tab-security" tabindex="0">
        <article class="settings-card security-card">
          <header class="section-heading"><div><h3>账号安全</h3><p>管理密码与登录设备，及时注销不再使用的会话。</p></div></header>
          <dl class="security-summary">
            <div><dt>账号创建时间</dt><dd>{{ user.created_at ? formatTime(user.created_at).slice(0, 10) : '未记录' }}</dd></div>
            <div><dt>登录失败次数</dt><dd>{{ user.failed_login_count }} <small>连续失败将临时锁定</small></dd></div>
            <div><dt>账号 ID</dt><dd class="account-id">{{ user.user_id }}</dd></div>
          </dl>
          <div class="setting-row">
            <div>
              <strong>修改密码</strong>
              <p>定期更新密码有助于保护账户安全</p>
            </div>
            <button class="ghost-btn" type="button" @click="togglePasswordForm">
              {{ passwordOpen ? "取消" : "修改密码" }}
            </button>
          </div>

          <div v-if="passwordOpen" class="password-form">
            <label><span>当前密码</span><input v-model="passwordForm.current" type="password" autocomplete="current-password"></label>
            <label><span>新密码</span><input v-model="passwordForm.next" type="password" autocomplete="new-password" placeholder="至少 10 位"></label>
            <label><span>确认新密码</span><input v-model="passwordForm.confirm" type="password" autocomplete="new-password"></label>
            <p v-if="passwordForm.next && passwordForm.next.length < 10" class="form-hint">新密码至少 10 位。</p>
            <p v-else-if="passwordForm.confirm && passwordForm.next !== passwordForm.confirm" class="form-hint">两次输入的新密码不一致。</p>
            <p class="form-hint">修改成功后当前会话与其他设备会话将全部失效，需要重新登录。</p>
            <p v-if="passwordMessage" class="form-ok">{{ passwordMessage }}</p>
            <p v-if="passwordError" class="form-error">{{ passwordError }}</p>
            <button
              class="save-btn"
              type="button"
              :disabled="!canSubmitPassword || changingPassword"
              @click="submitPassword"
            >
              {{ changingPassword ? "提交中..." : "确认修改" }}
            </button>
          </div>

          <div class="setting-row">
            <div>
              <strong>登录会话</strong>
              <p>共 {{ sessions.length }} 个有效会话；密码修改后全部失效</p>
            </div>
            <button
              class="ghost-btn"
              type="button"
              :disabled="otherSessionCount === 0 || sessionBusy !== ''"
              @click="revokeOtherSessions"
            >
              {{ sessionBusy === "others" ? "注销中..." : `注销其他 ${otherSessionCount} 个` }}
            </button>
          </div>

          <p v-if="sessionsError" class="form-error">{{ sessionsError }}</p>

          <ul class="session-list">
            <li v-for="item in sessions" :key="item.session_id">
              <div>
                <strong>
                  {{ item.is_current ? "当前会话" : `会话 ${item.session_id.slice(0, 8)}` }}
                  <StatusBadge v-if="item.is_current" tone="success">本机</StatusBadge>
                </strong>
                <p>
                  登录于 {{ formatTime(item.created_at) }} ·
                  最近活跃 {{ formatTime(item.last_seen_at) }} ·
                  过期于 {{ formatTime(item.expires_at) }}
                </p>
              </div>
              <button
                class="ghost-btn"
                type="button"
                :disabled="sessionBusy !== ''"
                @click="revokeSession(item)"
              >
                {{ sessionBusy === item.session_id ? "注销中..." : item.is_current ? "退出登录" : "注销" }}
              </button>
            </li>
            <li v-if="!sessions.length && !sessionsError" class="session-empty">暂无有效会话记录。</li>
          </ul>
        </article>
      </section>

      <section v-show="activeSection === 'activity'" id="profile-panel-activity" class="lower-grid" role="tabpanel" aria-labelledby="profile-tab-activity" tabindex="0">
        <article class="settings-card operation-card">
          <header>
            <div>
              <h3>最近操作记录</h3>
              <p v-if="activity.length" class="operation-summary">
                最近 {{ activity.length }} 条记录，每页 10 条。第 {{ activityPage }} / {{ activityTotalPages }} 页
              </p>
            </div>
            <ConsoleRefreshButton @refresh="loadActivity" />
          </header>
          <p v-if="activityError" class="form-error">{{ activityError }}</p>
          <template v-else-if="activity.length">
            <div class="activity-table-scroll" role="region" aria-label="最近操作记录表格" tabindex="0">
              <table>
                <colgroup>
                  <col class="activity-detail-col">
                  <col class="activity-module-col">
                  <col class="activity-time-col">
                  <col class="activity-outcome-col">
                  <col class="activity-ip-col">
                </colgroup>
                <thead>
                  <tr>
                    <th>操作内容</th>
                    <th>模块</th>
                    <th>时间</th>
                    <th>结果</th>
                    <th>IP 地址</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in pagedActivity" :key="row.activity_id">
                    <td>{{ row.detail || row.action }}</td>
                    <td>{{ row.module }}</td>
                    <td class="nowrap-cell">{{ formatTime(row.created_at) }}</td>
                    <td :class="row.outcome === 'ok' ? 'ok' : 'denied'">
                      {{ row.outcome === "ok" ? "成功" : "拒绝" }}
                    </td>
                    <td class="nowrap-cell">{{ row.ip_address || "-" }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="activity.length > ACTIVITY_PAGE_SIZE" class="operation-pagination">
              <button
                class="ghost-btn compact-btn"
                type="button"
                :disabled="activityPage === 1"
                @click="changeActivityPage(-1)"
              >
                上一页
              </button>
              <span>第 {{ activityPage }} / {{ activityTotalPages }} 页</span>
              <button
                class="ghost-btn compact-btn"
                type="button"
                :disabled="activityPage === activityTotalPages"
                @click="changeActivityPage(1)"
              >
                下一页
              </button>
            </div>
          </template>
          <p v-else class="form-hint">暂无操作记录。</p>
        </article>
      </section>
    </template>
  </div>
</template>

<style scoped>
.profile-page {
  display: grid;
  gap: var(--console-section-gap);
  width: 100%;
  max-width: 1440px;
  margin: 0 auto;
  min-width: 0;
}

.profile-hero,
.settings-card {
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}

.profile-hero {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 24px;
  align-items: center;
  padding: 22px 26px;
}

.avatar-block {
  display: grid;
  justify-items: center;
  gap: 8px;
}

.avatar {
  display: grid;
  place-items: center;
  width: 72px;
  height: 72px;
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--console-primary-ink);
  font-size: 29px;
  font-weight: var(--weight-semibold);
}

h2,
h3 {
  margin: 0;
  color: var(--console-text-primary);
}

h2 {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 26px;
}

h3 {
  margin-bottom: 16px;
  font-size: var(--text-chat);
}

.profile-copy dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 1fr);
  gap: 18px;
  margin: 18px 0 0;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  margin: 5px 0 0;
  font-weight: var(--weight-semibold);
}

.department-summary {
  display: grid;
  gap: 3px;
}

.department-summary small {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-medium);
}

.ok {
  color: var(--console-success);
}

.denied {
  color: var(--console-danger);
}

.ghost-btn,
.save-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  height: 34px;
  border: var(--border-width) solid var(--console-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--console-text-primary);
  padding: 0 14px;
  font-weight: var(--weight-semibold);
  line-height: 1;
  white-space: nowrap;
}

.compact-btn {
  min-width: 64px;
}

.save-btn {
  width: fit-content;
  max-width: 100%;
  border: 0;
  background: var(--console-primary);
  color: var(--c-on-brand);
  justify-self: center;
}

.ghost-btn:disabled,
.save-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.state-panel {
  display: grid;
  gap: 8px;
  place-items: center;
  padding: 24px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  text-align: center;
}

.state-panel.error {
  color: var(--console-danger);
}

.state-panel.warn {
  color: var(--c-warning);
  background: var(--c-warning-soft);
  border-color: var(--c-warning);
}

.form-actions {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  margin-top: 20px;
}

.form-actions .save-btn {
  width: auto;
  min-width: 160px;
}

.form-hint {
  margin: 0;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.form-ok {
  margin: 0;
  color: var(--console-success);
  font-size: var(--text-label);
}

.form-error {
  margin: 0;
  color: var(--console-danger);
  font-size: var(--text-label);
}

.switch-btn {
  padding: 0;
  background: none;
  border: 0;
  cursor: pointer;
}

.switch-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.session-list {
  display: grid;
  gap: 8px;
  margin: 12px 0 0;
  padding: 0;
  list-style: none;
}

.session-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  background: var(--c-surface-2);
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
}

.session-list li > div {
  min-width: 0;
}

.session-list strong {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--console-text-primary);
  font-size: var(--text-label);
}

.session-list p {
  margin: 4px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.session-list .ghost-btn {
  flex: 0 0 auto;
  min-width: 76px;
}

.session-empty {
  justify-content: center;
  color: var(--console-text-muted);
  font-size: var(--text-label);
}

.password-form {
  display: grid;
  gap: 10px;
  margin-top: 12px;
  padding: 14px;
  background: var(--c-surface-2);
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
}

.settings-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(280px, 1fr);
  align-items: start;
  gap: var(--console-section-gap);
}

.lower-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--console-section-gap);
}

.settings-card {
  min-width: 0;
  padding: 24px;
}

label {
  display: grid;
  grid-template-columns: 90px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

label span {
  color: var(--console-text-secondary);
  font-size: var(--text-label);
}

input {
  width: 100%;
  box-sizing: border-box;
  min-width: 0;
  height: 38px;
}

select {
  width: 100%;
  box-sizing: border-box;
  min-width: 0;
  height: 38px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 7px;
  background: var(--c-surface-2);
  color: var(--console-text-primary);
  padding: 0 10px;
}

.setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 58px;
}

.setting-row > div {
  min-width: 0;
}

.setting-row .ghost-btn {
  flex: 0 0 auto;
}

.setting-row + .setting-row {
  border-top: var(--border-width) solid var(--console-border);
}

.setting-row strong {
  display: block;
  font-size: var(--text-body);
}

.setting-row p {
  margin: 5px 0 0;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}

.switch {
  display: block;
  position: relative;
  flex: none;
  width: 34px;
  height: 18px;
  border-radius: 999px;
  background: var(--c-border-strong);
}

.switch::after {
  content: "";
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 999px;
  background: var(--c-surface);
}

.switch.on {
  background: var(--console-primary);
}

.switch.on::after {
  left: 18px;
}

.operation-card header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.operation-card header h3 {
  margin-bottom: 0;
}

.operation-summary {
  margin: 5px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  line-height: 1.5;
}

.operation-card a {
  color: var(--console-primary-ink);
  font-size: var(--text-label);
  text-decoration: none;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-label);
  table-layout: fixed;
}

th,
td {
  border-bottom: var(--border-width) solid var(--console-border);
  padding: 10px 12px;
  text-align: left;
  vertical-align: middle;
}

th {
  color: var(--console-text-secondary);
  background: var(--c-surface-2);
}

td {
  overflow-wrap: anywhere;
}

.activity-detail-col {
  width: 38%;
}

.activity-module-col {
  width: 14%;
}

.activity-time-col {
  width: 22%;
}

.activity-outcome-col {
  width: 10%;
}

.activity-ip-col {
  width: 16%;
}

.nowrap-cell {
  white-space: nowrap;
}

.operation-pagination {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 14px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.profile-page :deep(.page-header) { margin-bottom: 4px; }
.profile-copy { min-width: 0; }
.identity-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.identity-caption { margin: 6px 0 0; color: var(--console-text-secondary); font-size: var(--text-label); }
dd { overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.profile-hero > .ghost-btn { align-self: start; }
.profile-tabs { display: flex; gap: 24px; border-bottom: var(--border-width) solid var(--console-border); overflow-x: auto; }
.profile-tabs button { display: inline-flex; flex: 0 0 auto; align-items: center; gap: 8px; padding: 14px 4px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--console-text-secondary); font: inherit; font-weight: var(--weight-medium); cursor: pointer; }
.profile-tabs button[aria-selected="true"] { border-bottom-color: var(--console-primary); color: var(--console-primary-ink); font-weight: var(--weight-semibold); }
.profile-page :is(button, a, [tabindex="0"]):focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
.section-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 20px; }
.section-heading h3 { margin: 0; }
.section-heading p { margin: 6px 0 0; color: var(--console-text-secondary); font-size: var(--text-label); line-height: 1.6; }
.scope-note { display: inline-flex; align-items: center; gap: 6px; color: var(--console-text-muted); font-size: var(--text-caption); }
.capabilities-panel { padding: 12px 0; min-width: 0; }
.capability-group + .capability-group { margin-top: 24px; }
.capability-group-heading { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.capability-group-heading h4 { margin: 0; font-size: var(--text-label); font-weight: var(--weight-semibold); color: var(--console-text-secondary); }
.capability-group-heading > span { font-size: var(--text-caption); color: var(--console-text-muted); }
.capability-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.capability-item { min-width: 0; border: var(--border-width) solid var(--console-border); border-radius: 12px; background: var(--console-card-bg); }
.capability-link { display: flex; gap: 14px; align-items: center; padding: 18px; color: var(--console-text-primary); text-decoration: none; border-radius: 12px; }
.capability-icon { display: grid; place-items: center; flex: 0 0 38px; height: 38px; border-radius: 10px; color: var(--console-primary-ink); background: var(--console-primary-soft); }
.capability-copy { display: grid; gap: 6px; min-width: 0; flex: 1; }
.capability-copy strong { font-size: var(--text-body); font-weight: var(--weight-semibold); }
.capability-copy > span { font-size: var(--text-label); color: var(--console-text-secondary); line-height: 1.6; }
.capability-arrow { flex: none; color: var(--console-text-muted); }
.capability-children { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0 18px 16px 70px; }
.capability-children a { color: var(--console-primary-ink); font-size: var(--text-caption); text-underline-offset: 4px; }
.capability-link:hover, .ghost-btn:hover:not(:disabled) { background: var(--c-surface-2); }
.profile-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 20px; }
.profile-fields label { grid-template-columns: minmax(0, 1fr); gap: 8px; margin: 0; }
.profile-fields label:last-child { align-self: start; }
.preferences-card label { grid-template-columns: 100px minmax(0, 1fr); }
.preferences-card .form-hint { margin-top: 16px; }
.preference-error { display: grid; justify-items: start; gap: 12px; margin-top: 12px; }
.security-summary { display: grid; grid-template-columns: 1fr 1fr 1.5fr; gap: 20px; padding: 16px 0 24px; margin: 0 0 8px; border-bottom: var(--border-width) solid var(--console-border); }
.security-summary small { display: block; margin-top: 4px; color: var(--console-text-muted); font-size: var(--text-caption); font-weight: var(--weight-regular); }
.account-id { font-size: var(--text-label); }
.security-card .password-form { max-width: 600px; margin-bottom: 20px; }
.activity-table-scroll { overflow-x: auto; }
.activity-table-scroll table { min-width: 700px; }
.profile-tabs button:hover { color: var(--console-primary-ink); }
@media (max-width: 1100px) {
  .settings-grid { grid-template-columns: minmax(0, 1fr); }
  .profile-hero { gap: 18px; padding: 22px; }
  .profile-copy dl { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 700px) {
  .profile-hero { grid-template-columns: auto minmax(0, 1fr); padding: 18px; align-items: start; }
  .profile-hero > .ghost-btn { grid-column: 2; justify-self: start; }
  .avatar { width: 48px; height: 48px; font-size: 22px; }
  h2 { font-size: 22px; }
  .profile-copy dl, .profile-fields, .capability-list, .security-summary { grid-template-columns: minmax(0, 1fr); }
  .profile-tabs { gap: 16px; }
  .profile-tabs button { font-size: var(--text-label); }
  .settings-card { padding: 18px; }
  .session-list li, .setting-row { align-items: flex-start; flex-wrap: wrap; padding-block: 12px; }
  .security-card .password-form label { grid-template-columns: minmax(0, 1fr); }
  .operation-pagination { justify-content: center; }
}
</style>
