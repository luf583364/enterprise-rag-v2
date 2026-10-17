<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { Building2, Check, RefreshCw, ShieldCheck } from "@lucide/vue";

import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import SourceEgressGrants from "@/components/SourceEgressGrants.vue";

import { identityApi } from "@/api/identity";
import { knowledgeBaseGovernanceApi } from "@/api/knowledgeBaseGovernance";
import { useAuthStore } from "@/stores/auth";
import type { Department } from "@/types/identity";
import type {
  KnowledgeBaseAccessControl,
  KnowledgeBaseAccessGrant,
  KnowledgeBaseClassificationStatus,
  KnowledgeBaseQueryScopeMode,
  ResourceAuthorizationDiagnostic,
} from "@/types/knowledgeBaseGovernance";
import { deriveQueryScope, planGrantSynchronization } from "@/utils/knowledgeBaseAccessControl";

const props = defineProps<{ kbId: string }>();
const auth = useAuthStore();

const accessControl = ref<KnowledgeBaseAccessControl | null>(null);
const departments = ref<Department[]>([]);
const ownerDepartmentId = ref("");
const classificationStatus = ref<KnowledgeBaseClassificationStatus>("PENDING");
const queryScope = ref<KnowledgeBaseQueryScopeMode>("specified_departments");
const selectedDepartmentIds = ref<string[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const notice = ref("");
const directUserId = ref("");
const directUserValidUntil = ref("");
const directUserReason = ref("");
const diagnostic = ref<ResourceAuthorizationDiagnostic | null>(null);
const diagnosticLoading = ref(false);
const diagnosticError = ref("");

const canReadAccessControl = computed(() => auth.hasCapability("authorization.grant.read"));
const canManageGrants = computed(() => auth.hasCapability("authorization.grant.manage"));
const canManageGovernance = computed(() => auth.hasCapability("knowledge.kb.manage"));

const classificationOptions: Array<{
  value: KnowledgeBaseClassificationStatus;
  label: string;
  detail: string;
}> = [
  { value: "PENDING", label: "待确认", detail: "业务归属尚未确认" },
  { value: "CONFIRMED", label: "已确认", detail: "归属和访问边界已经确认" },
  { value: "SPLIT_REQUIRED", label: "需要拆分", detail: "包含不同权限边界的内容" },
  { value: "EXCLUDED", label: "已排除", detail: "不进入普通用户检索" },
];

const activeDepartments = computed(() =>
  departments.value.filter((department) => department.status === "ACTIVE"),
);
const ownerDepartmentOptions = computed(() => [
  { value: "", label: "尚未确认" },
  ...departments.value.map((department) => ({
    value: department.department_id,
    label: `${department.display_name} · ${department.department_code}${department.status === "INACTIVE" ? "（已停用）" : ""}`,
    disabled:
      department.status !== "ACTIVE" && department.department_id !== ownerDepartmentId.value,
  })),
]);
const classificationSelectOptions = classificationOptions.map((option) => ({
  value: option.value,
  label: `${option.label} · ${option.detail}`,
}));
const departmentById = computed(
  () => new Map(departments.value.map((department) => [department.department_id, department])),
);
const currentGrants = computed(() => accessControl.value?.grants ?? []);
const canSubmit = computed(() => Boolean(
  canManageGrants.value
  && canManageGovernance.value
  && !loading.value
  && !saving.value
  && accessControl.value !== null,
));
const canSubmitUserGrant = computed(() => Boolean(
  canManageGrants.value
  && directUserId.value.trim()
  && directUserValidUntil.value
  && directUserReason.value.trim().length >= 3
  && !saving.value,
));

onMounted(loadAccessControl);
watch(
  () => props.kbId,
  (next, previous) => {
    if (next !== previous) void loadAccessControl();
  },
);

async function loadAccessControl(): Promise<void> {
  if (!canReadAccessControl.value) return;
  loading.value = true;
  error.value = "";
  notice.value = "";
  try {
    const [loadedAccessControl, loadedDepartments] = await Promise.all([
      knowledgeBaseGovernanceApi.getAccessControl(props.kbId),
      identityApi.listDepartments(),
    ]);
    accessControl.value = loadedAccessControl;
    departments.value = loadedDepartments;
    hydrateForm(loadedAccessControl);
  } catch (caught) {
    accessControl.value = null;
    error.value = messageFor(caught, "无法读取知识库访问控制，请稍后重试。");
  } finally {
    loading.value = false;
  }
}

function hydrateForm(value: KnowledgeBaseAccessControl): void {
  ownerDepartmentId.value = value.knowledge_base.owner_department_id ?? "";
  classificationStatus.value = value.knowledge_base.classification_status;
  const derived = deriveQueryScope(value.grants, value.knowledge_base.owner_department_id);
  selectedDepartmentIds.value = derived.departmentIds;
  queryScope.value = derived.mode;
}

function selectQueryScope(mode: KnowledgeBaseQueryScopeMode): void {
  queryScope.value = mode;
  error.value = "";
}

async function saveAccessControl(): Promise<void> {
  const current = accessControl.value;
  if (!current || saving.value || !canManageGrants.value || !canManageGovernance.value) return;
  error.value = "";
  notice.value = "";
  if (classificationStatus.value === "CONFIRMED" && !ownerDepartmentId.value) {
    error.value = "已确认知识库必须设置归属部门。";
    return;
  }
  if (queryScope.value === "owner_department" && !ownerDepartmentId.value) {
    error.value = "选择“仅归属部门”前，请先设置归属部门。";
    return;
  }
  if (queryScope.value === "specified_departments" && selectedDepartmentIds.value.length === 0) {
    error.value = "请至少选择一个查询部门。";
    return;
  }

  saving.value = true;
  try {
    await knowledgeBaseGovernanceApi.updateGovernance(props.kbId, {
      owner_department_id: ownerDepartmentId.value || null,
      classification_status: classificationStatus.value,
      expected_revision: current.knowledge_base.governance_revision,
    });
    await synchronizeGrants(current.grants);
    await loadAccessControl();
    notice.value = "归属部门、分类状态和查询范围已保存。";
  } catch (caught) {
    const failure = messageFor(caught, "保存未完整完成，已重新读取服务端真实状态。");
    await loadAccessControl();
    error.value = failure;
  } finally {
    saving.value = false;
  }
}

async function synchronizeGrants(existingGrants: KnowledgeBaseAccessGrant[]): Promise<void> {
  const plan = planGrantSynchronization(
    existingGrants,
    queryScope.value,
    ownerDepartmentId.value || null,
    selectedDepartmentIds.value,
  );

  await Promise.all([
    ...plan.desiredDepartmentIds.map((departmentId) =>
      knowledgeBaseGovernanceApi.upsertDepartmentGrant(props.kbId, departmentId, "ACTIVE"),
    ),
    ...(plan.organizationDesired
      ? [knowledgeBaseGovernanceApi.upsertOrganizationGrant(props.kbId, "ACTIVE")]
      : []),
  ]);

  await Promise.all(
    plan.grantsToDeactivate.map((grant) =>
      knowledgeBaseGovernanceApi.updateGrantStatus(props.kbId, grant.grant_id, {
        status: "INACTIVE",
        expected_revision: grant.revision,
      }),
    ),
  );
}

async function toggleGrant(grant: KnowledgeBaseAccessGrant): Promise<void> {
  if (saving.value || !canManageGrants.value) return;
  saving.value = true;
  error.value = "";
  notice.value = "";
  try {
    await knowledgeBaseGovernanceApi.updateGrantStatus(props.kbId, grant.grant_id, {
      status: grant.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
      expected_revision: grant.revision,
    });
    await loadAccessControl();
    notice.value = grant.status === "ACTIVE" ? "查询权限已停用。" : "查询权限已启用。";
  } catch (caught) {
    const failure = messageFor(caught, "查询权限更新失败，已重新读取真实状态。");
    await loadAccessControl();
    error.value = failure;
  } finally {
    saving.value = false;
  }
}

function grantSubjectLabel(grant: KnowledgeBaseAccessGrant): string {
  if (grant.subject_type === "ORGANIZATION") return "企业全员";
  if (grant.subject_type === "USER") return `用户 · ${grant.subject_id}`;
  const department = departmentById.value.get(grant.subject_id);
  return department
    ? `${department.display_name} · ${department.department_code}`
    : `已移除部门 · ${grant.subject_id}`;
}

async function createShadowUserGrant(): Promise<void> {
  if (!canSubmitUserGrant.value) return;
  saving.value = true;
  error.value = "";
  notice.value = "";
  try {
    await knowledgeBaseGovernanceApi.upsertUserGrant(props.kbId, directUserId.value.trim(), {
      valid_until: new Date(directUserValidUntil.value).toISOString(),
      grant_reason: directUserReason.value.trim(),
    });
    directUserId.value = "";
    directUserValidUntil.value = "";
    directUserReason.value = "";
    await loadAccessControl();
    notice.value = "用户例外已作为 V2 影子数据保存，尚未进入正常查询授权。";
  } catch (caught) {
    error.value = messageFor(caught, "无法保存用户例外；服务端未接受该影子授权变更。 ");
  } finally {
    saving.value = false;
  }
}

async function loadShadowDiagnostic(mode: "comparison" | "preview"): Promise<void> {
  const userId = directUserId.value.trim();
  if (!userId || !canReadAccessControl.value || diagnosticLoading.value) return;
  diagnosticLoading.value = true;
  diagnosticError.value = "";
  try {
    diagnostic.value = mode === "comparison"
      ? await knowledgeBaseGovernanceApi.getUserAuthorizationComparison(userId)
      : await knowledgeBaseGovernanceApi.previewResourceAuthorization({
        subject_type: "USER",
        subject_id: userId,
        knowledge_base_id: props.kbId,
        valid_until: new Date(directUserValidUntil.value).toISOString(),
        grant_reason: directUserReason.value.trim(),
      });
  } catch (caught) {
    diagnostic.value = null;
    diagnosticError.value = messageFor(caught, "无法读取 V1/V2 影子诊断结果。 ");
  } finally {
    diagnosticLoading.value = false;
  }
}

function diagnosticText(value: ResourceAuthorizationDiagnostic): string {
  return JSON.stringify(value, null, 2);
}

function messageFor(caught: unknown, fallback: string): string {
  return caught instanceof Error && caught.message ? caught.message : fallback;
}
</script>

<template>
  <section class="access-card" aria-label="知识库访问控制">
    <header class="access-head">
      <div class="access-heading">
        <span class="access-icon"><ShieldCheck :size="20" /></span>
        <div>
          <h2>
            访问控制 <span v-if="accessControl" class="access-classification">{{
              classificationOptions.find(option => option.value === accessControl?.knowledge_base.classification_status)?.label
            }}</span>
          </h2>
          <span>设置治理归属与查询部门；归属部门不会自动获得查询权限。</span>
        </div>
      </div>
      <button
        class="refresh-btn"
        type="button"
        :disabled="loading || saving"
        @click="loadAccessControl"
      >
        <RefreshCw :size="15" :class="{ spin: loading }" />刷新
      </button>
    </header>

    <p v-if="loading" class="access-state">正在读取访问控制…</p>
    <p v-if="error" class="access-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="access-notice" role="status"><Check :size="14" />{{ notice }}</p>

    <details class="access-settings">
      <summary>配置归属、查询授权与文件许可<span v-if="accessControl">（{{ currentGrants.length }} 条查询授权）</span></summary>
      <form v-if="accessControl" class="access-form" @submit.prevent="saveAccessControl">
        <div class="governance-grid">
          <label>
            <span>归属部门</span>
            <AppSelect
              v-model="ownerDepartmentId"
              :options="ownerDepartmentOptions"
              aria-label="归属部门"
            />
            <small>用于治理责任，不会自动创建 QUERY Grant。</small>
          </label>

          <label>
            <span>分类状态</span>
            <AppSelect
              v-model="classificationStatus"
              :options="classificationSelectOptions"
              aria-label="分类状态"
            />
            <small>需要拆分或已排除的知识库不会进入后续普通检索范围。</small>
          </label>
        </div>

        <fieldset class="scope-fieldset">
          <legend>查询范围</legend>
          <div class="scope-options">
            <button
              type="button"
              data-scope="owner_department"
              :aria-pressed="queryScope === 'owner_department'"
              :class="{ active: queryScope === 'owner_department' }"
              @click="selectQueryScope('owner_department')"
            >
              <Building2 :size="16" /><span><strong>仅归属部门</strong><small>为当前归属部门启用查询</small></span>
            </button>
            <button
              type="button"
              data-scope="specified_departments"
              :aria-pressed="queryScope === 'specified_departments'"
              :class="{ active: queryScope === 'specified_departments' }"
              @click="selectQueryScope('specified_departments')"
            >
              <Building2 :size="16" /><span><strong>指定部门</strong><small>从规范部门目录多选</small></span>
            </button>
            <button
              type="button"
              data-scope="organization"
              :aria-pressed="queryScope === 'organization'"
              :class="{ active: queryScope === 'organization' }"
              @click="selectQueryScope('organization')"
            >
              <ShieldCheck :size="16" /><span><strong>企业全员</strong><small>使用服务端权威组织 ID</small></span>
            </button>
          </div>

          <div v-if="queryScope === 'specified_departments'" class="department-picker">
            <label
              v-for="department in activeDepartments"
              :key="department.department_id"
              class="department-option"
              :class="{ selected: selectedDepartmentIds.includes(department.department_id) }"
            >
              <input
                v-model="selectedDepartmentIds"
                class="department-checkbox"
                type="checkbox"
                :value="department.department_id"
                :aria-label="`选择${department.display_name}`"
              >
              <span class="department-check" aria-hidden="true">
                <Check :size="12" :stroke-width="3" />
              </span>
              <span class="department-copy">
                <strong>{{ department.display_name }}</strong>
                <small>{{ department.department_code }}</small>
              </span>
            </label>
            <p v-if="activeDepartments.length === 0">当前没有可用的规范部门。</p>
          </div>
        </fieldset>

        <section class="grant-section" aria-label="当前查询权限">
          <header>
            <div>
              <h3>当前 Grant</h3>
              <p>每条 QUERY 权限都可独立启用或停用。</p>
            </div>
            <strong>{{ currentGrants.length }} 条</strong>
          </header>
          <ul v-if="currentGrants.length">
            <li v-for="grant in currentGrants" :key="grant.grant_id">
              <span class="grant-mark" :class="grant.subject_type.toLocaleLowerCase()">
                <Building2 v-if="grant.subject_type === 'DEPARTMENT'" :size="15" />
                <ShieldCheck v-else :size="15" />
              </span>
              <span class="grant-copy"><strong>{{ grantSubjectLabel(grant) }}</strong><small>{{
                grant.subject_type === "DEPARTMENT" ? "部门 QUERY" : "组织 QUERY"
              }}</small></span>
              <span class="grant-status" :class="grant.status.toLocaleLowerCase()">{{
                grant.status === "ACTIVE" ? "已启用" : "已停用"
              }}</span>
              <button type="button" :disabled="saving" @click="toggleGrant(grant)">
                {{ grant.status === "ACTIVE" ? "停用" : "启用" }}
              </button>
            </li>
          </ul>
          <p v-else class="empty-grants">当前没有查询授权，保存查询范围后将创建 Grant。</p>
        </section>

        <section class="shadow-section" aria-label="Resource Authorization V2 shadow controls">
          <header>
            <div>
              <p>RESOURCE AUTHORIZATION V2 · SHADOW / PRE-CUTOVER</p>
              <h3>用户直接例外与 V1/V2 诊断</h3>
              <span>仅用于管理诊断和预演；不会调用聊天、ScopeGrant 或改变当前 V1 正常查询授权。</span>
            </div>
          </header>
          <div class="shadow-grid">
            <label><span>用户 ID</span><input v-model="directUserId" maxlength="64" autocomplete="off" placeholder="服务端用户 ID"></label>
            <label v-if="canManageGrants"><span>到期时间（用户例外必填）</span><AppDatePicker v-model="directUserValidUntil" with-time aria-label="到期时间" /></label>
            <label v-if="canManageGrants" class="shadow-wide"><span>例外原因（用户例外必填）</span><input v-model="directUserReason" maxlength="256" placeholder="至少 3 个字符，写入服务端审计"></label>
          </div>
          <div class="shadow-actions">
            <button v-if="canManageGrants" type="button" :disabled="!canSubmitUserGrant" @click="createShadowUserGrant">保存 V2 用户例外</button>
            <button type="button" :disabled="!directUserId.trim() || diagnosticLoading" @click="loadShadowDiagnostic('comparison')">读取 V1 / V2 比较</button>
            <button v-if="canManageGrants" type="button" :disabled="!canSubmitUserGrant || diagnosticLoading" @click="loadShadowDiagnostic('preview')">预演本知识库</button>
          </div>
          <p v-if="!canManageGrants" class="shadow-readonly">当前会话可读取诊断，但没有 `authorization.grant.manage`，因此没有写入入口。</p>
          <p v-if="diagnosticLoading" class="shadow-state">正在读取服务端影子诊断…</p>
          <p v-else-if="diagnosticError" class="access-error" role="alert">{{ diagnosticError }}</p>
          <pre v-else-if="diagnostic" class="diagnostic-output">{{ diagnosticText(diagnostic) }}</pre>
        </section>

        <footer class="access-footer">
          <p><ShieldCheck :size="14" />这里只维护授权数据，本批不会改变普通用户聊天检索。</p>
          <button type="submit" :disabled="!canSubmit">
            {{ saving ? "保存中…" : "保存访问控制" }}
          </button>
        </footer>
      </form>
      <SourceEgressGrants :kb-id="kbId" />
    </details>
  </section>
</template>

<style scoped>
.access-settings > summary {
  padding: 10px 20px;
  color: var(--c-brand-link);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  cursor: pointer;
}
.access-settings[open] > summary {
  border-bottom: 1px solid var(--c-border);
}
.access-card {
  margin-bottom: 16px;
  overflow: hidden;
  border: 1px solid var(--kb-border);
  border-radius: 14px;
  background: var(--kb-surface);
  box-shadow: 0 10px 26px rgba(37, 35, 29, 0.04);
}
.access-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--kb-border);
  background: linear-gradient(115deg, rgba(var(--c-brand-rgb), 0.06), var(--c-surface-soft) 42%);
}
.access-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.access-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--kb-green);
  color: var(--c-on-brand);
  box-shadow: 0 9px 20px rgba(var(--c-brand-rgb), 0.18);
}
.access-heading p,
.access-heading h2,
.access-heading span {
  margin: 0;
}
.access-heading h2 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 2px;
  color: var(--kb-text);
  font-size: var(--text-chat);
}
.access-classification {
  color: var(--c-text-sub);
  font-size: var(--text-label);
  font-weight: var(--weight-medium);
}
.access-heading div > span {
  display: block;
  margin-top: 3px;
  color: var(--kb-muted);
  font-size: var(--text-label);
}
.refresh-btn,
.access-footer button,
.grant-section li > button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: var(--c-surface-soft);
  color: var(--kb-sub);
  padding: 0 11px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.refresh-btn:disabled,
