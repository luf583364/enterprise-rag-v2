<script setup lang="ts">
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  ArrowRight,
  BookOpen,
  Database,
  Eye,
  EyeOff,
  KeyRound,
  MessageCircle,
  ShieldCheck,
  Sparkles,
  UserRound,
} from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();

const account = ref("Admin");
const accessKey = ref(auth.apiKey);
const showKey = ref(false);
const activeTab = ref<"login" | "access">("login");

const canSubmit = computed(() => accessKey.value.trim().length > 0);
const secretInputType = computed(() => (showKey.value ? "text" : "password"));

const capabilityCards = [
  {
    title: "智能问数",
    desc: "自然语言查询业务数据",
    icon: Database,
  },
  {
    title: "RAG",
    desc: "知识库检索与问答增强",
    icon: BookOpen,
  },
  {
    title: "审计留痕",
    desc: "引用、事件和回归可追踪",
    icon: ShieldCheck,
  },
];

const trustItems = ["知识库隔离", "业务槽位优先", "Citation 单源"];

function submitLogin(): void {
  if (!canSubmit.value) return;
  auth.setApiKey(accessKey.value.trim());
  void router.push(loginRedirectTarget());
}

function enterDemo(): void {
  void router.push("/");
}

function openAccessPanel(): void {
  activeTab.value = "access";
}

function backToLogin(): void {
  activeTab.value = "login";
}

function loginRedirectTarget(): string {
  const redirect = route.query.redirect;
  if (typeof redirect !== "string") return "/";
  if (!redirect.startsWith("/") || redirect.startsWith("//") || redirect.startsWith("/login")) {
    return "/";
  }
  return redirect;
}
</script>

