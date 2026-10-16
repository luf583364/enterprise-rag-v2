<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { KeyRound, LogOut, ShieldCheck } from "@lucide/vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import { useAuthStore } from "@/stores/auth";
import ThemePicker from "@/components/ui/ThemePicker.vue";

const auth = useAuthStore();
const router = useRouter();
const currentPassword = ref("");
const newPassword = ref("");
const confirmation = ref("");
const busy = ref(false);
const error = ref("");
const canSubmit = computed(() => currentPassword.value.length > 0 && newPassword.value.length >= 10 && newPassword.value === confirmation.value && !busy.value);

async function submit(): Promise<void> {
  if (!canSubmit.value) return;
  busy.value = true;
  error.value = "";
  try {
    await identityApi.changePassword(currentPassword.value, newPassword.value);
    auth.clearSession();
    await router.replace({ path: "/login", query: { passwordChanged: "1" } });
  } catch (caught) {
    error.value = caught instanceof IdentityApiError ? caught.message : "密码修改失败，请稍后再试。";
  } finally { busy.value = false; }
}

async function signOut(): Promise<void> { await auth.logout(); await router.replace("/login"); }
</script>

<template>
  <section class="password-page">
    <div class="password-theme"><ThemePicker /></div>
    <form class="password-card" @submit.prevent="submit">
      <span class="symbol"><ShieldCheck :size="22" /></span>
      <div><p class="eyebrow">ACCOUNT SECURITY</p><h1>首次登录，请修改密码</h1></div>
      <p class="intro">当前密码由管理员临时设置。新密码至少 10 位，修改成功后需重新登录。</p>
      <label><span>当前密码</span><div><KeyRound :size="16" /><input v-model="currentPassword" type="password" autocomplete="current-password"></div></label>
      <label><span>新密码</span><div><KeyRound :size="16" /><input v-model="newPassword" type="password" autocomplete="new-password"></div></label>
      <label><span>确认新密码</span><div><KeyRound :size="16" /><input v-model="confirmation" type="password" autocomplete="new-password"></div></label>
      <p v-if="newPassword && confirmation && newPassword !== confirmation" class="error">两次输入的新密码不一致。</p>
      <p v-if="error" class="error">{{ error }}</p>
      <button class="primary" type="submit" :disabled="!canSubmit">{{ busy ? "正在保存…" : "保存并重新登录" }}</button>
      <button class="secondary" type="button" @click="signOut"><LogOut :size="15" />退出当前账号</button>
    </form>
  </section>
</template>

<style scoped>
.password-page { position: relative; display: grid; place-items: center; min-height: 100vh; padding: 90px 24px 40px; background: var(--app-canvas); color: var(--c-text); }
.password-theme { position: absolute; top: 24px; right: 24px; }
.password-card { display: grid; gap: 18px; width: min(460px,100%); padding: 38px; border: var(--panel-border); border-radius: 22px; background: var(--c-surface-soft); box-shadow: var(--panel-shadow); }
.symbol { display: grid; place-items: center; width: 50px; height: 50px; border-radius: 14px; background: var(--c-brand-soft); color: var(--c-brand-link); }
.eyebrow { margin: 0 0 5px; color: var(--c-brand-link); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .1em; }
h1,p { margin: 0; }
h1 { font-family: var(--font-display); font-size: 27px; }
.intro { color: var(--c-text-sub); font-size: var(--text-label); line-height: 1.7; }
label { display: grid; gap: 7px; color: var(--c-text-sub); font-size: var(--text-label); font-weight: var(--weight-semibold); }
label div { display: grid; grid-template-columns: 20px minmax(0,1fr); align-items: center; gap: 9px; height: 52px; padding: 0 14px; border: 1px solid var(--c-border-strong); border-radius: 10px; color: var(--c-text-muted); }
label div:focus-within { outline: var(--focus-outline); outline-offset: 2px; }
input { width: 100%; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--c-text); font-size: 15px; }
.error { color: var(--c-danger); font-size: var(--text-caption); }
.primary,.secondary { display: flex; align-items: center; justify-content: center; gap: 7px; min-height: 50px; border-radius: 10px; font-weight: var(--weight-semibold); }
.primary { border: 0; background: var(--c-brand); color: var(--c-on-brand); }
.primary:hover:not(:disabled) { background: var(--c-brand-hover); }
.primary:disabled { opacity: .45; }
.secondary { border: 1px solid var(--c-border-strong); background: transparent; color: var(--c-text-sub); }
@media (max-width: 560px) { .password-card { padding: 24px; } }
</style>
