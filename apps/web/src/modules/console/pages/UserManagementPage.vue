<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Building2, Check, KeyRound, Pencil, Plus, Power, Search, ShieldCheck, X } from "@lucide/vue";
import { useRouter } from "vue-router";

import { identityApi, IdentityApiError } from "@/api/identity";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import AppActionMenu from "@/components/ui/AppActionMenu.vue";
import type { ActionMenuItem } from "@/components/ui/AppActionMenu.vue";
import RoleBadgeList from "@/modules/console/components/authorization/RoleBadgeList.vue";
import UserRoleAssignmentsDialog from "@/modules/console/components/authorization/UserRoleAssignmentsDialog.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import { useAuthStore } from "@/stores/auth";
import type { AuthorizationRoleReference } from "@/types/authorization";
import type {
  CapabilityKey,
  Department,
  DepartmentMembership,
  DepartmentStatus,
  MembershipStatus,
  MembershipType,
  PurgeEligibility,
  UpdateUserInput,
  UserDirectoryItem,
  UserDirectoryResponse,
  UserRole,
  UserStatus,
} from "@/types/identity";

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
  parent_id: string;
  sort_order: number;
}

interface MembershipEditorForm {
  department_id: string;
  membership_type: MembershipType;
  status: MembershipStatus;
  access_enabled: boolean;
  valid_from: string;
  valid_until: string;
  assign_reason: string;
}

interface DepartmentTreeItem {
  department: Department;
  depth: number;
}

type LifecycleAction = "deactivate" | "reactivate" | "archive" | "restore";

const auth = useAuthStore();
const router = useRouter();

const emptyDirectory = (): UserDirectoryResponse => ({
  items: [], total: 0, page: 1, page_size: 10,
  status_counts: { active: 0, disabled: 0, archived: 0 },
  active_admin_count: 0, locked_count: 0,
});
const directory = ref<UserDirectoryResponse>(emptyDirectory());
const users = computed(() => directory.value.items);
const departments = ref<Department[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref("");
const notice = ref("");
const searchText = ref("");
const statusFilter = ref<"ALL" | UserStatus>("ALL");
const page = ref(1);
const pageSize = 10;
const editorOpen = ref(false);
const editing = ref<UserDirectoryItem | null>(null);
const resetTarget = ref<UserDirectoryItem | null>(null);
const roleTarget = ref<UserDirectoryItem | null>(null);
const resetPassword = ref("");
const departmentManagerOpen = ref(false);
const departmentEditing = ref<Department | null>(null);
const savingDepartment = ref(false);
const departmentError = ref("");
const membershipTarget = ref<UserDirectoryItem | null>(null);
const memberships = ref<DepartmentMembership[]>([]);
const membershipEditing = ref<DepartmentMembership | null>(null);
const membershipLoading = ref(false);
const membershipSaving = ref(false);
const membershipError = ref("");
const lifecycleTarget = ref<UserDirectoryItem | null>(null);
const lifecycleAction = ref<LifecycleAction | null>(null);
const lifecycleReason = ref("");
const purgeTarget = ref<UserDirectoryItem | null>(null);
const purgeEligibility = ref<PurgeEligibility | null>(null);
const purgeConfirmation = ref("");
const purgeReason = ref("");
const purgeChecking = ref(false);
const purgeSaving = ref(false);
let searchTimer: ReturnType<typeof setTimeout> | undefined;

const form = reactive<UserEditorForm>({ username: "", display_name: "", password: "", role: "viewer", email: "", department_id: "" });
const departmentForm = reactive<DepartmentEditorForm>({
  department_code: "", display_name: "", status: "ACTIVE", parent_id: "", sort_order: 0,
});
const membershipForm = reactive<MembershipEditorForm>({
  department_id: "", membership_type: "SECONDARY", status: "ACTIVE", access_enabled: false,
  valid_from: "", valid_until: "", assign_reason: "",
});
const roleLabels: Record<UserRole, string> = { admin: "系统管理员", analyst: "分析人员", viewer: "只读用户" };
const statusLabels: Record<UserStatus, string> = { ACTIVE: "使用中", DISABLED: "已停用", ARCHIVED: "已归档" };
const lifecycleLabels: Record<LifecycleAction, string> = { deactivate: "停用账号", reactivate: "重新启用", archive: "归档账号", restore: "恢复账号" };
const departmentStatusLabels: Record<Department["status"], string> = { ACTIVE: "使用中", INACTIVE: "已停用" };
const lifecycleCapabilities: Record<LifecycleAction, CapabilityKey> = {
  deactivate: "identity.user.deactivate",
  reactivate: "identity.user.reactivate",
  archive: "identity.user.archive",
  restore: "identity.user.restore",
};
const canReadDepartments = computed(() => auth.hasCapability("identity.department.read"));
const canManageDepartments = computed(
  () => canReadDepartments.value && auth.hasCapability("identity.department.manage"),
);
const canAssignDepartment = computed(
  () => canReadDepartments.value && auth.hasCapability("identity.department.assign"),
);
const canManageMemberships = computed(() => canAssignDepartment.value);
const canAssignRole = computed(() => auth.hasCapability("identity.role.assign"));
const canOpenRoleManagement = computed(
  () => canAssignRole.value && auth.hasCapability("system.platform.manage"),
);
const departmentOptions = computed(() => [
  { value: "", label: "未分配主部门" },
  ...departments.value.map((department) => ({
    value: department.department_id,
    label: `${department.department_code} · ${department.display_name}（${departmentStatusLabels[department.status]}）`,
    disabled: department.status !== "ACTIVE",
  })),
]);
const departmentTree = computed<DepartmentTreeItem[]>(() => {
  const byParent = new Map<string | null, Department[]>();
  for (const department of departments.value) {
    const parentId = department.parent_id ?? null;
    const current = byParent.get(parentId) ?? [];
    current.push(department);
    byParent.set(parentId, current);
  }
  const order = (items: Department[]) => [...items].sort(
    (left, right) => left.sort_order - right.sort_order || left.department_code.localeCompare(right.department_code),
  );
  const result: DepartmentTreeItem[] = [];
  const seen = new Set<string>();
  const visit = (parentId: string | null, depth: number): void => {
    for (const department of order(byParent.get(parentId) ?? [])) {
      if (seen.has(department.department_id)) continue;
      seen.add(department.department_id);
      result.push({ department, depth });
      visit(department.department_id, depth + 1);
    }
  };
  visit(null, 0);
  // Historic malformed parent links are surfaced instead of being hidden from administrators.
  for (const department of order(departments.value)) {
    if (!seen.has(department.department_id)) result.push({ department, depth: 0 });
  }
  return result;
});
const departmentParentOptions = computed(() => [
  { value: "", label: "顶级部门" },
  ...departmentTree.value
    .filter(({ department }) => department.department_id !== departmentEditing.value?.department_id)
    .map(({ department, depth }) => ({
      value: department.department_id,
      label: `${"· ".repeat(depth)}${department.department_code} · ${department.display_name}`,
      disabled: department.status !== "ACTIVE",
    })),
]);
const selectedDepartment = computed(() => departments.value.find((department) => department.department_id === form.department_id) ?? null);
const canSaveDepartment = computed(() => departmentForm.department_code.trim().length > 0 && departmentForm.display_name.trim().length > 0 && !savingDepartment.value);
const canSaveMembership = computed(() => Boolean(
  membershipTarget.value
  && membershipForm.department_id
  && membershipForm.assign_reason.trim().length >= 3
  && !membershipSaving.value,
));
const activeCount = computed(() => directory.value.status_counts.active);
const allCount = computed(() => Object.values(directory.value.status_counts).reduce((sum, value) => sum + value, 0));
const adminCount = computed(() => directory.value.active_admin_count);
const lockedCount = computed(() => directory.value.locked_count);
const statusOptions = computed(() => [
  { value: "ALL", label: "全部（不含归档）", count: activeCount.value + directory.value.status_counts.disabled },
  { value: "ACTIVE", label: "使用中", count: activeCount.value },
  { value: "DISABLED", label: "已停用", count: directory.value.status_counts.disabled },
  { value: "ARCHIVED", label: "已归档", count: directory.value.status_counts.archived },
] as const);
const totalPages = computed(() => Math.max(1, Math.ceil(directory.value.total / pageSize)));
const canSave = computed(() => form.display_name.trim().length > 0 && (editing.value !== null || (form.username.trim().length >= 3 && form.password.length >= 10)) && !saving.value);
const canSubmitLifecycle = computed(() => lifecycleReason.value.trim().length >= 3 && !saving.value);
const canSubmitPurge = computed(() => Boolean(
  purgeEligibility.value?.eligible
  && purgeTarget.value
  && purgeConfirmation.value.trim().toLocaleLowerCase() === purgeTarget.value.username.toLocaleLowerCase()
  && purgeReason.value.trim().length >= 3
  && !purgeSaving.value,
));

onMounted(async () => {
  await Promise.all([
    loadUsers(),
    canReadDepartments.value ? loadDepartments() : Promise.resolve(),
  ]);
});
onBeforeUnmount(() => { if (searchTimer) clearTimeout(searchTimer); });
watch([searchText, statusFilter], () => {
  page.value = 1;
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { void loadUsers(); }, 250);
});

