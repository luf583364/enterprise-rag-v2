<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { dataPlatformApi, type DataQueryRule, type DataQueryRuleGrant } from "@/api/dataPlatform";
import { identityApi, IdentityApiError } from "@/api/identity";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useQueryGrantStatus } from "@/composables/useQueryGrantStatus";
import ConsoleDialog from "./ConsoleDialog.vue";
import GrantExpirySelect from "./authorization/GrantExpirySelect.vue";
import { useQueryGrantFields } from "./authorization/useQueryGrantFields";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { useAuthStore } from "@/stores/auth";
import type { Department, UserDirectoryItem } from "@/types/identity";
import { explainEffectiveAccess } from "@/modules/console/api/authorizationOperations";
import type { AuthorizationExplainResponse } from "@/modules/console/api/types";
import { displayProtocolValue } from "@/modules/console/pages/authorizationDisplay";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const panel = ref<"grant" | "records" | "state" | "explain" | null>(null);
const auth = useAuthStore();
const canRead = computed(() => auth.isAuthenticated && auth.hasCapability("authorization.grant.read"));
const canManage = computed(() => canRead.value && auth.hasCapability("authorization.grant.manage"));
const rules = ref<DataQueryRule[]>([]);
const selectedId = ref("");
const selected = computed(() => rules.value.find(rule => rule.rule_id === selectedId.value));
const nextEnabled = computed(() => Boolean(selected.value && (!selected.value.enabled || selected.value.reason_code === "data_query_rule_definition_conflict")));
const ruleStatus = computed(() => {
  if (!auth.hasCapability("business.analytics.execute")) return "缺少业务查询功能权限";
  switch (selected.value?.reason_code) {
    case "allowed": return "来源与规则授权均已通过";
    case "data_query_rule_forbidden": return "尚未获得此来源或规则的查询授权";
    case "data_query_rule_definition_conflict": return "规则定义已更新，需要核对并重新发布状态";
    case "data_query_rule_not_ready": return "规则的数据来源尚未就绪";
    case "data_query_rule_disabled": return "规则已停用";
    default: return "请核对规则状态与查询权限";
  }
});
const grants = ref<DataQueryRuleGrant[]>([]);
const { activeGrants, statusName } = useQueryGrantStatus(grants);
const departments = ref<Department[]>([]);
const users = ref<UserDirectoryItem[]>([]);
const subjectType = ref<"DEPARTMENT" | "USER">("DEPARTMENT");
const subjectId = ref("");
const query = ref("");
const { reason, customReason, reasonOptions, grantReason, until, validity, validityOptions, hasValidity, resetValidity, resolveExpiry }
  = useQueryGrantFields(subjectType, ["规则维护", "查询口径调整"]);
const loading = ref(false);
const grantsLoading = ref(false);
const saving = ref(false);
const findingUsers = ref(false);
const error = ref("");
const notice = ref("");
const explanation = ref<AuthorizationExplainResponse | null>(null);
const explaining = ref(false);
let explainGeneration = 0;
let explainController: AbortController | undefined;
let listController: AbortController | undefined;
let grantsController: AbortController | undefined;
let saveController: AbortController | undefined;
let userGeneration = 0;
const ruleOptions = computed(() => rules.value.map(rule => ({ value: rule.rule_id,
  label: `${rule.display_name} · ${rule.enabled ? "已启用" : "已停用"}${!rule.source_ready ? " · 来源未就绪" : rule.reason_code === "data_query_rule_definition_conflict" ? " · 定义待确认" : ""}`,
})));
const subjectOptions = computed(() => subjectType.value === "DEPARTMENT"
  ? departments.value.map(item => ({ value: item.department_id, label: item.display_name }))
  : users.value.map(item => ({ value: item.user_id, label: `${item.display_name}（${item.username}）` })));
const canSave = computed(() => canManage.value && selected.value && !loading.value && !grantsLoading.value && !saving.value
  && Boolean(subjectId.value && grantReason.value.length >= 3) && hasValidity.value);

