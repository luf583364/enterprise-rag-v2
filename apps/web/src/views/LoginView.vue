<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ArrowRight, BarChart3, BookOpen, Eye, EyeOff, KeyRound, ShieldCheck, UserRound } from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";
import brandSealUrl from "@/assets/dhe-brand-seal-transparent.png";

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
    <div class="login-background" aria-hidden="true">
      <div class="ambient-grid"></div>
      <div class="signal-lines">
        <span class="signal-line signal-line-one"></span>
        <span class="signal-line signal-line-two"></span>
        <span class="signal-line signal-line-three"></span>
        <i class="signal-node signal-node-one"></i>
        <i class="signal-node signal-node-two"></i>
        <i class="signal-node signal-node-three"></i>
      </div>
      <div class="card-aura"></div>
    </div>
    <div class="login-shell">
      <section class="brand-panel" aria-label="产品介绍">
        <div class="brand-mark">
          <!-- eslint-disable-next-line vue/html-self-closing -->
          <img :src="brandSealUrl" alt="东华能源标识" />
        </div>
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
 .login-page { position: relative; isolation: isolate; overflow: hidden; min-height: 100vh; color: #20231f; background: linear-gradient(115deg, #dfeee6 0%, #f7f3e9 47%, #e8e0d3 100%); }
 .login-background { position: absolute; inset: 0; z-index: -1; overflow: hidden; pointer-events: none; }
 .login-background::before { content: ""; position: absolute; inset: -32%; background: radial-gradient(circle at 23% 35%, rgba(130,184,158,.34), transparent 25%), radial-gradient(circle at 71% 18%, rgba(226,214,181,.34), transparent 23%), radial-gradient(circle at 38% 86%, rgba(181,213,196,.3), transparent 28%); filter: blur(18px); animation: login-ambient-drift 18s ease-in-out infinite alternate; }
 .login-background::after { content: ""; position: absolute; inset: 0; background: radial-gradient(circle at 46% 50%, transparent 0 34%, rgba(248,246,240,.1) 63%, rgba(248,246,240,.48) 100%); }
 .ambient-grid { position: absolute; inset: -20%; opacity: .36; background-image: linear-gradient(rgba(47,109,85,.1) 1px, transparent 1px), linear-gradient(90deg, rgba(47,109,85,.1) 1px, transparent 1px); background-size: 72px 72px; transform: rotate(-12deg); mask-image: radial-gradient(ellipse at 30% 50%, black 0 22%, transparent 68%); animation: login-grid-drift 32s linear infinite; }
 .signal-lines { position: absolute; inset: 0; opacity: .65; }
 .signal-line { position: absolute; display: block; width: 68vw; height: 24vw; border: 1px solid rgba(47,109,85,.28); border-radius: 50%; filter: blur(.1px); transform: rotate(-22deg); animation: login-signal-drift 22s ease-in-out infinite alternate; }
 .signal-line-one { top: -8vw; left: -17vw; }
 .signal-line-two { top: 18vw; left: -22vw; animation-delay: -7s; opacity: .65; }
 .signal-line-three { bottom: -13vw; left: -13vw; animation-delay: -13s; opacity: .48; }
 .signal-node { position: absolute; display: block; width: 7px; height: 7px; border-radius: 50%; background: rgba(47,109,85,.42); box-shadow: 0 0 0 5px rgba(47,109,85,.08), 0 0 18px rgba(47,109,85,.2); animation: login-node-pulse 5.5s ease-in-out infinite; }
 .signal-node-one { top: 18%; left: 20%; }
 .signal-node-two { top: 34%; left: 39%; animation-delay: -2.2s; }
 .signal-node-three { bottom: 18%; left: 27%; animation-delay: -4s; }
 .login-shell { position: relative; z-index: 1; display: grid; grid-template-columns: minmax(0, 1fr) minmax(460px, 568px); align-items: center; gap: clamp(64px, 5.2vw, 96px); width: min(1300px, calc(100% - 80px)); min-height: 100vh; margin: auto; padding: 56px 0; }
.brand-panel { display: grid; max-width: 620px; gap: 22px; }
.brand-mark { display: grid; place-items: center; width: 54px; height: 54px; opacity: .64; }
.brand-mark img { display: block; width: 100%; height: 100%; object-fit: contain; filter: saturate(.54) contrast(.86) brightness(1.08); }
.eyebrow { margin: 0; color: #2f6d55; font-size: 12px; font-weight: 800; letter-spacing: .1em; }
h1, h2, p { margin: 0; }
h1 { max-width: 636px; font-family: "Songti SC", "STSong", serif; font-size: clamp(40px, 2.7vw, 48px); line-height: 1.2; letter-spacing: -.025em; }
.lead { max-width: 604px; color: #5e645d; font-family: "STXihei", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; font-size: 16px; font-weight: 400; line-height: 1.86; letter-spacing: .035em; }
.capabilities { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 8px; }
.capabilities article { display: grid; grid-template-columns: 28px 1fr; gap: 7px; min-height: 102px; padding: 17px 16px; border: 1px solid rgba(31,35,32,.08); border-radius: 13px; background: rgba(255,255,252,.68); color: #2f6d55; }
.capabilities strong { align-self: end; color: #30322d; font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; font-size: 14px; font-weight: 700; letter-spacing: .055em; line-height: 1.2; }.capabilities span { grid-column: 2; color: #6f746c; font-family: "STXihei", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; font-size: 12.5px; line-height: 1.55; letter-spacing: .025em; }
.auth-card { display: grid; gap: 26px; padding: 56px 50px 40px; border: 1px solid rgba(255,255,255,.86); border-radius: 28px; background: rgba(255,254,250,.92); box-shadow: 0 30px 76px rgba(44,42,35,.13); backdrop-filter: blur(16px); }
.auth-card header { display: grid; grid-template-columns: 64px 1fr; align-items: center; gap: 18px; }.card-icon { display: grid; place-items: center; width: 60px; height: 60px; border-radius: 17px; background: #e8f2ee; color: #2f6d55; }
h2 { margin-top: 4px; font-family: "Songti SC", "STSong", serif; font-size: 32px; }.hint, .auth-card footer { color: #777970; font-size: 14px; }.auth-card footer { padding-top: 4px; text-align: center; }
form { display: grid; gap: 20px; } label { display: grid; gap: 9px; color: #595c55; font-size: 13px; font-weight: 700; }
.input-shell { display: grid; grid-template-columns: 20px 1fr auto; align-items: center; gap: 10px; height: 62px; padding: 0 16px 0 18px; border: 1px solid #dedbd2; border-radius: 12px; background: #fffefa; color: #969a92; }
.input-shell:focus-within { border-color: #5b917c; box-shadow: 0 0 0 4px rgba(47,109,85,.1); }.input-shell input { min-width: 0; border: 0; outline: 0; background: transparent; font-size: 15px; color: #20231f; }.input-shell button { display: grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: #777970; }
 .error { padding: 10px 12px; border-radius: 9px; background: #f8e9e5; color: #a74637; font-size: 13px; }
 .submit { display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 62px; border: 0; border-radius: 12px; background: #2f6d55; color: white; font-weight: 800; box-shadow: 0 14px 30px rgba(47,109,85,.22); }.submit:hover:not(:disabled) { background: #255a46; }.submit:disabled { opacity: .5; box-shadow: none; }
 .card-aura { position: absolute; top: 50%; right: 3%; width: min(38vw, 560px); aspect-ratio: 1; border: 1px solid rgba(47,109,85,.2); border-radius: 50%; box-shadow: 0 0 0 24px rgba(47,109,85,.045), 0 0 70px rgba(47,109,85,.12); opacity: .82; transform: translateY(-50%) rotate(-8deg); animation: login-card-orbit 26s linear infinite; }
 .card-aura::before { content: ""; position: absolute; inset: 12%; border: 1px solid rgba(47,109,85,.17); border-radius: 50%; transform: rotate(28deg); animation: login-card-orbit-reverse 20s linear infinite; }
 .card-aura::after { content: ""; position: absolute; top: 12%; left: 18%; width: 10px; height: 10px; border-radius: 50%; background: rgba(47,109,85,.45); box-shadow: 0 0 0 7px rgba(47,109,85,.08), 0 0 24px rgba(47,109,85,.22); animation: login-card-node 6s ease-in-out infinite; }
 @keyframes login-ambient-drift { from { transform: translate3d(-2%, -1%, 0) scale(1); } to { transform: translate3d(3%, 2%, 0) scale(1.06); } }
 @keyframes login-grid-drift { from { transform: rotate(-12deg) translate3d(-2%, 0, 0); } to { transform: rotate(-12deg) translate3d(2%, 1%, 0); } }
 @keyframes login-signal-drift { from { transform: translate3d(-2%, 1%, 0) rotate(-22deg) scale(.98); } to { transform: translate3d(3%, -2%, 0) rotate(-20deg) scale(1.03); } }
 @keyframes login-node-pulse { 0%, 100% { opacity: .25; transform: scale(.78); } 50% { opacity: .85; transform: scale(1); } }
 @keyframes login-card-orbit { from { transform: translateY(-50%) rotate(-8deg); } to { transform: translateY(-50%) rotate(352deg); } }
 @keyframes login-card-orbit-reverse { from { transform: rotate(28deg); } to { transform: rotate(-332deg); } }
 @keyframes login-card-node { 0%, 100% { opacity: .28; transform: scale(.8); } 50% { opacity: .9; transform: scale(1.12); } }
 @media (prefers-reduced-motion: reduce) { .login-background::before, .ambient-grid, .signal-line, .signal-node, .card-aura, .card-aura::before, .card-aura::after { animation: none; }.login-background::before { transform: none; }.ambient-grid { transform: rotate(-12deg); }.signal-line { transform: rotate(-22deg); }.signal-node { opacity: .42; }.card-aura { transform: translateY(-50%) rotate(-8deg); } }
 @media (max-width: 1120px) { .login-shell { grid-template-columns: 1fr; width: min(680px, calc(100% - 32px)); gap: 36px; }.capabilities { display: none; } h1 { font-size: 46px; } }
 @media (max-width: 560px) { .login-shell { padding: 28px 0; }.brand-panel { gap: 14px; } h1 { font-size: 36px; }.auth-card { padding: 30px 22px 24px; border-radius: 18px; }.ambient-grid { opacity: .16; }.signal-lines { opacity: .34; }.card-aura { right: -46%; width: 92vw; opacity: .38; } }
</style>
