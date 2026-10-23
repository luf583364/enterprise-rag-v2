<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Archive, Check, Info, LockKeyhole, Plus, Search, ShieldCheck, UserPlus, X } from "@lucide/vue";
import { useRoute } from "vue-router";

import { authorizationApi, AuthorizationApiError } from "@/api/authorization";
import { identityApi } from "@/api/identity";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import AppActionMenu from "@/components/ui/AppActionMenu.vue";
import type { ActionMenuItem } from "@/components/ui/AppActionMenu.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import CapabilityCatalogPicker from "@/modules/console/components/authorization/CapabilityCatalogPicker.vue";
import RoleCapabilityList from "@/modules/console/components/authorization/RoleCapabilityList.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { useAuthStore } from "@/stores/auth";
import { formatDateTime24 } from "@/utils/dateTime";
import type {
  CapabilityDefinition,
  RoleChangePreview,
  RoleDetail,
  RoleMember,
  RoleSummary,
} from "@/types/authorization";
import type { CapabilityKey, UserDirectoryItem } from "@/types/identity";

type DetailTab = "capabilities" | "members";
type LifecycleOperation = "archive" | "restore" | "delete";
type RoleActionId = "edit" | "activate" | "deactivate" | "set_capabilities" | LifecycleOperation;

const auth = useAuthStore();
const route = useRoute();
const roles = ref<RoleSummary[]>([]);
const catalog = ref<CapabilityDefinition[]>([]);
const selectedRoleId = ref("");
const selectedRole = ref<RoleDetail | null>(null);
const selectedCapabilities = ref<CapabilityKey[]>([]);
const roleCapabilities = ref<CapabilityDefinition[]>([]);
const members = ref<RoleMember[]>([]);
const memberTotal = ref<number | null>(null);
const users = ref<UserDirectoryItem[]>([]);
const roleSearch = ref("");
const activeTab = ref<DetailTab>(route.query.tab === "members" ? "members" : "capabilities");
const loading = ref(false);
const detailLoading = ref(false);
const saving = ref(false);
const error = ref("");
const detailError = ref("");
const notice = ref("");
const archivedView = ref(false);
const archiveEnabled = ref(false);
const lifecycleTarget = ref<RoleDetail | null>(null);
const lifecycleReasonInput = ref<HTMLInputElement | null>(null);
const archiveViewButton = ref<HTMLButtonElement | null>(null);
let lifecycleReturnFocus: HTMLElement | null = null;
const lifecycle = reactive({ operation: "archive" as LifecycleOperation, reason: "", confirmKey: "" });
const lifecycleLabel = computed(() => ({ archive: "归档角色", restore: "恢复角色", delete: "删除角色" })[lifecycle.operation]);
let workspaceRequest = 0;
let detailRequest = 0;
const capabilityEditorOpen = ref(false);
const descriptionExpanded = ref(false);
const descriptionOverflow = ref(false);
const descriptionElement = ref<HTMLParagraphElement | null>(null);
let descriptionObserver: ResizeObserver | undefined;

const editorOpen = ref(false);
const editorMode = ref<"create" | "edit">("create");
const editor = reactive({ key: "", name: "", description: "", reason: "", capabilities: [] as CapabilityKey[] });

const assignmentOpen = ref(false);
const revokeTarget = ref<RoleMember | null>(null);
const assignment = reactive({ user_id: "", valid_from: "", valid_until: "", reason: "" });

const previewOpen = ref(false);
const previewTitle = ref("");
const preview = ref<RoleChangePreview | null>(null);
const previewError = ref("");
let previewCommit: (() => Promise<void>) | null = null;

const canManageRoles = computed(() => auth.hasCapability("system.platform.manage"));
const canAssignRoles = computed(() => auth.hasCapability("identity.role.assign"));
const visibleRoles = computed(() => {
  const keyword = roleSearch.value.trim().toLocaleLowerCase();
  if (!keyword) return roles.value;
  return roles.value.filter((role) =>
    [role.key, role.name, role.description ?? ""].some((value) =>
      value.toLocaleLowerCase().includes(keyword),
    ),
  );
});
const userOptions = computed(() => users.value.map((user) => ({
  value: user.user_id,
  label: `${user.display_name} · @${user.username}`,
  disabled: user.status !== "ACTIVE",
})));
const roleDescription = computed(() => {
  const role = selectedRole.value;
  if (!role) return "";
  const builtins: Record<string, string> = {
    "Built-in admin compatibility role": "系统内置管理员兼容角色。",
    "Built-in analyst compatibility role": "系统内置分析人员兼容角色。",
    "Built-in viewer compatibility role": "系统内置只读用户兼容角色。",
  };
  return (role.type === "BUILTIN" ? builtins[role.description] : undefined) ?? role.description ?? "";
});
const activeMemberCount = computed(
  () => members.value.filter((member) => member.assignment.effective).length,
);
const capabilityNameByKey = computed(
  () => new Map(catalog.value.map((capability) => [capability.key, capability.name])),
);
const canSubmitAssignment = computed(() => {
  if (saving.value || assignment.reason.trim().length < 3) return false;
  if (revokeTarget.value) return true;
  if (!assignment.user_id) return false;
  if (assignment.valid_from && assignment.valid_until) {
    return Date.parse(assignment.valid_until) > Date.parse(assignment.valid_from);
  }
  return true;
});

onMounted(loadWorkspace);
watch(descriptionElement, (element) => {
  descriptionObserver?.disconnect();
  descriptionExpanded.value = false;
  descriptionOverflow.value = false;
  if (!element) return;
  const measure = () => {
    if (!descriptionExpanded.value) descriptionOverflow.value = element.scrollHeight > element.clientHeight + 1;
  };
  measure();
  if (typeof ResizeObserver !== "undefined") {
    descriptionObserver = new ResizeObserver(measure);
    descriptionObserver.observe(element);
  }
}, { flush: "post" });
onBeforeUnmount(() => { ++workspaceRequest; ++detailRequest; descriptionObserver?.disconnect(); });
watch(() => route.query.tab, tab => { activeTab.value = tab === "members" ? "members" : "capabilities"; });
watch(() => route.query.role_id, id => {
  if (typeof id === "string" && roles.value.some(role => role.id === id)) selectedRoleId.value = id;
});
watch(lifecycleTarget, async (role) => {
  if (role) lifecycleReturnFocus = document.activeElement as HTMLElement | null;
  await nextTick();
  if (role) lifecycleReasonInput.value?.focus();
  else if (lifecycleReturnFocus?.isConnected) lifecycleReturnFocus.focus();
  else archiveViewButton.value?.focus();
});
watch(archivedView, () => {
  selectedRoleId.value = "";
  clearRoleDetail();
  roles.value = [];
  void loadWorkspace();
});
watch(selectedRoleId, (roleId) => {
  if (roleId) void loadRole(roleId);
  else clearRoleDetail();
});

