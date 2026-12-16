<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { SlidersHorizontal, X } from "@lucide/vue";
import { useQueryGrantStatus } from "@/composables/useQueryGrantStatus";
import { databaseAccessApi, type DatabaseGrant, type DatabaseSource } from "@/api/databaseAccess";
import { identityApi, IdentityApiError } from "@/api/identity";
import type { Department, UserDirectoryItem } from "@/types/identity";
import { useAuthStore } from "@/stores/auth";
import AppSelect from "@/components/ui/AppSelect.vue";
import GrantExpirySelect from "./authorization/GrantExpirySelect.vue";
import { useQueryGrantFields } from "./authorization/useQueryGrantFields";

const auth = useAuthStore();
const canRead = computed(() => auth.hasCapability("authorization.grant.read"));
const canManage = computed(() => auth.hasCapability("authorization.grant.manage"));
const sources = ref<DatabaseSource[]>([]);
const selected = ref("");
const grants = ref<DatabaseGrant[]>([]);
const { activeGrants, statusName } = useQueryGrantStatus(grants);
const settingsDialog = ref<HTMLDialogElement>();
const showRecords = ref(false);
const departments = ref<Department[]>([]);
const users = ref<UserDirectoryItem[]>([]);
const subjectType = ref<"DEPARTMENT" | "USER">("DEPARTMENT");
const subjectId = ref("");
const query = ref("");
const { reason, customReason, reasonOptions, grantReason, until, validity, validityOptions, hasValidity, resetValidity, resolveExpiry }
  = useQueryGrantFields(subjectType);
const loading = ref(false);
const saving = ref(false);
const findingUsers = ref(false);
const error = ref("");
const notice = ref("");
let loadGeneration = 0;
let userGeneration = 0;
const canSave = computed(() => canManage.value && !loading.value && !saving.value
  && selectedSourceEnabled.value
  && Boolean(selected.value && subjectId.value && grantReason.value.length >= 3)
  && hasValidity.value);
const selectedSourceEnabled = computed(() => sources.value.find(source => source.source_id === selected.value)?.status === "enabled");
const sourceOptions = computed(() => sources.value.map(source => ({
  value: source.source_id,
  label: `${source.display_name} · ${source.source_kind === "query_connection" ? "数据库查询" : "业务分析"}${source.status !== "enabled" ? " · 暂不可用" : ""}`,
})));
const subjectTypeOptions = [
  { value: "DEPARTMENT", label: "部门" },
  { value: "USER", label: "个人" },
];
const subjectOptions = computed(() => subjectType.value === "DEPARTMENT"
  ? departments.value.map(department => ({ value: department.department_id, label: department.display_name }))
  : users.value.map(user => ({ value: user.user_id, label: `${user.display_name}（${user.username}）` })));

onMounted(async () => {
  if (!canRead.value) return;
  try {
    sources.value = await databaseAccessApi.sources();
    selected.value = sources.value[0]?.source_id ?? "";
    if (auth.hasCapability("identity.department.read")) {
      departments.value = (await identityApi.listDepartments()).filter(item => item.status === "ACTIVE");
    }
  } catch (caught) { error.value = message(caught); }
});
watch(selected, () => { void loadGrants(); });
watch(subjectType, () => {
  subjectId.value = "";
  userGeneration++;
  findingUsers.value = false;
});

async function loadGrants() {
  const generation = ++loadGeneration;
  const source = selected.value;
  grants.value = [];
  if (!source) { loading.value = false; return; }
  loading.value = true;
  error.value = "";
  try {
    const result = await databaseAccessApi.grants(source);
    if (generation === loadGeneration) grants.value = result;
  } catch (caught) {
    if (generation === loadGeneration) error.value = message(caught);
  } finally {
    if (generation === loadGeneration) loading.value = false;
  }
}

function openSettings() {
  if (!canRead.value || !selected.value || saving.value) return;
  error.value = "";
  notice.value = "";
  subjectType.value = "DEPARTMENT";
  subjectId.value = "";
  query.value = "";
  reason.value = "";
  customReason.value = "";
  resetValidity();
  showRecords.value = !canManage.value || !selectedSourceEnabled.value;
  settingsDialog.value?.showModal();
}

function cancelSettings() {
  if (saving.value) return;
  userGeneration++;
  findingUsers.value = false;
  error.value = "";
  notice.value = "";
  settingsDialog.value?.close();
}

async function findUsers() {
  if (!auth.hasCapability("identity.user.read")) return;
  const generation = ++userGeneration;
  findingUsers.value = true;
  subjectId.value = "";
  try {
    const result = await identityApi.listUsers({ status: "ACTIVE", query: query.value, pageSize: 100 });
    if (generation !== userGeneration) return;
    users.value = result.items;
    notice.value = result.total > result.items.length ? "搜索结果较多，请输入更完整的姓名或账号。" : "";
  } catch (caught) {
    if (generation === userGeneration) error.value = message(caught);
  } finally { if (generation === userGeneration) findingUsers.value = false; }
}

