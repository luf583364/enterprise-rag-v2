<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { X } from "@lucide/vue";
import { authorizationApi, AuthorizationApiError } from "@/api/authorization";
import AppSelect from "@/components/ui/AppSelect.vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import { useAuthStore } from "@/stores/auth";
import type { RoleChangePreview, RoleSummary, UserRoleAssignmentResponse, UserRoleAssignmentSummary } from "@/types/authorization";

const props = defineProps<{ user: { user_id: string; username: string; display_name: string } }>();
const emit = defineEmits<{ close: []; changed: [] }>();
const auth = useAuthStore();
const closeButton = ref<HTMLButtonElement | null>(null);
const loading = ref(true), busy = ref(false), error = ref(""), notice = ref("");
const overview = ref<UserRoleAssignmentResponse | null>(null);
const roles = ref<RoleSummary[]>([]);
const selectedRoleId = ref(""), reason = ref(""), validFrom = ref(""), validUntil = ref("");
const revokeTarget = ref<UserRoleAssignmentSummary | null>(null);
const preview = ref<RoleChangePreview | null>(null);
const canManage = computed(() => auth.hasCapability("identity.role.assign") && auth.hasCapability("system.platform.manage"));
const availableRoles = computed(() => roles.value.filter(role => role.status === "ACTIVE" && !role.archived_at && !overview.value?.assignments.some(item => item.role.id === role.id)));
const roleOptions = computed(() => availableRoles.value.map(role => ({ value: role.id, label: `${role.name} · ${role.key}` })));
const dateWindowValid = computed(() => !validFrom.value || !validUntil.value || Date.parse(validUntil.value) > Date.parse(validFrom.value));
let request = 0;
onMounted(async () => {
  await nextTick(); closeButton.value?.focus();
  await load();
});
onBeforeUnmount(() => { request++; });

async function load(): Promise<void> {
  const current = ++request;
  loading.value = true;
  error.value = "";
  preview.value = null; revokeTarget.value = null;
  overview.value = null;
  if (!canManage.value) { error.value = "当前账号没有人员角色管理权限。"; loading.value = false; return; }
  try {
    const [assigned, catalog] = await Promise.all([authorizationApi.listUserRoles(props.user.user_id), authorizationApi.listRoles()]);
    const missing = assigned.assignments.filter(item => !catalog.items.some(role => role.id === item.role.id));
    const archived = await Promise.all(missing.map(item => authorizationApi.getRole(item.role.id)));
    if (current !== request) return;
    overview.value = assigned;
    roles.value = [...catalog.items, ...archived];
    selectedRoleId.value = "";
  } catch (caught) { if (current === request) error.value = message(caught); }
  finally { if (current === request) loading.value = false; }
}

function message(caught: unknown): string {
  if (caught instanceof AuthorizationApiError) {
    if (caught.code === "ROLE_VERSION_CONFLICT") return "角色已被修改，原确认已取消，请核对最新列表后重新操作。";
    if (caught.code === "BUILTIN_BASE_ROLE_REQUIRED") return "该人员必须保留至少一个长期有效的内置基础角色，不能移除此角色。";
    if (caught.code === "LAST_PLATFORM_MANAGER") return "系统必须保留可用的平台管理员，不能移除此分配。";
  }
  return caught instanceof Error ? caught.message : "角色分配操作失败，请重试。";
}

async function afterWrite(): Promise<void> {
  preview.value = null; revokeTarget.value = null; reason.value = "";
  validFrom.value = ""; validUntil.value = ""; overview.value = null;
  await auth.loadAccessContext();
  emit("changed");
  if (!canManage.value) { emit("close"); return; }
  await load();
}

async function failed(caught: unknown): Promise<void> {
  if (caught instanceof AuthorizationApiError && caught.status === 409) {
    preview.value = null; revokeTarget.value = null;
    await load();
  }
  error.value = message(caught);
}

async function assignRole(): Promise<void> {
  const role = availableRoles.value.find(item => item.id === selectedRoleId.value);
  if (!canManage.value || !role || loading.value || busy.value || reason.value.trim().length < 3 || !dateWindowValid.value) return;
  busy.value = true; error.value = ""; notice.value = "";
  try {
    await authorizationApi.assignUserRole(props.user.user_id, {
      role_id: role.id, expected_role_version: role.version, reason: reason.value.trim(),
      valid_from: validFrom.value ? new Date(validFrom.value).toISOString() : null,
      valid_until: validUntil.value ? new Date(validUntil.value).toISOString() : null,
    });
    notice.value = "角色已添加。";
    await afterWrite();
  } catch (caught) { await failed(caught); }
  finally { busy.value = false; }
}

