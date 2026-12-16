<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onMounted, ref, watch } from "vue";
import { Building2, Check, ShieldCheck, SlidersHorizontal, UserRound, UserRoundPlus, X } from "@lucide/vue";

import SourceEgressGrants from "@/components/SourceEgressGrants.vue";

import { useQueryGrantStatus } from "@/composables/useQueryGrantStatus";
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
import { deriveQueryScope, planGrantSynchronization, userGrantExpiry } from "@/utils/knowledgeBaseAccessControl";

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
const settingsDialog = ref<HTMLDialogElement>();
const showRecords = ref(false);
const exceptionDialog = ref<HTMLDialogElement>();
const directUserId = ref("");
const duration = ref(1);
const durationUnit = ref<"day" | "month" | "year">("day");
const durationOptions = [
  { value: "day", label: "天" },
  { value: "month", label: "个月" },
  { value: "year", label: "年" },
] as const;
const directUserReason = ref("");
const diagnostic = ref<ResourceAuthorizationDiagnostic | null>(null);
const diagnosticLoading = ref(false);
const diagnosticError = ref("");
let diagnosticRequest = 0;

const canReadAccessControl = computed(() => auth.hasCapability("authorization.grant.read"));
const canManageGrants = computed(() => auth.hasCapability("authorization.grant.manage"));
const canManageGovernance = computed(() => auth.hasCapability("knowledge.kb.manage"));

