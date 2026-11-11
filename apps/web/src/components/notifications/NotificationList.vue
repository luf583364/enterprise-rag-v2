<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { Bell, Check, ChevronRight, CircleAlert, FileText, MessageCircle, Megaphone, X } from "@lucide/vue";
import { notificationApi, type AnnouncementDetail, type NotificationItem } from "@/api/notifications";
import { openReportNotification } from "@/api/reportNotifications";
import { useNotificationsStore } from "@/stores/notifications";
import { useAuthStore } from "@/stores/auth";

defineProps<{ compact?: boolean }>();
const emit = defineEmits<{ navigate: [] }>();
const store = useNotificationsStore();
const auth = useAuthStore();
const router = useRouter();
const dialog = ref<HTMLDialogElement | null>(null);
const detail = ref<AnnouncementDetail | null>(null);
const actionError = ref("");
const busy = ref(false);
const confirmWithdraw = ref(false);
let active = true;
let returnFocus: HTMLElement | null = null;
let reportWindow: Window | null = null;
const kindLabels = { update: "系统更新", maintenance: "维护通知", incident: "服务异常", recovery: "服务恢复" };
function source(n: NotificationItem): string {
  return n.announcement_kind ? kindLabels[n.announcement_kind] :
    { conversation: "智能对话", report: "报告通知", attachment: "附件处理", system: "系统公告" }[n.kind];
}
function date(value: string): string {
  return new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}
function close(): void { dialog.value?.close(); detail.value = null; confirmWithdraw.value = false; returnFocus?.focus(); }
watch(() => auth.identityRevision, () => { close(); reportWindow?.close(); busy.value = false; actionError.value = ""; }, { flush: "sync" });
onBeforeUnmount(() => { active = false; dialog.value?.close(); reportWindow?.close(); });

async function open(n: NotificationItem): Promise<void> {
  if (busy.value) return;
  const identity = auth.identityRevision;
  const current = () => active && identity === auth.identityRevision;
  returnFocus = document.activeElement as HTMLElement;
  busy.value = true; actionError.value = "";
  if (n.kind === "report") {
    reportWindow = window.open("about:blank", "_blank");
    if (reportWindow) reportWindow.opener = null;
  }
  try {
    if (n.kind === "system") {
      const result = await notificationApi.announcement(n.target_id);
      if (!current()) return;
      detail.value = result; dialog.value?.showModal();
    } else if (n.kind === "report") {
      if (!reportWindow) throw new Error("浏览器阻止了新窗口，请允许后重试。");
      const result = await openReportNotification(n.target_id);
      if (!current()) return;
      if (result.secure_report_path !== `/api/report-notifications/${encodeURIComponent(n.target_id)}/content`) {
        throw new Error("报告地址无效，请从报告通知页重新打开。");
      }
      reportWindow.location.href = result.secure_report_path;
      reportWindow = null;
    } else {
      if (!n.session_id) throw new Error("原会话不可定位，请刷新通知。");
      if (!n.read && !await store.markRead([n.id])) return;
      if (!current()) return;
      await router.push({ path: "/dialogue", query: {
        notification_session: n.session_id,
        ...(n.kind === "conversation" ? { notification_message: n.target_id } : { notification_attachment: n.target_id }),
      } });
      if (!current()) return;
      emit("navigate");
    }
    // Navigation success and reading a notice never mark a business problem resolved.
    if (current() && !n.read && (n.kind === "system" || n.kind === "report")) await store.markRead([n.id]);
  } catch (error) {
    reportWindow?.close(); reportWindow = null;
    if (current()) actionError.value = error instanceof Error ? error.message : "无法打开通知。";
  } finally { if (current()) busy.value = false; }
}

async function withdraw(): Promise<void> {
  if (!detail.value || busy.value) return;
  const identity = auth.identityRevision;
  busy.value = true; actionError.value = "";
  try {
    await notificationApi.withdraw(detail.value.id);
    if (!active || identity !== auth.identityRevision) return;
    close(); await store.refresh();
  } catch (error) {
    if (active && identity === auth.identityRevision) actionError.value = error instanceof Error ? error.message : "撤回失败。";
  } finally { if (active && identity === auth.identityRevision) busy.value = false; }
}
</script>

