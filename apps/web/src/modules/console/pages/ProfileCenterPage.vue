<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";

import { adminApi } from "@/api/admin";
import { identityApi, IdentityApiError } from "@/api/identity";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { useAuthStore } from "@/stores/auth";
import type { AdminKb } from "@/types/admin";
import type {
  IdentitySession,
  IdentityUser,
  UserActivity,
  UserPreferences,
} from "@/types/identity";

const ROLE_LABELS: Record<string, string> = {
  admin: "超级管理员",
  analyst: "分析人员",
  viewer: "只读用户",
};

const auth = useAuthStore();
const user = ref<IdentityUser | null>(null);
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

const roleLabel = computed(() => (user.value ? ROLE_LABELS[user.value.role] ?? user.value.role : "-"));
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

onMounted(load);

async function load(): Promise<void> {
  loading.value = true;
  loadError.value = "";
  try {
    const current = await identityApi.me();
    applyUser(current);
    await Promise.all([loadSessions(), loadPreferences(), loadKnowledgeBases(), loadActivity()]);
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : "加载账号信息失败。";
  } finally {
    loading.value = false;
  }
}

async function loadActivity(): Promise<void> {
  activityError.value = "";
  try {
    activity.value = await identityApi.listOwnActivity(ACTIVITY_FETCH_LIMIT);
    activityPage.value = 1;
  } catch (error) {
    activity.value = [];
    activityPage.value = 1;
    activityError.value = error instanceof Error ? error.message : "加载操作记录失败。";
  }
}

async function loadPreferences(): Promise<void> {
  preferencesError.value = "";
  try {
    preferences.value = await identityApi.getOwnPreferences();
  } catch (error) {
    preferencesError.value = error instanceof Error ? error.message : "加载偏好设置失败。";
  }
}

async function loadKnowledgeBases(): Promise<void> {
  // The default-KB picker needs real options; an empty list degrades the select
  // to "不设置" rather than inventing knowledge bases that do not exist.
  try {
    knowledgeBases.value = await adminApi.listKbs(auth.normalizedApiKey);
  } catch {
    knowledgeBases.value = [];
  }
}

async function savePreference(field: string, value: unknown): Promise<void> {
  if (savingPreference.value) return;
  savingPreference.value = field;
  preferencesError.value = "";
  try {
    preferences.value = await identityApi.updateOwnPreferences({ [field]: value });
    await loadActivity();
  } catch (error) {
    preferencesError.value = error instanceof Error ? error.message : "保存偏好设置失败。";
    await loadPreferences();
  } finally {
    savingPreference.value = "";
  }
}

async function loadSessions(): Promise<void> {
  sessionsError.value = "";
  try {
    sessions.value = await identityApi.listOwnSessions();
  } catch (error) {
    sessions.value = [];
    sessionsError.value = error instanceof Error ? error.message : "加载登录会话失败。";
  }
}

async function revokeSession(session: IdentitySession): Promise<void> {
  if (sessionBusy.value) return;
  sessionBusy.value = session.session_id;
  try {
    await identityApi.revokeOwnSession(session.session_id);
    if (session.is_current) {
      auth.clearSession();
      return;
    }
    await loadSessions();
  } catch (error) {
    sessionsError.value = error instanceof Error ? error.message : "注销会话失败。";
  } finally {
    sessionBusy.value = "";
  }
}