const classificationOptions: Array<{
  value: KnowledgeBaseClassificationStatus;
  label: string;
}> = [
  { value: "PENDING", label: "待确认" },
  { value: "CONFIRMED", label: "已确认" },
  { value: "SPLIT_REQUIRED", label: "需要拆分" },
  { value: "EXCLUDED", label: "已排除" },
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
const departmentById = computed(
  () => new Map(departments.value.map((department) => [department.department_id, department])),
);
const currentGrants = computed(() => accessControl.value?.grants ?? []);
const { activeGrants, statusName } = useQueryGrantStatus(currentGrants);
const scopeChanged = computed(() => {
  const current = accessControl.value;
  if (!current) return false;
  const kb = current.knowledge_base;
  const original = deriveQueryScope(current.grants, kb.owner_department_id);
  return ownerDepartmentId.value !== (kb.owner_department_id ?? "")
    || classificationStatus.value !== kb.classification_status
    || queryScope.value !== original.mode
    || (queryScope.value === "specified_departments" && (
      original.departmentIds.length !== selectedDepartmentIds.value.length
      || original.departmentIds.some(id => !selectedDepartmentIds.value.includes(id))
    ));
});
const canSubmit = computed(() => Boolean(
  canManageGrants.value
  && canManageGovernance.value
  && !loading.value
  && !saving.value
  && accessControl.value !== null,
));
const canSubmitUserGrant = computed(() => Boolean(
  canManageGrants.value
  && !diagnosticLoading.value
  && directUserId.value.trim()
  && userGrantExpiry(duration.value, durationUnit.value)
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

function openSettings(): void {
  if (!accessControl.value || !canReadAccessControl.value) return;
  hydrateForm(accessControl.value);
  showRecords.value = !canManageGrants.value || !canManageGovernance.value;
  error.value = "";
  notice.value = "";
  settingsDialog.value?.showModal();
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
    settingsDialog.value?.close();
    if (!error.value) notice.value = "访问权限已保存。";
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

  // Re-upserting unchanged grants would replace their existing expiry and reason.
  const active = existingGrants.filter(grant => grant.status === "ACTIVE");
  await Promise.all([
    ...plan.desiredDepartmentIds
      .filter(id => !active.some(grant => grant.subject_type === "DEPARTMENT" && grant.subject_id === id))
      .map(id => knowledgeBaseGovernanceApi.upsertDepartmentGrant(props.kbId, id, "ACTIVE")),
    ...(plan.organizationDesired && !active.some(grant => grant.subject_type === "ORGANIZATION")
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
  if (saving.value || !canManageGrants.value || scopeChanged.value || grant.status === "REVOKED") return;
  saving.value = true;
  error.value = "";
  notice.value = "";
  try {
    await knowledgeBaseGovernanceApi.updateGrantStatus(props.kbId, grant.grant_id, {
      status: grant.status === "ACTIVE" ? "INACTIVE" : "ACTIVE",
      expected_revision: grant.revision,
    });
    await loadAccessControl();
    if (!error.value) notice.value = grant.status === "ACTIVE" ? "查询权限已停用。" : "查询权限已启用。";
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
  if (grant.subject_type === "USER") return grant.subject_id;
  const department = departmentById.value.get(grant.subject_id);
  return department
    ? `${department.display_name} · ${department.department_code}`
    : `已移除部门 · ${grant.subject_id}`;
}

watch([directUserId, directUserReason, duration, durationUnit], () => {
  diagnostic.value = null;
  diagnosticError.value = "";
});

function resetException(): void {
  diagnosticRequest++;
  diagnosticLoading.value = false;
  directUserId.value = "";
  duration.value = 1;
  durationUnit.value = "day";
  directUserReason.value = "";
  diagnostic.value = null;
  diagnosticError.value = "";
}

async function createShadowUserGrant(): Promise<void> {
  const validUntil = userGrantExpiry(duration.value, durationUnit.value);
  const current = accessControl.value;
  if (!current || !canSubmitUserGrant.value || !validUntil) return;
  saving.value = true;
  error.value = "";
  notice.value = "";
  try {
    const saved = await knowledgeBaseGovernanceApi.upsertUserGrant(props.kbId, directUserId.value.trim(), {
      valid_until: validUntil,
      grant_reason: directUserReason.value.trim(),
    });
    // Keep unsaved department and scope edits while updating the returned grant.
    const index = current.grants.findIndex(grant => grant.grant_id === saved.grant_id);
    if (index < 0) current.grants.push(saved);
    else current.grants[index] = saved;
    exceptionDialog.value?.close();
    notice.value = "已保存用户例外，V1 查询权限不变。";
  } catch (caught) {
    diagnosticError.value = messageFor(caught, "无法保存用户例外。");
  } finally {
    saving.value = false;
  }
}

async function loadShadowDiagnostic(mode: "comparison" | "preview"): Promise<void> {
  const userId = directUserId.value.trim();
  if (!userId || !canReadAccessControl.value || diagnosticLoading.value) return;
  const validUntil = userGrantExpiry(duration.value, durationUnit.value);
  if (mode === "preview" && (!canSubmitUserGrant.value || !validUntil)) return;
  const request = ++diagnosticRequest;
  diagnosticLoading.value = true;
  diagnosticError.value = "";
  try {
    const result = mode === "comparison"
      ? await knowledgeBaseGovernanceApi.getUserAuthorizationComparison(userId)
      : await knowledgeBaseGovernanceApi.previewResourceAuthorization({
        subject_type: "USER",
        subject_id: userId,
        knowledge_base_id: props.kbId,
        valid_until: validUntil,
        grant_reason: directUserReason.value.trim(),
      });
    if (request === diagnosticRequest) diagnostic.value = result;
  } catch (caught) {
    if (request !== diagnosticRequest) return;
    diagnostic.value = null;
    diagnosticError.value = messageFor(caught, "无法读取授权诊断。");
  } finally {
    if (request === diagnosticRequest) diagnosticLoading.value = false;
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
        <h2>查询授权</h2>
      </div>
      <div class="access-actions">
        <button
          v-if="accessControl"
          type="button"
          aria-haspopup="dialog"
          :disabled="loading"
          @click="exceptionDialog?.showModal()"
        >
          <UserRoundPlus :size="16" />{{ canManageGrants ? "个人例外" : "权限诊断" }}
        </button>
        <SourceEgressGrants :kb-id="kbId" :kb-name="accessControl?.knowledge_base.name" />
        <ConsoleRefreshButton :disabled="loading || saving" :loading="loading" @refresh="loadAccessControl" />
        <button
          v-if="accessControl"
          type="button"
          class="settings-trigger"
          aria-haspopup="dialog"
          :disabled="loading"
          @click="openSettings"
        >
          <SlidersHorizontal :size="16" />{{ canManageGrants ? "设置权限" : "查看详情" }}
        </button>
      </div>
    </header>

    <p v-if="loading" class="access-state">正在读取访问控制…</p>
    <p v-if="error" class="access-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="access-notice" role="status"><Check :size="14" />{{ notice }}</p>

    <template v-if="accessControl">
      <ul v-if="activeGrants.length" class="grant-summary" aria-label="当前查询授权">
        <li v-for="grant in activeGrants" :key="grant.grant_id">
          <span class="grant-mark" :class="grant.subject_type.toLowerCase()">
            <Building2 v-if="grant.subject_type === 'DEPARTMENT'" :size="16" />
            <UserRound v-else-if="grant.subject_type === 'USER'" :size="16" />
            <ShieldCheck v-else :size="16" />
          </span>
          <strong>{{ grantSubjectLabel(grant) }}</strong>
          <span>{{ grant.subject_type === 'USER' ? '个人例外 · V2' : grant.subject_type === 'DEPARTMENT' ? '部门' : '组织' }}</span>
          <span>{{ grant.valid_until ? '至 ' + new Date(grant.valid_until).toLocaleString('zh-CN') : '永久' }}</span>
        </li>
      </ul>
      <p v-else-if="!loading" class="empty-grants">暂无有效的直接授权</p>

      <dialog
        ref="settingsDialog"
        class="exception-dialog settings-dialog"
        aria-labelledby="settings-title"
        @cancel="saving && $event.preventDefault()"
      >
        <header class="exception-head">
          <span class="access-icon"><SlidersHorizontal :size="19" /></span>
          <div>
            <h2 id="settings-title">{{ canManageGrants ? "设置权限" : "授权详情" }}</h2>
            <span>{{ accessControl.knowledge_base.name || kbId }}</span>
          </div>
          <button type="button" class="workspace-drawer-close" aria-label="关闭权限设置" :disabled="saving" @click="settingsDialog?.close()">
            <X :size="17" />
          </button>
        </header>
        <div v-if="canManageGovernance && canManageGrants" class="settings-switch">
          <button type="button" :aria-pressed="!showRecords" :disabled="saving" @click="showRecords = false">查询范围</button>
          <button type="button" :aria-pressed="showRecords" :disabled="saving" @click="showRecords = true">授权记录（{{ currentGrants.length }}）</button>
        </div>
        <p v-if="error" class="access-error" role="alert">{{ error }}</p>
        <p v-if="notice" class="access-notice" role="status">{{ notice }}</p>
        <form v-if="!showRecords && canManageGovernance && canManageGrants" class="access-form" @submit.prevent="saveAccessControl">
          <fieldset class="scope-fields" :disabled="saving">
            <div class="governance-grid">
              <label>
                <span>归属部门</span>
                <AppSelect
                  v-model="ownerDepartmentId"
                  :options="ownerDepartmentOptions"
                  aria-label="归属部门"
                />
              </label>

              <label>
                <span>分类状态</span>
                <AppSelect
                  v-model="classificationStatus"
                  :options="classificationOptions"
                  aria-label="分类状态"
                />
                <small v-if="classificationStatus === 'SPLIT_REQUIRED' || classificationStatus === 'EXCLUDED'">该状态下不参与普通检索。</small>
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
                  <Building2 :size="16" />仅归属部门
                </button>
                <button
                  type="button"
                  data-scope="specified_departments"
                  :aria-pressed="queryScope === 'specified_departments'"
                  :class="{ active: queryScope === 'specified_departments' }"
                  @click="selectQueryScope('specified_departments')"
                >
                  <Building2 :size="16" />指定部门
                </button>
                <button
                  type="button"
                  data-scope="organization"
                  :aria-pressed="queryScope === 'organization'"
                  :class="{ active: queryScope === 'organization' }"
                  @click="selectQueryScope('organization')"
                >
                  <ShieldCheck :size="16" />企业全员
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
          </fieldset>
          <footer class="access-footer">
            <p v-if="queryScope === 'specified_departments' && !selectedDepartmentIds.includes(ownerDepartmentId)">归属部门不会自动获得查询权限。</p>
            <button type="button" class="cancel-settings" :disabled="saving" @click="settingsDialog?.close()">取消</button>
            <button type="submit" :disabled="!canSubmit || !scopeChanged">
              {{ saving ? "保存中…" : "保存访问控制" }}
            </button>
          </footer>
        </form>

        <section v-else class="grant-section" aria-label="授权记录">
          <header>
            <h3>已配置的查询权限</h3>
            <span v-if="canManageGrants">{{ scopeChanged ? "请先保存或取消范围修改" : "启停立即生效" }}</span>
            <span v-else>{{ departmentById.get(ownerDepartmentId)?.display_name || "未设置归属部门" }} · {{ classificationOptions.find(option => option.value === classificationStatus)?.label }}</span>
          </header>
          <ul v-if="currentGrants.length">
            <li v-for="grant in currentGrants" :key="grant.grant_id">
              <span class="grant-mark" :class="grant.subject_type.toLocaleLowerCase()">
                <Building2 v-if="grant.subject_type === 'DEPARTMENT'" :size="15" />
                <UserRound v-else-if="grant.subject_type === 'USER'" :size="15" />
                <ShieldCheck v-else :size="15" />
              </span>
              <span class="grant-copy">
                <strong>{{ grantSubjectLabel(grant) }}</strong>
                <span v-if="grant.subject_type === 'USER'">个人例外 · V2</span>
                <span v-if="grant.valid_until">至 {{ new Date(grant.valid_until).toLocaleString("zh-CN") }}</span>
                <span v-else-if="grant.subject_type !== 'USER' && grant.status === 'ACTIVE'">永久</span>
                <span v-else-if="grant.subject_type === 'USER'">缺少到期时间</span>
              </span>
              <span class="grant-status" :class="statusName(grant) === '已启用' ? 'active' : 'inactive'">{{
                statusName(grant)
              }}</span>
              <button v-if="canManageGrants && grant.status !== 'REVOKED'" type="button" :disabled="saving || scopeChanged" @click="toggleGrant(grant)">
                {{ grant.status === "ACTIVE" ? "停用" : "启用" }}
              </button>
            </li>
          </ul>
          <p v-else class="empty-grants">暂无查询授权</p>
        </section>
      </dialog>

      <dialog
        ref="exceptionDialog"
        class="exception-dialog"
        aria-labelledby="exception-title"
        @cancel="saving && $event.preventDefault()"
        @close="resetException"
      >
        <header class="exception-head">
          <span class="access-icon"><UserRoundPlus :size="19" /></span>
          <div>
            <h2 id="exception-title">{{ canManageGrants ? "个人例外" : "权限诊断" }}</h2>
            <span>{{ accessControl.knowledge_base.name || kbId }}</span>
          </div>
          <button type="button" class="workspace-drawer-close" aria-label="关闭弹窗" :disabled="saving" @click="exceptionDialog?.close()">
            <X :size="17" />
          </button>
        </header>
        <div class="exception-body">
          <div class="shadow-grid">
            <label>
              <span>用户 ID</span>
              <input v-model="directUserId" maxlength="64" autocomplete="off" autofocus :disabled="saving || diagnosticLoading">
            </label>
            <div v-if="canManageGrants" class="duration">
              <span>有效期</span>
              <div role="group" aria-label="有效期单位">
                <input v-model="duration" type="number" min="1" step="1" required aria-label="有效期数值" :disabled="saving || diagnosticLoading">
                <button
                  v-for="unit in durationOptions"
                  :key="unit.value"
                  type="button"
                  :aria-pressed="durationUnit === unit.value"
                  :disabled="saving || diagnosticLoading"
                  @click="durationUnit = unit.value"
                >
                  {{ unit.label }}
                </button>
              </div>
            </div>
            <label v-if="canManageGrants" class="reason">
              <span>例外原因</span>
              <textarea v-model="directUserReason" rows="3" maxlength="256" placeholder="至少 3 个字符，将记录到审计日志" :disabled="saving || diagnosticLoading" />
            </label>
          </div>
          <p v-if="canManageGrants" class="shadow-state">个人例外仅用于 V2，不改变 V1 查询权限。</p>
          <p v-if="diagnosticLoading" class="shadow-state" role="status">正在读取诊断…</p>
          <p v-else-if="diagnosticError" class="access-error" role="alert">{{ diagnosticError }}</p>
          <pre v-else-if="diagnostic" class="diagnostic-output">{{ diagnosticText(diagnostic) }}</pre>
        </div>
        <footer class="shadow-actions">
          <button type="button" :disabled="!directUserId.trim() || diagnosticLoading || saving" @click="loadShadowDiagnostic('comparison')">比较 V1 / V2</button>
          <button v-if="canManageGrants" type="button" :disabled="!canSubmitUserGrant" @click="loadShadowDiagnostic('preview')">预演权限</button>
          <button v-if="canManageGrants" class="save-exception" type="button" :disabled="!canSubmitUserGrant" @click="createShadowUserGrant">
            {{ saving ? "保存中…" : "保存个人例外" }}
          </button>
        </footer>
      </dialog>
    </template>
  </section>
</template>

<style scoped>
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
  background: var(--c-surface-soft);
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
.access-heading h2 {
  margin: 0;
  color: var(--kb-text);
  font-size: var(--text-chat);
}
.access-actions,
.shadow-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.access-actions > button,
.shadow-actions button,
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
.shadow-actions button:disabled,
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
.access-form { padding: 20px 24px; }
.scope-fields { margin: 0; padding: 0; min-width: 0; border: 0; }
.grant-summary { margin: 0; padding: 0 20px; list-style: none; }
.grant-summary li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) minmax(120px, 20%) minmax(190px, 24%);
  gap: 12px;
  align-items: center;
  padding: 14px 0;
  font-size: var(--text-body);
  color: var(--kb-sub);
}
.grant-summary li + li { border-top: 1px solid var(--kb-border); }
.grant-summary strong { overflow-wrap: anywhere; color: var(--kb-text); }
.grant-summary span:last-child { text-align: right; }
.settings-switch { display: flex; gap: 20px; padding: 0 24px; border-bottom: 1px solid var(--kb-border); }
.settings-switch button {
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  padding: 13px 0;
  color: var(--kb-sub);
}
.settings-switch button[aria-pressed="true"] { color: var(--c-brand-link); border-bottom-color: currentColor; }
.access-actions .settings-trigger { background: var(--kb-green); color: var(--c-on-brand); border-color: var(--kb-green); }
.governance-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.governance-grid label,
.shadow-grid label,
.duration {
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
  align-items: center;
  justify-content: center;
  gap: 8px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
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
  margin: 20px 24px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  overflow: hidden;
}
.exception-dialog {
  width: min(560px, calc(100vw - 48px));
  max-height: calc(100dvh - 64px);
  margin: auto;
  padding: 0;
  border: 1px solid var(--kb-border);
  border-radius: var(--r-panel);
  background: var(--kb-surface);
  color: var(--kb-text);
  box-shadow: var(--elevation-prominent);
}
.settings-dialog { width: min(720px, calc(100vw - 48px)); }
.settings-dialog .department-picker { max-height: 30vh; overflow: auto; }
.exception-dialog::backdrop { background: var(--overlay-mask); }
.exception-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 20px 24px;
  border-bottom: 1px solid var(--kb-border);
}
.exception-head h2 { margin: 0 0 3px; font-size: 18px; }
.exception-head div { min-width: 0; overflow-wrap: anywhere; }
.exception-head div span, .shadow-state { color: var(--kb-muted); font-size: var(--text-label); }
.exception-head button { margin-left: auto; }
.exception-body { display: grid; gap: 14px; padding: 22px 24px; }
.exception-body p { margin: 0; }
.shadow-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.shadow-grid label:only-child, .reason { grid-column: 1 / -1; }
.shadow-grid input, .shadow-grid textarea { min-width: 0; width: 100%; font: inherit; }
.shadow-grid textarea { resize: vertical; min-height: 78px; }
.duration > div { display: flex; align-items: stretch; gap: 3px; }
.duration input { margin-right: 5px; }
.duration button {
  flex: 0 0 44px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: var(--c-surface-soft);
  color: var(--kb-sub);
}
.duration button[aria-pressed="true"] {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  border-color: var(--kb-border-strong);
}
.shadow-actions {
  padding: 16px 24px;
  border-top: 1px solid var(--kb-border);
  background: var(--c-surface-soft);
}
.shadow-actions .save-exception {
  margin-left: auto;
  color: var(--c-on-brand);
  border-color: var(--kb-green);
  background: var(--kb-green);
}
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
.grant-section header > span {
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
  display: flex;
  align-items: center;
  min-width: 0;
  gap: 12px;
}
.grant-copy strong {
  overflow: hidden;
  color: var(--kb-text);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.grant-copy span {
  white-space: nowrap;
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
.access-footer .cancel-settings {
  margin-left: auto;
  background: var(--c-surface);
  color: var(--kb-text);
  min-width: 72px;
  border-color: var(--kb-border);
  box-shadow: none;
}
.access-footer button {
  min-width: 132px;
  border-color: var(--kb-green);
  background: var(--kb-green);
  color: var(--c-on-brand);
  box-shadow: 0 8px 18px rgba(var(--c-brand-rgb), 0.13);
}
</style>