.access-footer button:disabled,
.grant-section li > button:disabled {
  cursor: not-allowed;
  opacity: 0.48;
}
.access-state,
.access-error,
.access-notice {
  margin: 14px 20px;
  border-radius: 8px;
  padding: 10px 12px;
  font-size: var(--text-caption);
}
.access-state {
  color: var(--kb-muted);
  background: var(--c-surface-soft);
}
.access-error {
  color: var(--kb-red);
  background: var(--kb-red-soft);
}
.access-notice {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--c-success);
  background: var(--c-success-soft);
}
.access-form {
  padding: 18px 20px 20px;
}
.governance-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.governance-grid label {
  display: grid;
  gap: 7px;
  color: var(--kb-sub);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.governance-grid :deep(.app-select__trigger) {
  border-color: var(--kb-border);
  border-radius: 8px;
}
.governance-grid small {
  color: var(--kb-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-medium);
  line-height: 1.5;
}
.scope-fieldset {
  margin: 18px 0 0;
  border: 0;
  border-top: 1px solid var(--kb-border);
  padding: 16px 0 0;
}
.scope-fieldset legend {
  color: var(--kb-text);
  padding: 0 10px 0 0;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}
.scope-options {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.scope-options > button {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  min-height: 68px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--c-surface-soft);
  color: var(--kb-muted);
  padding: 12px;
  text-align: left;
}
.scope-options > button.active {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
  box-shadow: inset 0 0 0 1px rgba(var(--c-brand-rgb), 0.07);
}
.scope-options button > span {
  display: grid;
  gap: 4px;
}
.scope-options strong {
  color: var(--kb-text);
  font-size: var(--text-caption);
}
.scope-options small {
  color: var(--kb-muted);
  font-size: var(--text-caption);
  line-height: 1.35;
}
.department-picker {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 9px;
  margin-top: 12px;
  border: 1px solid rgba(42, 45, 39, 0.045);
  border-radius: 12px;
  background: var(--c-surface-2);
  padding: 11px;
}
.department-option {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: 54px;
  overflow: hidden;
  border: 1px solid rgba(42, 45, 39, 0.08);
  border-radius: 10px;
  background: var(--c-surface-soft);
  box-shadow: 0 1px 2px rgba(37, 35, 29, 0.025);
  padding: 10px 12px;
  cursor: pointer;
}
.department-option:hover {
  border-color: rgba(var(--c-brand-rgb), 0.24);
  background: var(--c-surface-soft);
  box-shadow: 0 5px 14px rgba(37, 35, 29, 0.055);
}
.department-option.selected {
  border-color: rgba(var(--c-brand-rgb), 0.38);
  background: var(--c-brand-soft);
  box-shadow:
    inset 0 0 0 1px rgba(var(--c-brand-rgb), 0.045),
    0 5px 14px rgba(var(--c-brand-rgb), 0.075);
}
.department-option:focus-within {
  border-color: var(--kb-green);
  outline: var(--focus-outline);
  outline-offset: 2px;
}
.department-checkbox {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  opacity: 0;
  pointer-events: none;
}
.department-check {
  display: grid;
  flex: none;
  place-items: center;
  width: 20px;
  height: 20px;
  border: 1.5px solid rgba(42, 45, 39, 0.23);
  border-radius: 50%;
  background: var(--c-surface-soft);
  color: transparent;
  box-shadow: inset 0 0 0 3px var(--c-surface);
}
.department-option:hover .department-check {
  border-color: rgba(var(--c-brand-rgb), 0.42);
}
.department-option.selected .department-check {
  border-color: var(--kb-green);
  background: var(--kb-green);
  color: var(--c-on-brand);
  box-shadow: 0 3px 8px rgba(var(--c-brand-rgb), 0.2);
}
.department-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.department-copy strong {
  overflow: hidden;
  color: var(--kb-text);
  font-size: 11.5px;
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.department-copy small {
  color: var(--kb-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  letter-spacing: 0.01em;
}
.department-option.selected .department-copy small {
  color: var(--c-brand-link);
}
.department-picker > p {
  grid-column: 1/-1;
  margin: 8px;
  color: var(--kb-muted);
  font-size: var(--text-caption);
  text-align: center;
}
.grant-section {
  margin-top: 16px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  overflow: hidden;
}
.shadow-section {
  display: grid;
  gap: 12px;
  margin-top: 16px;
  padding: 16px;
  border: 1px dashed rgba(66, 105, 156, 0.42);
  border-radius: 10px;
  background: linear-gradient(135deg, rgba(240, 246, 255, 0.94), rgba(255, 255, 255, 0.92));
}
.shadow-section header { display: grid; gap: 4px; }
.shadow-section header p { margin: 0; color: var(--console-info); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .08em; }
.shadow-section header h3 { margin: 0; color: var(--kb-text); font-size: var(--text-body); }
.shadow-section header span,.shadow-readonly,.shadow-state { color: var(--kb-muted); font-size: var(--text-caption); line-height: 1.55; }
.shadow-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.shadow-grid label { display: grid; gap: 6px; color: var(--kb-sub); font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.shadow-grid input { min-width: 0; height: 36px; border: 1px solid var(--kb-border); border-radius: 8px; background: var(--c-surface-soft); padding: 0 10px; color: var(--kb-text); }
.shadow-wide { grid-column: 1 / -1; }
.shadow-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.shadow-actions button { min-height: 33px; border: 1px solid var(--kb-border); border-radius: 8px; background: var(--c-surface-soft); color: var(--kb-sub); padding: 0 10px; font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.shadow-actions button:first-child { border-color: var(--console-info); color: var(--console-info); }
.shadow-actions button:disabled { cursor: not-allowed; opacity: .46; }
.shadow-readonly,.shadow-state { margin: 0; padding: 8px 10px; border-radius: 7px; background: rgba(255,255,255,.72); }
.diagnostic-output { max-height: 260px; overflow: auto; margin: 0; border: 1px solid rgba(66, 105, 156, 0.2); border-radius: 8px; background: #17212f; color: #dceaff; padding: 11px; font: var(--text-caption)/1.55 var(--font-mono, ui-monospace, monospace); white-space: pre-wrap; overflow-wrap: anywhere; }
.grant-section > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 13px;
  background: var(--c-surface-soft);
}
.grant-section h3,
.grant-section p {
  margin: 0;
}
.grant-section h3 {
  color: var(--kb-text);
  font-size: var(--text-label);
}
.grant-section header p {
  margin-top: 2px;
  color: var(--kb-muted);
  font-size: var(--text-caption);
}
.grant-section header > strong {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}
.grant-section ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
.grant-section li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 9px;
  padding: 10px 13px;
  border-top: 1px solid var(--kb-border);
}
.grant-mark {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
}
.grant-mark.organization {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}
.grant-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.grant-copy strong {
  overflow: hidden;
  color: var(--kb-text);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.grant-copy small {
  color: var(--kb-muted);
  font-size: var(--text-caption);
}
.grant-status {
  min-height: 23px;
  border-radius: 999px;
  padding: 4px 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.grant-status.active {
  background: var(--c-success-soft);
  color: var(--c-success);
}
.grant-status.inactive {
  background: var(--kb-surface-soft);
  color: var(--kb-muted);
}
.empty-grants {
  margin: 0;
  border-top: 1px solid var(--kb-border);
  color: var(--kb-muted);
  padding: 18px;
  font-size: var(--text-caption);
  text-align: center;
}
.access-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-top: 16px;
}
.access-footer p {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--kb-muted);
  font-size: var(--text-caption);
}
.access-footer button {
  min-width: 132px;
  border-color: var(--kb-green);
  background: var(--kb-green);
  color: var(--c-on-brand);
  box-shadow: 0 8px 18px rgba(var(--c-brand-rgb), 0.13);
}
.spin {
  animation: access-spin 1s linear infinite;
}
@keyframes access-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 900px) {
  .governance-grid,
  .scope-options {
    grid-template-columns: 1fr;
  }
  .access-footer {
    align-items: stretch;
    flex-direction: column;
  }
  .access-footer button {
    width: 100%;
  }
  .grant-section li {
    grid-template-columns: auto minmax(0, 1fr) auto;
  }
  .grant-section li > button {
    grid-column: 2/-1;
    justify-self: end;
  }
}
</style>
