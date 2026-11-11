import { computed, ref, watch } from "vue";
import { defineStore } from "pinia";
import { notificationApi, type NotificationItem } from "@/api/notifications";
import { useAuthStore } from "@/stores/auth";

export const useNotificationsStore = defineStore("notifications", () => {
  const auth = useAuthStore();
  const enabled = ref<boolean | null>(null);
  const items = ref<NotificationItem[]>([]);
  const loading = ref(false);
  const writing = ref(false);
  const error = ref("");
  const truncated = ref(false);
  const unavailableSources = ref<string[]>([]);
  const unread = computed(() => items.value.filter(n => !n.read).length);
  let generation = 0;
  let requestVersion = 0;
  watch([() => auth.identityRevision, () => auth.capabilities.join(",")], () => {
    generation++; requestVersion++;
    items.value = []; enabled.value = null; loading.value = writing.value = false;
    error.value = ""; truncated.value = false; unavailableSources.value = [];
  }, { flush: "sync" });

  async function refresh(): Promise<void> {
    if (!auth.isAuthenticated || loading.value || writing.value) return;
    const version = ++requestVersion, lifetime = generation;
    const current = () => version === requestVersion && lifetime === generation;
    loading.value = true;
    try {
      if (enabled.value === null) {
        const capability = await notificationApi.capability();
        if (!current()) return;
        enabled.value = capability.enabled;
      }
      if (!enabled.value) return;
      const result = await notificationApi.list();
      if (!current()) return;
      items.value = result.items; truncated.value = result.truncated;
      unavailableSources.value = result.unavailable_sources; error.value = "";
    } catch (caught) {
      if (current()) { items.value = []; error.value = caught instanceof Error ? caught.message : "通知加载失败。"; }
    } finally { if (current()) loading.value = false; }
  }

  async function markRead(ids: string[]): Promise<boolean> {
    if (!ids.length) return true;
    if (writing.value) return false;
    const lifetime = generation;
    requestVersion++; loading.value = false; writing.value = true;
    try {
      await notificationApi.read(ids);
      if (lifetime !== generation) return false;
      const selected = new Set(ids);
      items.value = items.value.map(n => selected.has(n.id) ? { ...n, read: true } : n);
      error.value = "";
      return true;
    } catch (caught) {
      if (lifetime === generation) error.value = caught instanceof Error ? caught.message : "未能保存已读状态。";
      return false;
    } finally { if (lifetime === generation) writing.value = false; }
  }
  return { enabled, items, loading, writing, error, truncated, unavailableSources, unread, refresh, markRead };
});