async function loadWorkspace(): Promise<void> {
  if (!canManageRoles.value) {
    error.value = "当前账号没有角色管理权限。";
    return;
  }
  loading.value = true;
  const request = ++workspaceRequest;
  const archived = archivedView.value;
  error.value = "";
  try {
    const [roleResponse, capabilityItems] = await Promise.all([
      authorizationApi.listRoles(archived),
      authorizationApi.listCapabilities(),
    ]);
    if (request !== workspaceRequest) return;
    archiveEnabled.value = roleResponse.archive_enabled === true;
    const roleItems = roleResponse.items;
    roles.value = roleItems;
    catalog.value = capabilityItems;
    const nextId = roleItems.some((role) => role.id === selectedRoleId.value)
      ? selectedRoleId.value
      : roleItems.find(role => role.id === route.query.role_id)?.id ?? roleItems[0]?.id ?? "";
    if (nextId === selectedRoleId.value && nextId) await loadRole(nextId);
    else selectedRoleId.value = nextId;
    if (!nextId) clearRoleDetail();
  } catch (caught) {
    if (request === workspaceRequest) error.value = messageFor(caught);
  } finally {
    if (request === workspaceRequest) loading.value = false;
  }
}

async function loadRole(roleId: string): Promise<void> {
  clearRoleDetail();
  const request = ++detailRequest;
  detailLoading.value = true;
  try {
    const [detail, capabilityResponse, memberResponse] = await Promise.all([
      authorizationApi.getRole(roleId),
      authorizationApi.getRoleCapabilities(roleId),
      authorizationApi.listRoleUsers(roleId),
    ]);
    if (request !== detailRequest || selectedRoleId.value !== roleId) return;
    selectedRole.value = detail;
    roleCapabilities.value = capabilityResponse.capabilities;
    selectedCapabilities.value = capabilityResponse.capabilities.map((item) => item.key);
    members.value = memberResponse.items;
    memberTotal.value = memberResponse.total;
  } catch (caught) {
    if (request === detailRequest && selectedRoleId.value === roleId) detailError.value = messageFor(caught);
  } finally {
    if (request === detailRequest) detailLoading.value = false;
  }
}

function clearRoleDetail(): void {
  ++detailRequest;
  detailLoading.value = false;
  detailError.value = "";
  capabilityEditorOpen.value = false;
  selectedRole.value = null;
  roleCapabilities.value = [];
  selectedCapabilities.value = [];
  members.value = [];
  memberTotal.value = null;
}

function openCreateRole(): void {
  if (!canManageRoles.value) return;
  editorMode.value = "create";
  Object.assign(editor, { key: "", name: "", description: "", reason: "创建自定义角色", capabilities: [] });
  editorOpen.value = true;
}

function openEditRole(): void {
  const role = selectedRole.value;
  if (!role || !isActionAllowed(role, "edit")) return;
  editorMode.value = "edit";
  Object.assign(editor, {
    key: role.key,
    name: role.name,
    description: role.description ?? "",
    reason: "更新角色说明",
    capabilities: [...selectedCapabilities.value],
  });
  editorOpen.value = true;
}

async function submitRoleEditor(): Promise<void> {
  if (!canManageRoles.value || !editor.name.trim() || editor.reason.trim().length < 3) return;
  if (editorMode.value === "create") {
    if (!editor.key.trim()) return;
    await runMutation(async () => {
      const created = await authorizationApi.createRole({
        key: editor.key.trim(),
        name: editor.name.trim(),
        description: editor.description.trim(),
        capability_keys: editor.capabilities,
        reason: editor.reason.trim(),
      });
      editorOpen.value = false;
      selectedRoleId.value = created.id;
      if (archivedView.value) archivedView.value = false;
      notice.value = "自定义角色已创建。";
    });
    return;
  }
  const role = selectedRole.value;
  if (!role || !isActionAllowed(role, "edit")) return;
  await runMutation(async () => {
    await authorizationApi.updateRole(role.id, {
      name: editor.name.trim(),
      description: editor.description.trim(),
      expected_version: role.version,
      reason: editor.reason.trim(),
    });
    editorOpen.value = false;
    notice.value = "角色信息已更新。";
  });
}

async function saveCapabilities(): Promise<void> {
  const role = selectedRole.value;
  if (!role || !isActionAllowed(role, "set_capabilities")) return;
  const payload = {
    action: "SET_CAPABILITIES" as const,
    capability_keys: [...selectedCapabilities.value],
  };
  await prepareRolePreview(role, "确认变更权限能力", payload, async () => {
    await authorizationApi.replaceRoleCapabilities(role.id, {
      expected_version: role.version,
      reason: `更新角色 ${role.key} 的权限能力`,
      capability_keys: payload.capability_keys,
    });
    notice.value = "角色权限能力已更新。";
  });
}

function roleMenuItems(role: RoleDetail): ActionMenuItem[] {
  if (role.archived_at) return [
    { id: "restore", label: "恢复角色", disabled: !isActionAllowed(role, "restore"), reason: actionReason(role, "restore") },
    { id: "delete", label: "删除角色", danger: true, disabled: !isActionAllowed(role, "delete"), reason: actionReason(role, "delete") },
  ];
  const statusAction: RoleActionId = role.status === "ACTIVE" ? "deactivate" : "activate";
  return [
    { id: "edit", label: "编辑角色", disabled: !isActionAllowed(role, "edit"), reason: actionReason(role, "edit") },
    { id: "set_capabilities", label: "配置权限能力", disabled: !isActionAllowed(role, "set_capabilities"), reason: actionReason(role, "set_capabilities") },
    {
      id: statusAction,
      label: role.status === "ACTIVE" ? "停用角色" : "启用角色",
      disabled: !isActionAllowed(role, statusAction),
      reason: actionReason(role, statusAction),
      danger: statusAction === "deactivate",
    },
    ...(archiveEnabled.value ? [{ id: "archive", label: "归档角色", disabled: !isActionAllowed(role, "archive"), reason: actionReason(role, "archive") }] : []),
  ];
}

