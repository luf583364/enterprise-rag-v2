<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { Check, KeyRound, Pencil, Plus, RefreshCw, Search, ShieldCheck, UserRound, UserX, X } from "@lucide/vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import { useAuthStore } from "@/stores/auth";
import type { CreateUserInput, IdentityUser, UpdateUserInput, UserRole } from "@/types/identity";

const auth = useAuthStore();
const users = ref<IdentityUser[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const notice = ref("");
const searchText = ref("");
const statusFilter = ref<"all" | "active" | "inactive">("all");
const editorOpen = ref(false);
const editing = ref<IdentityUser | null>(null);
const resetTarget = ref<IdentityUser | null>(null);
const resetPassword = ref("");

const form = reactive<CreateUserInput>({ username: "", display_name: "", password: "", role: "viewer", email: "", department: "" });
const roleLabels: Record<UserRole, string> = { admin: "系统管理员", analyst: "分析人员", viewer: "只读用户" };
const filteredUsers = computed(() => {
  const keyword = searchText.value.trim().toLocaleLowerCase();
  return users.value.filter((user) => {
    const matchesStatus = statusFilter.value === "all" || (statusFilter.value === "active" ? user.is_active : !user.is_active);
    const haystack = [user.username, user.display_name, user.department, user.email].filter(Boolean).join(" ").toLocaleLowerCase();
    return matchesStatus && (!keyword || haystack.includes(keyword));
  });
});
const activeCount = computed(() => users.value.filter((user) => user.is_active).length);
const adminCount = computed(() => users.value.filter((user) => user.is_active && user.role === "admin").length);
const lockedCount = computed(() => users.value.filter((user) => isLocked(user)).length);
const canSave = computed(() => form.display_name.trim().length > 0 && (editing.value !== null || (form.username.trim().length >= 3 && form.password.length >= 10)) && !saving.value);

onMounted(loadUsers);

async function loadUsers(): Promise<void> {
  loading.value = true; error.value = "";
  try { users.value = await identityApi.listUsers(); }
  catch (caught) { error.value = messageFor(caught); }
  finally { loading.value = false; }
}

function openCreate(): void {
  editing.value = null;
  Object.assign(form, { username: "", display_name: "", password: "", role: "viewer", email: "", department: "" });
  editorOpen.value = true; error.value = "";
}

function openEdit(user: IdentityUser): void {
  editing.value = user;
  Object.assign(form, { username: user.username, display_name: user.display_name, password: "", role: user.role, email: user.email ?? "", department: user.department ?? "" });
  editorOpen.value = true; error.value = "";
}

async function saveUser(): Promise<void> {
  if (!canSave.value) return;
  saving.value = true; error.value = "";
  try {
    if (editing.value) {
      const payload: UpdateUserInput = { display_name: form.display_name.trim(), role: form.role, email: emptyToNull(form.email), department: emptyToNull(form.department) };
      await identityApi.updateUser(editing.value.user_id, payload);
      notice.value = "人员信息已更新。";
    } else {
      await identityApi.createUser({ ...form, username: form.username.trim(), display_name: form.display_name.trim(), email: emptyToNull(form.email), department: emptyToNull(form.department) });
      notice.value = "人员账号已创建，首次登录需修改临时密码。";
    }
    editorOpen.value = false;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

async function toggleActive(user: IdentityUser): Promise<void> {
  const action = user.is_active ? "停用" : "启用";
  if (!window.confirm(`确认${action}账号“${user.display_name}”吗？`)) return;
  error.value = "";
  try {
    if (user.is_active) await identityApi.deactivateUser(user.user_id);
    else await identityApi.updateUser(user.user_id, { is_active: true });
    notice.value = `账号已${action}。`;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
}

function openReset(user: IdentityUser): void { resetTarget.value = user; resetPassword.value = ""; error.value = ""; }
async function submitReset(): Promise<void> {
  if (!resetTarget.value || resetPassword.value.length < 10) return;
  saving.value = true;
  try {
    await identityApi.resetPassword(resetTarget.value.user_id, resetPassword.value);
    notice.value = "临时密码已重置，该用户的现有会话已失效。";
    resetTarget.value = null;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

function isLocked(user: IdentityUser): boolean { return Boolean(user.locked_until && Date.parse(user.locked_until) > Date.now()); }
function emptyToNull(value?: string | null): string | null { return value?.trim() || null; }
function formatDate(value: string | null): string { return value ? new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "尚未登录"; }
function messageFor(caught: unknown): string { return caught instanceof IdentityApiError ? caught.message : "操作失败，请稍后重试。"; }
</script>

<template>
  <section class="user-page">
    <header class="page-head">
      <div><p class="eyebrow">IDENTITY & ACCESS</p><h1>人员管理</h1><p>账号数据直接写入应用数据库。当前使用 SQLite，后续可通过同一 SQLAlchemy 模型迁移至 MySQL。</p></div>
      <button class="primary" type="button" @click="openCreate"><Plus :size="16" />新增人员</button>
    </header>

    <div class="metrics">
      <article><UserRound :size="18" /><div><span>全部人员</span><strong>{{ users.length }}</strong></div></article>
      <article><Check :size="18" /><div><span>启用账号</span><strong>{{ activeCount }}</strong></div></article>
      <article><ShieldCheck :size="18" /><div><span>管理员</span><strong>{{ adminCount }}</strong></div></article>
      <article :class="{ warning: lockedCount > 0 }"><KeyRound :size="18" /><div><span>临时锁定</span><strong>{{ lockedCount }}</strong></div></article>
    </div>

    <p v-if="notice" class="notice"><Check :size="15" />{{ notice }}<button type="button" @click="notice = ''"><X :size="14" /></button></p>
    <p v-if="error" class="error" role="alert">{{ error }}<button type="button" @click="error = ''"><X :size="14" /></button></p>

    <section class="directory">
      <header class="toolbar">
        <label class="search"><Search :size="16" /><input v-model="searchText" placeholder="搜索姓名、账号、部门或邮箱"></label>
        <AppSelect
          v-model="statusFilter"
          :options="[
            { value: 'all', label: '全部状态' },
            { value: 'active', label: '已启用' },
            { value: 'inactive', label: '已停用' },
          ]"
          size="small"
          aria-label="用户状态"
        />
        <button class="refresh" type="button" :disabled="loading" @click="loadUsers"><RefreshCw :size="15" :class="{ spin: loading }" />刷新</button>
      </header>

      <div class="table-wrap">
        <table>
          <thead><tr><th>人员</th><th>角色</th><th>部门 / 邮箱</th><th>状态</th><th>最近登录</th><th class="actions">操作</th></tr></thead>
          <tbody>
            <tr v-for="user in filteredUsers" :key="user.user_id">
              <td><div class="person"><span class="avatar">{{ (user.display_name || user.username).slice(0, 1).toUpperCase() }}</span><span><strong>{{ user.display_name }}</strong><small>@{{ user.username }}</small></span></div></td>
              <td><span class="role" :class="user.role">{{ roleLabels[user.role] }}</span></td>
              <td><div class="secondary"><span>{{ user.department || "未设置部门" }}</span><small>{{ user.email || "未设置邮箱" }}</small></div></td>
              <td><span class="status" :class="user.is_active ? (isLocked(user) ? 'locked' : 'active') : 'inactive'"><i />{{ user.is_active ? (isLocked(user) ? "已锁定" : "使用中") : "已停用" }}</span><small v-if="user.must_change_password" class="password-flag">待修改初始密码</small></td>
              <td>{{ formatDate(user.last_login_at) }}</td>
              <td class="actions"><button title="编辑" type="button" @click="openEdit(user)"><Pencil :size="15" /></button><button title="重置密码" type="button" @click="openReset(user)"><KeyRound :size="15" /></button><button :title="user.is_active ? '停用' : '启用'" type="button" :disabled="user.user_id === auth.user?.user_id" @click="toggleActive(user)"><UserX :size="15" /></button></td>
            </tr>
            <tr v-if="!loading && filteredUsers.length === 0"><td colspan="6" class="empty">没有符合当前条件的人员。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="editorOpen" class="modal-backdrop" @click.self="editorOpen = false">
      <form class="modal" @submit.prevent="saveUser">
        <header><div><p class="eyebrow">{{ editing ? "EDIT MEMBER" : "NEW MEMBER" }}</p><h2>{{ editing ? "编辑人员" : "新增人员" }}</h2></div><button type="button" @click="editorOpen = false"><X :size="18" /></button></header>
        <div class="form-grid">
          <label><span>登录账号</span><input v-model="form.username" :disabled="Boolean(editing)" autocomplete="off" placeholder="例如 zhangsan"></label>
          <label><span>显示姓名</span><input v-model="form.display_name" placeholder="人员真实姓名"></label>
          <label v-if="!editing" class="wide"><span>临时密码</span><input v-model="form.password" type="password" autocomplete="new-password" placeholder="至少 10 位，首次登录必须修改"></label>
          <label><span>角色</span><AppSelect
            v-model="form.role"
            :options="[
              { value: 'admin', label: '系统管理员' },
              { value: 'analyst', label: '分析人员' },
              { value: 'viewer', label: '只读用户' },
            ]"
            aria-label="角色"
          /></label>
          <label><span>部门</span><input v-model="form.department" placeholder="选填"></label>
          <label class="wide"><span>邮箱</span><input v-model="form.email" type="email" placeholder="选填"></label>
        </div>
        <aside><ShieldCheck :size="16" /><span>管理员可维护账号；分析人员与只读用户的细粒度数据权限将在上线前权限阶段接入。</span></aside>
        <footer><button type="button" class="ghost" @click="editorOpen = false">取消</button><button type="submit" class="primary" :disabled="!canSave">{{ saving ? "正在保存…" : "保存" }}</button></footer>
      </form>
    </div>

    <div v-if="resetTarget" class="modal-backdrop" @click.self="resetTarget = null">
      <form class="modal compact" @submit.prevent="submitReset">
        <header><div><p class="eyebrow">PASSWORD RESET</p><h2>重置 {{ resetTarget.display_name }} 的密码</h2></div><button type="button" @click="resetTarget = null"><X :size="18" /></button></header>
        <p class="modal-copy">提交后，该账号的所有现有登录会话会立即失效，并在下次登录时要求修改临时密码。</p>
        <label><span>新临时密码</span><input v-model="resetPassword" type="password" autocomplete="new-password" placeholder="至少 10 位"></label>
        <footer><button type="button" class="ghost" @click="resetTarget = null">取消</button><button type="submit" class="primary" :disabled="resetPassword.length < 10 || saving">确认重置</button></footer>
      </form>
    </div>
  </section>
</template>

<style scoped>
.user-page { display: grid; gap: 18px; }.page-head { display: flex; align-items: end; justify-content: space-between; gap: 24px; }.page-head h1 { margin: 4px 0 6px; font-family: "Songti SC",serif; font-size: 30px; }.page-head p { margin: 0; color: var(--console-text-secondary); font-size: 13px; }.eyebrow { color: var(--console-primary) !important; font-size: 10px !important; font-weight: 800; letter-spacing: .12em; }.primary,.ghost,.refresh { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 36px; padding: 0 14px; border-radius: 8px; font-weight: 700; }.primary { border: 0; background: var(--console-primary); color: white; }.primary:disabled { opacity: .45; }.ghost,.refresh { border: 1px solid var(--console-border); background: white; color: var(--console-text-secondary); }.metrics { display: grid; grid-template-columns: repeat(4,1fr); gap: 12px; }.metrics article { display: flex; align-items: center; gap: 12px; min-height: 84px; padding: 16px; border: 1px solid var(--console-border); border-radius: 10px; background: white; color: var(--console-primary); box-shadow: var(--console-card-shadow-soft); }.metrics article > div { display: grid; gap: 4px; }.metrics span { color: var(--console-text-secondary); font-size: 12px; }.metrics strong { color: var(--console-text-primary); font-size: 23px; }.metrics .warning { color: var(--console-warning); }.notice,.error { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 12px; border-radius: 8px; font-size: 12px; }.notice { background: var(--console-success-soft); color: var(--console-success); }.error { background: var(--console-danger-soft); color: var(--console-danger); }.notice button,.error button { display: grid; place-items: center; margin-left: auto; border: 0; background: transparent; color: currentColor; }.directory { overflow: hidden; border: 1px solid var(--console-border); border-radius: 10px; background: white; box-shadow: var(--console-card-shadow-soft); }.toolbar { display: flex; gap: 10px; padding: 13px; border-bottom: 1px solid var(--console-border); }.search { display: flex; align-items: center; gap: 8px; flex: 1; max-width: 440px; height: 36px; padding: 0 11px; border: 1px solid var(--console-border); border-radius: 8px; color: var(--console-text-muted); }.search input { flex: 1; border: 0; outline: 0; }.toolbar select,.form-grid select { height: 36px; padding: 0 10px; border: 1px solid var(--console-border); border-radius: 8px; background: white; color: var(--console-text-secondary); }.table-wrap { overflow: auto; }table { width: 100%; border-collapse: collapse; }th { padding: 11px 14px; background: #fbfaf6; color: var(--console-text-muted); font-size: 10px; letter-spacing: .04em; text-align: left; }td { padding: 13px 14px; border-top: 1px solid var(--console-border); color: var(--console-text-secondary); font-size: 12px; }tr:hover td { background: #fdfcf8; }.person { display: flex; align-items: center; gap: 9px; }.person .avatar { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 9px; background: var(--console-primary-soft); color: var(--console-primary); font-weight: 800; }.person > span:last-child,.secondary { display: grid; gap: 2px; }.person strong { color: var(--console-text-primary); }.person small,.secondary small { color: var(--console-text-muted); }.role,.status { display: inline-flex; align-items: center; gap: 6px; min-height: 24px; padding: 0 8px; border-radius: 999px; font-size: 11px; }.role { background: var(--console-neutral-soft); color: var(--console-neutral); }.role.admin { background: var(--console-primary-soft); color: var(--console-primary); }.role.analyst { background: var(--console-info-soft); color: var(--console-info); }.status i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }.status.active { color: var(--console-success); }.status.inactive { color: var(--console-text-muted); }.status.locked { color: var(--console-warning); }.password-flag { display: block; margin-top: 4px; color: var(--console-warning); font-size: 9px; }.actions { text-align: right; white-space: nowrap; }.actions button { display: inline-grid; place-items: center; width: 29px; height: 29px; margin-left: 3px; border: 1px solid transparent; border-radius: 7px; background: transparent; color: var(--console-text-secondary); }.actions button:hover:not(:disabled) { border-color: var(--console-border); background: white; color: var(--console-primary); }.actions button:disabled { opacity: .25; }.empty { height: 120px; text-align: center; }.modal-backdrop { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; padding: 24px; background: rgba(26,28,25,.36); backdrop-filter: blur(3px); }.modal { display: grid; gap: 18px; width: min(620px,100%); max-height: calc(100vh - 48px); overflow: auto; padding: 25px; border: 1px solid rgba(255,255,255,.8); border-radius: 14px; background: white; box-shadow: 0 28px 80px rgba(23,24,22,.24); }.modal.compact { width: min(470px,100%); }.modal header { display: flex; justify-content: space-between; align-items: start; }.modal h2 { margin: 3px 0 0; font-family: "Songti SC",serif; font-size: 22px; }.modal header > button { display: grid; place-items: center; width: 30px; height: 30px; border: 0; border-radius: 7px; background: var(--console-page-bg); color: var(--console-text-secondary); }.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }.form-grid .wide { grid-column: 1 / -1; }.modal label { display: grid; gap: 7px; color: var(--console-text-secondary); font-size: 12px; font-weight: 650; }.modal input { height: 39px; padding: 0 11px; border: 1px solid var(--console-border); border-radius: 8px; outline: 0; }.modal input:focus,.modal select:focus { border-color: var(--console-primary); box-shadow: 0 0 0 3px rgba(47,109,85,.1); }.modal aside { display: flex; gap: 8px; padding: 10px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary); font-size: 11px; line-height: 1.6; }.modal aside svg { flex: none; }.modal footer { display: flex; justify-content: flex-end; gap: 8px; padding-top: 3px; }.modal-copy { margin: 0; color: var(--console-text-secondary); font-size: 12px; line-height: 1.7; }.spin { animation: spin 1s linear infinite; }@keyframes spin { to { transform: rotate(360deg); } }@media (max-width: 1000px) { .metrics { grid-template-columns: repeat(2,1fr); }.page-head { align-items: start; }.form-grid { grid-template-columns: 1fr; }.form-grid .wide { grid-column: auto; } }@media (max-width: 620px) { .metrics { grid-template-columns: 1fr 1fr; }.page-head { display: grid; }.toolbar { flex-wrap: wrap; }.search { flex-basis: 100%; }.user-page { min-width: 760px; } }
</style>
