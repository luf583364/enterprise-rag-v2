<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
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
const departments = ref<Department[]>([]);
const users = ref<UserDirectoryItem[]>([]);
const subjectType = ref<"DEPARTMENT" | "USER">("DEPARTMENT");
const subjectId = ref("");
const query = ref("");
const { reason, customReason, reasonOptions, grantReason, until, validity, validityOptions, hasValidity, resolveExpiry }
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
    if (canManage.value && auth.hasCapability("identity.department.read")) {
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
      await loadGrants();
      notice.value = "查询授权已保存。使用者还需具备相应业务功能权限。";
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
function statusName(grant: DatabaseGrant) {
  if (grant.status === "REVOKED") return "已撤销";
  if (grant.status === "INACTIVE") return "未启用";
  if (grant.valid_until && Date.parse(grant.valid_until) <= Date.now()) return "已到期";
  if (grant.valid_from && Date.parse(grant.valid_from) > Date.now()) return "尚未生效";
  return "有效";
}
function message(caught: unknown) {
  if (caught instanceof IdentityApiError && caught.status === 409) return "授权已被其他管理员修改，已读取最新版本，请核对后再操作。";
  return caught instanceof Error ? caught.message : "授权操作失败，请重试。";
}
</script>

<template>
  <section v-if="canRead" class="access-panel" aria-label="数据库查询授权">
    <h2>数据库查询授权</h2>
    <p>按人员或部门分配查询范围。超级管理员通过正式角色获得全范围查询权，仍接受审计和数据校验。</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <label for="database-access-source">数据来源
      <AppSelect
        id="database-access-source"
        v-model="selected"
        :options="sourceOptions"
        :disabled="saving || !sources.length"
        aria-label="数据来源"
        placeholder="请选择数据来源"
      />
    </label>
    <p v-if="!sources.length && !error">暂无可管理的数据来源。</p>
    <p v-if="selected && !selectedSourceEnabled">该来源当前无法用于受控查询。现有授权可查看或撤销，来源就绪后才能添加授权。</p>
    <form v-if="selected && canManage && selectedSourceEnabled" @submit.prevent="saveGrant">
      <fieldset :disabled="saving || loading">
        <legend>添加或更新查询授权</legend>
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
          <label>搜索人员<input v-model="query" placeholder="姓名或账号" /></label>
          <button type="button" :disabled="findingUsers" @click="findUsers">{{ findingUsers ? "搜索中…" : "搜索人员" }}</button>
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
          <AppSelect id="database-access-validity" v-model="validity" :options="validityOptions"
            :disabled="saving || loading" aria-label="授权有效期" placeholder="请选择有效期" />
        </label>
        <GrantExpirySelect v-if="validity === 'custom'" v-model="until" :disabled="saving || loading" />
        <label class="reason" for="database-access-reason">授权原因
          <AppSelect id="database-access-reason" v-model="reason" :options="reasonOptions"
            :disabled="saving || loading" aria-label="授权原因" placeholder="请选择授权原因" />
        </label>
        <label v-if="reason === 'other'" class="reason">补充原因
          <input v-model="customReason" minlength="3" maxlength="256" required placeholder="简要说明用途（至少 3 个字）" />
        </label>
        <button type="submit" :disabled="!canSave">{{ saving ? "保存中…" : "保存查询授权" }}</button>
      </fieldset>
    </form>
    <p v-if="loading" role="status">正在读取授权…</p>
    <div v-else-if="grants.length" class="table-wrap"><table>
      <thead><tr><th>对象</th><th>状态</th><th>有效期至</th><th>原因</th><th>操作</th></tr></thead>
      <tbody><tr v-for="grant in grants" :key="grant.grant_id">
        <td>{{ subjectName(grant) }}</td><td>{{ statusName(grant) }}</td>
        <td>{{ grant.valid_until ? new Date(grant.valid_until).toLocaleString() : "未设到期" }}</td><td>{{ grant.grant_reason || "—" }}</td>
        <td><button v-if="canManage && grant.status !== 'REVOKED'" type="button" :disabled="saving" @click="revoke(grant)">撤销授权</button><span v-else>—</span></td>
      </tr></tbody>
    </table></div>
    <p v-else-if="selected && !error">该来源暂无单独配置的查询授权。</p>
  </section>
</template>

<style scoped>
.access-panel { margin-top: 24px; padding: 24px; background: var(--console-card-bg); border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); }
h2 { margin: 0 0 12px; font-size: var(--text-section); }
p { color: var(--console-text-secondary); line-height: 1.6; }
fieldset { display: flex; flex-wrap: wrap; align-items: end; gap: 14px; margin: 20px 0; padding: 16px; border: var(--border-width) solid var(--console-border); border-radius: 10px; }
label { display: grid; gap: 7px; font-size: var(--text-label); }
input { min-height: 36px; max-width: 100%; }
button { min-height: 36px; max-width: 100%; padding: 7px 10px; border: var(--border-width) solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); color: inherit; }
button { cursor: pointer; } button:disabled { opacity: .5; cursor: default; }
.reason { flex: 1; min-width: 180px; }
.table-wrap { overflow: auto; } table { width: 100%; border-collapse: collapse; font-size: var(--text-label); }
th, td { padding: 12px; text-align: left; border-bottom: var(--border-width) solid var(--console-border); }
.error { color: var(--console-danger); }
</style>