async function previewRevoke(assignment: UserRoleAssignmentSummary): Promise<void> {
  if (!canManage.value || busy.value || loading.value) return;
  busy.value = true; error.value = ""; notice.value = ""; preview.value = null;
  revokeTarget.value = assignment; reason.value = "";
  try { preview.value = await authorizationApi.previewUserRoleChange(props.user.user_id, assignment.role.id, { action: "REVOKE" }); }
  catch (caught) { revokeTarget.value = null; error.value = message(caught); }
  finally { busy.value = false; }
}

async function confirmRevoke(): Promise<void> {
  const assignment = revokeTarget.value;
  const role = roles.value.find(item => item.id === assignment?.role.id);
  if (!canManage.value || !assignment || !role || !preview.value?.allowed || busy.value || reason.value.trim().length < 3) return;
  busy.value = true; error.value = "";
  try {
    await authorizationApi.revokeUserRole(props.user.user_id, role.id, { expected_role_version: role.version, reason: reason.value.trim() });
    notice.value = "该人员的角色分配已移除。";
    await afterWrite();
  } catch (caught) { await failed(caught); }
  finally { busy.value = false; }
}

function close(): void { if (!busy.value) emit("close"); }
function keepFocus(event: KeyboardEvent): void {
  const controls = (event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), [tabindex="0"]');
  const edge = controls[event.shiftKey ? 0 : controls.length - 1];
  if (document.activeElement === edge) { event.preventDefault(); controls[event.shiftKey ? controls.length - 1 : 0]?.focus(); }
}
</script>

<template>
  <Teleport to="body">
    <div class="ai-console role-assignment-backdrop" @click.self="close">
      <section class="role-assignment-dialog" role="dialog" aria-modal="true" :aria-label="`${user.display_name}的角色分配`" @keydown.tab="keepFocus" @keydown.esc.stop.prevent="close">
        <header><div><h2>管理角色</h2><p>{{ user.display_name }} · @{{ user.username }}</p></div><button ref="closeButton" class="ghost" type="button" aria-label="关闭角色分配" :disabled="busy" @click="close"><X :size="18" /></button></header>
        <div v-if="error" class="error" role="alert">{{ error }} <button v-if="!busy && !loading && canManage" class="ghost" type="button" @click="load">重新读取</button></div>
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <p v-if="loading" role="status">正在读取角色分配…</p>
        <template v-else-if="overview">
          <div class="assignment-table" role="region" aria-label="已分配角色" tabindex="0">
            <table>
              <thead><tr><th>角色</th><th>分配状态</th><th>有效期</th><th>操作</th></tr></thead><tbody>
                <tr v-for="item in overview.assignments" :key="item.assignment_id">
                  <td><strong>{{ item.role.name }}</strong><small>{{ item.role.key }}</small><small v-if="roles.find(role => role.id === item.role.id)?.archived_at">已归档</small><small v-else-if="item.role.status !== 'ACTIVE'">角色已停用</small></td>
                  <td>{{ item.effective ? '生效中' : '未生效' }}</td>
                  <td>{{ item.valid_from || '立即生效' }}<small>{{ item.valid_until ? `至 ${item.valid_until}` : '长期有效' }}</small></td>
                  <td><button class="remove" type="button" :disabled="busy || !canManage" :aria-label="`移除角色 ${item.role.key}`" @click="previewRevoke(item)">移除</button></td>
                </tr>
                <tr v-if="!overview.assignments.length"><td colspan="4">暂无角色分配。</td></tr>
              </tbody>
            </table>
          </div>
          <section v-if="revokeTarget" class="revoke-preview" aria-label="移除角色确认">
            <h3>移除 {{ revokeTarget.role.name }}</h3><p>{{ revokeTarget.role.key }} · 仅移除此人的分配，角色定义保留。</p>
            <template v-if="preview">
              <p v-if="!preview.allowed" class="error" role="alert">当前分配不能移除。</p>
              <ul v-if="preview.blockers.length"><li v-for="blocker in preview.blockers" :key="blocker.code">{{ blocker.code === 'BUILTIN_BASE_ROLE_REQUIRED' ? '必须保留至少一个长期有效的内置基础角色。' : blocker.code === 'LAST_PLATFORM_MANAGER' ? '系统必须保留可用的平台管理员。' : blocker.message }}</li></ul>
              <p v-if="preview.affects_platform_manager">此操作影响平台管理能力，请确认其他管理员仍可使用。</p>
              <label>操作原因<input v-model="reason" maxlength="256" :disabled="busy" placeholder="至少 3 个字符"></label>
              <footer><button class="ghost" type="button" :disabled="busy" @click="revokeTarget = null; preview = null">取消移除</button><button class="primary" type="button" :disabled="busy || !preview.allowed || reason.trim().length < 3 || !canManage" @click="confirmRevoke">确认移除</button></footer>
            </template>
          </section>
          <form v-else-if="canManage" class="assign-form" @submit.prevent="assignRole">
            <h3>添加角色</h3>
            <label>选择角色<AppSelect v-model="selectedRoleId" :options="roleOptions" aria-label="选择待添加角色" placeholder="选择尚未分配的已启用角色" :disabled="busy" /></label>
            <div class="dates"><label>生效时间<AppDatePicker v-model="validFrom" with-time aria-label="角色生效时间" :disabled="busy" /></label><label>失效时间<AppDatePicker v-model="validUntil" with-time aria-label="角色失效时间" :disabled="busy" /></label></div>
            <p v-if="!dateWindowValid" class="error">失效时间须晚于生效时间。</p>
            <label>操作原因<input v-model="reason" maxlength="256" :disabled="busy" placeholder="至少 3 个字符"></label>
            <footer><button class="primary" type="submit" :disabled="busy || !selectedRoleId || reason.trim().length < 3 || !dateWindowValid">添加角色</button></footer>
          </form>
        </template>
        <footer><button class="ghost" type="button" :disabled="busy" @click="close">完成</button></footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.role-assignment-backdrop { position: fixed; inset: 0; z-index: 70; display: grid; place-items: center; padding: var(--sp-5); background: rgb(25 27 24 / 40%); }
