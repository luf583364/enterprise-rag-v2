<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Check, Megaphone, X } from "@lucide/vue";
import NotificationList from "@/components/notifications/NotificationList.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { useNotificationsStore } from "@/stores/notifications";
import { useAuthStore } from "@/stores/auth";
import { notificationApi, type AnnouncementWrite } from "@/api/notifications";

const store = useNotificationsStore(), auth = useAuthStore();
const dialog = ref<HTMLDialogElement | null>(null);
const error = ref(""), publishing = ref(false), acknowledged = ref(false);
const form = reactive<AnnouncementWrite>({ publication_key: "", kind: "update", title: "", body: "" });
const options = [{ value: "update", label: "系统更新" }, { value: "maintenance", label: "维护通知" }, { value: "incident", label: "服务异常" }, { value: "recovery", label: "服务恢复" }];
let active = true;
let returnFocus: HTMLElement | null = null;
function close(): void { dialog.value?.close(); returnFocus?.focus(); }
function compose(): void {
  returnFocus = document.activeElement as HTMLElement;
  Object.assign(form, { publication_key: crypto.randomUUID(), kind: "update", title: "", body: "" });
  error.value = ""; acknowledged.value = false; dialog.value?.showModal();
}
async function publish(): Promise<void> {
  if (!acknowledged.value || publishing.value) return;
  const identity = auth.identityRevision;
  publishing.value = true; error.value = "";
  try {
    await notificationApi.publish({ ...form });
    if (!active || identity !== auth.identityRevision) return;
    close(); await store.refresh();
  } catch (caught) {
    if (active && identity === auth.identityRevision) error.value = caught instanceof Error ? caught.message : "公告发布失败。";
  } finally { if (active && identity === auth.identityRevision) publishing.value = false; }
}
watch(() => auth.identityRevision, () => { close(); error.value = ""; publishing.value = false; }, { flush: "sync" });
onMounted(() => store.refresh());
onBeforeUnmount(() => { active = false; dialog.value?.close(); });
</script>
<template>
  <section class="notifications-page">
    <ConsolePageHeader crumb="消息 / 通知中心" title="通知中心" :subtitle="`${store.unread} 条未读 · 最近 30 天的任务结果与系统公告`">
      <template #actions>
        <ConsoleRefreshButton :loading="store.loading" @refresh="store.refresh()" />
        <button class="notice-action" type="button" :disabled="!store.unread || store.writing" @click="store.markRead(store.items.filter(n => !n.read).map(n => n.id))"><Check :size="16" />全部标为已读</button>
        <button v-if="store.enabled && auth.hasCapability('system.platform.manage')" class="notice-action" type="button" @click="compose"><Megaphone :size="16" />发布公告</button>
      </template>
    </ConsolePageHeader>
    <div class="notifications-sheet"><NotificationList /></div>
    <dialog ref="dialog" class="publish-dialog" aria-labelledby="publish-title" @cancel.prevent="!publishing && close()">
      <form @submit.prevent="publish"><header><h2 id="publish-title">发布系统公告</h2><button type="button" :disabled="publishing" aria-label="关闭" @click="close"><X :size="18" /></button></header>
        <p class="publish-hint">发布后，当前系统所有登录用户都能看到这条公告。</p>
        <label>公告类型<AppSelect v-model="form.kind" :options="options" :disabled="publishing" /></label>
        <label>标题<input v-model="form.title" required maxlength="100" :disabled="publishing" placeholder="例如：本周系统更新说明"></label>
        <label>正文<textarea v-model="form.body" required maxlength="4000" rows="7" :disabled="publishing" placeholder="说明实际变化、受影响功能；维护公告请写明时间和注意事项。" /></label>
        <label class="confirm"><input v-model="acknowledged" type="checkbox" :disabled="publishing">{{ form.kind === 'update' ? '我已核实更新已实际上线，确认向所有登录用户发布。' : '我已核实公告内容，确认向所有登录用户发布。' }}</label>
        <p v-if="error" role="alert" class="publish-error">{{ error }}</p>
        <footer><button type="button" class="notice-action" :disabled="publishing" @click="close">取消</button><button type="submit" class="notice-action primary" :disabled="!acknowledged || !form.title.trim() || !form.body.trim() || publishing">{{ publishing ? '正在发布…' : '确认发布' }}</button></footer>
      </form>
    </dialog>
  </section>
</template>
<style scoped>
.notifications-page{padding:36px 44px;display:grid;gap:26px}.notifications-sheet{background:var(--c-surface);border:var(--border-width) solid var(--c-border);border-radius:12px;padding:6px 26px}.notice-action{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:36px;padding:7px 13px;border:var(--border-width) solid var(--c-border);border-radius:7px;background:var(--c-surface);color:var(--c-text);font:inherit;cursor:pointer}.notice-action:disabled{opacity:.5;cursor:default}.publish-dialog{width:570px;max-height:85vh;overflow:auto;border:var(--border-width) solid var(--c-border);border-radius:12px;background:var(--c-surface);color:var(--c-text);padding:26px}.publish-dialog::backdrop{background:#232b333d}.publish-dialog header{display:flex;align-items:center;justify-content:space-between}.publish-dialog h2{font-size:20px;margin:0}.publish-dialog header button{border:0;background:transparent;color:var(--c-text);cursor:pointer}.publish-hint{font-size:13px;color:var(--c-text-muted);margin:14px 0 22px}.publish-dialog label{display:grid;gap:8px;font-size:13px;margin:16px 0}.publish-dialog input:not([type=checkbox]),.publish-dialog textarea{width:100%}.publish-dialog textarea{resize:vertical}.publish-dialog .confirm{display:flex;align-items:flex-start;color:var(--c-text-muted);font-size:12px}.publish-dialog footer{display:flex;justify-content:flex-end;gap:10px;margin-top:24px}.primary{background:var(--c-brand-soft)}.publish-error{color:var(--c-text);padding:10px;background:var(--c-surface-2)}.notifications-page button:focus-visible{outline:var(--focus-outline,2px solid var(--c-brand-link));outline-offset:2px}
</style>