function clearSelection(): void {
  grantsController?.abort(); saveController?.abort();
  grants.value = []; saving.value = false; grantsLoading.value = false;
  closePanel();
  error.value = ""; notice.value = "";
}
function openPanel(view: NonNullable<typeof panel.value>) {
  notice.value = "";
  subjectType.value = view === "explain" ? "USER" : "DEPARTMENT";
  resetValidity();
  panel.value = view;
}
function closePanel() {
  panel.value = null;
  query.value = "";
  subjectId.value = ""; reason.value = ""; customReason.value = ""; resetValidity();
  userGeneration++; findingUsers.value = false;
  clearExplanation();
}
function clearExplanation(): void { explainController?.abort(); explainGeneration++; explanation.value = null; explaining.value = false; }
async function explainUser(): Promise<void> {
  if (!canRead.value || subjectType.value !== "USER" || findingUsers.value || !subjectId.value || !selected.value || explaining.value || saving.value) return;
  const generation = ++explainGeneration; explaining.value = true; explanation.value = null; error.value = "";
  const controller = explainController = new AbortController();
  try {
    const result = await explainEffectiveAccess({ user_id: subjectId.value, resource_type: "DATA_QUERY_RULE", resource_id: selected.value.rule_id, action: "QUERY" }, controller.signal);
    if (generation === explainGeneration) explanation.value = result;
  } catch (caught) { if (generation === explainGeneration) error.value = message(caught); }
  finally { if (generation === explainGeneration) explaining.value = false; }
}
function message(caught: unknown): string {
  if (caught instanceof IdentityApiError && caught.status === 409) return "规则或授权已被其他管理员修改，已刷新最新状态，请核对后重新操作。";
  if (caught instanceof IdentityApiError && [401, 403].includes(caught.status)) return "当前会话无权管理查询规则或授权，请重新登录或联系管理员。";
  if (caught instanceof IdentityApiError && caught.status === 503) return "查询规则管理暂不可用，请联系管理员核对服务启用状态后重试。";
  return caught instanceof Error ? caught.message : "查询规则操作失败，请重试。";
}
async function loadRules(): Promise<void> {
  listController?.abort(); clearSelection();
  selectedId.value = ""; rules.value = []; departments.value = []; users.value = [];
  loading.value = false;
  if (!canRead.value) return;
  const controller = listController = new AbortController(); loading.value = true;
  try {
    const entries = await dataPlatformApi.adminRules(controller.signal);
    if (controller.signal.aborted) return;
    rules.value = entries; selectedId.value = entries[0]?.rule_id ?? "";
    if (canManage.value && auth.hasCapability("identity.department.read")) {
      const entries = await identityApi.listDepartments();
      if (!controller.signal.aborted) departments.value = entries.filter(item => item.status === "ACTIVE");
    }
  } catch (caught) { if (!controller.signal.aborted) error.value = message(caught); }
  finally { if (!controller.signal.aborted) loading.value = false; }
}
async function loadGrants(): Promise<void> {
  grantsController?.abort(); grants.value = []; grantsLoading.value = false;
  const rule = selected.value;
  if (!canRead.value || !rule) return;
  const controller = grantsController = new AbortController(); grantsLoading.value = true;
  try {
    const entries = await dataPlatformApi.grants(rule.rule_id, controller.signal);
    if (!controller.signal.aborted) grants.value = entries;
  } catch (caught) { if (!controller.signal.aborted) error.value = message(caught); }
  finally { if (!controller.signal.aborted) grantsLoading.value = false; }
}
async function findUsers(): Promise<void> {
  if (!canManage.value || !auth.hasCapability("identity.user.read")) return;
  const generation = ++userGeneration; findingUsers.value = true; subjectId.value = ""; users.value = [];
  try {
    const result = await identityApi.listUsers({ status: "ACTIVE", query: query.value, pageSize: 100 });
    if (generation !== userGeneration) return;
    users.value = result.items;
    notice.value = result.total > result.items.length ? "搜索结果较多，请输入更完整的姓名或账号。" : "";
  } catch (caught) { if (generation === userGeneration) error.value = message(caught); }
  finally { if (generation === userGeneration) findingUsers.value = false; }
}
async function changeState(): Promise<void> {
  const rule = selected.value;
  if (!canManage.value || !rule || saving.value || loading.value || grantReason.value.length < 3 || (nextEnabled.value && !rule.source_ready)) return;
  const identity = auth.identityRevision;
  const authority = auth.accessContext?.authorization_revision;
  clearExplanation();
  const controller = saveController = new AbortController(); saving.value = true; error.value = ""; notice.value = "";
  try {
    const updated = await dataPlatformApi.setEnabled(rule, nextEnabled.value, grantReason.value, controller.signal);
    if (controller.signal.aborted) return;
    rules.value = rules.value.map(item => item.rule_id === updated.rule_id ? updated : item);
    closePanel();
    notice.value = `规则已${updated.enabled ? "启用" : "停用"}，Agent 与 BI 的后续查询按新状态执行。`;
  } catch (caught) {
    if (!controller.signal.aborted) {
      if (caught instanceof IdentityApiError && caught.status === 409) await loadRules();
      if (identity === auth.identityRevision && authority === auth.accessContext?.authorization_revision && canRead.value) error.value = message(caught);
    }
  } finally { if (!controller.signal.aborted) saving.value = false; }
}
async function saveGrant(): Promise<void> {
  if (!canSave.value || !selected.value) return;
  const expiry = resolveExpiry();
  if ("error" in expiry) { error.value = expiry.error; return; }
  const rule = selected.value;
  const existing = grants.value.find(grant => grant.subject_type === subjectType.value && grant.subject_id === subjectId.value);
  clearExplanation();
  const controller = saveController = new AbortController(); saving.value = true; error.value = ""; notice.value = "";
  try {
    await dataPlatformApi.grant(rule.rule_id, {
      subject_type: subjectType.value, subject_id: subjectId.value, grant_reason: grantReason.value,
      valid_until: expiry.validUntil, expected_revision: existing?.revision ?? -1,
    }, controller.signal);
    if (controller.signal.aborted) return;
    await loadGrants();
    if (!controller.signal.aborted) {
      closePanel();
      notice.value = "授权已保存，查询还需具备来源授权和业务功能权限。";
    }
  } catch (caught) {
    if (!controller.signal.aborted) {
      if (caught instanceof IdentityApiError && caught.status === 409) await loadGrants();
      if (!controller.signal.aborted) error.value = message(caught);
    }
  } finally { if (!controller.signal.aborted) saving.value = false; }
}
async function revoke(grant: DataQueryRuleGrant): Promise<void> {
  const rule = selected.value;
  if (!canManage.value || !rule || saving.value || grantsLoading.value) return;
  if (grant.resource_id !== rule.rule_id) { error.value = "授权所属规则已变化，请刷新后操作。"; return; }
  clearExplanation();
  const controller = saveController = new AbortController(); saving.value = true; error.value = ""; notice.value = "";
  try {
    await dataPlatformApi.revoke(rule.rule_id, grant, controller.signal);
    if (controller.signal.aborted) return;
    await loadGrants();
    if (!controller.signal.aborted) notice.value = "此条授权已撤销；其他个人、部门或组织授权仍可能提供有效访问权限。";
  } catch (caught) {
    if (!controller.signal.aborted) {
      if (caught instanceof IdentityApiError && caught.status === 409) await loadGrants();
      if (!controller.signal.aborted) error.value = message(caught);
    }
  } finally { if (!controller.signal.aborted) saving.value = false; }
}
function subjectName(grant: DataQueryRuleGrant): string {
  if (grant.subject_type === "USER") return users.value.find(item => item.user_id === grant.subject_id)?.display_name ?? grant.subject_id;
  if (grant.subject_type === "DEPARTMENT") return departments.value.find(item => item.department_id === grant.subject_id)?.display_name ?? grant.subject_id;
  return "组织授权";
}
watch(selectedId, () => { clearSelection(); void loadGrants(); }, { flush: "sync" });
watch(subjectType, () => { subjectId.value = ""; userGeneration++; findingUsers.value = false; });
watch([subjectId, subjectType], clearExplanation, { flush: "sync" });
watch([() => auth.identityRevision, () => auth.accessContext?.authorization_revision, canRead, canManage],
  () => { void loadRules(); }, { immediate: true, flush: "sync" });