.role-assignment-dialog { width: min(860px, 100%); min-width: 0; max-height: calc(100dvh - 40px); overflow: auto; display: grid; gap: var(--sp-4); padding: var(--sp-5); border-radius: var(--r-lg); background: var(--c-surface); box-shadow: var(--panel-shadow); }
header, footer { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); } footer { justify-content: flex-end; } h2, h3, p { margin: 0; } h2 { font-size: var(--text-section); } h3 { font-size: var(--text-body); } header p, small { color: var(--c-text-sub); font-size: var(--text-caption); }
small { display: block; overflow-wrap: anywhere; } label, .assign-form, .revoke-preview { display: grid; gap: var(--sp-2); } .assign-form, .revoke-preview { padding-top: var(--sp-4); border-top: 1px solid var(--c-border); }
.dates { display: grid; grid-template-columns: 1fr 1fr; gap: var(--sp-3); } .assignment-table { max-height: 280px; overflow: auto; } table { width: 100%; border-collapse: collapse; text-align: left; } th, td { padding: var(--sp-3); border-bottom: 1px solid var(--c-border); vertical-align: top; } th { color: var(--c-text-sub); font-size: var(--text-caption); }
button, input { min-height: 36px; border-radius: var(--r-md); padding: var(--sp-2) var(--sp-3); font: inherit; } input { width: 100%; border: 1px solid var(--c-border-strong); background: var(--c-surface); color: var(--c-text); } button:disabled { opacity: .5; cursor: default; } .primary { border: 0; background: var(--c-brand); color: var(--c-on-brand); } .ghost { border: 1px solid var(--c-border); background: var(--c-surface); color: var(--c-text-sub); } .remove { border: 0; background: transparent; color: var(--c-danger); white-space: nowrap; }
button:not(:disabled) { cursor: pointer; } button:focus-visible, input:focus-visible, [tabindex]:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
.error, .notice { padding: var(--sp-3); border-radius: var(--r-md); } .error { color: var(--c-danger); background: var(--c-danger-soft); } .notice { color: var(--c-success); background: var(--c-success-soft); }
@media (max-width: 620px) { .dates { grid-template-columns: 1fr; } .role-assignment-dialog { padding: var(--sp-4); } th, td { padding: var(--sp-2); } }
</style>