<template>
  <section class="login-page" aria-label="登录企业智能知识工作台">
    <div class="ambient-grid" aria-hidden="true" />

    <div class="login-shell">
      <section class="brand-panel">
        <div class="brand-mark-wrap">
          <div class="brand-mark">AI</div>
          <span class="brand-line" />
        </div>

        <p class="eyebrow">DONGHUA ENERGY WORKSPACE</p>
        <h1>把知识库、业务数据和智能问答放进一个干净的工作台。</h1>
        <p class="lead">
          轻量、清晰、可追踪。像和 GPT 对话一样使用系统，同时保留企业项目需要的权限、审计和流程。
        </p>

        <div class="capability-grid" aria-label="核心能力">
          <article v-for="item in capabilityCards" :key="item.title" class="capability-card">
            <span class="capability-icon"><component :is="item.icon" :size="19" /></span>
            <strong>{{ item.title }}</strong>
            <span>{{ item.desc }}</span>
          </article>
        </div>
      </section>

      <aside class="auth-card" aria-label="账号登录">
        <div class="card-head">
          <span class="card-symbol"><Sparkles :size="18" /></span>
          <div>
            <h2>欢迎回来</h2>
            <p>登录后继续进入东华能源智能工作台</p>
          </div>
        </div>

        <div class="tab-row" role="tablist" aria-label="登录方式">
          <button
            class="tab-button"
            :class="{ active: activeTab === 'login' }"
            type="button"
            role="tab"
            :aria-selected="activeTab === 'login'"
            @click="backToLogin"
          >
            登录
          </button>
          <button
            class="tab-button"
            :class="{ active: activeTab === 'access' }"
            type="button"
            role="tab"
            :aria-selected="activeTab === 'access'"
            @click="openAccessPanel"
          >
            申请访问
          </button>
        </div>

        <form v-if="activeTab === 'login'" class="login-form" @submit.prevent="submitLogin">
          <label class="field-block">
            <span class="field-title">账号</span>
            <span class="input-shell">
              <UserRound :size="17" />
              <input v-model="account" type="text" autocomplete="username" placeholder="请输入账号">
            </span>
          </label>

          <label class="field-block">
            <span class="field-title">访问密钥</span>
            <span class="input-shell">
              <KeyRound :size="17" />
              <input
                v-model="accessKey"
                :type="secretInputType"
                autocomplete="current-password"
                placeholder="请输入 X-API-Key"
              >
              <button
                class="icon-button"
                type="button"
                :title="showKey ? '隐藏密钥' : '显示密钥'"
                :aria-label="showKey ? '隐藏密钥' : '显示密钥'"
                @click="showKey = !showKey"
              >
                <EyeOff v-if="showKey" :size="17" />
                <Eye v-else :size="17" />
              </button>
            </span>
          </label>

          <div class="form-meta">
            <span>仅本次会话保存</span>
            <button type="button" @click="openAccessPanel">没有密钥？</button>
          </div>

          <button class="primary-action" type="submit" :disabled="!canSubmit">
            <span>登录工作台</span>
            <ArrowRight :size="17" />
          </button>

          <button class="secondary-action" type="button" @click="enterDemo">
            进入基础查询视图
          </button>
        </form>

        <div v-else class="access-panel">
          <div class="access-icon"><MessageCircle :size="22" /></div>
          <h3>申请访问权限</h3>
          <p>访问密钥由管理员统一发放。拿到密钥后回到登录页输入，即可开启知识库、上传和控制台能力。</p>
          <button class="primary-action" type="button" @click="backToLogin">
            <span>返回登录</span>
            <ArrowRight :size="17" />
          </button>
        </div>

        <footer class="trust-strip" aria-label="系统原则">
          <span v-for="item in trustItems" :key="item">{{ item }}</span>
        </footer>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.login-page {
  --login-bg: #f7f5ef;
  --login-surface: rgba(255, 254, 250, 0.94);
  --login-surface-strong: #fffefa;
  --login-ink: #20231f;
  --login-muted: #76786f;
  --login-subtle: #9b9a92;
  --login-border: rgba(42, 45, 39, 0.1);
  --login-border-strong: rgba(47, 109, 85, 0.24);
  --login-brand: #14967f;
  --login-brand-deep: #0f806d;
  --login-brand-soft: #e4f3ef;
  --login-amber: #b97935;
  --login-blue: #587dc7;

  position: relative;
  min-height: 100vh;
  overflow: hidden;
  background:
    linear-gradient(105deg, rgba(224, 242, 237, 0.9) 0%, rgba(249, 248, 243, 0.96) 42%, rgba(239, 235, 226, 0.94) 100%),
    var(--login-bg);
  color: var(--login-ink);
  font-family: var(--font-sans);
}

.ambient-grid {
  position: fixed;
  inset: 0;
  pointer-events: none;
  background:
    linear-gradient(90deg, rgba(255, 255, 255, 0.74), rgba(255, 255, 255, 0.1) 46%, rgba(255, 255, 255, 0.38)),
    repeating-linear-gradient(90deg, rgba(31, 35, 32, 0.028) 0 1px, transparent 1px 96px);
  opacity: 0.9;
}

.login-shell {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(420px, 520px);
  align-items: center;
  gap: 84px;
  width: min(1280px, calc(100% - 96px));
  min-height: 100vh;
  margin: 0 auto;
  padding: 64px 0;
}

.brand-panel {
  display: grid;
  gap: 24px;
  min-width: 0;
}

.brand-mark-wrap {
  display: flex;
  align-items: center;
  gap: 16px;
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 18px;
  background: #20231f;
  color: #fffefa;
  font-family: "Times New Roman", "Songti SC", serif;
  font-size: 22px;
  font-weight: 800;
  box-shadow: 0 18px 40px rgba(31, 35, 32, 0.14);
}

.brand-line {
  width: 92px;
  height: 1px;
  background: linear-gradient(90deg, rgba(20, 150, 127, 0.58), transparent);
}

.eyebrow {
  margin: 12px 0 -4px;
  color: var(--login-brand-deep);
  font-size: 13px;
  font-weight: 800;
  letter-spacing: 0;
}