function handleRoleMenu(id: string): void {
  if (id === "edit") openEditRole();
  else if (id === "set_capabilities") {
    if (!canManageRoles.value || !selectedRole.value || !isActionAllowed(selectedRole.value, "set_capabilities")) return;
    selectedCapabilities.value = roleCapabilities.value.map(item => item.key);
    activeTab.value = "capabilities";
    capabilityEditorOpen.value = true;
  }
  else if (id === "activate" || id === "deactivate") void prepareStatusChange(id);
  else if (id === "archive" || id === "restore" || id === "delete") {
    const role = selectedRole.value;
    if (!role || !isActionAllowed(role, id)) return;
    error.value = "";
    lifecycle.operation = id;
    lifecycle.reason = "";
    lifecycle.confirmKey = "";
    lifecycleTarget.value = role;
  }
}

async function submitLifecycle(): Promise<void> {
  const role = lifecycleTarget.value;
  if (!role || saving.value || lifecycle.reason.trim().length < 3) return;
  if (lifecycle.operation === "delete" && lifecycle.confirmKey !== role.key) return;
  const payload = { expected_version: role.version, reason: lifecycle.reason.trim() };
  await runMutation(async () => {
    if (lifecycle.operation === "archive") await authorizationApi.archiveRole(role.id, payload);
    else if (lifecycle.operation === "restore") await authorizationApi.restoreRole(role.id, payload);
    else await authorizationApi.deleteRole(role.id, { ...payload, confirm_key: lifecycle.confirmKey });
    notice.value = lifecycle.operation === "restore" ? "角色已恢复为停用状态，请按需手动启用。" : lifecycle.operation === "archive" ? "角色已归档，可在归档列表中查看。" : "角色已删除，历史审计保留。";
    lifecycleTarget.value = null;
    selectedRoleId.value = "";
    clearRoleDetail();
  });
}

function keepLifecycleFocus(event: KeyboardEvent): void {
  const controls = (event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled)");
  const edge = controls[event.shiftKey ? 0 : controls.length - 1];
  if (edge && document.activeElement === edge) {
    event.preventDefault();
    controls[event.shiftKey ? controls.length - 1 : 0]?.focus();
  }
}

async function prepareStatusChange(operation: "activate" | "deactivate"): Promise<void> {
  const role = selectedRole.value;
  if (!role || !isActionAllowed(role, operation)) return;
  const payload = {
    action: "DEACTIVATE" as const,
    reason: operation === "activate" ? "重新启用自定义角色" : "停用不再使用的自定义角色",
  };
  const commit = async () => {
    const writePayload = { expected_version: role.version, reason: payload.reason };
    if (operation === "activate") await authorizationApi.activateRole(role.id, writePayload);
    else await authorizationApi.deactivateRole(role.id, writePayload);
    notice.value = operation === "activate" ? "角色已启用。" : "角色已停用。";
  };
  if (operation === "activate") await runMutation(commit);
  else await prepareRolePreview(role, "确认停用角色", { action: payload.action }, commit);
}

async function openAssignment(): Promise<void> {
  if (!canAssignRoles.value || !selectedRole.value) return;
  error.value = "";
  try {
    const directory = await identityApi.listUsers({ status: "ACTIVE", pageSize: 100 });
    users.value = directory.items;
    const requestedUserId = typeof route.query.user_id === "string" ? route.query.user_id : "";
    Object.assign(assignment, {
      user_id: directory.items.some((user) => user.user_id === requestedUserId) ? requestedUserId : "",
      valid_from: "",
      valid_until: "",
      reason: "分配工作所需角色",
    });
    revokeTarget.value = null;
    assignmentOpen.value = true;
  } catch (caught) {
    error.value = messageFor(caught);
  }
}

function openRevoke(member: RoleMember): void {
  if (!canAssignRoles.value) return;
  Object.assign(assignment, { user_id: member.user_id, valid_from: "", valid_until: "", reason: "撤销不再需要的角色" });
  revokeTarget.value = member;
  assignmentOpen.value = true;
}

async function submitAssignment(): Promise<void> {
  const role = selectedRole.value;
  if (!role || !canAssignRoles.value || !canSubmitAssignment.value) return;
  const targetUserId = revokeTarget.value?.user_id ?? assignment.user_id;
  if (!targetUserId) return;
  const validFrom = toIsoDateTime(assignment.valid_from);
  const validUntil = toIsoDateTime(assignment.valid_until);
  const operation = revokeTarget.value ? "revoke" : "assign";
  const commit = async () => {
      if (operation === "assign") {
        await authorizationApi.assignUserRole(targetUserId, {
          role_id: role.id,
          expected_role_version: role.version,
          valid_from: validFrom,
          valid_until: validUntil,
          reason: assignment.reason.trim(),
        });
      } else {
        await authorizationApi.revokeUserRole(targetUserId, role.id, {
          expected_role_version: role.version,
          reason: assignment.reason.trim(),
        });
      }
      assignmentOpen.value = false;
      revokeTarget.value = null;
      notice.value = operation === "assign" ? "角色已分配。" : "角色已撤销。";
  };
  if (operation === "assign") {
    await runMutation(commit);
    return;
  }
  try {
    const result = await authorizationApi.previewUserRoleChange(targetUserId, role.id, {
      action: "REVOKE",
    });
    openPreview(result, "确认撤销角色", commit);
  } catch (caught) {
    error.value = messageFor(caught);
  }
}

async function prepareRolePreview(
  role: RoleDetail,
  title: string,
  payload: Parameters<typeof authorizationApi.previewRoleChange>[1],
  commit: () => Promise<void>,
): Promise<void> {
  if (!canManageRoles.value) return;
  try {
    const result = await authorizationApi.previewRoleChange(role.id, payload);
    openPreview(result, title, commit);
  } catch (caught) {
    error.value = messageFor(caught);
  }
}