async function loadUsers(): Promise<void> {
  loading.value = true; error.value = "";
  try {
    directory.value = await identityApi.listUsers({
      status: statusFilter.value,
      query: searchText.value,
      page: page.value,
      pageSize,
    });
  }
  catch (caught) { error.value = messageFor(caught); }
  finally { loading.value = false; }
}

async function loadDepartments(): Promise<void> {
  try { departments.value = await identityApi.listDepartments(); }
  catch (caught) { error.value = messageFor(caught); }
}

async function changePage(nextPage: number): Promise<void> {
  page.value = Math.min(Math.max(nextPage, 1), totalPages.value);
  await loadUsers();
}

function openCreate(): void {
  if (!auth.hasCapability("identity.user.create")) return;
  editing.value = null;
  Object.assign(form, { username: "", display_name: "", password: "", role: "viewer", email: "", department_id: "" });
  editorOpen.value = true; error.value = "";
}

function openEdit(user: UserDirectoryItem): void {
  if (!auth.hasCapability("identity.user.edit") || !user.actions.edit.allowed) return;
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
  if (!canReadDepartments.value) return;
  departmentManagerOpen.value = true;
  openCreateDepartment();
}

function openCreateDepartment(): void {
  if (!canManageDepartments.value) return;
  departmentEditing.value = null;
  Object.assign(departmentForm, {
    department_code: "", display_name: "", status: "ACTIVE", parent_id: "", sort_order: 0,
  });
  departmentError.value = "";
}

function openEditDepartment(department: Department): void {
  if (!canManageDepartments.value) return;
  departmentEditing.value = department;
  Object.assign(departmentForm, {
    department_code: department.department_code,
    display_name: department.display_name,
    status: department.status,
    parent_id: department.parent_id ?? "",
    sort_order: department.sort_order,
  });
  departmentError.value = "";
}

