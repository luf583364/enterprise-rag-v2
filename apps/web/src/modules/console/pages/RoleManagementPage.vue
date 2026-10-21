<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { Check, Plus, ShieldCheck, UserPlus, X } from "@lucide/vue";
import { useRoute } from "vue-router";

import { authorizationApi, AuthorizationApiError } from "@/api/authorization";
import { identityApi } from "@/api/identity";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import AppActionMenu from "@/components/ui/AppActionMenu.vue";
import type { ActionMenuItem } from "@/components/ui/AppActionMenu.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import CapabilityCatalogPicker from "@/modules/console/components/authorization/CapabilityCatalogPicker.vue";
import RoleBadgeList from "@/modules/console/components/authorization/RoleBadgeList.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { useAuthStore } from "@/stores/auth";
import type {
  CapabilityDefinition,
  RoleChangePreview,
  RoleDetail,
  RoleMember,
  RoleSummary,
} from "@/types/authorization";
import type { CapabilityKey, UserDirectoryItem } from "@/types/identity";

type DetailTab = "overview" | "capabilities" | "members";
type LifecycleOperation = "archive" | "restore" | "delete";
type RoleActionId = "edit" | "activate" | "deactivate" | "set_capabilities" | LifecycleOperation;

const auth = useAuthStore();
const route = useRoute();
const roles = ref<RoleSummary[]>([]);
const catalog = ref<CapabilityDefinition[]>([]);
const selectedRoleId = ref("");
const selectedRole = ref<RoleDetail | null>(null);
const selectedCapabilities = ref<CapabilityKey[]>([]);
const members = ref<RoleMember[]>([]);
const users = ref<UserDirectoryItem[]>([]);
const roleSearch = ref("");
const activeTab = ref<DetailTab>("overview");
const loading = ref(false);
const detailLoading = ref(false);
const saving = ref(false);
const error = ref("");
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
const selectedRoleReference = computed(() => selectedRole.value ? [{
  key: selectedRole.value.key,
  name: selectedRole.value.name,
  type: selectedRole.value.type,
}] : []);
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
  activeTab.value = "overview";
  void loadWorkspace();
});
watch(selectedRoleId, (roleId) => {
  if (roleId) void loadRole(roleId);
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
      : roleItems[0]?.id ?? "";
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
  detailLoading.value = true;
  error.value = "";
  try {
    const [detail, capabilityResponse, memberResponse] = await Promise.all([
      authorizationApi.getRole(roleId),
      authorizationApi.getRoleCapabilities(roleId),
      authorizationApi.listRoleUsers(roleId),
    ]);
    if (selectedRoleId.value !== roleId) return;
    selectedRole.value = detail;
    selectedCapabilities.value = capabilityResponse.capabilities.map((item) => item.key);
    members.value = memberResponse.items;
  } catch (caught) {
    error.value = messageFor(caught);
  } finally {
    detailLoading.value = false;
  }
}

function clearRoleDetail(): void {
  selectedRole.value = null;
  selectedCapabilities.value = [];
  members.value = [];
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
</script>

<template>
  <section class="role-page">
    <ConsolePageHeader
      crumb="系统治理 / 组织与权限"
      title="角色管理"
      subtitle="角色决定账号可以执行哪些操作；具体业务资源访问仍由后续 Resource Grant 独立控制。"
    >
      <template #actions>
        <ConsoleRefreshButton :loading="loading" @refresh="loadWorkspace" />
        <button v-if="archiveEnabled" ref="archiveViewButton" class="ghost" type="button" :aria-pressed="archivedView" @click="archivedView = !archivedView">{{ archivedView ? "返回角色列表" : "归档角色" }}</button>
        <button v-if="canManageRoles" class="primary" type="button" @click="openCreateRole"><Plus :size="15" />创建自定义角色</button>
      </template>
    </ConsolePageHeader>
    <p v-if="archivedView" class="archive-hint">归档角色不参与授权。恢复后保持停用；删除前须在成员页撤销全部角色分配。</p>

    <p v-if="notice" class="notice"><Check :size="14" />{{ notice }}<button type="button" @click="notice = ''"><X :size="13" /></button></p>
    <p v-if="error" class="error" role="alert">{{ error }}<button type="button" @click="error = ''"><X :size="13" /></button></p>

    <div v-if="canManageRoles" class="role-workspace">
      <aside class="role-list panel">
        <input v-model="roleSearch" type="search" aria-label="搜索角色" placeholder="搜索角色名称或 key">
        <button
          v-for="role in visibleRoles"
          :key="role.id"
          type="button"
          class="role-row"
          :class="{ active: selectedRoleId === role.id }"
          @click="selectedRoleId = role.id"
        >
          <span class="role-mark"><ShieldCheck :size="16" /></span>
          <span><b :title="role.name">{{ role.name }}</b><small :title="`${role.key} · ${role.member_count} 个成员`">{{ role.key }} · {{ role.member_count }} 个成员</small></span>
          <StatusBadge :tone="role.status === 'ACTIVE' ? 'success' : 'neutral'">
            {{ role.archived_at ? "已归档" : role.type === "BUILTIN" ? "内置" : role.status === "ACTIVE" ? "自定义" : "已停用" }}
          </StatusBadge>
        </button>
        <p v-if="!visibleRoles.length" class="empty">没有匹配的角色。</p>
      </aside>

      <main v-if="selectedRole" class="role-detail panel">
        <header class="detail-head">
          <div>
            <RoleBadgeList :roles="selectedRoleReference" />
            <div class="role-title"><h2>{{ selectedRole.name }}</h2><span class="role-version" :aria-label="`角色版本 v${selectedRole.version}`">v{{ selectedRole.version }}</span></div>
            <p>{{ selectedRole.description || "暂无角色说明。" }}</p>
          </div>
          <AppActionMenu :items="roleMenuItems(selectedRole)" @select="handleRoleMenu" />
        </header>
        <nav class="tabs" aria-label="角色详情">
          <button v-for="tab in ['overview','capabilities','members'] as DetailTab[]" :key="tab" type="button" :class="{ active: activeTab === tab }" @click="activeTab = tab">
            {{ { overview: "角色详情", capabilities: "权限能力", members: "成员" }[tab] }}
          </button>
        </nav>

        <p v-if="detailLoading" class="empty">正在加载角色详情…</p>
        <section v-else-if="activeTab === 'overview'" class="overview-grid">
          <dl class="overview-summary">
            <div class="overview-item metric">
              <dt>权限能力</dt>
              <dd>{{ selectedCapabilities.length }}<small>项</small></dd>
            </div>
            <div class="overview-item metric">
              <dt>全部成员</dt>
              <dd>{{ selectedRole.member_count }}<small>人</small></dd>
            </div>
            <div class="overview-item metric">
              <dt>当前有效成员</dt>
              <dd>{{ activeMemberCount }}<small>人</small></dd>
            </div>
            <div class="overview-item">
              <dt>保护状态</dt>
              <dd><span class="overview-tag">{{ selectedRole.protected ? "受保护" : "可变更" }}</span></dd>
            </div>
            <div class="overview-item">
              <dt>稳定 key</dt>
              <dd><code>{{ selectedRole.key }}</code></dd>
            </div>
            <div class="overview-item">
              <dt>角色类型</dt>
              <dd>{{ selectedRole.type === "BUILTIN" ? "内置角色" : "自定义角色" }}</dd>
            </div>
            <div class="overview-item">
              <dt>角色状态</dt>
              <dd><span class="overview-tag status">{{ selectedRole.archived_at ? "已归档" : selectedRole.status === "ACTIVE" ? "已启用" : "已停用" }}</span></dd>
            </div>
          </dl>
        </section>

        <section v-else-if="activeTab === 'capabilities'" class="capability-panel">
          <header><div><h3>权限能力目录</h3><p>只能从服务端代码目录选择，不能输入任意权限字符串。</p></div><button class="primary" type="button" :disabled="!isActionAllowed(selectedRole, 'set_capabilities') || saving" @click="saveCapabilities">预览并保存</button></header>
          <CapabilityCatalogPicker v-model="selectedCapabilities" :catalog="catalog" :disabled="!isActionAllowed(selectedRole, 'set_capabilities')" />
        </section>

        <section v-else class="members-panel">
          <header><div><h3>角色成员 <StatusBadge>{{ members.length }}</StatusBadge></h3><p>有效期和账号状态由后端计算，不在浏览器推断授权。</p></div><button v-if="canAssignRoles && !selectedRole.archived_at" class="primary" type="button" @click="openAssignment"><UserPlus :size="15" />分配成员</button></header>
          <p v-if="!members.length" class="member-empty" role="status">此角色暂无成员。</p>
          <div v-else class="member-table-scroll" tabindex="0" role="region" aria-label="角色成员列表">
            <table class="member-table">
              <colgroup><col class="member-person-column"><col class="member-status-column"><col class="member-validity-column"><col class="member-reason-column"><col class="member-action-column"></colgroup>
              <thead><tr><th scope="col">人员</th><th scope="col">分配状态</th><th scope="col">有效期</th><th scope="col">分配原因</th><th scope="col">操作</th></tr></thead>
              <tbody>
                <tr v-for="member in members" :key="member.assignment.assignment_id">
                  <td><div class="member-person"><span class="member-avatar" aria-hidden="true">{{ member.display_name.slice(0, 1) }}</span><div class="member-identity"><b>{{ member.display_name }}</b><small>@{{ member.username }} · {{ member.status }}</small></div></div></td>
                  <td><StatusBadge :tone="member.assignment.effective ? 'success' : 'neutral'"><span class="member-status-dot" aria-hidden="true" />{{ member.assignment.effective ? "有效" : "未生效" }}</StatusBadge></td>
                  <td><div class="member-validity"><span>{{ member.assignment.valid_from || "立即生效" }}</span><small>{{ member.assignment.valid_until ? `至 ${member.assignment.valid_until}` : "长期有效" }}</small></div></td>
                  <td>{{ member.assignment.reason }}</td>
                  <td><button v-if="canAssignRoles" class="danger-link" type="button" :aria-label="`撤销 ${member.display_name} 的角色`" @click="openRevoke(member)">撤销</button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </main>
      <main v-else class="role-detail panel empty">{{ loading ? "正在加载角色…" : "尚未创建角色。" }}</main>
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
      <form class="modal" @submit.prevent="submitRoleEditor">
        <header><div><p class="eyebrow">{{ editorMode === "create" ? "CUSTOM ROLE" : "EDIT ROLE" }}</p><h2>{{ editorMode === "create" ? "创建自定义角色" : "编辑角色" }}</h2></div><button type="button" @click="editorOpen = false"><X :size="18" /></button></header>
        <label><span>角色 key</span><input v-model="editor.key" :disabled="editorMode === 'edit'" maxlength="64" placeholder="例如 sales_analyst"></label>
        <label><span>角色名称</span><input v-model="editor.name" maxlength="128"></label>
        <label><span>说明</span><textarea v-model="editor.description" rows="3" /></label>
        <label><span>变更原因</span><input v-model="editor.reason" maxlength="256"></label>
        <CapabilityCatalogPicker v-if="editorMode === 'create'" v-model="editor.capabilities" :catalog="catalog" />
        <footer><button class="ghost" type="button" @click="editorOpen = false">取消</button><button class="primary" type="submit" :disabled="saving">{{ editorMode === "create" ? "创建" : "预览变更" }}</button></footer>
      </form>
    </div>

    <div v-if="assignmentOpen" class="modal-backdrop" @click.self="assignmentOpen = false">
      <form class="modal compact" @submit.prevent="submitAssignment">
        <header><div><p class="eyebrow">ROLE ASSIGNMENT</p><h2>{{ revokeTarget ? "撤销角色" : "分配角色" }}</h2></div><button type="button" @click="assignmentOpen = false"><X :size="18" /></button></header>
        <p v-if="revokeTarget">确认从 {{ revokeTarget.display_name }} 撤销 {{ selectedRole?.name }}。</p>
        <AppSelect v-else v-model="assignment.user_id" :options="userOptions" aria-label="选择人员" placeholder="选择 ACTIVE 人员" />
        <div v-if="!revokeTarget" class="date-grid"><label><span>生效时间</span><AppDatePicker v-model="assignment.valid_from" with-time aria-label="生效时间" /></label><label><span>失效时间</span><AppDatePicker v-model="assignment.valid_until" with-time aria-label="失效时间" /></label></div>
        <label><span>操作原因</span><input v-model="assignment.reason" maxlength="256"></label>
        <footer><button class="ghost" type="button" @click="assignmentOpen = false">取消</button><button class="primary" type="submit" :disabled="!canSubmitAssignment">{{ revokeTarget ? "影响预览" : "确认分配" }}</button></footer>
      </form>
    </div>

    <div v-if="previewOpen && preview" class="modal-backdrop" @click.self="!saving && (previewOpen = false)">
      <section class="modal compact preview-modal">
        <header><div><p class="eyebrow">CHANGE PREVIEW</p><h2>{{ previewTitle }}</h2></div><button type="button" :disabled="saving" @click="previewOpen = false"><X :size="18" /></button></header>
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
.archive-hint { margin: 0; color: var(--console-text-muted); font-size: var(--text-label); }
.role-page { display: grid; gap: 16px; }.role-workspace { display: grid; grid-template-columns: 300px minmax(0,1fr); gap: 14px; }.panel { min-width: 0; border: 1px solid var(--console-border); border-radius: 12px; background: white; box-shadow: var(--console-card-shadow-soft); }.role-list { display: grid; align-content: start; gap: 7px; padding: 12px; }.role-list > input { height: 36px; border: 1px solid var(--console-border); border-radius: 8px; padding: 0 10px; }.role-row { display: grid; grid-template-columns: auto minmax(0,1fr) auto; align-items: center; gap: 9px; padding: 10px; border: 1px solid transparent; border-radius: 9px; background: transparent; text-align: left; }.role-row:hover,.role-row.active { border-color: var(--console-border); background: var(--console-primary-soft); }.role-row > span:nth-child(2) { display: grid; gap: 3px; min-width: 0; }.role-row b { color: var(--console-text-primary); }.role-row small { overflow: hidden; color: var(--console-text-muted); font-size: 9px; text-overflow: ellipsis; white-space: nowrap; }.role-mark { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 8px; background: white; color: var(--console-primary-ink); }.role-detail { padding: 18px; }.detail-head,.capability-panel > header,.members-panel > header { display: flex; align-items: start; justify-content: space-between; gap: 14px; }.detail-head h2 { margin: 8px 0 4px; font-family: "Songti SC",serif; }.detail-head p,.capability-panel header p,.members-panel header p { margin: 0; color: var(--console-text-muted); font-size: 11px; }.tabs { display: flex; gap: 4px; margin: 16px 0; border-bottom: 1px solid var(--console-border); }.tabs button { padding: 9px 12px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--console-text-secondary); font-weight: 700; }.tabs button.active { border-color: var(--console-primary); color: var(--console-primary-ink); }.overview-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }.overview-grid dl,.preview-modal dl { display: grid; grid-template-columns: 130px minmax(0,1fr); gap: 10px; margin: 0; padding: 14px; border: 1px solid var(--console-border); border-radius: 10px; }.overview-grid dt,.preview-modal dt { color: var(--console-text-muted); }.overview-grid dd,.preview-modal dd { margin: 0; color: var(--console-text-primary); font-weight: 700; overflow-wrap: anywhere; }.capability-panel,.members-panel { display: grid; gap: 14px; }.primary,.ghost { display: inline-flex; min-height: 35px; align-items: center; justify-content: center; gap: 6px; padding: 0 12px; border-radius: 8px; font-weight: 700; }.primary { border: 0; background: var(--console-primary); color: var(--c-on-brand); }.ghost { border: 1px solid var(--console-border); background: white; color: var(--console-text-secondary); }.primary:disabled,.ghost:disabled { opacity: .45; }.notice,.error { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 12px; border-radius: 8px; }.notice { background: var(--console-success-soft); color: var(--console-success); }.error { background: var(--console-danger-soft); color: var(--console-danger); }.notice button,.error button { margin-left: auto; border: 0; background: transparent; color: currentColor; }.danger-link { border: 0; background: transparent; color: var(--console-danger); font-weight: 700; }.empty { padding: 24px; color: var(--console-text-muted); text-align: center; }.modal-backdrop { position: fixed; z-index: 70; inset: 0; display: grid; place-items: center; padding: 22px; background: rgba(25,27,24,.4); }.modal { display: grid; gap: 14px; width: min(720px,100%); max-height: calc(100vh - 44px); overflow: auto; padding: 22px; border-radius: 14px; background: white; box-shadow: 0 28px 80px rgba(23,24,22,.24); }.modal.compact { width: min(520px,100%); }.modal header { display: flex; justify-content: space-between; gap: 12px; }.modal header h2 { margin: 3px 0 0; }.modal header > button { width: 30px; height: 30px; border: 0; border-radius: 7px; }.modal label { display: grid; gap: 6px; color: var(--console-text-secondary); font-size: 11px; font-weight: 700; }.modal input,.modal textarea { border: 1px solid var(--console-border); border-radius: 8px; padding: 9px 10px; }.modal footer { display: flex; justify-content: flex-end; gap: 8px; }.eyebrow { color: var(--console-primary-ink); font-size: 10px; font-weight: 800; letter-spacing: .1em; }.date-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }.preview-allow,.preview-deny { padding: 10px; border-radius: 8px; }.preview-allow { background: var(--console-success-soft); color: var(--console-success); }.preview-deny { background: var(--console-danger-soft); color: var(--console-danger); }.preview-modal ul { margin: 0; padding-left: 20px; color: var(--console-danger); }@media(max-width:980px){.role-workspace{grid-template-columns:1fr}.role-list{max-height:320px;overflow:auto}.overview-grid{grid-template-columns:1fr}}
.member-empty {
  display: grid;
  place-content: center;
  min-height: 0;
  height: 100%;
  margin: 0;
  padding: 32px;
  color: var(--console-text-muted);
  text-align: center;
}
.member-table-scroll {
  min-width: 0;
  align-self: start;
  overflow-x: auto;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}