function openPreview(result: RoleChangePreview, title: string, commit: () => Promise<void>): void {
  preview.value = result;
  previewTitle.value = title;
  previewError.value = "";
  previewCommit = commit;
  previewOpen.value = true;
}

async function confirmPreview(): Promise<void> {
  if (!preview.value?.allowed || !previewCommit) return;
  const commit = previewCommit;
  saving.value = true;
  error.value = "";
  previewError.value = "";
  try {
    await commit();
    previewOpen.value = false;
    previewCommit = null;
    await auth.loadAccessContext();
    if (!auth.hasCapability("system.platform.manage")) {
      window.location.assign("/");
      return;
    }
    await loadWorkspace();
  } catch (caught) {
    previewError.value = messageFor(caught);
    if (caught instanceof AuthorizationApiError && caught.status === 409) {
      await loadWorkspace();
    }
  } finally {
    saving.value = false;
  }
}

async function runMutation(operation: () => Promise<void>): Promise<void> {
  saving.value = true;
  error.value = "";
  try {
    await operation();
    await auth.loadAccessContext();
    if (!auth.hasCapability("system.platform.manage")) {
      window.location.assign("/");
      return;
    }
    await loadWorkspace();
  } catch (caught) {
    const message = messageFor(caught);
    if (caught instanceof AuthorizationApiError && caught.status === 409) {
      await loadWorkspace();
    }
    error.value = message;
  } finally {
    saving.value = false;
  }
}

function isActionAllowed(role: RoleDetail, action: RoleActionId): boolean {
  const serverDecision = role.actions?.[action];
  if (serverDecision) return serverDecision.allowed;
  if (action === "archive" || action === "restore" || action === "delete" || role.archived_at) return false;
  if (action === "activate") return role.type === "CUSTOM" && role.status === "DISABLED";
  if (action === "deactivate") return role.type === "CUSTOM" && role.status === "ACTIVE";
  return role.type === "CUSTOM" && !role.protected;
}

function actionReason(role: RoleDetail, action: RoleActionId): string | null {
  return role.actions?.[action]?.reason ?? (isActionAllowed(role, action) ? null : "内置或受保护角色不可执行此操作。");
}

function messageFor(caught: unknown): string {
  if (
    caught instanceof AuthorizationApiError
    && caught.code === "BUILTIN_BASE_ROLE_REQUIRED"
  ) {
    return "该用户必须保留至少一个长期有效的内置基础角色，当前角色不能直接撤销。";
  }
  return caught instanceof Error ? caught.message : "角色管理操作失败，请稍后重试。";
}

function previewBlockerMessage(blocker: RoleChangePreview["blockers"][number]): string {
  if (blocker.code === "BUILTIN_BASE_ROLE_REQUIRED") {
    return "该用户必须保留至少一个长期有效的内置基础角色，当前角色不能直接撤销。";
  }
  return blocker.message;
}

function toIsoDateTime(value: string): string | null {
  return value ? new Date(value).toISOString() : null;
}

function displayCapabilityList(keys: readonly CapabilityKey[]): string {
  return keys.map((key) => capabilityNameByKey.value.get(key) ?? key).join("、");
}

function roleMemberLabel(role: RoleSummary): string {
  return typeof role.member_count === "number" ? `${role.member_count} 名成员` : "成员数未提供";
}

function navigateTab(event: KeyboardEvent, tab: DetailTab): void {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  activeTab.value = event.key === "Home" ? "capabilities" : event.key === "End" ? "members" : tab === "members" ? "capabilities" : "members";
  document.getElementById(`role-tab-${activeTab.value}`)?.focus();
}
</script>