onBeforeUnmount(() => { listController?.abort(); clearSelection(); });
</script>

<template>
  <section v-if="canRead" class="access-panel" aria-labelledby="data-query-rules-title">
    <div class="panel-heading"><h2 id="data-query-rules-title">数据查询规则与权限</h2><ConsoleRefreshButton :loading="loading" :disabled="saving" label="刷新规则与权限" @refresh="loadRules" /></div>
    <p v-if="error && !panel" class="error" role="alert">{{ error }}</p><p v-if="notice && !panel" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">正在读取查询规则…</p>
    <div v-if="rules.length" class="rule-toolbar">
      <label>查询规则<AppSelect v-model="selectedId" :options="ruleOptions" :disabled="loading || saving || !rules.length" aria-label="管理查询规则" placeholder="暂无已发布规则" /></label>
      <div v-if="selected" class="rule-summary">
        <strong>{{ selected.source_id }} · {{ selected.source_ready ? "来源就绪" : "来源未就绪" }}</strong>
        <span>当前账号 · {{ selected.can_execute && auth.hasCapability("business.analytics.execute") ? "可执行" : ruleStatus }}</span>
      </div>
      <button v-if="canManage" :disabled="loading || saving" @click="openPanel('state')">{{ nextEnabled ? '启用规则' : '停用规则' }}</button>
    </div>
    <p v-else-if="!loading && !error">暂无可管理的已发布查询规则。</p>
    <template v-if="selected">
      <div class="panel-heading">
        <strong>直接授权</strong>
        <div class="rule-actions">
          <button :disabled="loading || saving" @click="openPanel('records')">授权记录</button>
          <button v-if="canManage && auth.hasCapability('identity.user.read')" :disabled="loading || saving" @click="openPanel('explain')">权限诊断</button>
          <button v-if="canManage" class="primary" :disabled="loading || grantsLoading || saving" @click="openPanel('grant')">设置权限</button>
        </div>
      </div>
      <p v-if="grantsLoading" role="status">正在读取规则授权…</p>
      <div v-else-if="!error || grants.length" class="subjects">
        <span v-for="grant in activeGrants" :key="grant.grant_id">
          {{ subjectName(grant) }}<small v-if="grant.valid_until">至 {{ new Date(grant.valid_until).toLocaleDateString() }}</small>
        </span>
        <span v-if="!activeGrants.length">暂无有效的直接授权</span>
      </div>
      <ConsoleDialog
        v-if="panel" :busy="saving"
        :title="panel === 'records' ? '授权记录' : panel === 'explain' ? '权限诊断' : panel === 'grant' ? '设置权限' : nextEnabled ? '启用规则' : '停用规则'"
        :size="panel === 'records' ? 'drawer' : undefined" @close="closePanel"
      >
        <strong>{{ selected.display_name }} · v{{ selected.rule_version }}</strong>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="notice" role="status">{{ notice }}</p>
        <div v-if="panel === 'state'" class="rule-context">
          <span>{{ selected.source_id }} · {{ selected.source_version || '版本未知' }} · 修订 {{ selected.revision }}</span>
          <span>数据截止 {{ selected.data_as_of || '未知' }} · {{ selected.source_ready ? '来源就绪' : '来源未就绪' }}</span>
          <span>变更将影响 Agent 和 BI 的后续查询。</span>
        </div>
        <form v-if="canManage && panel !== 'records'" id="rule-edit" @submit.prevent="panel === 'state' ? changeState() : panel === 'grant' ? saveGrant() : explainUser()">
          <fieldset :disabled="loading || saving || grantsLoading">
            <template v-if="panel !== 'explain'">
              <label class="reason" for="query-rule-reason">操作原因
                <AppSelect id="query-rule-reason" v-model="reason" :options="reasonOptions" :disabled="saving || loading || grantsLoading" aria-label="操作原因" placeholder="请选择操作原因" />
              </label>
              <label v-if="reason === 'other'" class="reason">补充原因<input v-model="customReason" minlength="3" maxlength="256" required placeholder="简要说明用途（至少 3 个字）"></label>
            </template>
            <template v-if="panel !== 'state'">
              <label v-if="panel === 'grant'">授权对象类型<AppSelect v-model="subjectType" :options="[{ value: 'DEPARTMENT', label: '部门' }, { value: 'USER', label: '个人' }]" :disabled="saving || grantsLoading" aria-label="规则授权对象类型" /></label>
              <template v-if="subjectType === 'USER'"><label>搜索人员<input v-model="query" placeholder="姓名或账号"></label><button type="button" :disabled="findingUsers || !auth.hasCapability('identity.user.read')" @click="findUsers">{{ findingUsers ? '搜索中…' : '搜索人员' }}</button></template>
              <label>授权对象<AppSelect v-model="subjectId" :options="subjectOptions" :disabled="saving || grantsLoading || findingUsers || !subjectOptions.length" aria-label="规则授权对象" :placeholder="subjectType === 'DEPARTMENT' ? '请选择部门' : '请选择搜索到的人员'" /></label>
              <label v-if="panel === 'grant'" for="query-rule-validity">授权有效期
                <AppSelect id="query-rule-validity" v-model="validity" :options="validityOptions" :disabled="saving || loading || grantsLoading" aria-label="规则授权有效期" placeholder="请选择有效期" />
              </label>
              <GrantExpirySelect v-if="panel === 'grant' && validity === 'custom'" v-model="until" :disabled="saving || loading || grantsLoading" />
            </template>
          </fieldset>
        </form>
        <section v-if="explanation" class="rule-context" aria-label="人员有效权限解释">
          <strong>当前有效访问 <StatusBadge :tone="explanation.decision === 'ALLOW' ? 'success' : 'danger'">{{ displayProtocolValue(explanation.decision) }}</StatusBadge></strong>
          <span>业务查询功能：{{ explanation.functional_capability_allowed ? '已授权' : '未授权' }} · 规则授权：{{ explanation.data_query_rule?.rule_authorized ? '已授权' : '未授权' }} · 来源授权：{{ explanation.data_query_rule?.source_authorized ? '已授权' : '未授权' }}</span>
          <span v-for="source in explanation.resource_sources" :key="`rule:${source.grant_id}:${source.membership_id}`">规则依据：{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : '' }}</span>
          <span v-for="source in explanation.data_query_rule?.source_sources || []" :key="`source:${source.grant_id}:${source.membership_id}`">来源依据：{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : '' }}</span>
          <span v-for="reasonCode in explanation.reason_codes" :key="reasonCode">{{ displayProtocolValue(reasonCode) }}</span>
        </section>
        <p v-if="panel === 'grant'">查询还需要业务功能权限和数据来源授权。</p>
        <template v-if="panel === 'records'">
          <p>撤销单条授权后，其他授权仍可能生效。</p>
          <p v-if="grantsLoading" role="status">正在读取规则授权…</p>
          <div v-else-if="grants.length" class="table-wrap">
            <table>
              <thead><tr><th>对象</th><th>状态</th><th>生效时间</th><th>到期时间</th><th>原因</th><th>修订</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="grant in grants" :key="grant.grant_id">
                  <td>{{ subjectName(grant) }}</td><td>{{ statusName(grant) }}</td><td>{{ grant.valid_from ? new Date(grant.valid_from).toLocaleString() : '即刻生效' }}</td>
                  <td>{{ grant.valid_until ? new Date(grant.valid_until).toLocaleString() : '未设到期' }}</td><td>{{ grant.grant_reason || '—' }}</td><td>{{ grant.revision }}</td>
                  <td><button v-if="canManage && grant.status !== 'REVOKED'" type="button" :disabled="saving" @click="revoke(grant)">撤销规则授权</button><span v-else>—</span></td>
                </tr>
              </tbody>
            </table>
          </div><p v-else-if="!error">此规则暂无单独配置的授权。</p>
        </template>
        <template v-if="canManage && panel !== 'records'" #footer>
          <button type="button" :disabled="saving" @click="closePanel">取消</button>
          <button v-if="panel === 'state'" class="primary" type="submit" form="rule-edit" :disabled="saving || grantsLoading || grantReason.length < 3 || (nextEnabled && !selected.source_ready)">{{ selected.reason_code === 'data_query_rule_definition_conflict' ? '确认当前定义并启用' : selected.enabled ? '停用规则' : '启用规则' }}</button>
          <button v-else-if="panel === 'grant'" type="submit" form="rule-edit" class="primary" :disabled="!canSave">{{ saving ? '保存中…' : '保存规则授权' }}</button>
          <button v-else type="submit" form="rule-edit" class="primary" :disabled="!subjectId || explaining || saving">{{ explaining ? '查询中…' : '查看此人员有效权限' }}</button>
        </template>
      </ConsoleDialog>
    </template>
  </section>