h1,
h2,
h3,
p {
  margin: 0;
}

.brand-panel h1 {
  max-width: 730px;
  color: #1f211d;
  font-family: "Songti SC", "STSong", "Noto Serif CJK SC", "Microsoft YaHei", serif;
  font-size: 64px;
  font-weight: 900;
  line-height: 1.08;
  letter-spacing: 0;
}

.lead {
  max-width: 650px;
  color: var(--login-muted);
  font-size: 17px;
  line-height: 1.95;
}

.capability-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  width: min(760px, 100%);
  margin-top: 14px;
}

.capability-card {
  display: grid;
  grid-template-columns: 34px 1fr;
  gap: 8px 12px;
  min-height: 112px;
  border: 1px solid rgba(42, 45, 39, 0.08);
  border-radius: 14px;
  background: rgba(255, 254, 250, 0.78);
  padding: 16px;
  box-shadow: 0 18px 42px rgba(44, 42, 35, 0.06);
}

.capability-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--login-brand-soft);
  color: var(--login-brand-deep);
}

.capability-card strong {
  align-self: center;
  min-width: 0;
  color: var(--login-ink);
  font-size: 16px;
  font-weight: 850;
  line-height: 1.35;
}

.capability-card span:last-child {
  grid-column: 2;
  color: var(--login-muted);
  font-size: 13px;
  line-height: 1.6;
}

.auth-card {
  position: relative;
  display: grid;
  gap: 24px;
  width: 100%;
  border: 1px solid rgba(255, 255, 255, 0.74);
  border-radius: 30px;
  background: var(--login-surface);
  padding: 48px 40px 34px;
  box-shadow:
    0 34px 80px rgba(44, 42, 35, 0.13),
    inset 0 0 0 1px rgba(42, 45, 39, 0.04);
  backdrop-filter: blur(18px);
}

.auth-card::before {
  content: "";
  position: absolute;
  inset: 18px;
  z-index: -1;
  border-radius: 24px;
  border: 1px solid rgba(20, 150, 127, 0.08);
}

.card-head {
  display: grid;
  grid-template-columns: 56px 1fr;
  gap: 16px;
  align-items: center;
}

.card-symbol {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: #e4f3ef;
  color: var(--login-brand-deep);
}

.card-head h2 {
  color: var(--login-ink);
  font-family: "Songti SC", "STSong", "Noto Serif CJK SC", "Microsoft YaHei", serif;
  font-size: 29px;
  font-weight: 900;
  line-height: 1.25;
}

.card-head p {
  margin-top: 4px;
  color: var(--login-muted);
  font-size: 14px;
}

.tab-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border-bottom: 1px solid rgba(42, 45, 39, 0.1);
}

.tab-button {
  position: relative;
  height: 48px;
  border: 0;
  background: transparent;
  color: var(--login-muted);
  font-size: 15px;
  font-weight: 750;
}

.tab-button::after {
  content: "";
  position: absolute;
  right: 8px;
  bottom: -1px;
  left: 8px;
  height: 2px;
  border-radius: 999px;
  background: transparent;
}

.tab-button.active {
  color: var(--login-brand-deep);
}

.tab-button.active::after {
  background: var(--login-brand);
}

.login-form,
.access-panel {
  display: grid;
  gap: 18px;
}

.field-block {
  display: grid;
  gap: 8px;
}

.field-title {
  color: #585b54;
  font-size: 13px;
  font-weight: 750;
}

.input-shell {
  display: grid;
  grid-template-columns: 20px 1fr auto;
  align-items: center;
  gap: 10px;
  height: 58px;
  border: 1px solid rgba(42, 45, 39, 0.12);
  border-radius: 13px;
  background: #fffefa;
  color: #b4b8b1;
  padding: 0 14px 0 16px;
  box-shadow: 0 8px 22px rgba(44, 42, 35, 0.035);
}

