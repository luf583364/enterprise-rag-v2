<script setup lang="ts">
import { computed, onBeforeMount, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ArrowRight, BarChart3, BookOpen, Eye, EyeOff, Image, KeyRound, ShieldCheck, UserRound } from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";
import { loginRedirectTarget } from "@/router/loginRedirect";
import ThemePicker from "@/components/ui/ThemePicker.vue";
import brandSealUrl from "@/assets/dhe-brand-seal-transparent.png";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const demoUser = import.meta.env.VITE_SHOWCASE_VISITOR;
const username = ref(demoUser || "");
const password = ref(import.meta.env.VITE_SHOWCASE_PASSPHRASE || "");
const showPassword = ref(false);
const canSubmit = computed(() => username.value.trim().length >= 3 && password.value.length > 0 && !auth.loading);
const backgroundKey = "dhe.login-background";
const gradientBackground = ref(false);

onBeforeMount(() => {
  try {
    gradientBackground.value = window.localStorage.getItem(backgroundKey) === "gradient";
  } catch {
    // The white background is usable when storage is blocked.
  }
});

function toggleBackground(): void {
  gradientBackground.value = !gradientBackground.value;
  try {
    window.localStorage.setItem(backgroundKey, gradientBackground.value ? "gradient" : "white");
  } catch {
    // The change still applies to the current page.
  }
}

async function submitLogin(): Promise<void> {
  if (!canSubmit.value) return;
  try {
    const user = await auth.login(username.value.trim(), password.value);
    await router.replace(user.must_change_password ? "/change-password" : loginRedirectTarget(route.query.redirect));
  } catch {
    // The store exposes a stable, non-enumerating error message.
  }
}

</script>

<template>
  <section class="login-page" :class="{ 'has-gradient': gradientBackground }">
    <div class="login-background" aria-hidden="true">
      <div class="ambient-grid" />
      <span class="signal-line signal-line-one" />
      <span class="signal-line signal-line-two" />
      <span class="signal-line signal-line-three" />
      <i class="signal-node signal-node-one" />
      <i class="signal-node signal-node-two" />
      <i class="signal-node signal-node-three" />
      <div class="card-aura" />
    </div>
    <header class="login-masthead">
      <div class="brand-lockup">
        <span class="brand-mark"><img :src="brandSealUrl" alt="东华能源标识"></span>
        <span class="brand-copy"><strong>DHE</strong><span>企业知识中枢</span></span>
      </div>
      <div class="login-appearance">
        <button
          type="button"
          class="background-toggle"
          aria-label="渐变背景"
          :aria-pressed="gradientBackground"
          :title="gradientBackground ? '切换为纯白背景' : '启用浅绿暖金背景'"
          @click="toggleBackground"
        >
          <Image :size="17" aria-hidden="true" /><span>渐变背景</span>
        </button>
        <ThemePicker />
      </div>
    </header>
    <div class="login-shell">
      <section class="brand-panel" aria-label="产品介绍">
        <p class="eyebrow">ENTERPRISE INTELLIGENCE WORKSPACE</p>
        <h1>让经营数据与企业知识，<br>在同一个工作台<em>协同。</em></h1>
        <p class="lead">面向制造业的知识检索、经营分析与可信问答。每次访问均关联到真实账号，便于后续权限治理和审计追溯。</p>
        <div class="capabilities">
          <article><BarChart3 :size="24" aria-hidden="true" /><strong>经营分析</strong><span>确定性查数与可视化</span></article>
          <article><BookOpen :size="24" aria-hidden="true" /><strong>知识检索</strong><span>产品资料与证据引用</span></article>
          <article><ShieldCheck :size="24" aria-hidden="true" /><strong>受控访问</strong><span>人员、角色与会话管理</span></article>
        </div>
      </section>

      <aside class="auth-card" aria-label="账号登录">
        <header>
          <div><p class="eyebrow">ACCOUNT ACCESS</p><h2>登录工作台</h2></div>
        </header>
        <p class="hint">{{ demoUser ? "公开只读演示 · 已填入访客账号，直接进入即可体验合成数据。" : "请输入管理员分配的账号和密码。" }}</p>
        <form :aria-busy="auth.loading" @submit.prevent="submitLogin">
          <label>
            <span>账号</span>
            <span class="input-shell field-shell"><UserRound :size="17" /><input v-model="username" autocomplete="username" placeholder="请输入账号" autofocus></span>
          </label>
          <label>
            <span>密码</span>
            <span class="input-shell field-shell">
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
 .login-page { position: relative; isolation: isolate; overflow: hidden; min-height: 100dvh; color: var(--c-text); background: var(--c-surface); }