<template>
  <div class="notification-list" :class="{ compact }" :aria-busy="store.loading || busy">
    <p v-if="store.error || actionError" role="alert" class="notice-error">{{ actionError || store.error }}
      <button type="button" :disabled="store.loading" @click="actionError = ''; store.refresh()">重试加载</button>
    </p>
    <p v-if="store.unavailableSources.length" class="notice-warning">报告通知暂不可用，其他通知正常显示。</p>
    <div v-if="store.enabled === false" class="notice-empty"><Bell :size="24" /><strong>通知中心尚未启用</strong><span>报告通知仍可从左侧入口查看。</span></div>
    <div v-else-if="store.loading && !store.items.length" class="notice-empty" role="status">正在加载通知…</div>
    <div v-else-if="!store.items.length && !store.error" class="notice-empty"><Bell :size="24" /><strong>暂无新通知</strong><span>任务结果和已发布的系统公告会显示在这里。</span></div>
    <button v-for="n in store.items" :key="n.id" class="notice-row" :class="{ unread: !n.read, failed: n.status === 'failed', partial: n.status === 'partial' }"
      type="button" :disabled="busy || store.writing" :aria-label="`${n.read ? '' : '未读，'}${n.title}`" @click="open(n)">
      <span class="notice-icon"><component :is="n.kind === 'system' ? Megaphone : n.status === 'failed' ? CircleAlert : n.kind === 'report' ? FileText : MessageCircle" :size="18" aria-hidden="true" /></span>
      <span class="notice-copy"><span class="notice-title">{{ n.title }}<i v-if="!n.read" aria-hidden="true" /></span>
        <span class="notice-description">{{ n.description }}</span><span class="notice-meta">{{ source(n) }}<span v-if="compact"> · {{ date(n.occurred_at) }}</span></span>
      </span>
      <time v-if="!compact" :datetime="n.occurred_at">{{ date(n.occurred_at) }}</time><ChevronRight v-if="!compact" :size="15" aria-hidden="true" />
    </button>
    <p v-if="store.items.length" class="notice-end">{{ store.truncated ? '当前展示最近 200 条通知' : '已显示最近 30 天的全部可用通知' }}</p>
    <dialog ref="dialog" aria-labelledby="announcement-title" class="announcement-dialog" @cancel.prevent="close()">
      <template v-if="detail"><header><span>{{ kindLabels[detail.kind] }}</span><button type="button" aria-label="关闭公告" @click="close()"><X :size="18" /></button></header>
        <h2 id="announcement-title">{{ detail.title }}</h2><time :datetime="detail.published_at">{{ date(detail.published_at) }}</time><p class="announcement-body">{{ detail.body }}</p>
        <p v-if="actionError" role="alert" class="notice-error">{{ actionError }}</p>
        <footer><template v-if="auth.hasCapability('system.platform.manage')"><button v-if="!confirmWithdraw" type="button" @click="confirmWithdraw = true">撤回公告</button><button v-else type="button" :disabled="busy" @click="withdraw">确认撤回，对所有用户隐藏</button></template><button type="button" @click="close()"><Check :size="15" />知道了</button></footer>
      </template>
    </dialog>
  </div>
</template>

<style scoped>
.notice-row{display:flex;align-items:flex-start;gap:16px;width:100%;text-align:left;border:0;border-bottom:var(--border-width) solid var(--c-border);background:transparent;padding:23px 4px;color:var(--c-text);cursor:pointer}.notice-row:hover{background:var(--c-surface-2)}.notice-row:disabled{cursor:wait}.notice-icon{display:grid;place-items:center;flex-shrink:0;width:35px;height:35px;border:var(--border-width) solid var(--c-border);border-radius:9px;background:var(--c-surface-2);color:var(--c-brand-link)}.failed .notice-icon{color:#9b4833;background:#faf0e9}.partial .notice-icon{color:#806023;background:#fbf4e3}.notice-copy{flex:1;min-width:0}.notice-title{display:flex;align-items:center;gap:8px;font-size:14px;font-weight:500}.unread .notice-title{font-weight:650}.notice-title i{width:6px;height:6px;border-radius:50%;background:var(--c-brand-link);flex-shrink:0}.notice-description{display:block;font-size:13px;color:var(--c-text-muted);margin-top:5px;overflow-wrap:anywhere}.notice-meta{display:block;font-size:12px;color:var(--c-text-muted);margin-top:7px}.notice-row time{font-size:12px;white-space:nowrap;color:var(--c-text-muted);margin-left:12px}.notice-row>svg{margin-top:4px;color:var(--c-text-muted)}.notice-end{text-align:center;font-size:12px;color:var(--c-text-muted);padding:17px}.notice-empty{display:flex;align-items:center;flex-direction:column;gap:12px;padding:48px 20px;color:var(--c-text-muted);text-align:center}.notice-empty strong{color:var(--c-text);font-weight:550}.notice-empty span{font-size:12px}.notice-error,.notice-warning{padding:12px;font-size:13px;background:var(--c-surface-2);color:var(--c-text)}.notice-error button{margin-left:8px;text-decoration:underline}.compact .notice-row{padding:14px 12px;gap:12px;border-bottom:0;border-radius:8px;line-height:1.5}.compact .notice-row + .notice-row{margin-top:3px}.compact .notice-icon{width:30px;height:30px;border:0}.compact .notice-title{font-size:13px}.compact .notice-meta{margin-top:6px;font-size:11px}.compact .notice-end{margin:0;padding:16px 8px;font-size:11px}.compact .notice-description{font-size:12px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.notification-list button:focus-visible{outline:var(--focus-outline,2px solid var(--c-brand-link));outline-offset:2px}.announcement-dialog{width:560px;max-height:80vh;overflow:auto;padding:26px;border:var(--border-width) solid var(--c-border);border-radius:12px;background:var(--c-surface);color:var(--c-text);box-shadow:var(--elevation-panel)}.announcement-dialog::backdrop{background:#232b333d}.announcement-dialog header,.announcement-dialog footer{display:flex;justify-content:space-between;align-items:center;gap:12px}.announcement-dialog header,.announcement-dialog time{color:var(--c-text-muted);font-size:12px}.announcement-dialog h2{font-size:21px;margin:18px 0 8px;overflow-wrap:anywhere}.announcement-dialog button,.notice-error button{border:0;background:transparent;color:var(--c-brand-link);cursor:pointer}.announcement-dialog footer{border-top:var(--border-width) solid var(--c-border);padding-top:18px;justify-content:flex-end}.announcement-dialog footer button{display:flex;align-items:center;gap:6px;padding:8px}.announcement-body{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px;line-height:1.9;margin:24px 0}
</style>
