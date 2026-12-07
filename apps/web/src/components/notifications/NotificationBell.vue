<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Bell } from "@lucide/vue";
import NotificationList from "./NotificationList.vue";
import { useNotificationsStore } from "@/stores/notifications";
import { useAuthStore } from "@/stores/auth";
import { useDialogueStore } from "@/stores/dialogue";

const store = useNotificationsStore(), auth = useAuthStore(), dialogue = useDialogueStore();
defineProps<{ fallbackUnread?: number }>();
const route = useRoute(), router = useRouter();
const open = ref(false), root = ref<HTMLElement | null>(null), trigger = ref<HTMLButtonElement | null>(null);
function close(restore = false): void { open.value = false; if (restore) trigger.value?.focus(); }
function outside(event: PointerEvent): void { if (!root.value?.contains(event.target as Node)) close(); }
async function refresh(): Promise<void> {
  if (document.visibilityState !== "visible") return;
  await store.refresh();
  // Only acknowledge results that really are rendered in the current visible chat.
  if (route.name !== "dialogue" || !document.hasFocus() || document.visibilityState !== "visible") return;
  const visible = new Set(dialogue.messages.map(m => m.persistedMessageId || m.id));
  const ids = store.items.filter(n => !n.read && n.kind === "conversation" &&
    n.session_id === dialogue.sessionId && visible.has(n.target_id)).map(n => n.id);
  if (ids.length) await store.markRead(ids);
}
async function toggle(): Promise<void> {
  if (store.enabled === false) { await router.push("/admin/report-notifications"); return; }
  open.value = !open.value;
  if (open.value) await refresh();
}
watch([() => auth.identityRevision, () => auth.capabilities.join(",")], () => { close(); void refresh(); }, { flush: "post" });
watch(() => route.fullPath, () => close());
watch(() => dialogue.runningSessionIds.join(","), () => { void refresh(); });
let timer: ReturnType<typeof setInterval>;
onMounted(() => { void refresh(); timer = setInterval(() => void refresh(), 30000); document.addEventListener("pointerdown", outside); document.addEventListener("visibilitychange", refresh); });
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener("pointerdown", outside); document.removeEventListener("visibilitychange", refresh); });
</script>
<template>
  <div v-if="store.enabled !== false || auth.hasCapability('report.read')" ref="root" class="notification-bell" @keydown.esc.stop="close(true)">
    <button ref="trigger" type="button" class="bell-trigger" :aria-label="store.enabled === false ? '报告通知' : `通知中心，${store.unread} 条未读`" :aria-expanded="open" aria-controls="global-notifications" @click="toggle">
      <Bell :size="18" /><span v-if="store.enabled === false ? fallbackUnread : store.unread" class="bell-count">{{ Math.min(99, store.enabled === false ? fallbackUnread || 0 : store.unread) }}</span><span v-else-if="store.error" class="bell-error" aria-label="通知加载失败">!</span>
    </button>
    <section v-if="open" id="global-notifications" aria-label="最近通知" class="notification-popover">
      <header><div><strong>通知</strong><span>{{ store.unread }} 条未读</span></div><button type="button" :disabled="!store.unread || store.writing" @click="store.markRead(store.items.filter(n => !n.read).map(n => n.id))">全部已读</button></header>
      <div class="popover-body" tabindex="0" role="region" aria-label="通知列表，可滚动查看"><NotificationList compact @navigate="close()" /></div>
      <button class="all-notifications" type="button" @click="router.push('/notifications'); close()">查看全部通知 →</button>
    </section>
  </div>
</template>
<style scoped>
.notification-bell { position: relative; }
.bell-trigger { position: relative; display: grid; place-items: center; width: 38px; height: 38px; border: 0; border-radius: 8px; background: transparent; color: var(--c-brand-link); cursor: pointer; }
.bell-trigger:hover, .bell-trigger[aria-expanded=true] { background: var(--c-surface-2); }
.bell-count, .bell-error { position: absolute; top: 0; right: -3px; min-width: 16px; padding: 0 3px; border-radius: 10px; font-size: 10px; line-height: 16px; background: var(--c-brand-deep); color: var(--c-surface); border: 2px solid var(--c-surface); }
.notification-popover { position: absolute; right: 0; top: 48px; width: 414px; height: min(620px, calc(100dvh - 88px)); display: flex; flex-direction: column; background: var(--c-surface); border: var(--border-width) solid var(--c-border); border-radius: 12px; box-shadow: var(--elevation-panel); z-index: 100; overflow: hidden; }
.notification-popover > header { flex: none; display: flex; align-items: center; justify-content: space-between; padding: 18px 20px 14px; }
.notification-popover strong { font-size: 17px; }
.notification-popover header span { margin-left: 9px; font-size: 12px; color: var(--c-text-muted); }
.notification-popover > header button, .all-notifications { border: 0; background: transparent; color: var(--c-brand-link); cursor: pointer; font: inherit; font-size: 12px; }
.notification-popover > header button:disabled { opacity: .5; cursor: default; }
.popover-body { flex: 1; min-height: 0; padding: 0 8px 4px; overflow-y: auto; overscroll-behavior-y: contain; scrollbar-gutter: stable; scrollbar-width: thin; scrollbar-color: var(--c-border-strong) transparent; }
.popover-body::-webkit-scrollbar { width: 6px; }
.popover-body::-webkit-scrollbar-thumb { background: var(--c-border-strong); border-radius: 6px; }
.notification-popover .all-notifications { flex: none; width: 100%; border-top: var(--border-width) solid var(--c-border); padding: 14px; font-size: 13px; }
.all-notifications:hover { background: var(--c-surface-2); }
.notification-bell button:focus-visible, .popover-body:focus-visible { outline: var(--focus-outline, 2px solid var(--c-brand-link)); outline-offset: -2px; }
</style>
