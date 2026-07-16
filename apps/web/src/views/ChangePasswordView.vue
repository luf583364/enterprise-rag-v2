<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { KeyRound, LogOut, ShieldCheck } from "@lucide/vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import { useAuthStore } from "@/stores/auth";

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
.password-page { display: grid; place-items: center; min-height: 100vh; padding: 24px; background: linear-gradient(130deg,#e8f2ee,#f7f5ef 55%,#eeeae1); color: #20231f; }.password-card { display: grid; gap: 18px; width: min(460px,100%); padding: 38px; border: 1px solid rgba(255,255,255,.8); border-radius: 22px; background: rgba(255,254,250,.95); box-shadow: 0 28px 70px rgba(44,42,35,.13); }.symbol { display: grid; place-items: center; width: 50px; height: 50px; border-radius: 14px; background: #e8f2ee; color: #2f6d55; }.eyebrow { margin: 0 0 5px; color: #2f6d55; font-size: 11px; font-weight: 800; letter-spacing: .1em; }h1,p { margin: 0; }h1 { font-family: "Songti SC",serif; font-size: 27px; }.intro { color: #74766e; font-size: 13px; line-height: 1.7; }label { display: grid; gap: 7px; color: #595c55; font-size: 13px; font-weight: 700; }label div { display: grid; grid-template-columns: 20px 1fr; align-items: center; gap: 9px; height: 52px; padding: 0 14px; border: 1px solid #dedbd2; border-radius: 10px; color: #92968e; }input { border: 0; outline: 0; background: transparent; font-size: 15px; }.error { color: #b24d3d; font-size: 12px; }.primary,.secondary { display: flex; align-items: center; justify-content: center; gap: 7px; min-height: 50px; border-radius: 10px; font-weight: 750; }.primary { border: 0; background: #2f6d55; color: white; }.primary:disabled { opacity: .45; }.secondary { border: 1px solid #dedbd2; background: transparent; color: #6f7069; }
</style>
