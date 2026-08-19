<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { Building2, Check, KeyRound, Pencil, Plus, Power, RefreshCw, Search, ShieldCheck, UserRound, UserX, X } from "@lucide/vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import { useAuthStore } from "@/stores/auth";
import type { Department, DepartmentStatus, IdentityUser, UpdateUserInput, UserRole } from "@/types/identity";

interface UserEditorForm {
  username: string;
  display_name: string;
  password: string;
  role: UserRole;
  email: string;
  department_id: string;
}

interface DepartmentEditorForm {
  department_code: string;
  display_name: string;
  status: DepartmentStatus;
}

const auth = useAuthStore();
const users = ref<IdentityUser[]>([]);
const departments = ref<Department[]>([]);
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
const departmentManagerOpen = ref(false);
const departmentEditing = ref<Department | null>(null);
const savingDepartment = ref(false);
const departmentError = ref("");

const form = reactive<UserEditorForm>({ username: "", display_name: "", password: "", role: "viewer", email: "", department_id: "" });
const departmentForm = reactive<DepartmentEditorForm>({ department_code: "", display_name: "", status: "ACTIVE" });
const roleLabels: Record<UserRole, string> = { admin: "系统管理员", analyst: "分析人员", viewer: "只读用户" };
const departmentStatusLabels: Record<Department["status"], string> = { ACTIVE: "使用中", INACTIVE: "已停用" };
const departmentOptions = computed(() => [
  { value: "", label: "未分配主部门" },
  ...departments.value.map((department) => ({
    value: department.department_id,
    label: `${department.department_code} · ${department.display_name}（${departmentStatusLabels[department.status]}）`,
    disabled: department.status !== "ACTIVE",
  })),
]);
const selectedDepartment = computed(() => departments.value.find((department) => department.department_id === form.department_id) ?? null);
const canSaveDepartment = computed(() => departmentForm.department_code.trim().length > 0 && departmentForm.display_name.trim().length > 0 && !savingDepartment.value);
const filteredUsers = computed(() => {
  const keyword = searchText.value.trim().toLocaleLowerCase();
  return users.value.filter((user) => {
    const matchesStatus = statusFilter.value === "all" || (statusFilter.value === "active" ? user.is_active : !user.is_active);
    const haystack = [
      user.username,
      user.display_name,
      user.primary_department?.department_code,
      user.primary_department?.display_name,
      user.department,
      user.email,
    ].filter(Boolean).join(" ").toLocaleLowerCase();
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
  try {
    [users.value, departments.value] = await Promise.all([
      identityApi.listUsers(),
      identityApi.listDepartments(),
    ]);
  }
  catch (caught) { error.value = messageFor(caught); }
  finally { loading.value = false; }
}

function openCreate(): void {
  editing.value = null;
  Object.assign(form, { username: "", display_name: "", password: "", role: "viewer", email: "", department_id: "" });
  editorOpen.value = true; error.value = "";
}

function openEdit(user: IdentityUser): void {
  editing.value = user;
  Object.assign(form, {
    username: user.username,
    display_name: user.display_name,
    password: "",
    role: user.role,
    email: user.email ?? "",
    department_id: user.primary_department_id ?? "",
  });
  editorOpen.value = true; error.value = "";
}

function openDepartmentManager(): void {
  departmentManagerOpen.value = true;
  openCreateDepartment();
}

function openCreateDepartment(): void {
  departmentEditing.value = null;
  Object.assign(departmentForm, { department_code: "", display_name: "", status: "ACTIVE" });
  departmentError.value = "";
}

function openEditDepartment(department: Department): void {
  departmentEditing.value = department;
  Object.assign(departmentForm, {
    department_code: department.department_code,
    display_name: department.display_name,
    status: department.status,
  });
  departmentError.value = "";
}

async function saveDepartment(): Promise<void> {
  if (!canSaveDepartment.value) return;
  savingDepartment.value = true;
  departmentError.value = "";
  try {
    const payload = {
      department_code: departmentForm.department_code.trim(),
      display_name: departmentForm.display_name.trim(),
      status: departmentForm.status,
    };
    if (departmentEditing.value) {
      await identityApi.updateDepartment(departmentEditing.value.department_id, {
        expected_revision: departmentEditing.value.revision,
        ...payload,
      });
      notice.value = "部门信息已更新。";
    } else {
      await identityApi.createDepartment(payload);
      notice.value = "规范部门已创建。";
    }
    [users.value, departments.value] = await Promise.all([
      identityApi.listUsers(),
      identityApi.listDepartments(),
    ]);
    openCreateDepartment();
  } catch (caught) {
    departmentError.value = messageFor(caught);
  } finally {
    savingDepartment.value = false;
  }
}

async function deactivateDepartment(department: Department): Promise<void> {
  if (!window.confirm(`确认停用部门“${department.display_name}”吗？停用后该部门不再参与知识授权。`)) return;
  savingDepartment.value = true;
  departmentError.value = "";
  try {
    await identityApi.updateDepartment(department.department_id, {
      expected_revision: department.revision,
      status: "INACTIVE",
    });
    [users.value, departments.value] = await Promise.all([
      identityApi.listUsers(),
      identityApi.listDepartments(),
    ]);
    openCreateDepartment();
    notice.value = "部门已停用。";
  } catch (caught) {
    departmentError.value = messageFor(caught);
  } finally {
    savingDepartment.value = false;
  }
}

async function saveUser(): Promise<void> {
  if (!canSave.value) return;
  saving.value = true; error.value = "";
  try {
    if (editing.value) {
      const payload: UpdateUserInput = { display_name: form.display_name.trim(), role: form.role, email: emptyToNull(form.email) };
      await identityApi.updateUser(editing.value.user_id, payload);
      await savePrimaryDepartment(editing.value.user_id, editing.value.primary_department_id ?? "");
      notice.value = "人员信息已更新。";
    } else {
      const created = await identityApi.createUser({
        username: form.username.trim(),
        display_name: form.display_name.trim(),
        password: form.password,
        role: form.role,
        email: emptyToNull(form.email),
      });
      if (form.department_id) {
        try {
          await identityApi.setPrimaryDepartment(created.user_id, form.department_id);
        } catch (caught) {
          editorOpen.value = false;
          await loadUsers();
          error.value = `账号已创建，但主部门分配失败：${messageFor(caught)}`;
          return;
        }
      }
      notice.value = "人员账号已创建，首次登录需修改临时密码。";
    }
    editorOpen.value = false;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

async function savePrimaryDepartment(userId: string, originalDepartmentId: string): Promise<void> {
  if (form.department_id === originalDepartmentId) return;
  if (form.department_id) await identityApi.setPrimaryDepartment(userId, form.department_id);
  else await identityApi.clearPrimaryDepartment(userId);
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
      <div class="head-actions">
        <button class="ghost" type="button" @click="openDepartmentManager"><Building2 :size="16" />部门目录</button>
        <button class="primary" type="button" @click="openCreate"><Plus :size="16" />新增人员</button>
      </div>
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
              <td>
                <div v-if="user.primary_department" class="secondary department-cell">
                  <span>{{ user.primary_department.display_name }}</span>
                  <small>{{ user.primary_department.department_code }} · {{ departmentStatusLabels[user.primary_department.status] }}</small>
                  <em>{{ user.email || "未设置邮箱" }}</em>
                </div>
                <div v-else class="secondary department-cell unassigned">
                  <span>未分配</span>
                  <small>暂无主部门</small>
                  <em>{{ user.email || "未设置邮箱" }}</em>
                </div>
              </td>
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
          <label>
            <span>主部门</span>
            <AppSelect
              v-model="form.department_id"
              :options="departmentOptions"
              aria-label="主部门"
              placeholder="选择规范部门"
            />
            <small v-if="selectedDepartment" class="field-help">
              {{ selectedDepartment.department_code }} · {{ departmentStatusLabels[selectedDepartment.status] }}
            </small>
            <small v-else class="field-help">未分配时，用户不会获得部门知识库授权。</small>
          </label>
          <label class="wide"><span>邮箱</span><input v-model="form.email" type="email" placeholder="选填"></label>
        </div>
        <aside><ShieldCheck :size="16" /><span>主部门是知识授权的权威来源，仅管理员可以从规范部门目录中维护。</span></aside>
        <footer><button type="button" class="ghost" @click="editorOpen = false">取消</button><button type="submit" class="primary" :disabled="!canSave">{{ saving ? "正在保存…" : "保存" }}</button></footer>
      </form>
    </div>

    <div v-if="departmentManagerOpen" class="modal-backdrop" @click.self="departmentManagerOpen = false">
      <section class="modal department-modal" aria-label="规范部门目录">
        <header>
          <div><p class="eyebrow">CANONICAL DEPARTMENTS</p><h2>规范部门目录</h2></div>
          <button type="button" @click="departmentManagerOpen = false"><X :size="18" /></button>
        </header>

        <div class="department-workspace">
          <section class="department-list" aria-label="部门列表">
            <div class="department-list-head">
              <div><strong>全部部门</strong><small>{{ departments.length }} 个规范部门</small></div>
              <button class="ghost compact-action" type="button" @click="openCreateDepartment"><Plus :size="14" />新建</button>
            </div>
            <button
              v-for="department in departments"
              :key="department.department_id"
              class="department-row"
              :class="{ selected: departmentEditing?.department_id === department.department_id }"
              type="button"
              @click="openEditDepartment(department)"
            >
              <span class="department-mark"><Building2 :size="16" /></span>
              <span class="department-row-copy">
                <strong>{{ department.display_name }}</strong>
                <small>{{ department.department_code }} · revision {{ department.revision }}</small>
              </span>
              <span class="department-state" :class="department.status.toLocaleLowerCase()">
                {{ departmentStatusLabels[department.status] }}
              </span>
            </button>
            <p v-if="departments.length === 0" class="department-empty">还没有规范部门，请先创建第一个部门。</p>
          </section>

          <form class="department-editor" @submit.prevent="saveDepartment">
            <div>
              <p class="eyebrow">{{ departmentEditing ? "EDIT DEPARTMENT" : "NEW DEPARTMENT" }}</p>
              <h3>{{ departmentEditing ? "编辑部门" : "创建部门" }}</h3>
              <p>部门编码是稳定业务标识，名称用于界面展示。</p>
            </div>
            <label><span>部门编码</span><input v-model="departmentForm.department_code" maxlength="64" placeholder="例如 HR" autocomplete="off"></label>
            <label><span>部门名称</span><input v-model="departmentForm.display_name" maxlength="128" placeholder="例如 人力资源部"></label>
            <label>
              <span>部门状态</span>
              <AppSelect
                v-model="departmentForm.status"
                :options="[
                  { value: 'ACTIVE', label: '使用中' },
                  { value: 'INACTIVE', label: '已停用' },
                ]"
                aria-label="部门状态"
              />
            </label>
            <p v-if="departmentError" class="department-form-error" role="alert">{{ departmentError }}</p>
            <aside><ShieldCheck :size="16" /><span>只有使用中的部门可以作为用户主部门并参与知识库授权。</span></aside>
            <footer>
              <button
                v-if="departmentEditing?.status === 'ACTIVE'"
                class="danger-action"
                type="button"
                :disabled="savingDepartment"
                @click="deactivateDepartment(departmentEditing)"
              >
                <Power :size="14" />停用部门
              </button>
              <button class="primary" type="submit" :disabled="!canSaveDepartment">
                {{ savingDepartment ? "保存中…" : departmentEditing ? "保存部门" : "创建部门" }}
              </button>
            </footer>
          </form>
        </div>
      </section>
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
.department-cell em { color: var(--console-text-muted); font-size: 10px; font-style: normal; }
.department-cell.unassigned > span { color: var(--console-warning); }
.field-help { color: var(--console-text-muted); font-size: 10px; font-weight: 500; line-height: 1.45; }
.head-actions { display: flex; align-items: center; gap: 9px; }
.department-modal { width: min(920px, 100%); }
.department-workspace { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(320px, .9fr); gap: 18px; min-height: 430px; }
.department-list { overflow: auto; max-height: 520px; border: 1px solid var(--console-border); border-radius: 11px; background: #fbfaf6; padding: 9px; }
.department-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 7px 12px; }
.department-list-head > div { display: grid; gap: 3px; }
.department-list-head strong { color: var(--console-text-primary); font-size: 13px; }
.department-list-head small { color: var(--console-text-muted); font-size: 10px; }
.compact-action { min-height: 30px; padding-inline: 10px; font-size: 11px; }
.department-row { display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 11px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: var(--console-text-secondary); text-align: left; }
.department-row:hover,.department-row.selected { border-color: var(--console-border); background: white; }
.department-row.selected { box-shadow: 0 6px 18px rgba(47,109,85,.08); }
.department-mark { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 9px; background: var(--console-primary-soft); color: var(--console-primary); }
.department-row-copy { display: grid; gap: 3px; min-width: 0; }
.department-row-copy strong { overflow: hidden; color: var(--console-text-primary); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.department-row-copy small { color: var(--console-text-muted); font-size: 10px; }
.department-state { min-height: 23px; padding: 4px 8px; border-radius: 999px; font-size: 10px; font-weight: 700; }
.department-state.active { background: var(--console-success-soft); color: var(--console-success); }
.department-state.inactive { background: var(--console-neutral-soft); color: var(--console-text-muted); }
.department-empty { margin: 42px 12px; color: var(--console-text-muted); font-size: 12px; text-align: center; }
.department-editor { display: grid; align-content: start; gap: 14px; padding: 18px; border: 1px solid var(--console-border); border-radius: 11px; background: white; }
.department-editor h3 { margin: 3px 0 0; color: var(--console-text-primary); font-family: "Songti SC",serif; font-size: 20px; }
.department-editor > div > p:last-child { margin: 7px 0 0; color: var(--console-text-muted); font-size: 11px; line-height: 1.6; }
.department-form-error { margin: 0; padding: 9px 10px; border-radius: 8px; background: var(--console-danger-soft); color: var(--console-danger); font-size: 11px; }
.department-editor footer { margin-top: auto; }
.danger-action { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; margin-right: auto; padding: 0 12px; border: 1px solid rgba(183,77,69,.25); border-radius: 8px; background: white; color: var(--console-danger); font-size: 11px; font-weight: 700; }
.danger-action:disabled { opacity: .45; }
@media (max-width: 800px) { .department-workspace { grid-template-columns: 1fr; }.department-list { max-height: 260px; }.head-actions { align-items: stretch; flex-direction: column-reverse; } }
</style>