async function revokeOtherSessions(): Promise<void> {
  if (sessionBusy.value || otherSessionCount.value === 0) return;
  sessionBusy.value = "others";
  try {
    await identityApi.revokeOtherSessions();
    await loadSessions();
  } catch (error) {
    sessionsError.value = error instanceof Error ? error.message : "注销其他会话失败。";
  } finally {
    sessionBusy.value = "";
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
  if (!profileDirty.value || savingProfile.value) return;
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
    applyUser(updated);
    await auth.initialize(true);
    await loadActivity();
    profileMessage.value = "资料已保存。";
  } catch (error) {
    profileError.value =
      error instanceof IdentityApiError && error.status === 403
        ? "该字段不允许自助修改，请联系管理员。"
        : error instanceof Error
          ? error.message
          : "保存失败。";
  } finally {
    savingProfile.value = false;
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
  if (!canSubmitPassword.value || changingPassword.value) return;
  changingPassword.value = true;
  passwordMessage.value = "";
  passwordError.value = "";
  try {
    await identityApi.changePassword(passwordForm.current, passwordForm.next);
    // The backend revokes every session on success, so this tab is signed out
    // too — tell the user before the next request 401s on them.
    passwordMessage.value = "密码已修改，所有会话已失效，请重新登录。";
    passwordForm.current = "";
    passwordForm.next = "";
    passwordForm.confirm = "";
    auth.clearSession();
  } catch (error) {
    passwordError.value =
      error instanceof IdentityApiError && error.status === 401
        ? "当前密码不正确。"
        : error instanceof Error
          ? error.message
          : "修改密码失败。";
  } finally {
    changingPassword.value = false;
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
      subtitle="管理您的个人信息、账号安全、偏好设置与通知设置。"
    />

    <section v-if="loading" class="state-panel">加载账号信息...</section>
    <section v-else-if="loadError" class="state-panel error">
      <strong>账号信息加载失败</strong>
      <span>{{ loadError }}</span>
      <button class="ghost-btn" type="button" @click="load">重试</button>
    </section>

    <template v-else-if="user">
      <section
        v-if="user.must_change_password"
        class="state-panel warn"
      >
        <strong>请尽快修改初始密码</strong>
        <span>该账号仍在使用管理员设置的初始密码，修改后方可保障账号安全。</span>
      </section>

      <section class="profile-hero">
        <div class="avatar-block">
          <div class="avatar">{{ user.display_name.slice(0, 1) }}</div>
          <StatusBadge tone="success">在线</StatusBadge>
        </div>
        <div class="profile-copy">
          <div>
            <h2>{{ user.username }} <StatusBadge tone="info">{{ roleLabel }}</StatusBadge></h2>
          </div>
          <dl>
            <div><dt>姓名</dt><dd>{{ user.display_name }}</dd></div>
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
            <div>
              <dt>账号状态</dt>
              <dd :class="{ ok: accountStatus.ok }">{{ accountStatus.text }}</dd>
            </div>
          </dl>
        </div>
      </section>

      <section class="metric-grid">
        <MetricCard icon="shield" label="账号角色" :value="roleLabel" :delta="`账号 ID ${user.user_id.slice(0, 8)}`" tone="purple" />
        <MetricCard icon="gauge" label="账号状态" :value="accountStatus.text" :delta="user.is_active ? '启用中' : '已停用'" :tone="accountStatus.ok ? 'success' : 'warning'" />
        <MetricCard icon="bell" label="登录失败次数" :value="String(user.failed_login_count)" delta="连续失败将临时锁定" :tone="user.failed_login_count > 0 ? 'warning' : 'blue'" />
        <MetricCard icon="database" label="账号创建时间" :value="formatTime(user.created_at).slice(0, 10)" delta="由管理员创建" tone="blue" />
      </section>

      <section class="settings-grid">
        <article class="settings-card profile-form">
          <h3>基本资料</h3>
          <label><span>用户名</span><input :value="user.username" disabled></label>
          <label><span>角色</span><input :value="roleLabel" disabled></label>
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
                { value: 'Asia/Shanghai', label: '(UTC+08:00) 北京、重庆、香港特别行政区、乌鲁木齐' },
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
          <p class="form-hint">用户名、角色与部门由管理员维护，如需变更请在人员管理中处理。</p>
          <p v-if="profileMessage" class="form-ok">{{ profileMessage }}</p>
          <p v-if="profileError" class="form-error">{{ profileError }}</p>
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

        <article class="settings-card">
          <h3>安全设置</h3>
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

        <article v-if="preferences" class="settings-card">
          <h3>偏好设置</h3>
          <label>
            <span>默认知识库</span>
            <AppSelect
              :model-value="preferences.default_kb_id ?? ''"
              :options="[
                { value: '', label: '不设置' },
                ...knowledgeBases.map((kb) => ({ value: kb.kb_id, label: kb.name })),
              ]"
              :disabled="savingPreference !== ''"
              aria-label="默认知识库"
              @update:model-value="savePreference('default_kb_id', String($event) || null)"
            />
          </label>
          <label>
            <span>每页显示数量</span>
            <AppSelect
              :model-value="preferences.page_size"
              :options="[10, 20, 50, 100].map((size) => ({ value: size, label: `${size} 条` }))"
              :disabled="savingPreference !== ''"
              aria-label="每页显示数量"
              @update:model-value="savePreference('page_size', Number($event))"
            />
          </label>
          <div class="setting-row">
            <div>
              <strong>SSE 流式输出</strong>
              <p>启用 SSE 流式输出，获得更快响应</p>
            </div>
            <button
              class="switch-btn"
              type="button"
              role="switch"
              aria-label="SSE 流式输出"
              :aria-checked="preferences.streaming_output"
              :disabled="savingPreference !== ''"
              @click="savePreference('streaming_output', !preferences.streaming_output)"
            >
              <span class="switch" :class="{ on: preferences.streaming_output }" aria-hidden="true" />
            </button>
          </div>
          <p v-if="preferencesError" class="form-error">{{ preferencesError }}</p>
          <p v-else-if="preferences.updated_at" class="form-hint">
            偏好已保存于 {{ formatTime(preferences.updated_at) }}，随账号生效。
          </p>
          <p v-else class="form-hint">偏好尚未保存过，当前为系统默认值。</p>
        </article>
      </section>

      <section class="lower-grid">
        <article class="settings-card operation-card">
          <header>
            <div>
              <h3>最近操作记录</h3>
              <p v-if="activity.length" class="operation-summary">
                每页 10 条，当前显示第 {{ activityPage }} / {{ activityTotalPages }} 页，共 {{ activity.length }} 条
              </p>
            </div>
            <button class="ghost-btn compact-btn" type="button" @click="loadActivity">刷新</button>
          </header>
          <p v-if="activityError" class="form-error">{{ activityError }}</p>
          <template v-else-if="activity.length">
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
}

.profile-hero,
.settings-card {
  border: 1px solid var(--console-border);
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
  background: linear-gradient(145deg, #dceee6, #f4f8f4);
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
  grid-template-columns: 1fr 1.2fr 1.1fr 1.8fr 0.8fr;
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
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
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
  width: 260px;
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
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  text-align: center;
}

.state-panel.error {
  color: var(--console-danger);
}

.state-panel.warn {
  color: #8a5a00;
  background: #fffaf1;
  border-color: #e3c989;
}

.form-actions {
  display: flex;
  gap: 10px;
  justify-content: center;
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
  background: #fbfaf5;
  border: 1px solid var(--console-border);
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
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
}

.settings-grid {
  display: grid;
  grid-template-columns: 1.05fr 1fr 1.05fr;
  gap: var(--console-section-gap);
}

.lower-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--console-section-gap);
}

.settings-card {
  padding: 20px;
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

input,
select {
  width: 100%;
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 7px;
  background: #fbfaf7;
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
  border-top: 1px solid var(--console-border);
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
  background: #d9d2c1;
}

.switch::after {
  content: "";
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 999px;
  background: #fff;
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
  border-bottom: 1px solid var(--console-border);
  padding: 10px 12px;
  text-align: left;
  vertical-align: middle;
}

th {
  color: var(--console-text-secondary);
  background: #fbfaf5;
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

@media (max-width: 1360px) {
  .settings-grid,
  .lower-grid {
    grid-template-columns: 1fr;
  }

  .profile-copy dl,
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