</template>

<style scoped>
.access-panel { margin-bottom: 24px; padding: 24px; background: var(--console-card-bg); border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; } h2 { margin: 0; font-size: var(--text-section); }
p, .rule-context { color: var(--console-text-secondary); line-height: 1.6; }.rule-context { display: grid; gap: 6px; margin: 16px 0; padding: 16px; background: var(--console-primary-soft); border-radius: 10px; font-size: var(--text-label); }
fieldset { display: flex; flex-wrap: wrap; align-items: end; gap: 14px; margin: 20px 0 0; padding:0; border:0; min-width:0; }
label { display: grid; gap: 7px; font-size: var(--text-label); } input { min-height: 36px; max-width: 100%; } button { min-height: 36px; max-width: 100%; padding: 7px 10px; border: var(--border-width) solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); color: inherit; font: inherit; }
button { cursor: pointer; } button:disabled { opacity: .5; cursor: default; } button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.rule-toolbar,.rule-actions,.subjects { display:flex; align-items:center; flex-wrap:wrap; gap:10px; }
.rule-toolbar { padding:18px 0; border-bottom:1px solid var(--console-border); margin-bottom:16px; gap:24px; align-items:end; }
.rule-toolbar label { width:min(400px,100%); }
.rule-summary { flex:1; display:grid; gap:6px; }
.rule-summary span,.subjects { font-size:var(--text-label); color:var(--console-text-secondary); }
.subjects { margin-top:12px; }
.subjects span { background:var(--console-neutral-soft); border-radius:6px; padding:6px 10px; }
.subjects small { margin-left:6px; }
button.primary { background:var(--console-primary); color:var(--c-on-brand); border-color:var(--console-primary); }
fieldset label { min-width:0; flex:1 1 200px; }
fieldset .reason { flex-basis:100%; }
.table-wrap { overflow: auto; } table { width: 100%; border-collapse: collapse; font-size: var(--text-label); } th, td { padding: 12px; text-align: left; border-bottom: var(--border-width) solid var(--console-border); }.error { color: var(--console-danger); }
</style>