async function saveDepartment(): Promise<void> {
  if (!canManageDepartments.value || !canSaveDepartment.value) return;
  savingDepartment.value = true;
  departmentError.value = "";
  try {
    const payload = {
      department_code: departmentForm.department_code.trim(),
      display_name: departmentForm.display_name.trim(),
      status: departmentForm.status,
      parent_id: emptyToNull(departmentForm.parent_id),
      sort_order: Number(departmentForm.sort_order) || 0,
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
    await Promise.all([loadUsers(), loadDepartments()]);
    openCreateDepartment();
  } catch (caught) {
    departmentError.value = messageFor(caught);
  } finally {
    savingDepartment.value = false;
  }
}

async function deactivateDepartment(department: Department): Promise<void> {
  if (!canManageDepartments.value) return;
  if (!window.confirm(`确认停用部门“${department.display_name}”吗？这会停用组织目录节点，并保留既有关系记录。`)) return;
  savingDepartment.value = true;
  departmentError.value = "";
  try {
    await identityApi.updateDepartment(department.department_id, {
      expected_revision: department.revision,
      status: "INACTIVE",
    });
    await Promise.all([loadUsers(), loadDepartments()]);
    openCreateDepartment();
    notice.value = "部门已停用。";
  } catch (caught) {
    departmentError.value = messageFor(caught);
  } finally {
    savingDepartment.value = false;
  }
}

async function openMembershipManager(user: UserDirectoryItem): Promise<void> {
  if (!canReadDepartments.value) return;
  membershipTarget.value = user;
  membershipEditing.value = null;
  membershipError.value = "";
  resetMembershipForm();
  membershipLoading.value = true;
  try {
    memberships.value = await identityApi.listUserDepartmentMemberships(user.user_id);
  } catch (caught) {
    membershipError.value = messageFor(caught);
  } finally {
    membershipLoading.value = false;
  }
}

function resetMembershipForm(): void {
  membershipEditing.value = null;
  Object.assign(membershipForm, {
    department_id: "", membership_type: "SECONDARY", status: "ACTIVE", access_enabled: false,
    valid_from: "", valid_until: "", assign_reason: "",
  });
}

function editMembership(membership: DepartmentMembership): void {
  if (!canManageMemberships.value) return;
  membershipEditing.value = membership;
  Object.assign(membershipForm, {
    department_id: membership.department_id,
    membership_type: membership.membership_type,
    status: membership.status,
    access_enabled: membership.access_enabled,
    valid_from: toLocalDateTimeValue(membership.valid_from),
    valid_until: toLocalDateTimeValue(membership.valid_until),
    assign_reason: membership.assign_reason ?? "",
  });
}

async function saveMembership(): Promise<void> {
  if (!membershipTarget.value || !canManageMemberships.value || !canSaveMembership.value) return;
  membershipSaving.value = true;
  membershipError.value = "";
  const payload = {
    membership_type: membershipForm.membership_type,
    status: membershipForm.status,
    access_enabled: membershipForm.access_enabled,
    valid_from: toIsoOrNull(membershipForm.valid_from),
    valid_until: toIsoOrNull(membershipForm.valid_until),
    assign_reason: membershipForm.assign_reason.trim(),
  };
  try {
    if (membershipEditing.value) {
      await identityApi.updateUserDepartmentMembership(
        membershipTarget.value.user_id,
        membershipEditing.value.membership_id,
        { expected_revision: membershipEditing.value.revision, ...payload },
      );
      notice.value = "组织关系已更新。";
    } else {
      await identityApi.createUserDepartmentMembership(membershipTarget.value.user_id, {
        department_id: membershipForm.department_id,
        membership_type: payload.membership_type,
        access_enabled: payload.access_enabled,
        valid_from: payload.valid_from,
        valid_until: payload.valid_until,
        assign_reason: payload.assign_reason,
      });
      notice.value = "组织关系已创建。";
    }
    memberships.value = await identityApi.listUserDepartmentMemberships(membershipTarget.value.user_id);
    await Promise.all([loadUsers(), loadDepartments()]);
    resetMembershipForm();
  } catch (caught) {
    membershipError.value = messageFor(caught);
  } finally {
    membershipSaving.value = false;
  }
}

async function saveUser(): Promise<void> {
  const canWrite = editing.value
    ? auth.hasCapability("identity.user.edit") && editing.value.actions.edit.allowed
    : auth.hasCapability("identity.user.create");
  if (!canWrite || !canSave.value) return;
  saving.value = true; error.value = "";
  try {
    if (editing.value) {
      const payload: UpdateUserInput = {
        display_name: form.display_name.trim(),
        email: emptyToNull(form.email),
      };
      await identityApi.updateUser(editing.value.user_id, payload);
      if (canAssignDepartment.value) {
        await savePrimaryDepartment(editing.value.user_id, editing.value.primary_department_id ?? "");
      }
      notice.value = "人员信息已更新。";
    } else {
      const created = await identityApi.createUser({
        username: form.username.trim(),
        display_name: form.display_name.trim(),
        password: form.password,
        email: emptyToNull(form.email),
        ...(canAssignRole.value ? { role: form.role } : {}),
      });
      if (canAssignDepartment.value && form.department_id) {
        try {
          await identityApi.setPrimaryDepartment(created.user_id, form.department_id);
        } catch (caught) {
          editorOpen.value = false;
          await auth.loadAccessContext();
          await loadUsers();
          error.value = `账号已创建，但主部门分配失败：${messageFor(caught)}`;
          return;
        }
      }
      notice.value = "人员账号已创建，首次登录需修改临时密码。";
    }
    await auth.loadAccessContext();
    editorOpen.value = false;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

async function savePrimaryDepartment(userId: string, originalDepartmentId: string): Promise<void> {
  if (!canAssignDepartment.value) return;
  if (form.department_id === originalDepartmentId) return;
  if (form.department_id) await identityApi.setPrimaryDepartment(userId, form.department_id);
  else await identityApi.clearPrimaryDepartment(userId);
}

function rowMenuItems(user: UserDirectoryItem): ActionMenuItem[] {
  const ids: LifecycleAction[] = user.status === "ACTIVE"
    ? ["deactivate", "archive"]
    : user.status === "DISABLED"
      ? ["reactivate", "archive"]
      : ["restore"];
  const items: ActionMenuItem[] = ids
    .filter((id) => auth.hasCapability(lifecycleCapabilities[id]))
    .map((id) => ({
    id,
    label: lifecycleLabels[id],
    disabled: !user.actions[id].allowed,
    reason: user.actions[id].reason,
    danger: id === "deactivate" || id === "archive",
  }));
  const secondary: ActionMenuItem[] = [];
  if (auth.hasCapability("identity.user.reset_password")) secondary.push({
    id: "reset_password", label: "重置密码", disabled: !user.actions.reset_password.allowed,
    reason: user.actions.reset_password.reason,
  });
  if (canReadDepartments.value) secondary.push({ id: "departments", label: "组织关系" });
  if (canOpenRoleManagement.value) secondary.push({ id: "roles", label: "角色管理" });
  items.unshift(...secondary);
  if (user.status === "ARCHIVED" && auth.hasCapability("identity.user.purge")) {
    items.push({
      id: "purge",
      label: "永久清除",
      disabled: !user.actions.purge.allowed,
      reason: user.actions.purge.reason,
      danger: true,
    });
  }
  return items;
}

function handleMenuAction(user: UserDirectoryItem, id: string): void {
  if (id === "reset_password") { openReset(user); return; }
  if (id === "departments") { void openMembershipManager(user); return; }
  if (id === "roles") { openRoleManagement(user); return; }
  if (id === "purge") { void openPurge(user); return; }
  if (Object.hasOwn(lifecycleCapabilities, id)) openLifecycle(user, id as LifecycleAction);
}

function openLifecycle(user: UserDirectoryItem, action: LifecycleAction): void {
  if (!auth.hasCapability(lifecycleCapabilities[action]) || !user.actions[action].allowed) return;
  lifecycleTarget.value = user;
  lifecycleAction.value = action;
  lifecycleReason.value = {
    deactivate: "管理员确认停用",
    reactivate: "管理员确认重新启用",
    archive: "管理员确认归档",
    restore: "管理员确认恢复",
  }[action];
  error.value = "";
}

async function submitLifecycle(): Promise<void> {
  if (!lifecycleTarget.value || !lifecycleAction.value || !canSubmitLifecycle.value) return;
  if (!auth.hasCapability(lifecycleCapabilities[lifecycleAction.value])) return;
  saving.value = true; error.value = "";
  try {
    const target = lifecycleTarget.value;
    const reason = lifecycleReason.value.trim();
    if (lifecycleAction.value === "deactivate") await identityApi.deactivateUser(target.user_id, reason);
    else if (lifecycleAction.value === "reactivate") await identityApi.reactivateUser(target.user_id, reason);
    else if (lifecycleAction.value === "archive") await identityApi.archiveUser(target.user_id, reason);
    else await identityApi.restoreUser(target.user_id, reason);
    notice.value = `${lifecycleLabels[lifecycleAction.value]}已完成。`;
    await auth.loadAccessContext();
    lifecycleTarget.value = null;
    lifecycleAction.value = null;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

async function openPurge(user: UserDirectoryItem): Promise<void> {
  if (!auth.hasCapability("identity.user.purge") || !user.actions.purge.allowed) return;
  purgeTarget.value = user;
  purgeEligibility.value = null;
  purgeConfirmation.value = "";
  purgeReason.value = "确认误建且无使用足迹";
  purgeChecking.value = true;
  error.value = "";
  try { purgeEligibility.value = await identityApi.getPurgeEligibility(user.user_id); }
  catch (caught) {
    if (caught instanceof IdentityApiError && caught.eligibility) purgeEligibility.value = caught.eligibility;
    else error.value = messageFor(caught);
  } finally { purgeChecking.value = false; }
}

async function submitPurge(): Promise<void> {
  if (!auth.hasCapability("identity.user.purge") || !purgeTarget.value || !canSubmitPurge.value) return;
  purgeSaving.value = true; error.value = "";
  try {
    await identityApi.purgeUser(
      purgeTarget.value.user_id,
      purgeConfirmation.value.trim(),
      purgeReason.value.trim(),
    );
    notice.value = "账号已永久清除，最小审计墓碑已保留。";
    await auth.loadAccessContext();
    purgeTarget.value = null;
    await loadUsers();
  } catch (caught) {
    if (caught instanceof IdentityApiError && caught.eligibility) purgeEligibility.value = caught.eligibility;
    error.value = messageFor(caught);
  } finally { purgeSaving.value = false; }
}

function openReset(user: UserDirectoryItem): void {
  if (!auth.hasCapability("identity.user.reset_password") || !user.actions.reset_password.allowed) return;
  resetTarget.value = user; resetPassword.value = ""; error.value = "";
}
async function submitReset(): Promise<void> {
  if (!auth.hasCapability("identity.user.reset_password") || !resetTarget.value || resetPassword.value.length < 10) return;
  saving.value = true;
  try {
    await identityApi.resetPassword(resetTarget.value.user_id, resetPassword.value);
    notice.value = "临时密码已重置，该用户的现有会话已失效。";
    resetTarget.value = null;
    await loadUsers();
  } catch (caught) { error.value = messageFor(caught); }
  finally { saving.value = false; }
}

function isLocked(user: UserDirectoryItem): boolean { return Boolean(user.locked_until && Date.parse(user.locked_until) > Date.now()); }
function effectiveRoles(user: UserDirectoryItem): AuthorizationRoleReference[] { return user.roles ?? []; }
function openRoleManagement(user: UserDirectoryItem): void {
  if (!canOpenRoleManagement.value) return;
  roleTarget.value = user;
}
function closeRoleManagement(): void {
  const userId = roleTarget.value?.user_id;
  roleTarget.value = null;
  void nextTick(() => document.getElementById(`manage-roles-${userId}`)?.focus());
}
async function roleAssignmentsChanged(): Promise<void> {
  if (!auth.hasCapability("identity.user.read")) { roleTarget.value = null; await router.push("/"); return; }
  await loadUsers();
}
function emptyToNull(value?: string | null): string | null { return value?.trim() || null; }
function formatDate(value: string | null): string { return value ? new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "尚未登录"; }
function toLocalDateTimeValue(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}
function toIsoOrNull(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}
function messageFor(caught: unknown): string { return caught instanceof IdentityApiError ? caught.message : "操作失败，请稍后重试。"; }
</script>

<template>
  <section class="user-page">
    <ConsolePageHeader crumb="组织与权限 / 人员管理" title="人员管理" subtitle="维护人员档案、角色与账号状态。">
      <template #actions>
        <button v-if="canReadDepartments" class="ghost" type="button" @click="openDepartmentManager"><Building2 :size="16" />部门目录</button>
        <button v-if="auth.hasCapability('identity.user.create')" class="primary" type="button" @click="openCreate"><Plus :size="16" />新增人员</button>
      </template>
    </ConsolePageHeader>

    <p v-if="notice" class="notice"><Check :size="15" />{{ notice }}<button type="button" @click="notice = ''"><X :size="14" /></button></p>
    <p v-if="error" class="error" role="alert">{{ error }}<button type="button" @click="error = ''"><X :size="14" /></button></p>

    <section class="directory" aria-labelledby="personnel-directory-title">
      <header class="directory-head">
        <div class="directory-summary">
          <h2 id="personnel-directory-title">人员目录</h2>
          <span class="total-count" title="全部人员（含归档）">{{ searchText.trim() ? '搜索匹配' : '全部人员' }} {{ allCount }} 人<span>（含归档）</span></span>
          <dl class="directory-stats" aria-label="人员统计">
            <div><dt><ShieldCheck :size="15" aria-hidden="true" />全局在用管理员</dt><dd>{{ adminCount }}</dd></div>
            <div :class="{ warning: lockedCount > 0 }" title="匹配搜索条件的未归档账号"><dt><KeyRound :size="15" aria-hidden="true" />临时锁定</dt><dd>{{ lockedCount }}</dd></div>
          </dl>
        </div>
        <ConsoleRefreshButton :loading="loading" @refresh="loadUsers" />
      </header>
      <div class="toolbar" role="search" aria-label="筛选人员">
        <label class="search"><Search :size="16" aria-hidden="true" /><input v-model="searchText" type="search" aria-label="搜索人员" placeholder="搜索姓名、账号、部门或邮箱"></label>
        <span class="filter-result" role="status">{{ loading ? '正在加载人员…' : `当前结果 ${directory.total} 人` }}</span>
      </div>
      <div class="status-filters" role="group" aria-label="用户状态">
        <button v-for="option in statusOptions" :key="option.value" type="button" :aria-pressed="statusFilter === option.value" @click="statusFilter = option.value">
          {{ option.label }}<span>{{ option.count }}</span>
        </button>
      </div>

      <p class="table-hint">左右滑动查看完整人员信息与操作</p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="人员列表">
        <table aria-label="人员目录" :aria-busy="loading">
          <colgroup><col class="person-col"><col class="roles-col"><col class="department-col"><col class="email-col"><col class="status-col"><col class="login-col"><col class="actions-col"></colgroup>
          <thead><tr><th scope="col">人员</th><th scope="col">角色</th><th scope="col">主部门</th><th scope="col">邮箱</th><th scope="col">账号状态</th><th scope="col">最近登录</th><th scope="col" class="actions">操作</th></tr></thead>
          <tbody>
            <tr v-for="user in users" :key="user.user_id">
              <td><div class="person"><span class="avatar">{{ (user.display_name || user.username).slice(0, 1).toUpperCase() }}</span><span><strong>{{ user.display_name }}</strong><small>@{{ user.username }}</small></span></div></td>
              <td><div class="role-cell"><RoleBadgeList :roles="effectiveRoles(user)" :assignments="user.role_assignments ?? []" :legacy-label="roleLabels[user.role]" /><button v-if="canOpenRoleManagement" :id="`manage-roles-${user.user_id}`" class="role-manage-link" type="button" :aria-label="`管理${user.display_name}的角色`" title="管理角色" @click="openRoleManagement(user)"><Pencil :size="14" aria-hidden="true" /></button></div></td>
              <td>
                <div v-if="user.primary_department" class="secondary department-cell">
                  <span>{{ user.primary_department.display_name }}</span>
                  <small>{{ user.primary_department.department_code }} · {{ departmentStatusLabels[user.primary_department.status] }}</small>
                </div>
                <div v-else class="secondary department-cell unassigned">
                  <span>未分配</span>
                </div>
              </td>
              <td class="email-cell" :class="{ muted: !user.email }">{{ user.email || "未设置" }}</td>
              <td><span class="status" :class="user.status.toLocaleLowerCase()" :data-locked="isLocked(user) || undefined"><i />{{ isLocked(user) && user.status === 'ACTIVE' ? "已锁定" : statusLabels[user.status] }}</span><small v-if="user.must_change_password" class="password-flag">待修改初始密码</small></td>
              <td><time v-if="user.last_login_at" class="last-login" :datetime="user.last_login_at"><span>{{ new Date(user.last_login_at).toLocaleDateString('zh-CN', { dateStyle: 'medium' }) }}</span><small>{{ new Date(user.last_login_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) }}</small></time><span v-else class="muted">尚未登录</span></td>
              <td class="actions">
                <div class="action-group">
                  <button v-if="auth.hasCapability('identity.user.edit')" class="text-action" type="button" :disabled="!user.actions.edit.allowed" :title="user.actions.edit.reason ?? '编辑'" @click="openEdit(user)"><Pencil :size="15" />编辑</button>
                  <AppActionMenu v-if="rowMenuItems(user).length" :items="rowMenuItems(user)" @select="handleMenuAction(user, $event)" />
                </div>
              </td>
            </tr>
            <tr v-if="users.length === 0"><td colspan="7" class="empty">{{ loading ? '正在加载人员…' : error ? '暂无人员数据，请查看上方提示。' : '没有符合当前条件的人员。' }}</td></tr>
          </tbody>
        </table>
      </div>
      <footer class="pagination">
        <span>当前筛选 {{ directory.total }} 人 · 每页 {{ pageSize }} 人 · 第 {{ page }} / {{ totalPages }} 页</span>
        <div><button type="button" :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button><button type="button" :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button></div>
      </footer>
    </section>

    <p class="access-hint"><ShieldCheck :size="16" aria-hidden="true" />操作范围以当前权限为准；部门归属不等于资源访问授权。</p>
    <UserRoleAssignmentsDialog v-if="roleTarget" :key="roleTarget.user_id" :user="roleTarget" @close="closeRoleManagement" @changed="roleAssignmentsChanged" />

    <div v-if="lifecycleTarget && lifecycleAction" class="modal-backdrop" @click.self="lifecycleTarget = null">
      <form class="modal compact" @submit.prevent="submitLifecycle">
        <header><div><p class="eyebrow">ACCOUNT LIFECYCLE</p><h2>{{ lifecycleLabels[lifecycleAction] }}</h2></div><button type="button" @click="lifecycleTarget = null"><X :size="18" /></button></header>
        <p class="modal-copy">
          目标账号：<strong>@{{ lifecycleTarget.username }}</strong>。停用和归档会立即撤销现有会话；恢复只回到“已停用”，不会直接启用。
        </p>
        <label><span>操作原因</span><input v-model="lifecycleReason" maxlength="256" placeholder="至少 3 个字符"></label>
        <footer><button type="button" class="ghost" @click="lifecycleTarget = null">取消</button><button type="submit" class="primary" :disabled="!canSubmitLifecycle">确认{{ lifecycleLabels[lifecycleAction] }}</button></footer>
      </form>
    </div>

    <div v-if="purgeTarget" class="modal-backdrop" @click.self="purgeTarget = null">
      <form class="modal compact purge-modal" @submit.prevent="submitPurge">
        <header>
          <div>
            <p class="eyebrow" :class="{ 'danger-copy': purgeEligibility?.eligible }">
              {{ purgeEligibility?.eligible ? "PERMANENT PURGE" : "ACCOUNT RETENTION" }}
            </p>
            <h2>{{ purgeChecking ? "检查清除资格" : purgeEligibility?.eligible ? "永久清除账号" : "此账号需要保留" }}</h2>
          </div>
          <button type="button" aria-label="关闭" @click="purgeTarget = null"><X :size="18" /></button>
        </header>
        <p v-if="purgeEligibility?.eligible" class="modal-copy">此操作不可恢复。系统会在提交时再次检查资格，绝不会级联删除业务历史。</p>
        <p v-else-if="purgeEligibility && !purgeChecking" class="modal-copy">
          该账号已处于归档状态，不能再登录或参与业务操作。为保证审计记录与业务历史可追溯，账号标识及相关历史必须继续保留。
        </p>
        <p v-if="purgeChecking" class="eligibility pending">正在检查清除资格…</p>
        <section v-else-if="purgeEligibility" class="eligibility" :class="purgeEligibility.eligible ? 'eligible' : 'blocked'">
          <div v-if="!purgeEligibility.eligible" class="retention-summary">
            <span class="retention-icon"><ShieldCheck :size="18" /></span>
            <div>
              <strong>账号已安全归档，无需继续处理</strong>
              <p>以下记录属于系统保护范围，不能通过永久清除移除。</p>
            </div>
          </div>
          <strong v-else>资格检查通过</strong>
          <ul v-if="purgeEligibility.blockers.length">
            <li v-for="blocker in purgeEligibility.blockers" :key="blocker.code">
              {{ blocker.message }}<span v-if="blocker.count !== null">（{{ blocker.count }}）</span>
            </li>
          </ul>
        </section>
        <template v-if="purgeEligibility?.eligible">
          <label><span>清除原因</span><input v-model="purgeReason" maxlength="256" placeholder="至少 3 个字符"></label>
          <label><span>输入账号名“{{ purgeTarget.username }}”确认</span><input v-model="purgeConfirmation" autocomplete="off"></label>
        </template>
        <footer v-if="purgeEligibility?.eligible">
          <button type="button" class="ghost" @click="purgeTarget = null">取消</button>
          <button type="submit" class="danger-action" :disabled="!canSubmitPurge">永久清除</button>
        </footer>
        <footer v-else class="retention-footer">
          <span v-if="purgeEligibility && !purgeChecking">保持已归档即可</span>
          <button type="button" class="primary" @click="purgeTarget = null">{{ purgeChecking ? "关闭" : "知道了" }}</button>
        </footer>
      </form>
    </div>

    <div v-if="editorOpen" class="modal-backdrop" @click.self="editorOpen = false">
      <form class="modal" @submit.prevent="saveUser">
        <header><div><p class="eyebrow">{{ editing ? "EDIT MEMBER" : "NEW MEMBER" }}</p><h2>{{ editing ? "编辑人员" : "新增人员" }}</h2></div><button type="button" @click="editorOpen = false"><X :size="18" /></button></header>
        <div class="form-grid">
          <label><span>登录账号</span><input v-model="form.username" :disabled="Boolean(editing)" autocomplete="off" placeholder="例如 zhangsan"></label>
          <label><span>显示姓名</span><input v-model="form.display_name" placeholder="人员真实姓名"></label>
          <label v-if="!editing" class="wide"><span>临时密码</span><input v-model="form.password" type="password" autocomplete="new-password" placeholder="至少 10 位，首次登录必须修改"></label>
          <label v-if="!editing && canAssignRole"><span>初始内置角色（兼容创建）</span><AppSelect
            v-model="form.role"
            :options="[
              { value: 'admin', label: '系统管理员' },
              { value: 'analyst', label: '分析人员' },
              { value: 'viewer', label: '只读用户' },
            ]"
            aria-label="初始内置角色"
          /></label>
          <label v-else-if="!editing"><span>初始内置角色</span><input :value="roleLabels[form.role]" disabled></label>
          <label v-if="canAssignDepartment">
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
            <small v-else class="field-help">未分配主部门时，不会建立 V1 主部门绑定。</small>
          </label>
          <label class="wide"><span>邮箱</span><input v-model="form.email" type="email" placeholder="选填"></label>
        </div>
        <aside><ShieldCheck :size="16" /><span>PRIMARY 仅保留现有 V1 主部门绑定。部门关系本身不会自动产生知识库访问权限。</span></aside>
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
            </div>
            <button
              v-for="item in departmentTree"
              :key="item.department.department_id"
              class="department-row"
              :class="{ selected: departmentEditing?.department_id === item.department.department_id }"
              type="button"
              :disabled="!canManageDepartments"
              @click="openEditDepartment(item.department)"
            >
              <span class="department-mark" :style="{ marginInlineStart: `${item.depth * 16}px` }"><Building2 :size="16" /></span>
              <span class="department-row-copy">
                <strong>{{ item.department.display_name }}</strong>
                <small>{{ item.department.department_code }} · 排序 {{ item.department.sort_order }} · revision {{ item.department.revision }}</small>
              </span>
              <span class="department-state" :class="item.department.status.toLocaleLowerCase()">
                {{ departmentStatusLabels[item.department.status] }}
              </span>
            </button>
            <p v-if="departments.length === 0" class="department-empty">还没有规范部门，请先创建第一个部门。</p>
          </section>

          <form v-if="canManageDepartments" class="department-editor" @submit.prevent="saveDepartment">
            <div>
              <p class="eyebrow">{{ departmentEditing ? "EDIT DEPARTMENT" : "NEW DEPARTMENT" }}</p>
              <h3>{{ departmentEditing ? "编辑部门" : "创建部门" }}</h3>
              <p>部门编码是稳定业务标识，名称用于界面展示。</p>
            </div>
            <label><span>部门编码</span><input v-model="departmentForm.department_code" maxlength="64" placeholder="例如 HR" autocomplete="off"></label>
            <label><span>部门名称</span><input v-model="departmentForm.display_name" maxlength="128" placeholder="例如 人力资源部"></label>
            <label>
              <span>上级部门</span>
              <AppSelect v-model="departmentForm.parent_id" :options="departmentParentOptions" aria-label="上级部门" />
            </label>
            <label><span>显示排序</span><input v-model.number="departmentForm.sort_order" min="0" step="1" type="number"></label>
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
            <aside><ShieldCheck :size="16" /><span>只有使用中的部门可以被选为主部门或登记组织关系；资源授权仍由现有 V1 授予链独立决定。</span></aside>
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
          <section v-else class="department-editor" aria-label="部门目录只读说明">
            <div>
              <p class="eyebrow">READ ONLY</p>
              <h3>部门目录为只读</h3>
              <p>当前账号可以查看规范部门，但没有维护部门的功能权限。</p>
            </div>
          </section>
        </div>
      </section>
    </div>

    <div v-if="membershipTarget" class="modal-backdrop" @click.self="membershipTarget = null">
      <section class="modal membership-modal" aria-label="组织关系管理">
        <header>
          <div><p class="eyebrow">ORGANIZATION MEMBERSHIPS</p><h2>{{ membershipTarget.display_name }} 的组织关系</h2></div>
          <button type="button" @click="membershipTarget = null"><X :size="18" /></button>
        </header>
        <aside class="membership-boundary"><ShieldCheck :size="16" /><span>这里仅维护部门关系、有效期和生命周期。PRIMARY 保留现有 V1 部门绑定；PRIMARY、SECONDARY 和 access_enabled 都不会自动授予知识库访问权限。</span></aside>
        <p v-if="membershipError" class="department-form-error" role="alert">{{ membershipError }}</p>
        <div class="membership-workspace">
          <section class="membership-list" aria-label="当前组织关系">
            <div class="department-list-head"><div><strong>已登记关系</strong><small>{{ memberships.length }} 条记录 · 停用关系保留审计轨迹</small></div></div>
            <p v-if="membershipLoading" class="department-empty">正在加载组织关系…</p>
            <button
              v-for="membership in memberships"
              :key="membership.membership_id"
              class="membership-row"
              :class="{ selected: membershipEditing?.membership_id === membership.membership_id }"
              type="button"
              :disabled="!canManageMemberships"
              @click="editMembership(membership)"
            >
              <span class="department-mark"><Building2 :size="16" /></span>
              <span class="department-row-copy">
                <strong>{{ membership.department.display_name }}</strong>
                <small>{{ membership.department.department_code }} · {{ membership.membership_type }} · {{ membership.status }}</small>
                <small>有效期：{{ membership.valid_from ? formatDate(membership.valid_from) : "未设开始" }} 至 {{ membership.valid_until ? formatDate(membership.valid_until) : "未设结束" }}</small>
              </span>
              <span class="membership-access">{{ membership.access_enabled ? "组织标记已开启" : "组织标记未开启" }}</span>
            </button>
            <p v-if="!membershipLoading && memberships.length === 0" class="department-empty">尚未登记组织关系。</p>
          </section>
          <form v-if="canManageMemberships" class="department-editor membership-editor" @submit.prevent="saveMembership">
            <div>
              <p class="eyebrow">{{ membershipEditing ? "EDIT MEMBERSHIP" : "NEW MEMBERSHIP" }}</p>
              <h3>{{ membershipEditing ? "编辑组织关系" : "新增组织关系" }}</h3>
              <p>停用关系用于生命周期留痕，不删除既有记录。</p>
            </div>
            <label><span>部门</span><AppSelect v-model="membershipForm.department_id" :options="departmentOptions.filter((option) => option.value)" :disabled="Boolean(membershipEditing)" aria-label="关系部门" /></label>
            <label>
              <span>关系类型</span>
              <AppSelect v-model="membershipForm.membership_type" :options="[{ value: 'PRIMARY', label: 'PRIMARY（V1 主部门绑定）' }, { value: 'SECONDARY', label: 'SECONDARY（组织关系）' }]" aria-label="关系类型" />
            </label>
            <label>
              <span>生命周期</span>
              <AppSelect v-model="membershipForm.status" :options="[{ value: 'ACTIVE', label: '使用中' }, { value: 'INACTIVE', label: '已停用' }]" aria-label="关系状态" />
            </label>
            <label class="toggle-label"><input v-model="membershipForm.access_enabled" type="checkbox"><span>记录 access_enabled 组织标记</span></label>
            <small class="field-help wide-help">此标记仅由后端记录；本界面不将它解释为任何资源、知识库或 ScopeGrant 权限。</small>
            <label><span>有效开始</span><AppDatePicker v-model="membershipForm.valid_from" with-time aria-label="有效开始" /></label>
            <label><span>有效结束</span><AppDatePicker v-model="membershipForm.valid_until" with-time aria-label="有效结束" /></label>
            <label class="wide"><span>变更原因</span><input v-model="membershipForm.assign_reason" maxlength="256" placeholder="至少 3 个字符，用于审计"></label>
            <footer><button v-if="membershipEditing" class="ghost" type="button" @click="resetMembershipForm">新建关系</button><button class="primary" type="submit" :disabled="!canSaveMembership">{{ membershipSaving ? "保存中…" : membershipEditing ? "保存关系" : "创建关系" }}</button></footer>
          </form>
          <section v-else class="department-editor" aria-label="组织关系只读说明"><div><p class="eyebrow">READ ONLY</p><h3>组织关系为只读</h3><p>当前账号可查看组织关系，但没有分配或修改组织关系的功能权限。</p></div></section>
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

.user-page { display: grid; width: 100%; min-width: 0; margin-inline: auto; gap: var(--console-section-gap); }
.eyebrow { color: var(--console-primary-ink) !important; font-size: 10px !important; font-weight: 800; letter-spacing: .12em; }
.primary,.ghost { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 38px; padding: 0 14px; border-radius: 8px; font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.primary { border: 1px solid transparent; background: var(--console-primary); color: var(--c-on-brand); }
.primary:hover:not(:disabled) { background: var(--console-primary-active); }
.primary:disabled { opacity: .45; cursor: not-allowed; }
.ghost { border: 1px solid var(--console-border); background: var(--console-card-bg); color: var(--console-text-secondary); }
.ghost:hover:not(:disabled) { border-color: var(--console-primary); color: var(--console-primary-ink); }
.user-page button:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
.notice,.error { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 12px; border-radius: 8px; font-size: 12px; }
.notice { background: var(--console-success-soft); color: var(--console-success); }
.error { background: var(--console-danger-soft); color: var(--console-danger); }
.notice button,.error button { display: grid; place-items: center; margin-left: auto; border: 0; background: transparent; color: currentColor; }
.directory { display: flex; flex-direction: column; gap: 16px; min-width: 0; overflow: hidden; padding: 22px 24px 16px; border: 1px solid var(--console-border); border-radius: 12px; background: var(--console-card-bg); }
.directory-head { display: flex; flex: none; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 16px; min-height: 36px; }
.directory-summary { display: flex; min-width: 0; align-items: center; flex-wrap: wrap; gap: 12px 18px; }
.directory-summary h2 { margin: 0; color: var(--console-text-primary); font-size: var(--text-section); line-height: 1.4; white-space: nowrap; }
.total-count { color: var(--console-text-secondary); font-size: 12px; white-space: nowrap; }
.total-count > span { color: var(--console-text-muted); }
.directory-stats { display: flex; align-items: center; flex-wrap: wrap; gap: 14px 24px; margin: 0; }
.directory-stats > div,.directory-stats dt { display: flex; align-items: center; gap: 8px; }
.directory-stats dt { color: var(--console-text-secondary); font-size: 12px; white-space: nowrap; }
.directory-stats dd { margin: 0; color: var(--console-text-primary); font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; }
.directory-stats .warning dt,.directory-stats .warning dd { color: var(--console-warning); }
.status i { flex: none; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.toolbar { display: flex; flex: none; align-items: center; flex-wrap: wrap; gap: 12px; }
.search { display: flex; align-items: center; gap: 8px; flex: 0 1 480px; min-width: 0; height: 38px; padding: 0 11px; border: 1px solid var(--console-border); border-radius: 8px; color: var(--console-text-muted); }
.search svg { flex: none; }
.search input { flex: 1; width: 100%; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--console-text-primary); font: inherit; font-size: 12px; }
.search input::placeholder { color: var(--console-text-muted); }
.search:focus-within { border-color: var(--console-primary); box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb), .1); }
.filter-result { margin-left: auto; color: var(--console-text-muted); font-size: 12px; }
.status-filters { display: flex; flex-wrap: wrap; gap: 6px; border-bottom: 1px solid var(--console-border); padding-bottom: 12px; }
.status-filters button { display: flex; align-items: center; gap: 8px; min-height: 36px; padding: 0 12px; border: 1px solid transparent; border-radius: 7px; background: transparent; color: var(--console-text-secondary); font: inherit; font-size: 12px; cursor: pointer; }
.status-filters button:hover { background: var(--console-neutral-soft); }
.status-filters button[aria-pressed="true"] { background: var(--console-primary-soft); color: var(--console-primary-ink); font-weight: 700; }
.status-filters button > span { padding: 1px 6px; border-radius: 4px; background: var(--console-neutral-soft); font-size: 11px; font-variant-numeric: tabular-nums; }
.form-grid select { height: 36px; padding: 0 10px; border: 1px solid var(--console-border); border-radius: 8px; background: var(--console-card-bg); color: var(--console-text-secondary); }
.table-wrap { overflow: auto; overscroll-behavior: contain; border: 1px solid var(--console-border); border-radius: 10px; }
.table-hint { display: none; margin: 0; color: var(--console-text-muted); font-size: 11px; }
.table-wrap:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
.directory table { width: 100%; min-width: 1080px; table-layout: fixed; border-collapse: collapse; text-align: left; }
.person-col { width: 16%; }.roles-col { width: 20%; }.department-col { width: 12%; }.email-col { width: 15%; }.status-col { width: 10%; }.actions-col { width: 164px; }
.directory th { padding: 12px; background: var(--console-neutral-soft); color: var(--console-text-primary); font-size: 12px; font-weight: 700; text-align: left; white-space: nowrap; }
.directory td { padding: 14px 12px; border-top: 1px solid var(--console-border); background: var(--console-card-bg); color: var(--console-text-secondary); font-size: 12px; vertical-align: middle; overflow-wrap: anywhere; }
.directory tbody tr:hover td { background: color-mix(in srgb, var(--console-primary) 4%, var(--console-card-bg)); }
.person { display: flex; min-width: 0; align-items: center; gap: 12px; }
.person .avatar { display: grid; flex: none; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--console-primary-soft); color: var(--console-primary-ink); font-size: 16px; font-weight: 700; }
.person > span:last-child,.secondary,.last-login { display: grid; min-width: 0; gap: 5px; }
.person strong { color: var(--console-text-primary); font-size: 13px; }
.person small,.secondary small,.last-login small,.muted { color: var(--console-text-muted); font-size: 12px; }
.role-cell { display: flex; align-items: center; gap: 6px; }
.directory :deep(.role-badges) { min-width: 0; gap: 5px; }
.directory :deep(.role-badge) { max-width: 100%; border-radius: 6px; font-size: 11px; overflow-wrap: anywhere; }
.directory :deep(.role-badge.active) { background: var(--c-surface-2); color: var(--console-text-secondary); }
.role-manage-link { display: grid; place-items: center; flex: none; width: 28px; height: 28px; padding: 0; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--console-primary-ink); cursor: pointer; }
.role-manage-link:hover { border-color: var(--console-border); background: var(--console-primary-soft); }
.status { display: inline-flex; align-items: center; gap: 6px; min-height: 24px; padding: 0 8px; border-radius: 6px; font-size: 11px; white-space: nowrap; }
.status.active { background: var(--console-success-soft); color: var(--console-success); }
.password-flag { display: block; margin-top: 5px; color: var(--console-warning); font-size: 10px; }
.last-login span { white-space: nowrap; }
.directory th.actions,.directory td.actions { text-align: left; }
.action-group { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.actions .text-action { display: inline-flex; flex: none; align-items: center; justify-content: center; gap: 4px; min-height: 34px; padding: 0 6px; border: 1px solid transparent; border-radius: 7px; background: transparent; color: var(--console-text-secondary); font: inherit; font-size: 12px; font-weight: 650; cursor: pointer; }
.actions .text-action:hover:not(:disabled) { border-color: var(--console-border); background: var(--console-card-bg); color: var(--console-primary-ink); }
.actions .text-action:disabled { cursor: not-allowed; opacity: .4; }
.directory td.empty { height: 120px; text-align: center; }
.pagination { display: flex; flex: none; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; min-height: 34px; color: var(--console-text-muted); font-size: 12px; }
.pagination div { display: flex; gap: 6px; }
.pagination button { min-height: 30px; padding: 0 10px; border: 1px solid var(--console-border); border-radius: 7px; background: var(--console-card-bg); color: var(--console-text-secondary); font: inherit; font-size: 12px; cursor: pointer; }
.pagination button:disabled { opacity: .4; cursor: not-allowed; }
.access-hint { display: flex; align-items: flex-start; gap: 8px; margin: 0; padding: 0 4px; color: var(--console-text-secondary); font-size: 12px; line-height: 1.6; }
.access-hint svg { flex: none; margin-top: 2px; }
.modal-backdrop { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; padding: 24px; background: rgba(26,28,25,.36); backdrop-filter: blur(3px); }.modal { display: grid; gap: 18px; width: min(620px,100%); max-height: calc(100vh - 48px); overflow: auto; padding: 25px; border: 1px solid rgba(255,255,255,.8); border-radius: 14px; background: var(--console-card-bg); box-shadow: 0 28px 80px rgba(23,24,22,.24); }.modal.compact { width: min(470px,100%); }.modal header { display: flex; justify-content: space-between; align-items: start; }.modal h2 { margin: 3px 0 0; font-family: var(--font-display); font-size: 22px; }.modal header > button { display: grid; place-items: center; width: 30px; height: 30px; border: 0; border-radius: 7px; background: var(--console-page-bg); color: var(--console-text-secondary); }.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }.form-grid .wide { grid-column: 1 / -1; }.modal label { display: grid; gap: 7px; color: var(--console-text-secondary); font-size: 12px; font-weight: 650; }.modal input { height: 39px; padding: 0 11px; border: 1px solid var(--console-border); border-radius: 8px; outline: 0; }.modal input:focus,.modal select:focus { border-color: var(--console-primary-ink); box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb), .1); }.modal aside { display: flex; gap: 8px; padding: 10px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary-ink); font-size: 11px; line-height: 1.6; }.modal aside svg { flex: none; }.modal footer { display: flex; justify-content: flex-end; gap: 8px; padding-top: 3px; }.modal-copy { margin: 0; color: var(--console-text-secondary); font-size: 12px; line-height: 1.7; }
.department-cell.unassigned > span { color: var(--console-warning); }
.field-help { color: var(--console-text-muted); font-size: 10px; font-weight: 500; line-height: 1.45; }
.department-modal { width: min(920px, 100%); }
.department-workspace { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(320px, .9fr); gap: 18px; height: min(646px, calc(100vh - 190px)); min-height: 430px; }
.department-list { height: 100%; min-height: 0; overflow-x: hidden; overflow-y: auto; border: 1px solid var(--console-border); border-radius: 11px; background: var(--c-surface-2); padding: 9px; }
.department-list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 7px 12px; }
.department-list-head > div { display: grid; gap: 3px; }
.department-list-head strong { color: var(--console-text-primary); font-size: 13px; }
.department-list-head small { color: var(--console-text-muted); font-size: 10px; }
.compact-action { min-height: 30px; padding-inline: 10px; font-size: 11px; }
.department-row { display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 11px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: var(--console-text-secondary); text-align: left; }
.department-row:hover,.department-row.selected { border-color: var(--console-border); background: var(--console-card-bg); }
.department-row.selected { box-shadow: 0 6px 18px rgba(var(--c-brand-rgb), .08); }
.department-mark { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 9px; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.department-row-copy { display: grid; gap: 3px; min-width: 0; }
.department-row-copy strong { overflow: hidden; color: var(--console-text-primary); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.department-row-copy small { color: var(--console-text-muted); font-size: 10px; }
.department-state { min-height: 23px; padding: 4px 8px; border-radius: 999px; font-size: 10px; font-weight: 700; }
.department-state.active { background: var(--console-success-soft); color: var(--console-success); }
.department-state.inactive { background: var(--console-neutral-soft); color: var(--console-text-muted); }
.department-empty { margin: 42px 12px; color: var(--console-text-muted); font-size: 12px; text-align: center; }
.department-editor { display: grid; align-content: start; min-height: 0; overflow-y: auto; gap: 14px; padding: 18px; border: 1px solid var(--console-border); border-radius: 11px; background: var(--console-card-bg); }
.department-editor h3 { margin: 3px 0 0; color: var(--console-text-primary); font-family: var(--font-display); font-size: 20px; }
.department-editor > div > p:last-child { margin: 7px 0 0; color: var(--console-text-muted); font-size: 11px; line-height: 1.6; }
.department-form-error { margin: 0; padding: 9px 10px; border-radius: 8px; background: var(--console-danger-soft); color: var(--console-danger); font-size: 11px; }
.department-editor footer { margin-top: auto; }
.membership-modal { width: min(1040px, 100%); }
.membership-boundary { background: var(--console-info-soft) !important; color: var(--console-info) !important; }
.membership-workspace { display: grid; grid-template-columns: minmax(0, 1.18fr) minmax(340px, .82fr); gap: 18px; min-height: 430px; }
.membership-list { overflow: auto; max-height: 540px; border: 1px solid var(--console-border); border-radius: 11px; background: var(--c-surface-2); padding: 9px; }
.membership-row { display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; margin-top: 7px; padding: 11px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: var(--console-text-secondary); text-align: left; }
.membership-row:hover,.membership-row.selected { border-color: var(--console-border); background: var(--console-card-bg); }
.membership-row.selected { box-shadow: 0 6px 18px rgba(var(--c-brand-rgb), .08); }
.membership-row:disabled { cursor: default; }
.membership-access { min-width: 78px; padding: 4px 7px; border-radius: 999px; background: var(--console-neutral-soft); color: var(--console-text-muted); font-size: 9px; font-weight: 700; text-align: center; }
.membership-editor { grid-template-columns: 1fr 1fr; }
.membership-editor > div,.membership-editor footer,.membership-editor .wide,.membership-editor .wide-help { grid-column: 1 / -1; }
.membership-editor label { min-width: 0; }
.toggle-label { display: flex !important; align-items: center; gap: 8px; min-height: 39px; padding-top: 18px; font-weight: 500 !important; }
.toggle-label input { width: 16px; height: 16px; padding: 0 !important; }
.wide-help { margin-top: -7px; }
.danger-action { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; margin-right: auto; padding: 0 12px; border: 1px solid rgba(183,77,69,.25); border-radius: 8px; background: var(--console-card-bg); color: var(--console-danger); font-size: 11px; font-weight: 700; }
.danger-action:disabled { opacity: .45; }
.status.disabled { color: var(--console-text-muted); }
.status.archived { background: var(--console-neutral-soft); color: var(--console-neutral); }
.status[data-locked="true"] { color: var(--console-warning); }
.danger-copy { color: var(--console-danger) !important; }
.eligibility { display: grid; gap: 8px; margin: 0; padding: 11px 12px; border-radius: 9px; font-size: 11px; line-height: 1.55; }
.eligibility.eligible { background: var(--console-success-soft); color: var(--console-success); }
.eligibility.blocked { border: 1px solid var(--console-border); background: var(--console-neutral-soft); color: var(--console-text-secondary); }
.eligibility.pending { background: var(--console-neutral-soft); color: var(--console-text-secondary); }
.eligibility ul { display: grid; gap: 5px; margin: 0; padding-left: 18px; }
.retention-summary { display: flex; align-items: flex-start; gap: 10px; }
.retention-summary p { margin: 3px 0 0; color: var(--console-text-muted); }
.retention-icon { display: grid; flex: none; place-items: center; width: 30px; height: 30px; border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.retention-footer { align-items: center; justify-content: space-between !important; }
.retention-footer > span { color: var(--console-text-muted); font-size: 11px; }
.purge-modal .danger-action { margin-right: 0; background: var(--console-danger); color: white; }

.form-grid { align-items: start; }
@media (max-width: 1000px) {
  .directory-stats { flex-basis: 100%; }
  .form-grid { grid-template-columns: 1fr; }
  .form-grid .wide { grid-column: auto; }
}
@media (max-width: 1200px) {
  .table-hint { display: block; }
}
@media (max-width: 600px) {
  .directory { padding: 16px 12px 12px; }
  .directory-head { align-items: flex-start; flex-wrap: nowrap; gap: 8px; }
  .directory-summary { gap: 10px; }
  .directory-stats { gap: 8px 12px; }
  .directory-stats dt { font-size: 11px; }
  .search { flex: 1 1 100%; }
  .filter-result { margin-left: 0; }
  .status-filters { gap: 4px; }
  .status-filters button { padding: 0 8px; }
}
</style>
