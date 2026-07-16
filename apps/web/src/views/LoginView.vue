<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ArrowRight, BarChart3, BookOpen, Eye, EyeOff, KeyRound, ShieldCheck, UserRound } from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const username = ref("");
const password = ref("");
const showPassword = ref(false);
const canSubmit = computed(() => username.value.trim().length >= 3 && password.value.length > 0 && !auth.loading);

async function submitLogin(): Promise<void> {
  if (!canSubmit.value) return;
  try {
    const user = await auth.login(username.value.trim(), password.value);
    await router.push(user.must_change_password ? "/change-password" : redirectTarget());
  } catch {
    // The store exposes a stable, non-enumerating error message.
  }
}

function redirectTarget(): string {
  const target = route.query.redirect;
  return typeof target === "string" && target.startsWith("/") && !target.startsWith("//") ? target : "/";
}
</script>

<template>
  <section class="login-page">
    <div class="login-shell">
      <section class="brand-panel" aria-label="产品介绍">
        <div class="brand-mark">DHE</div>
        <p class="eyebrow">ENTERPRISE INTELLIGENCE WORKSPACE</p>
        <h1>让经营数据与企业知识，在同一个工作台协同。</h1>
        <p class="lead">面向制造业的知识检索、经营分析与可信问答。每次访问均关联到真实账号，便于后续权限治理和审计追溯。</p>
        <div class="capabilities">
          <article><BarChart3 :size="19" /><strong>经营分析</strong><span>确定性查数与可视化</span></article>
          <article><BookOpen :size="19" /><strong>知识检索</strong><span>产品资料与证据引用</span></article>
          <article><ShieldCheck :size="19" /><strong>受控访问</strong><span>人员、角色与会话管理</span></article>
        </div>
      </section>

      <aside class="auth-card" aria-label="账号登录">
        <header>
          <span class="card-icon"><ShieldCheck :size="20" /></span>
          <div><p class="eyebrow">SECURE SIGN IN</p><h2>登录工作台</h2></div>
        </header>
        <p class="hint">请输入管理员分配的账号和密码。</p>
        <form @submit.prevent="submitLogin">
          <label>
            <span>账号</span>
            <span class="input-shell"><UserRound :size="17" /><input v-model="username" autocomplete="username" placeholder="请输入账号" autofocus></span>
          </label>
          <label>
            <span>密码</span>
            <span class="input-shell">
              <KeyRound :size="17" />
              <input v-model="password" :type="showPassword ? 'text' : 'password'" autocomplete="current-password" placeholder="请输入密码">
              <button type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword"><EyeOff v-if="showPassword" :size="17" /><Eye v-else :size="17" /></button>
            </span>
          </label>
          <p v-if="auth.error" class="error" role="alert">{{ auth.error }}</p>
          <button class="submit" type="submit" :disabled="!canSubmit"><span>{{ auth.loading ? "正在验证…" : "进入工作台" }}</span><ArrowRight :size="17" /></button>
        </form>
        <footer>没有账号？请联系系统管理员创建人员档案。</footer>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.login-page { min-height: 100vh; color: #20231f; background: linear-gradient(115deg, #e9f2ee 0%, #f8f6f0 47%, #eeeae1 100%); }
.login-shell { display: grid; grid-template-columns: minmax(0, 1.12fr) minmax(380px, 480px); align-items: center; gap: clamp(48px, 7vw, 104px); width: min(1240px, calc(100% - 72px)); min-height: 100vh; margin: auto; padding: 56px 0; }
.brand-panel { display: grid; gap: 22px; }
.brand-mark { display: grid; place-items: center; width: 62px; height: 62px; border-radius: 17px; background: #20231f; color: white; font-weight: 850; box-shadow: 0 18px 42px rgba(31,35,32,.16); }
.eyebrow { margin: 0; color: #2f6d55; font-size: 12px; font-weight: 800; letter-spacing: .1em; }
h1, h2, p { margin: 0; }
h1 { max-width: 720px; font-family: "Songti SC", "STSong", serif; font-size: clamp(42px, 5vw, 66px); line-height: 1.12; letter-spacing: -.025em; }
.lead { max-width: 660px; color: #6f7069; font-size: 16px; line-height: 1.9; }
.capabilities { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 10px; }
.capabilities article { display: grid; grid-template-columns: 28px 1fr; gap: 7px; min-height: 92px; padding: 16px; border: 1px solid rgba(31,35,32,.08); border-radius: 13px; background: rgba(255,255,252,.68); color: #2f6d55; }
.capabilities strong { color: #282a25; font-size: 14px; }.capabilities span { grid-column: 2; color: #777970; font-size: 12px; }
.auth-card { display: grid; gap: 22px; padding: 42px 38px 30px; border: 1px solid rgba(255,255,255,.86); border-radius: 24px; background: rgba(255,254,250,.92); box-shadow: 0 30px 76px rgba(44,42,35,.13); backdrop-filter: blur(16px); }
.auth-card header { display: grid; grid-template-columns: 52px 1fr; align-items: center; gap: 14px; }.card-icon { display: grid; place-items: center; width: 48px; height: 48px; border-radius: 14px; background: #e8f2ee; color: #2f6d55; }
h2 { margin-top: 4px; font-family: "Songti SC", "STSong", serif; font-size: 29px; }.hint, .auth-card footer { color: #777970; font-size: 13px; }.auth-card footer { padding-top: 4px; text-align: center; }
form { display: grid; gap: 18px; } label { display: grid; gap: 8px; color: #595c55; font-size: 13px; font-weight: 700; }
.input-shell { display: grid; grid-template-columns: 20px 1fr auto; align-items: center; gap: 10px; height: 56px; padding: 0 14px 0 16px; border: 1px solid #dedbd2; border-radius: 11px; background: #fffefa; color: #969a92; }
.input-shell:focus-within { border-color: #5b917c; box-shadow: 0 0 0 4px rgba(47,109,85,.1); }.input-shell input { min-width: 0; border: 0; outline: 0; background: transparent; font-size: 15px; color: #20231f; }.input-shell button { display: grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: #777970; }
.error { padding: 10px 12px; border-radius: 9px; background: #f8e9e5; color: #a74637; font-size: 13px; }
.submit { display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 56px; border: 0; border-radius: 11px; background: #2f6d55; color: white; font-weight: 800; box-shadow: 0 14px 30px rgba(47,109,85,.22); }.submit:hover:not(:disabled) { background: #255a46; }.submit:disabled { opacity: .5; box-shadow: none; }
@media (max-width: 960px) { .login-shell { grid-template-columns: 1fr; width: min(680px, calc(100% - 32px)); gap: 36px; }.capabilities { display: none; } h1 { font-size: 46px; } }
@media (max-width: 560px) { .login-shell { padding: 28px 0; }.brand-panel { gap: 14px; } h1 { font-size: 36px; }.auth-card { padding: 30px 22px 24px; border-radius: 18px; } }
</style>