.input-shell:focus-within {
  border-color: rgba(20, 150, 127, 0.58);
  box-shadow:
    0 0 0 4px rgba(20, 150, 127, 0.1),
    0 14px 30px rgba(44, 42, 35, 0.08);
}

.input-shell input {
  min-width: 0;
  width: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--login-ink);
  font-size: 15px;
}

.input-shell input::placeholder {
  color: #b3b5ae;
}

.icon-button {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #8a8d86;
}

.icon-button:hover {
  background: #f1efe8;
  color: var(--login-ink);
}

.form-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: var(--login-subtle);
  font-size: 13px;
}

.form-meta button {
  border: 0;
  background: transparent;
  color: var(--login-brand-deep);
  font-weight: 750;
  padding: 0;
}

.primary-action,
.secondary-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 58px;
  border-radius: 13px;
  font-weight: 850;
}

.primary-action {
  gap: 10px;
  border: 0;
  background: var(--login-brand);
  color: #fffefa;
  box-shadow: 0 16px 34px rgba(20, 150, 127, 0.22);
}

.primary-action:hover:not(:disabled) {
  background: var(--login-brand-deep);
  transform: translateY(-1px);
  box-shadow: 0 20px 42px rgba(20, 150, 127, 0.28);
}

.primary-action:disabled {
  background: #b8cec7;
  color: rgba(255, 254, 250, 0.86);
  box-shadow: none;
}

.secondary-action {
  border: 1px solid rgba(42, 45, 39, 0.1);
  background: rgba(255, 254, 250, 0.68);
  color: #6f746d;
}

.secondary-action:hover {
  border-color: rgba(20, 150, 127, 0.28);
  color: var(--login-brand-deep);
}

.access-panel {
  border: 1px solid rgba(42, 45, 39, 0.08);
  border-radius: 18px;
  background: rgba(255, 254, 250, 0.72);
  padding: 22px;
}

.access-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: #edf1f7;
  color: var(--login-blue);
}

.access-panel h3 {
  color: var(--login-ink);
  font-size: 20px;
  font-weight: 850;
}

.access-panel p {
  color: var(--login-muted);
  font-size: 14px;
  line-height: 1.75;
}

.trust-strip {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  padding-top: 2px;
  color: var(--login-subtle);
  font-size: 12px;
}

.trust-strip span {
  display: inline-flex;
  align-items: center;
  min-height: 25px;
  border: 1px solid rgba(42, 45, 39, 0.08);
  border-radius: 999px;
  background: rgba(255, 254, 250, 0.58);
  padding: 0 10px;
}

@media (max-width: 1180px) {
  .login-shell {
    grid-template-columns: 1fr;
    gap: 42px;
    width: min(760px, calc(100% - 48px));
    padding: 48px 0;
  }

  .brand-panel h1 {
    font-size: 52px;
  }

  .auth-card {
    padding: 40px 34px 30px;
  }
}

@media (max-width: 720px) {
  .login-page {
    overflow: auto;
  }

  .login-shell {
    width: min(100% - 28px, 560px);
    gap: 28px;
    min-height: auto;
    padding: 30px 0;
  }

  .brand-panel {
    gap: 16px;
  }

  .brand-mark {
    width: 54px;
    height: 54px;
    border-radius: 15px;
    font-size: 19px;
  }

  .brand-panel h1 {
    font-size: 38px;
    line-height: 1.16;
  }

  .lead {
    font-size: 15px;
    line-height: 1.8;
  }

  .capability-grid {
    grid-template-columns: 1fr;
  }

  .capability-card {
    min-height: 90px;
  }

  .auth-card {
    border-radius: 22px;
    padding: 28px 20px 24px;
  }

  .card-head {
    grid-template-columns: 46px 1fr;
    gap: 12px;
  }

  .card-symbol {
    width: 44px;
    height: 44px;
    border-radius: 13px;
  }

  .card-head h2 {
    font-size: 25px;
  }

  .input-shell {
    height: 54px;
  }
}
</style>