.login-page.has-gradient {
  background-image:
    radial-gradient(circle at 12% 20%, rgb(164 203 183 / 34%), transparent 31%),
    radial-gradient(circle at 88% 10%, rgb(220 197 155 / 27%), transparent 33%),
    linear-gradient(116deg, #e5f0e9 0%, #f7f4eb 48%, #eee5d8 100%);
}
.login-background { position: absolute; inset: 0; z-index: -1; overflow: hidden; pointer-events: none; opacity: .6; }
.has-gradient .login-background { opacity: 1; }
.has-gradient .login-background::before {
  content: "";
  position: absolute;
  inset: -20%;
  background: radial-gradient(circle at 23% 35%, rgb(130 184 158 / 24%), transparent 28%), radial-gradient(circle at 71% 18%, rgb(226 214 181 / 28%), transparent 26%);
  animation: login-ambient-drift 18s ease-in-out infinite alternate;
}
.ambient-grid {
  position: absolute;
  inset: -15%;
  opacity: .3;
  background-image:
    linear-gradient(rgb(47 109 85 / 9%) 1px, transparent 1px),
    linear-gradient(90deg, rgb(47 109 85 / 9%) 1px, transparent 1px);
  background-size: 74px 74px;
  transform: rotate(-10deg);
  mask-image: radial-gradient(ellipse at 35% 44%, black 0 24%, transparent 69%);
  animation: login-grid-drift 32s ease-in-out infinite alternate;
}
.signal-line { position: absolute; width: 68vw; height: 24vw; border: 1px solid rgba(var(--c-brand-rgb), .12); border-radius: 50%; transform: rotate(-22deg); animation: login-signal-drift 22s ease-in-out infinite alternate; }
.signal-line-one { top: -8vw; left: -17vw; }
.signal-line-two { top: 18vw; left: -22vw; animation-delay: -7s; opacity: .65; }
.signal-line-three { bottom: -13vw; left: -13vw; animation-delay: -13s; opacity: .48; }
.signal-node { position: absolute; width: 6px; height: 6px; border-radius: 50%; background: rgba(var(--c-brand-rgb), .35); box-shadow: 0 0 0 5px rgba(var(--c-brand-rgb), .06); animation: login-node-pulse 5.5s ease-in-out infinite; }
.signal-node-one { top: 18%; left: 20%; }
.signal-node-two { top: 34%; left: 39%; animation-delay: -2.2s; }
.signal-node-three { bottom: 18%; left: 27%; animation-delay: -4s; }
.card-aura { position: absolute; top: 50%; right: 3%; width: min(38vw, 560px); aspect-ratio: 1; border: 1px solid rgba(var(--c-brand-rgb), .1); border-radius: 50%; box-shadow: 0 0 0 24px rgba(var(--c-brand-rgb), .025); transform: translateY(-50%); animation: login-card-orbit 26s linear infinite; }
.card-aura::after { content: ""; position: absolute; top: 12%; left: 18%; width: 8px; height: 8px; border-radius: 50%; background: rgba(var(--c-brand-rgb), .24); box-shadow: 0 0 0 6px rgba(var(--c-brand-rgb), .04); }
@keyframes login-ambient-drift { from { transform: translate3d(-2%, -1%, 0) scale(1); } to { transform: translate3d(3%, 2%, 0) scale(1.06); } }
@keyframes login-grid-drift { from { transform: rotate(-10deg) translate3d(-2%, 0, 0); } to { transform: rotate(-10deg) translate3d(2%, 1%, 0); } }
@keyframes login-signal-drift { from { transform: translate3d(-2%, 1%, 0) rotate(-22deg); } to { transform: translate3d(3%, -2%, 0) rotate(-20deg); } }
@keyframes login-node-pulse { 0%, 100% { opacity: .3; transform: scale(.8); } 50% { opacity: .8; transform: scale(1); } }
@keyframes login-card-orbit { from { transform: translateY(-50%) rotate(0deg); } to { transform: translateY(-50%) rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .has-gradient .login-background::before, .ambient-grid, .signal-line, .signal-node, .card-aura { animation: none !important; }
}
 .login-shell { position: relative; z-index: 1; display: grid; grid-template-columns: minmax(0, 1fr) minmax(400px, 568px); align-items: center; gap: clamp(64px, 5.2vw, 96px); width: min(1440px, calc(100% - 112px)); min-height: calc(100dvh - 100px); margin: auto; padding: 48px 0 64px; }
.login-masthead { position: relative; z-index: 3; display: flex; align-items: center; justify-content: space-between; gap: 20px; min-height: 100px; margin: 0 clamp(24px, 4vw, 72px); border-bottom: var(--border-width) solid var(--c-border-strong); }
.login-appearance { display: flex; flex: none; align-items: center; gap: var(--sp-2); }
.background-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 34px;
  padding: 6px 12px;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-md);
  color: var(--c-brand-deep);
  background: var(--c-surface);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
@media (hover: hover) {
  .background-toggle:hover { border-color: var(--c-border-strong); background: var(--c-surface-hover); }
}
.background-toggle[aria-pressed="true"] {
  border-color: rgba(var(--c-brand-rgb), .16);
  background: color-mix(in srgb, var(--c-brand-soft) 45%, var(--c-surface));
}
.background-toggle:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.brand-lockup { display: flex; align-items: center; gap: 14px; }
.brand-copy { display: grid; gap: 2px; font-size: var(--text-label); }
.brand-copy strong { font-family: var(--font-display); font-size: 25px; line-height: 1.2; }
.brand-panel { display: grid; max-width: 620px; gap: 22px; }
.brand-mark { display: grid; place-items: center; width: 48px; height: 48px; }
.brand-mark img { display: block; width: 100%; height: 100%; object-fit: contain; }
.eyebrow { margin: 0; color: var(--c-brand-link); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .18em; line-height: 1.8; }
h1, h2, p { margin: 0; }
h1 { max-width: 636px; font-family: var(--font-display); font-size: clamp(40px, 2.7vw, 48px); line-height: 1.38; letter-spacing: -.025em; }
h1 em { font-style: normal; color: var(--c-brand-link); }
.lead { max-width: 604px; color: var(--c-text-sub); font-size: 15px; line-height: 1.86; }
.capabilities { display: grid; margin-top: 18px; border-top: var(--border-width) solid var(--c-border-strong); }
.capabilities article { display: grid; grid-template-columns: 34px minmax(90px, .8fr) minmax(0, 1.4fr); align-items: center; gap: 20px; min-height: 74px; padding: 18px 0; border-bottom: var(--border-width) solid var(--c-border-strong); color: var(--c-brand-link); }
.capabilities strong { padding-left: 18px; border-left: var(--border-width) solid var(--c-border-strong); color: var(--c-text); font-size: var(--text-chat); font-weight: var(--weight-semibold); }
.capabilities span { color: var(--c-text-sub); font-size: var(--text-label); line-height: 1.6; }
.auth-card { display: grid; gap: 24px; padding: 44px 40px 36px; border: var(--border-width) solid var(--c-border-strong); border-radius: var(--r-panel); background: var(--c-surface); }

h2 { margin-top: 8px; font-family: var(--font-display); font-size: 34px; line-height: 1.4; }
.hint, .auth-card footer { color: var(--c-text-sub); font-size: var(--text-body); line-height: 1.8; }
.auth-card footer { padding-top: 22px; border-top: var(--border-width) solid var(--c-border); text-align: center; }
form { display: grid; gap: 20px; } label { display: grid; gap: 9px; color: var(--c-text-sub); font-size: var(--text-label); font-weight: var(--weight-semibold); }
.input-shell { display: grid; grid-template-columns: 20px 1fr auto; align-items: center; gap: 10px; height: 56px; padding: 0 10px 0 18px; color: var(--c-text-muted); }
.input-shell input { width: 100%; min-width: 0; }
.input-shell button { display: grid; place-items: center; width: 44px; height: 44px; border: 0; border-radius: 8px; background: transparent; color: var(--c-text-sub); cursor: pointer; }
.input-shell button:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
 .error { padding: 10px 12px; border-radius: 9px; background: var(--c-danger-bg); color: var(--c-danger); font-size: var(--text-label); }
 .submit { display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 56px; border: 0; border-radius: 12px; background: var(--c-brand); color: var(--c-on-brand, white); font-weight: var(--weight-semibold); cursor: pointer; }.submit:hover:not(:disabled) { background: var(--c-brand-hover); }.submit:disabled { background: var(--c-surface-2); color: var(--c-text-sub); cursor: not-allowed; }
 @media (max-width: 1120px) { .login-shell { grid-template-columns: 1fr; width: min(600px, calc(100% - 48px)); gap: 36px; padding-top: 28px; }.auth-card { order: -1; }.brand-panel { padding: 0 16px; }.capabilities { display: none; } h1 { font-size: 34px; } h1 br { display: none; } }
@media (max-width: 480px) { .auth-card { padding: 28px 20px; }.login-shell { width: calc(100% - 32px); }.login-masthead { margin: 0 16px; } }
@media (max-width: 360px) {
  .background-toggle { width: 34px; padding: 0; }
  .background-toggle span { display: none; }
}
</style>