<template>
  <section class="role-page">
    <ConsolePageHeader
      crumb="组织与权限 / 角色管理"
      title="角色管理"
      subtitle="角色决定操作能力，资源访问范围由授权策略控制。"
    >
      <template #actions>
        <ConsoleRefreshButton :loading="loading" @refresh="loadWorkspace" />
        <button v-if="archiveEnabled" ref="archiveViewButton" class="ghost" type="button" :aria-pressed="archivedView" @click="archivedView = !archivedView"><Archive :size="16" aria-hidden="true" />{{ archivedView ? "返回角色列表" : "归档角色" }}</button>
        <button v-if="canManageRoles" class="primary" type="button" @click="openCreateRole"><Plus :size="15" />创建自定义角色</button>
      </template>
    </ConsolePageHeader>
    <p v-if="archivedView" class="archive-hint">归档角色不参与授权。恢复后保持停用；删除前须在成员页撤销全部角色分配。</p>

    <p v-if="notice" class="notice"><Check :size="14" />{{ notice }}<button type="button" @click="notice = ''"><X :size="13" /></button></p>
    <p v-if="error" class="error" role="alert">{{ error }}<ConsoleRefreshButton :loading="loading" label="重试" @refresh="loadWorkspace" /></p>

    <div v-if="canManageRoles" class="role-workspace">
      <aside class="role-list panel" aria-label="角色目录" :aria-busy="loading">
        <h2>角色目录 <span v-if="!loading && !error" class="count">{{ roles.length }}</span></h2>
        <label class="role-search"><Search :size="17" aria-hidden="true" /><input v-model="roleSearch" type="search" aria-label="搜索角色" placeholder="搜索角色名称或标识"></label>
        <p v-if="loading" class="empty" role="status">正在加载角色目录…</p>
        <nav v-else aria-label="选择角色">
          <button
            v-for="role in visibleRoles"
            :key="role.id"
            :data-role-id="role.id"
            type="button"
            class="role-row"
            :class="{ active: selectedRoleId === role.id }"
            :aria-current="selectedRoleId === role.id ? 'true' : undefined"
            :title="`${role.name} · ${role.key} · ${roleMemberLabel(role)}`"
            :disabled="saving"
            @click="selectedRoleId = role.id"
          >
            <span class="role-mark"><ShieldCheck :size="20" aria-hidden="true" /></span>
            <span class="role-row-copy">
              <span class="role-row-heading"><b :title="role.name">{{ role.name }}</b><StatusBadge :tone="role.type === 'BUILTIN' ? 'info' : 'neutral'">{{ role.type === "BUILTIN" ? "内置" : "自定义" }}</StatusBadge></span>
              <span class="role-row-meta"><span :title="role.key">{{ role.key }}</span><small>{{ roleMemberLabel(role) }}</small></span>
            </span>
          </button>
          <p v-if="!visibleRoles.length" class="empty" role="status">{{ error ? "角色目录加载失败，请重试。" : roles.length ? "没有匹配的角色，请调整搜索。" : archivedView ? "暂无归档角色。" : "暂无角色，可创建自定义角色。" }}</p>
        </nav>
      </aside>

      <main v-if="selectedRole" class="role-detail panel" :aria-label="`${selectedRole.name} · ${selectedRole.key}`">
        <header class="detail-head">
          <span class="role-summary-icon"><ShieldCheck :size="27" aria-hidden="true" /></span>
          <div class="role-summary-copy">
            <div class="role-title">
              <h2>{{ selectedRole.name }}</h2>
              <StatusBadge>{{ selectedRole.type === "BUILTIN" ? "内置角色" : "自定义角色" }}</StatusBadge>
              <StatusBadge :tone="selectedRole.archived_at ? 'neutral' : selectedRole.status === 'ACTIVE' ? 'success' : 'neutral'">{{ selectedRole.archived_at ? "已归档" : selectedRole.status === "ACTIVE" ? "已启用" : "已停用" }}</StatusBadge>
              <span v-if="selectedRole.protected" class="protected-label"><LockKeyhole :size="15" aria-hidden="true" />受保护</span>
            </div>
            <div class="role-meta"><span>角色标识 <b :title="selectedRole.key">{{ selectedRole.key }}</b></span><span>版本 <b class="role-version" :aria-label="`角色版本 v${selectedRole.version}`">v{{ selectedRole.version }}</b></span></div>
            <p ref="descriptionElement" class="role-description" :class="{ 'is-collapsed': !descriptionExpanded }">{{ roleDescription || "暂无角色说明。" }}</p>
            <button v-if="descriptionOverflow" type="button" class="text-button" :aria-expanded="descriptionExpanded" @click="descriptionExpanded = !descriptionExpanded">{{ descriptionExpanded ? "收起说明" : "展开说明" }}</button>
          </div>
          <AppActionMenu :items="roleMenuItems(selectedRole)" icon-only @select="handleRoleMenu" />
        </header>
        <div class="role-tabs-bar">
          <div class="tabs" role="tablist" aria-label="角色内容">
            <button v-for="tab in ['capabilities','members'] as DetailTab[]" :id="`role-tab-${tab}`" :key="tab" type="button" role="tab" :aria-selected="activeTab === tab" :aria-controls="`role-panel-${tab}`" :tabindex="activeTab === tab ? 0 : -1" :class="{ active: activeTab === tab }" @click="activeTab = tab" @keydown="navigateTab($event, tab)">
              {{ tab === "capabilities" ? "权限能力" : "成员" }}<span class="count">{{ tab === "capabilities" ? roleCapabilities.length : memberTotal }}</span>
            </button>
          </div>
          <span class="effective-members" title="按后端返回的角色分配 effective 标记统计；其他成员未必停用或过期。">当前有效成员 <b>{{ activeMemberCount }} 人</b><Info :size="15" aria-hidden="true" /></span>
        </div>

        <section v-if="activeTab === 'capabilities'" id="role-panel-capabilities" class="capability-panel" role="tabpanel" aria-labelledby="role-tab-capabilities">
          <template v-if="capabilityEditorOpen">
            <header><div><h3>权限能力目录</h3><p>从系统能力目录选择权限，保存前核对影响预览。</p></div><button class="ghost" type="button" :disabled="saving" @click="capabilityEditorOpen = false">取消配置</button></header>
            <CapabilityCatalogPicker v-model="selectedCapabilities" :catalog="catalog" :disabled="!isActionAllowed(selectedRole, 'set_capabilities') || saving" />
            <button class="primary save-capabilities" type="button" :disabled="!isActionAllowed(selectedRole, 'set_capabilities') || saving" @click="saveCapabilities">预览并保存</button>
          </template>
          <RoleCapabilityList v-else :key="selectedRole.id" :capabilities="roleCapabilities" />
          <p v-if="!isActionAllowed(selectedRole, 'set_capabilities')" class="role-readonly"><LockKeyhole :size="16" aria-hidden="true" />{{ selectedRole.type === "BUILTIN" ? "内置角色的权限由系统维护。" : actionReason(selectedRole, "set_capabilities") }}</p>
        </section>

        <section v-else id="role-panel-members" class="members-panel" role="tabpanel" aria-labelledby="role-tab-members">
          <header><p>分配状态和有效期以系统记录为准。</p><button v-if="canAssignRoles && !selectedRole.archived_at" class="primary" type="button" :disabled="saving" @click="openAssignment"><UserPlus :size="15" aria-hidden="true" />分配成员</button></header>
          <p v-if="!members.length" class="member-empty" role="status">此角色暂无成员。</p>
          <div v-else class="member-table-scroll" tabindex="0" role="region" aria-label="角色成员列表">
            <table class="member-table">
              <colgroup><col class="member-person-column"><col class="member-account-column"><col class="member-status-column"><col class="member-validity-column"><col class="member-reason-column"><col class="member-action-column"></colgroup>
              <thead><tr><th scope="col">人员</th><th scope="col">账号状态</th><th scope="col">分配状态</th><th scope="col">有效期</th><th scope="col">分配原因</th><th scope="col">操作</th></tr></thead>
              <tbody>
                <tr v-for="member in members" :key="member.assignment.assignment_id">
                  <td><div class="member-person"><span class="member-avatar" aria-hidden="true">{{ member.display_name.slice(0, 1) }}</span><div class="member-identity"><b :title="member.display_name">{{ member.display_name }}</b><small :title="member.username">@{{ member.username }}</small></div></div></td>
                  <td><StatusBadge :tone="member.status === 'ACTIVE' ? 'success' : 'neutral'">{{ { ACTIVE: "已启用", DISABLED: "已停用", ARCHIVED: "已归档" }[member.status] || member.status }}</StatusBadge></td>
                  <td><StatusBadge :tone="member.assignment.effective ? 'success' : 'neutral'"><span class="member-status-dot" aria-hidden="true" />{{ member.assignment.effective ? "有效" : "未生效" }}</StatusBadge></td>
                  <td><div class="member-validity"><span :title="member.assignment.valid_from || undefined">{{ member.assignment.valid_from ? formatDateTime24(member.assignment.valid_from) : "立即生效" }}</span><small :title="member.assignment.valid_until || undefined">{{ member.assignment.valid_until ? `至 ${formatDateTime24(member.assignment.valid_until)}` : "长期有效" }}</small></div></td>
                  <td><span class="member-reason" :title="member.assignment.reason">{{ member.assignment.reason || "—" }}</span></td>
                  <td><button v-if="canAssignRoles" class="danger-link" type="button" :disabled="saving" :aria-label="`撤销 ${member.display_name} 的角色`" @click="openRevoke(member)">撤销</button><span v-else class="missing">—</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </main>
      <main v-else class="role-detail panel role-state" :aria-busy="loading || detailLoading">
        <p v-if="loading || detailLoading" role="status">正在加载角色信息、权限与成员…</p>
        <template v-else-if="detailError"><p role="alert">{{ detailError }}</p><ConsoleRefreshButton label="重试角色信息" @refresh="loadRole(selectedRoleId)" /></template>
        <p v-else role="status">{{ error ? "角色信息加载失败，请重试。" : "从角色目录选择一个角色查看权限与成员。" }}</p>
      </main>
    </div>

    <Teleport to="body">
      <div v-if="lifecycleTarget" class="ai-console modal-backdrop" @click.self="!saving && (lifecycleTarget = null)">
        <form class="modal compact" role="dialog" aria-modal="true" :aria-label="lifecycleLabel" @keydown.tab="keepLifecycleFocus" @keydown.esc.prevent.stop="!saving && (lifecycleTarget = null)" @submit.prevent="submitLifecycle">
          <header><h2>{{ lifecycleLabel }}</h2><button type="button" :disabled="saving" aria-label="关闭角色操作" @click="lifecycleTarget = null"><X :size="18" /></button></header>
          <p>{{ lifecycleTarget.name }} · {{ lifecycleTarget.key }}</p>
          <p v-if="error" class="error" role="alert">{{ error }}</p>
          <p>{{ lifecycle.operation === 'delete' ? '删除后不可恢复，历史审计仍会保留。请先确认没有成员分配。' : lifecycle.operation === 'restore' ? '恢复到角色列表后仍为停用状态，不会自动恢复成员权限。' : '归档后从常用列表移除，角色保持停用；原成员分配和审计保留。' }}</p>
          <label><span>操作原因</span><input ref="lifecycleReasonInput" v-model="lifecycle.reason" required minlength="3" maxlength="256"></label>
          <label v-if="lifecycle.operation === 'delete'"><span>输入角色 key 确认删除</span><input v-model="lifecycle.confirmKey" required autocomplete="off" :placeholder="lifecycleTarget.key"></label>
          <footer><button class="ghost" type="button" :disabled="saving" @click="lifecycleTarget = null">取消</button><button class="primary" type="submit" :disabled="saving || lifecycle.reason.trim().length < 3 || (lifecycle.operation === 'delete' && lifecycle.confirmKey !== lifecycleTarget.key)">{{ saving ? '提交中…' : lifecycleLabel }}</button></footer>
        </form>
      </div>
    </Teleport>

    <div v-if="editorOpen" class="modal-backdrop" @click.self="editorOpen = false">
      <form class="modal" role="dialog" aria-modal="true" :aria-label="editorMode === 'create' ? '创建自定义角色' : '编辑角色'" @submit.prevent="submitRoleEditor">
        <header><h2>{{ editorMode === "create" ? "创建自定义角色" : "编辑角色" }}</h2><button type="button" aria-label="关闭角色编辑" @click="editorOpen = false"><X :size="18" /></button></header>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <label><span>角色 key</span><input v-model="editor.key" :disabled="editorMode === 'edit'" maxlength="64" placeholder="例如 sales_analyst"></label>
        <label><span>角色名称</span><input v-model="editor.name" maxlength="128"></label>
        <label><span>说明</span><textarea v-model="editor.description" rows="3" /></label>
        <label><span>变更原因</span><input v-model="editor.reason" maxlength="256"></label>
        <CapabilityCatalogPicker v-if="editorMode === 'create'" v-model="editor.capabilities" :catalog="catalog" />
        <footer><button class="ghost" type="button" @click="editorOpen = false">取消</button><button class="primary" type="submit" :disabled="saving">{{ editorMode === "create" ? "创建" : "预览变更" }}</button></footer>
      </form>
    </div>

    <div v-if="assignmentOpen" class="modal-backdrop" @click.self="assignmentOpen = false">
      <form class="modal compact" role="dialog" aria-modal="true" :aria-label="revokeTarget ? '撤销角色' : '分配角色'" @submit.prevent="submitAssignment">
        <header><h2>{{ revokeTarget ? "撤销角色" : "分配角色" }}</h2><button type="button" aria-label="关闭成员分配" @click="assignmentOpen = false"><X :size="18" /></button></header>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="revokeTarget">确认从 {{ revokeTarget.display_name }} 撤销 {{ selectedRole?.name }}。</p>
        <AppSelect v-else v-model="assignment.user_id" :options="userOptions" aria-label="选择人员" placeholder="选择 ACTIVE 人员" />
        <div v-if="!revokeTarget" class="date-grid"><label><span>生效时间</span><AppDatePicker v-model="assignment.valid_from" with-time aria-label="生效时间" /></label><label><span>失效时间</span><AppDatePicker v-model="assignment.valid_until" with-time aria-label="失效时间" /></label></div>
        <label><span>操作原因</span><input v-model="assignment.reason" maxlength="256"></label>
        <footer><button class="ghost" type="button" @click="assignmentOpen = false">取消</button><button class="primary" type="submit" :disabled="!canSubmitAssignment">{{ revokeTarget ? "影响预览" : "确认分配" }}</button></footer>
      </form>
    </div>

    <div v-if="previewOpen && preview" class="modal-backdrop" @click.self="!saving && (previewOpen = false)">
      <section class="modal compact preview-modal" role="dialog" aria-modal="true" :aria-label="previewTitle">
        <header><h2>{{ previewTitle }}</h2><button type="button" :disabled="saving" aria-label="关闭变更预览" @click="previewOpen = false"><X :size="18" /></button></header>
        <p :class="preview.allowed ? 'preview-allow' : 'preview-deny'">{{ preview.allowed ? "预览允许提交；服务端仍会在写入事务中重新校验。" : "预览拒绝，不能提交此变更。" }}</p>
        <ul v-if="preview.blockers.length"><li v-for="blocker in preview.blockers" :key="blocker.code"><b>{{ blocker.code }}</b> · {{ previewBlockerMessage(blocker) }}</li></ul>
        <p v-if="previewError" class="error preview-error" role="alert">{{ previewError }}</p>
        <dl><dt>受影响用户</dt><dd>{{ preview.affected_users }}（其中有效用户 {{ preview.active_users }}）</dd><dt>平台管理能力受影响</dt><dd>{{ preview.affects_platform_manager ? "是" : "否" }}</dd><dt>新增权限能力</dt><dd>{{ displayCapabilityList(preview.added_capabilities) || "无" }}</dd><dt>移除权限能力</dt><dd>{{ displayCapabilityList(preview.removed_capabilities) || "无" }}</dd></dl>
        <footer><button class="ghost" type="button" :disabled="saving" @click="previewOpen = false">取消</button><button class="primary" type="button" :disabled="!preview.allowed || saving" @click="confirmPreview">{{ saving ? "提交中…" : "确认提交" }}</button></footer>
      </section>
    </div>
  </section>