async function saveGrant() {
  if (!canSave.value) return;
  const expiry = resolveExpiry();
  if ("error" in expiry) { error.value = expiry.error; return; }
  saving.value = true;
  const source = selected.value;
  notice.value = "";
  error.value = "";
  try {
    await databaseAccessApi.grant(source, {
      subject_type: subjectType.value, subject_id: subjectId.value,
      grant_reason: grantReason.value, valid_until: expiry.validUntil,
    });
    if (selected.value === source) {
      userGeneration++;
      findingUsers.value = false;
      settingsDialog.value?.close();
      await loadGrants();
      if (!error.value) notice.value = "查询授权已保存。";
    }
  } catch (caught) { error.value = message(caught); }
  finally { saving.value = false; }
}

async function revoke(grant: DatabaseGrant) {
  if (!canManage.value || saving.value || loading.value) return;
  const source = selected.value;
  if (grant.resource_id !== source) {
    error.value = "授权所属来源已变化，请重新读取后操作。";
    return;
  }
  saving.value = true;
  notice.value = "";
  error.value = "";
  try {
    await databaseAccessApi.revoke(source, grant);
    if (selected.value === source) {
      await loadGrants();
      notice.value = "这条授权已撤销；其他有效授权仍可能提供访问权限。";
    }
  } catch (caught) {
    if (selected.value === source) {
      if (caught instanceof IdentityApiError && caught.status === 409) await loadGrants();
      error.value = message(caught);
    }
  }
  finally { saving.value = false; }
}

function subjectName(grant: DatabaseGrant) {
  if (grant.subject_type === "DEPARTMENT") return departments.value.find(item => item.department_id === grant.subject_id)?.display_name ?? grant.subject_id;
  if (grant.subject_type === "USER") return users.value.find(item => item.user_id === grant.subject_id)?.display_name ?? grant.subject_id;
  return "组织授权";
}
function message(caught: unknown) {
  if (caught instanceof IdentityApiError && caught.status === 409) return "授权已被其他管理员修改，已读取最新版本，请核对后再操作。";
  return caught instanceof Error ? caught.message : "授权操作失败，请重试。";
}
</script>

