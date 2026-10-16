<script setup lang="ts">
import { computed } from "vue";
import { LogOut, Settings } from "@lucide/vue";
import { useRouter } from "vue-router";

import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();

const displayName = computed(() => auth.user?.display_name || auth.user?.username || "用户");
const accountName = computed(() => auth.user?.username || "");
const initials = computed(() => displayName.value.slice(0, 1).toUpperCase());

function openGovernance(): void {
  void router.push("/admin/datasources");
}

function openProfile(): void {
  void router.push("/admin/profile");
}

async function signOut(): Promise<void> {
  await auth.logout();
  await router.replace("/login");
}
</script>

<template>
  <nav class="identity-actions" aria-label="账户操作">
    <button
      v-if="auth.hasCapability('system.runtime.read')"
      class="icon-button"
      type="button"
      title="系统治理"
      aria-label="系统治理"
      @click="openGovernance"
    >
      <Settings :size="18" />
    </button>

    <button class="account-button" type="button" title="个人中心" @click="openProfile">
      <span class="avatar" aria-hidden="true">{{ initials }}</span>
      <span class="account-copy">
        <strong>{{ displayName }}</strong>
        <small v-if="accountName">{{ accountName }}</small>
      </span>
    </button>

    <button class="logout-button" type="button" @click="signOut">
      <LogOut class="logout-icon" :size="15" aria-hidden="true" />
      <span>退出</span>
    </button>
  </nav>
</template>

<style scoped>
.identity-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-left: 16px;
  border-left: 1px solid var(--dashboard-border, var(--c-border));
}

button {
  font: inherit;
}

.icon-button,
.account-button,
.logout-button {
  border-radius: 9px;
  color: var(--dashboard-text-secondary, var(--c-text-sub));
  transition:
    background-color 150ms ease,
    border-color 150ms ease,
    color 150ms ease;
}

.icon-button {
  display: grid;
  width: 36px;
  height: 36px;
  padding: 0;
  place-items: center;
  border: 0;
  background: transparent;
}

.account-button {
  display: flex;
  min-height: 40px;
  padding: 3px 9px 3px 4px;
  align-items: center;
  gap: 9px;
  border: 0;
  background: transparent;
  text-align: left;
}

.avatar {
  display: grid;
  width: 32px;
  height: 32px;
  flex: none;
  place-items: center;
  border-radius: 50%;
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.account-copy {
  display: grid;
  gap: 1px;
  min-width: 72px;
}

.account-copy strong {
  overflow: hidden;
  max-width: 132px;
  color: var(--dashboard-text-primary, var(--c-text));
  font-size: var(--text-caption);
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-copy small {
  overflow: hidden;
  max-width: 132px;
  color: var(--dashboard-text-muted, var(--c-text-muted));
  font-size: var(--text-caption);
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.logout-button {
  display: inline-flex;
  height: 34px;
  padding: 0 11px;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--dashboard-border-strong, var(--c-border-strong));
  background: var(--dashboard-surface, var(--c-surface-soft));
  font-size: var(--text-caption);
}

.icon-button:hover,
.account-button:hover {
  background: rgba(var(--c-brand-rgb), 0.07);
  color: var(--c-brand-link);
}

.logout-button:hover {
  border-color: rgba(var(--c-brand-rgb), 0.35);
  color: var(--c-brand-link);
}

.icon-button:focus-visible,
.account-button:focus-visible,
.logout-button:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 2px;
}

@media (max-width: 760px) {
  .identity-actions {
    padding-left: 10px;
  }

  .account-copy,
  .logout-icon {
    display: none;
  }

  .account-button {
    min-height: 36px;
    padding-right: 4px;
  }
}
</style>
