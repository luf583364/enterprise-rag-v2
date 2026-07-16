<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();
const initials = computed(() => (auth.user?.display_name || auth.user?.username || "A").slice(0, 1).toUpperCase());
async function signOut(): Promise<void> { await auth.logout(); await router.replace("/login"); }
</script>

<template>
  <header class="topbar">
    <div class="context"><span>管理控制台</span><strong>{{ $route.meta.title ?? "系统治理" }}</strong></div>
    <div class="tools">
      <button type="button" class="icon-btn" title="系统设置" @click="router.push('/admin/settings')"><ConsoleIcon name="settings" :size="17" /></button>
      <button type="button" class="user" title="个人中心" @click="router.push('/admin/profile')"><span class="avatar">{{ initials }}</span><span><strong>{{ auth.user?.display_name }}</strong><small>{{ auth.user?.username }}</small></span></button>
      <button type="button" class="logout" @click="signOut">退出</button>
    </div>
  </header>
</template>

<style scoped>
.topbar { display: flex; align-items: center; flex: none; height: var(--console-topbar-height); padding: 0 var(--console-page-padding); border-bottom: 1px solid var(--console-border); background: var(--console-card-bg); }.context { display: grid; gap: 2px; }.context span { color: var(--console-text-muted); font-size: 10px; letter-spacing: .08em; text-transform: uppercase; }.context strong { font-size: 14px; }.tools { display: flex; align-items: center; gap: 8px; margin-left: auto; }.icon-btn { display: grid; place-items: center; width: 34px; height: 34px; border: 0; border-radius: 8px; background: transparent; color: var(--console-text-secondary); }.icon-btn:hover,.user:hover { background: var(--console-page-bg); }.user { display: flex; align-items: center; gap: 8px; min-height: 38px; padding: 3px 8px 3px 4px; border: 0; border-radius: 9px; background: transparent; text-align: left; }.user > span:last-child { display: grid; }.user strong { color: var(--console-text-primary); font-size: 12px; }.user small { color: var(--console-text-muted); font-size: 10px; }.avatar { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--console-primary-soft); color: var(--console-primary); font-size: 12px; font-weight: 750; }.logout { height: 32px; padding: 0 11px; border: 1px solid var(--console-border); border-radius: 8px; background: white; color: var(--console-text-secondary); font-size: 12px; }
</style>