<template>
  <section v-if="canRead" class="access-panel" aria-label="数据库查询授权">
    <header class="access-toolbar">
      <h2>数据库查询授权</h2>
      <AppSelect
        id="database-access-source"
        v-model="selected"
        :options="sourceOptions"
        :disabled="saving || !sources.length"
        aria-label="数据来源"
        placeholder="请选择数据来源"
      />
      <button v-if="selected" type="button" class="primary-action" :disabled="saving || loading" aria-haspopup="dialog" @click="openSettings">
        <SlidersHorizontal :size="16" />设置权限
      </button>
    </header>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="!sources.length && !error">暂无可管理的数据来源。</p>
    <p v-if="selected && !selectedSourceEnabled">来源暂不可用，仅可查看或撤销现有授权。</p>
    <dialog
      v-if="selected"
      ref="settingsDialog"
      aria-labelledby="db-access-title"
      @cancel.prevent="cancelSettings"
    >
      <header>
        <div>
          <h2 id="db-access-title">{{ canManage ? "设置权限" : "查看记录" }}</h2>
          <span>{{ sourceOptions.find(option => option.value === selected)?.label }}</span>
        </div>
        <button class="workspace-drawer-close" type="button" aria-label="关闭权限设置" :disabled="saving" @click="cancelSettings">
          <X :size="16" />
        </button>
      </header>
      <div v-if="canManage && selectedSourceEnabled" class="settings-switch">
        <button type="button" :disabled="saving" :aria-pressed="!showRecords" @click="showRecords = false">添加或更新授权</button>
        <button type="button" :disabled="saving" :aria-pressed="showRecords" @click="showRecords = true">授权记录（{{ grants.length }}）</button>
      </div>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
      <form v-if="canManage && !showRecords && selectedSourceEnabled" @submit.prevent="saveGrant">
        <fieldset :disabled="saving || loading">
          <label for="database-access-subject-type">授权对象类型
            <AppSelect
              id="database-access-subject-type"
              v-model="subjectType"
              :options="subjectTypeOptions"
              :disabled="saving || loading"
              aria-label="授权对象类型"
            />
          </label>
          <template v-if="subjectType === 'USER'">
            <div class="user-search">
              <label>搜索人员<input v-model="query" placeholder="姓名或账号" @keydown.enter.prevent="findUsers"></label>
              <button type="button" :disabled="findingUsers" @click="findUsers">{{ findingUsers ? "搜索中…" : "搜索" }}</button>
            </div>
          </template>
          <label for="database-access-subject">授权对象
            <AppSelect
              id="database-access-subject"
              v-model="subjectId"
              :options="subjectOptions"
              :disabled="saving || loading || findingUsers || !subjectOptions.length"
              :placeholder="subjectType === 'DEPARTMENT' ? '请选择部门' : '请选择搜索到的人员'"
              aria-label="授权对象"
            />
          </label>
          <label for="database-access-validity">授权有效期
            <AppSelect
              id="database-access-validity" v-model="validity" :options="validityOptions"
              :disabled="saving || loading" aria-label="授权有效期" placeholder="请选择有效期"
            />
          </label>
          <GrantExpirySelect v-if="validity === 'custom'" v-model="until" :disabled="saving || loading" />
          <label class="reason" for="database-access-reason">授权原因
            <AppSelect
              id="database-access-reason" v-model="reason" :options="reasonOptions"
              :disabled="saving || loading" aria-label="授权原因" placeholder="请选择授权原因"
            />
          </label>
          <label v-if="reason === 'other'" class="reason">补充原因
            <input v-model="customReason" minlength="3" maxlength="256" required placeholder="简要说明用途（至少 3 个字）">
          </label>
        </fieldset>
        <footer>
          <button type="button" :disabled="saving" @click="cancelSettings">取消</button>
          <button type="submit" class="primary-action" :disabled="!canSave">{{ saving ? "保存中…" : "保存查询授权" }}</button>
        </footer>
      </form>
      <div v-else-if="grants.length" class="table-wrap">
        <table>
          <thead><tr><th>对象</th><th>状态</th><th>有效期至</th><th>原因</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="grant in grants" :key="grant.grant_id">
              <td>{{ subjectName(grant) }}</td><td>{{ statusName(grant) }}</td>
              <td>{{ grant.valid_until ? new Date(grant.valid_until).toLocaleString() : "未设到期" }}</td><td>{{ grant.grant_reason || "—" }}</td>
              <td><button v-if="canManage && grant.status !== 'REVOKED'" type="button" :disabled="saving" @click="revoke(grant)">撤销授权</button><span v-else>—</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="selected && !error && !loading">该来源暂无单独配置的查询授权。</p>
    </dialog>

    <p v-if="loading" role="status">正在读取授权…</p>
    <div v-else-if="activeGrants.length" class="table-wrap">
      <table aria-label="当前数据库授权">
        <thead><tr><th>授权对象</th><th>类型</th><th>有效期</th></tr></thead>
        <tbody>
          <tr v-for="grant in activeGrants" :key="grant.grant_id">
            <td>{{ subjectName(grant) }}</td>
            <td>{{ grant.subject_type === "USER" ? "个人" : grant.subject_type === "DEPARTMENT" ? "部门" : "组织" }}</td>
            <td>{{ grant.valid_until ? new Date(grant.valid_until).toLocaleString("zh-CN") : "永久" }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="selected && !error">暂无有效的直接授权</p>
  </section>
</template>

<style scoped>
header, footer, .settings-switch, .primary-action {
  display: flex;
  align-items: center;
  gap: 10px;
}
header { justify-content: space-between; }
header h2 { margin: 0; }
.access-toolbar { margin-bottom: 14px; }
.access-toolbar h2 { margin-right: auto; }
.access-toolbar :deep(.app-select) { width: min(320px, 40%); }
.primary-action { background: var(--console-primary); color: var(--c-on-brand); border-color: var(--console-primary); }
dialog {
  width: min(680px, calc(100vw - 48px));
  max-height: calc(100dvh - 64px);
  margin: auto;
  padding: 24px;
  border: 1px solid var(--console-border);
  border-radius: var(--r-panel);
  background: var(--c-surface);
  color: var(--c-text);
  box-shadow: var(--elevation-prominent);
}
dialog::backdrop { background: var(--overlay-mask); }
dialog header span { color: var(--console-text-secondary); }
dialog .workspace-drawer-close { display: grid; place-items: center; width: 36px; padding: 0; }
.user-search { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 8px; }
.user-search input { min-width: 0; }
.settings-switch { margin-top: 16px; border-bottom: 1px solid var(--console-border); }
.settings-switch button { border: 0; border-radius: 0; border-bottom: 2px solid transparent; }
.settings-switch button[aria-pressed="true"] { color: var(--c-brand-link); border-bottom-color: currentColor; }
footer { justify-content: flex-end; }

.access-panel { margin-top: 24px; padding: 24px; background: var(--console-card-bg); border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); }
h2 { margin: 0 0 12px; font-size: var(--text-section); }
p { color: var(--console-text-secondary); line-height: 1.6; }
fieldset {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: end;
  gap: 16px;
  margin: 20px 0;
  padding: 0;
  border: 0;
}
fieldset :deep(.expiry) { grid-column: 1 / -1; }
label { display: grid; gap: 7px; font-size: var(--text-label); }
input { min-height: 36px; max-width: 100%; }
button { min-height: 36px; max-width: 100%; padding: 7px 10px; border: var(--border-width) solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); color: inherit; }
button { cursor: pointer; } button:disabled { opacity: .5; cursor: default; }
.reason:has(input), fieldset:has(.user-search) .reason, fieldset:has(.expiry) .reason { grid-column: 1 / -1; }
.table-wrap { overflow: auto; } table { width: 100%; border-collapse: collapse; font-size: var(--text-label); }
th, td { padding: 12px; text-align: left; border-bottom: var(--border-width) solid var(--console-border); }
.error { color: var(--console-danger); }
</style>