.members-panel .member-table {
  width: 100%;
  min-width: 740px;
  table-layout: fixed;
  border-collapse: collapse;
}
.member-table .member-person-column { width: 27%; }
.member-table .member-status-column { width: 14%; }
.member-table .member-validity-column { width: 18%; }
.member-table .member-reason-column { width: 28%; }
.member-table .member-action-column { width: 13%; }
.members-panel .member-table th,
.members-panel .member-table td {
  display: table-cell;
  padding: 16px 14px;
  border-bottom: 1px solid var(--console-border);
  vertical-align: middle;
  font-size: 12px;
  text-align: left;
  overflow-wrap: anywhere;
}
.member-table th {
  background: var(--console-neutral-soft);
  color: var(--console-text-primary);
  font-weight: 700;
  white-space: nowrap;
}
.member-table tr:last-child td { border-bottom: 0; }
.member-person { display: flex; align-items: center; gap: 10px; min-width: 0; }
.member-avatar {
  display: grid;
  place-items: center;
  flex: 0 0 36px;
  height: 36px;
  border-radius: 50%;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  font-weight: 700;
}
.member-identity,
.member-validity { display: grid; gap: 4px; min-width: 0; }
.member-identity small,
.member-validity small { color: var(--console-text-muted); font-size: 11px; }
.member-status-dot { width: 6px; height: 6px; margin-right: 5px; border-radius: 50%; background: currentColor; }
.member-table .danger-link {
  display: inline-flex;
  min-width: 64px;
  min-height: 34px;
  align-items: center;
  justify-content: center;
  padding: 0 12px;
  border: 1px solid var(--console-danger);
  border-radius: 6px;
  white-space: nowrap;
}
.member-table .danger-link:hover { background: var(--console-danger-soft); }
.role-title { display: flex; align-items: baseline; flex-wrap: wrap; gap: 10px; margin: 10px 0 4px; }
.detail-head > div { min-width: 0; }
.detail-head > :last-child { flex-shrink: 0; }
.detail-head .role-title h2 { margin: 0; overflow-wrap: anywhere; }
.role-version { padding: 2px 7px; border: 1px solid var(--console-border); border-radius: 4px; color: var(--console-text-muted); font-size: 11px; line-height: 1.5; font-variant-numeric: tabular-nums; }
.role-row b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.members-panel h3 { display: flex; align-items: center; gap: 8px; }
.role-list input:focus-visible,
.role-row:focus-visible,
.tabs button:focus-visible,
.member-table-scroll:focus-visible,
.role-page button:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }
@media (min-width: 981px) {
  .role-workspace {
    height: clamp(560px, calc(100dvh - 230px), 720px);
    min-height: 0;
    align-items: stretch;
  }
  .role-list {
    height: 100%;
    min-height: 0;
    overflow-y: auto;
    scrollbar-gutter: stable;
  }
  .role-detail {
    display: grid;
    grid-template-rows: auto auto minmax(0, 1fr);
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }
  .role-detail > .empty,
  .overview-grid,
  .members-panel {
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    scrollbar-gutter: stable;
  }
  .members-panel {
    grid-template-rows: auto minmax(0, 1fr);
  }
  .capability-panel {
    grid-template-rows: auto minmax(0, 1fr);
    min-height: 0;
    overflow: hidden;
  }
  .capability-panel :deep(.catalog-picker) {
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    scrollbar-gutter: stable;
    padding-right: 4px;
  }
}
.overview-tag {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
  padding: 3px 8px;
  border-radius: 999px;
  background: var(--console-neutral-soft);
  color: var(--console-text-secondary);
  font-size: 11px;
}
.overview-tag.status { background: var(--console-success-soft); color: var(--console-success); }
.panel { background: var(--console-card-bg); box-shadow: none; }
.role-workspace { grid-template-columns: 264px minmax(0, 1fr); gap: 20px; }
.role-detail { padding: 24px 28px; }
.detail-head h2 { font-family: var(--font-sans); font-size: 22px; margin-top: 10px; }
.role-row { min-height: 64px; }
.role-row small { font-size: 11px; }
.overview-grid .overview-summary { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); align-content: start; margin: 0; padding: 0; border: 0; gap: 0 24px; }
.role-detail > .overview-grid { grid-template-columns: 1fr; align-content: start; }
.overview-item dd { margin: 0; color: var(--console-text-primary); overflow-wrap: anywhere; }
.overview-item dt { color: var(--console-text-muted); }
.overview-item dd small { margin-left: 4px; color: var(--console-text-muted); font-size: 11px; font-weight: 700; }
.overview-item code { font-size: 14px; }
.overview-item { display: grid; grid-column: span 3; grid-template-columns: 100px minmax(0, 1fr); align-items: baseline; min-height: 0; border: 0; border-radius: 0; background: transparent; padding: 16px 0; gap: 12px; }
.overview-item dd { font-size: 13px; font-weight: 600; }
.overview-item dt { font-size: 12px; }
.overview-item.metric { grid-column: span 2; display: flex; flex-direction: column; align-items: flex-start; gap: 14px; margin-bottom: 18px; padding: 8px 0 24px; border-bottom: 1px solid var(--console-border); }
.overview-item.metric dd { font-size: 28px; }
@media (max-width: 980px) {
  .role-workspace { grid-template-columns: 1fr; }
  .role-detail { display: grid; grid-template-rows: auto auto minmax(0, 1fr); height: 640px; min-height: 0; overflow: hidden; }
  .overview-grid, .members-panel, .capability-panel { min-height: 0; overflow: auto; align-content: start; }
  .members-panel { grid-template-rows: auto minmax(0, 1fr); }
  .role-detail > .empty { overflow: auto; }
  .capability-panel > header, .members-panel > header { flex-wrap: wrap; }
  .capability-panel > header button, .members-panel > header button { white-space: nowrap; }
}
@media (max-width: 720px) { .role-detail { padding: 20px 16px; } .overview-grid .overview-summary { grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0 12px; } .overview-item:not(.metric) { grid-column: 1 / -1; } .overview-item.metric dd { font-size: 24px; } }
</style>