</template>

<style scoped>
.role-page { display: grid; gap: 16px; min-width: 0; }
.role-page :deep(.page-header) { margin-bottom: 4px; }
.role-workspace { display: grid; grid-template-columns: 256px minmax(0, 1fr); align-items: stretch; gap: 20px; height: clamp(560px, calc(100dvh - 240px), 900px); }
.role-workspace > .panel { height: 100%; min-height: 0; transition: none; }
.panel { min-width: 0; border: 1px solid var(--console-border); border-radius: 10px; background: var(--console-card-bg); }
.role-list { display: grid; grid-template-rows: auto auto minmax(0, 1fr); align-content: start; gap: 12px; padding: 16px 12px 12px; overflow: hidden; }
.role-list h2 { display: flex; align-items: center; gap: 10px; margin: 0 4px; font-size: var(--text-section); }
.count { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; padding: 1px 8px; border-radius: 12px; background: var(--console-neutral-soft); color: var(--console-text-primary); font-size: var(--text-label); font-weight: var(--weight-semibold); font-variant-numeric: tabular-nums; }
.role-search { display: flex; align-items: center; gap: 8px; min-width: 0; min-height: var(--console-control-height); padding: 0 10px; border: 1px solid var(--console-border); border-radius: 8px; color: var(--console-text-secondary); }
.role-search svg { flex: none; }
.role-search input { width: 100%; min-width: 0; padding: 8px 0; border: 0; outline: none; background: transparent; color: var(--console-text-primary); font: inherit; font-size: var(--text-label); }
.role-search:focus-within { outline: var(--focus-outline); outline-offset: 2px; }
.role-list nav { display: grid; align-content: start; gap: 4px; min-height: 0; overflow-y: auto; scrollbar-gutter: stable; }
.role-row { display: grid; grid-template-columns: 30px minmax(0, 1fr); align-items: center; gap: 8px; width: 100%; min-height: 64px; padding: 10px 8px; border: 1px solid transparent; border-radius: 8px; background: transparent; text-align: left; cursor: pointer; }
.role-row:hover { background: var(--console-neutral-soft); }
.role-row.active { background: var(--console-primary-soft); border-color: var(--console-border); }
.role-mark { display: grid; place-items: center; width: 30px; height: 30px; color: var(--console-primary-ink); }
.role-row-copy { display: grid; gap: 5px; min-width: 0; }
.role-row-heading, .role-row-meta { display: flex; align-items: center; gap: 8px; min-width: 0; }
.role-row-heading b { flex: 1; min-width: 0; overflow: hidden; color: var(--console-text-primary); text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-body); font-weight: var(--weight-semibold); }
.role-row-heading :deep(.badge) { flex: none; padding: 0 5px; }
.role-row-meta { color: var(--console-text-muted); font-size: var(--text-caption); }
.role-row-meta > span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.role-row-meta small { flex: none; font: inherit; }
.role-detail { display: flex; flex-direction: column; padding: 0; overflow: hidden; }
.detail-head, .role-tabs-bar { flex: none; }
.detail-head { max-height: 45%; overflow-y: auto; }
.detail-head { display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; align-items: start; gap: 16px; padding: 22px 24px; }
.role-summary-icon { display: grid; place-items: center; width: 48px; height: 48px; border-radius: 50%; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.role-summary-copy { display: grid; gap: 8px; min-width: 0; }
.role-title { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; min-width: 0; }
.role-title h2 { margin: 0 4px 0 0; color: var(--console-text-primary); font-size: 22px; font-weight: var(--weight-semibold); line-height: 1.45; overflow-wrap: anywhere; }
.protected-label { display: inline-flex; align-items: center; gap: 5px; color: var(--console-text-secondary); font-size: var(--text-label); }
.role-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 20px; font-size: var(--text-label); color: var(--console-text-secondary); }
.role-meta > span { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.role-meta b { min-width: 0; overflow-wrap: anywhere; color: var(--console-text-primary); font-weight: var(--weight-medium); }
.role-description { margin: 0; color: var(--console-text-secondary); font-size: var(--text-body); line-height: 1.65; white-space: pre-wrap; overflow-wrap: anywhere; }
.role-description.is-collapsed { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; }
.text-button { justify-self: start; padding: 0; border: 0; background: transparent; color: var(--console-primary-ink); font: inherit; font-size: var(--text-label); cursor: pointer; }
.role-tabs-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 16px; padding: 0 24px; border-block: 1px solid var(--console-border); }
.tabs { display: flex; gap: 20px; }
.tabs button { display: inline-flex; align-items: center; gap: 8px; min-height: 52px; padding: 10px 2px; border: 0; border-bottom: 3px solid transparent; background: transparent; color: var(--console-text-secondary); font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.tabs button.active { border-bottom-color: var(--console-primary); color: var(--console-text-primary); }
.effective-members { display: inline-flex; align-items: center; gap: 8px; padding: 6px 0; font-size: var(--text-label); color: var(--console-text-secondary); }
.effective-members b { color: var(--console-text-primary); font-weight: var(--weight-medium); font-variant-numeric: tabular-nums; }
.capability-panel, .members-panel { display: grid; flex: 1; align-content: start; gap: 16px; min-width: 0; min-height: 0; padding: 20px 24px; overflow-y: auto; scrollbar-gutter: stable; }
.capability-panel > header, .members-panel > header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.capability-panel h3 { margin: 0 0 4px; font-size: var(--text-body); }
.capability-panel header p, .members-panel header p { margin: 0; color: var(--console-text-muted); font-size: var(--text-label); }
.role-readonly { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--console-text-secondary); font-size: var(--text-label); }
.save-capabilities { justify-self: end; }
.member-table-scroll { min-width: 0; overflow-x: auto; border: 1px solid var(--console-border); border-radius: 8px; }
.member-table { width: 100%; min-width: 850px; table-layout: fixed; border-collapse: collapse; font-size: var(--text-body); }
.member-person-column { width: 22%; }.member-account-column, .member-status-column { width: 12%; }.member-validity-column { width: 23%; }.member-reason-column { width: 21%; }.member-action-column { width: 10%; }
.member-table th, .member-table td { padding: 10px 14px; border-bottom: 1px solid var(--console-border); vertical-align: middle; text-align: left; }
.member-table th { height: 40px; background: var(--console-neutral-soft); color: var(--console-text-primary); font-weight: var(--weight-semibold); white-space: nowrap; }
.member-table td { height: 56px; padding-block: 8px; color: var(--console-text-secondary); }
.member-table tr:last-child td { border-bottom: 0; }
.member-table tbody tr:hover { background: var(--console-surface-subtle); }
.member-person { display: flex; align-items: center; gap: 10px; min-width: 0; }
.member-avatar { display: grid; place-items: center; flex: 0 0 30px; height: 30px; border-radius: 50%; background: var(--console-primary-soft); color: var(--console-primary-ink); font-weight: var(--weight-semibold); }
.member-identity, .member-validity { display: grid; gap: 3px; min-width: 0; line-height: 1.4; }
.member-identity b, .member-identity small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.member-identity b { color: var(--console-text-primary); font-weight: var(--weight-semibold); }
.member-identity small, .member-validity small { color: var(--console-text-muted); font-size: var(--text-caption); }
.member-validity { font-size: var(--text-label); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.member-reason { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; }
.member-status-dot { width: 6px; height: 6px; margin-right: 5px; border-radius: 50%; background: currentColor; }
.danger-link { display: inline-flex; align-items: center; justify-content: center; min-width: 48px; padding: 5px 0; border: 0; background: transparent; color: var(--console-danger); font: inherit; font-weight: var(--weight-semibold); white-space: nowrap; cursor: pointer; }
.member-empty, .empty { margin: 0; padding: 24px 12px; color: var(--console-text-muted); text-align: center; }
.member-empty { display: grid; place-content: center; padding: 40px 16px; }
.role-state { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 32px; color: var(--console-text-muted); overflow-y: auto; }
.role-state p { margin: 0; }.role-state [role=alert] { color: var(--console-danger); }
.primary, .ghost { display: inline-flex; min-height: var(--console-control-height); align-items: center; justify-content: center; gap: 7px; padding: 7px 12px; border: 1px solid transparent; border-radius: 8px; font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.primary { background: var(--console-primary); color: var(--c-on-brand); }
.primary:hover:not(:disabled) { background: var(--console-primary-active); }
.ghost { border-color: var(--console-border); background: var(--c-surface); color: var(--console-text-secondary); }
.ghost:hover:not(:disabled) { background: var(--console-neutral-soft); }
button:disabled { opacity: .5; cursor: not-allowed; }
.archive-hint { margin: 0; color: var(--console-text-muted); font-size: var(--text-label); }
.notice, .error { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 12px; border-radius: 8px; }
.notice { background: var(--console-success-soft); color: var(--console-success); }
.error { background: var(--console-danger-soft); color: var(--console-danger); }
.notice button, .error button { flex: none; margin-left: auto; border: 0; background: transparent; color: currentColor; cursor: pointer; }
.role-page button:focus-visible, .member-table-scroll:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.modal-backdrop { position: fixed; z-index: 70; inset: 0; display: grid; place-items: center; padding: 22px; background: rgba(25,27,24,.4); }
.modal { display: grid; gap: 14px; width: min(720px,100%); max-height: calc(100vh - 44px); overflow: auto; padding: 22px; border-radius: 14px; background: var(--c-surface); box-shadow: 0 28px 80px rgba(23,24,22,.24); }
.modal.compact { width: min(520px,100%); }.modal header { display: flex; justify-content: space-between; gap: 12px; }.modal header h2 { margin: 3px 0 0; }.modal header > button { width: 30px; height: 30px; border: 0; border-radius: 7px; }
.modal label { display: grid; gap: 6px; color: var(--console-text-secondary); font-size: var(--text-label); font-weight: var(--weight-semibold); }.modal input, .modal textarea { border: 1px solid var(--console-border); border-radius: 8px; padding: 9px 10px; }.modal footer { display: flex; justify-content: flex-end; gap: 8px; }
.date-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.preview-allow, .preview-deny { padding: 10px; border-radius: 8px; }.preview-allow { background: var(--console-success-soft); color: var(--console-success); }.preview-deny { background: var(--console-danger-soft); color: var(--console-danger); }.preview-modal ul { margin: 0; padding-left: 20px; color: var(--console-danger); }
.preview-modal dl { display: grid; grid-template-columns: 130px minmax(0,1fr); gap: 10px; margin: 0; padding: 14px; border: 1px solid var(--console-border); border-radius: 8px; }.preview-modal dt { color: var(--console-text-muted); }.preview-modal dd { margin: 0; overflow-wrap: anywhere; }
</style>
