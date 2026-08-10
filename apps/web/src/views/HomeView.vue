<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  Activity,
  BarChart3,
  BookOpen,
  ChevronRight,
  Clock3,
  Database,
  FileText,
  Info,
  Layers3,
  MessageCircle,
  MessageSquare,
  PackageCheck,
  SendHorizontal,
  ShieldAlert,
  TriangleAlert,
} from "@lucide/vue";

import WorkspaceIdentityActions from "@/components/WorkspaceIdentityActions.vue";
import { getOverview } from "@/modules/console/api";
import type { OverviewPayload } from "@/modules/console/api/types";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";

const router = useRouter();
const auth = useAuthStore();
const sessions = useSessionsStore();
const quickQuestion = ref("");

// 系统概览 KPIs are driven by the real /api/admin/overview payload; the static
// list below is the graceful fallback when the endpoint is unreachable (no API
// key / not authorized), so the dashboard still renders.
const overview = ref<OverviewPayload | null>(null);

onMounted(() => {
  void loadOverview();
});

async function loadOverview(): Promise<void> {
  try {
    overview.value = await getOverview();
  } catch {
    overview.value = null;
  }
}

const featureCards = computed(() =>
  [
    {
      title: "智能对话",
      desc: "统一访问企业知识与经营数据\n自动选择合适的处理引擎",
      icon: MessageCircle,
      tone: "green",
      to: "/dialogue",
    },
    {
      title: "知识库管理",
      desc: "管理企业知识资产\n构建与维护知识库体系",
      icon: BookOpen,
      tone: "blue",
      to: "/knowledge",
    },
    {
      title: "业务数据查询",
      desc: "连接业务数据源\n进行多维查询与分析",
      icon: Database,
      tone: "orange",
      to: "/dialogue",
    },
    {
      title: "运行观测",
      desc: "监控系统运行状态\n追踪模型与检索表现",
      icon: Activity,
      tone: "purple",
      to: "/admin/overview",
      requiresAdmin: true,
    },
  ].filter((card) => !card.requiresAdmin || auth.isAdmin),
);

const fallbackKpis = [
  { label: "知识库数量", value: "—", delta: "", icon: Layers3, tone: "green" },
  { label: "文件数", value: "—", delta: "", icon: FileText, tone: "blue" },
  { label: "今日问答量", value: "—", delta: "", icon: MessageCircle, tone: "orange" },
  { label: "平均响应时间", value: "—", delta: "", icon: Clock3, tone: "purple" },
  { label: "待审核 Bad Case", value: "—", delta: "", icon: ShieldAlert, tone: "red" },
];

const kpis = computed(() => {
  const data = overview.value;
  if (!data) {
    return fallbackKpis;
  }
  const trend = data.trend;
  const today = trend[trend.length - 1];
  const prev = trend.length > 1 ? trend[trend.length - 2] : undefined;
  const kbCount = data.kbHealth.length;
  const fileCount = data.kbHealth.reduce((sum, kb) => sum + kb.fileCount, 0);
  const badcase = data.metrics.find((metric) => metric.id === "badcase");
  return [
    {
      label: "知识库数量",
      value: kbCount > 0 ? String(kbCount) : "—",
      delta: "",
      icon: Layers3,
      tone: "green",
    },
    {
      label: "文件数",
      value: kbCount > 0 ? String(fileCount) : "—",
      delta: "",
      icon: FileText,
      tone: "blue",
    },
    {
      label: "今日问答量",
      value: String(today?.requests ?? 0),
      delta: countDelta(today?.requests ?? 0, prev?.requests),
      icon: MessageCircle,
      tone: "orange",
    },
    {
      label: "平均响应时间",
      value: formatSeconds(today?.avg ?? 0),
      delta: secondsDelta(today?.avg ?? 0, prev?.avg),
      icon: Clock3,
      tone: "purple",
    },
    {
      label: "待审核 Bad Case",
      value: badcase?.value ?? "0",
      delta: "",
      icon: ShieldAlert,
      tone: "red",
    },
  ];
});

function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)}s`;
}

function countDelta(current: number, previous?: number): string {
  if (previous === undefined) {
    return "";
  }
  const diff = current - previous;
  if (diff === 0) {
    return "较昨日 持平";
  }
  return `较昨日 ${diff > 0 ? "↑" : "↓"} ${Math.abs(diff)}`;
}

function secondsDelta(currentMs: number, previousMs?: number): string {
  if (previousMs === undefined) {
    return "";
  }
  const diff = (currentMs - previousMs) / 1000;
  if (Math.abs(diff) < 0.05) {
    return "较昨日 持平";
  }
  return `较昨日 ${diff > 0 ? "↑" : "↓"} ${Math.abs(diff).toFixed(1)}s`;
}

const displayName = computed(() => auth.user?.display_name || auth.user?.username || "用户");

const recentSessions = computed(() =>
  sessions
    .sessionsByType("dialogue")
    .filter((session) => new Date(session.createdAt).getTime() > 0)
    .slice(0, 3)
    .map((session, index) => ({
      ...session,
      desc: "智能对话会话",
      time: formatSessionTime(session.createdAt),
      icon: index === 0 ? MessageCircle : FileText,
      tone: index === 0 ? "green" : "blue",
    })),
);

const recentKbs = computed(() =>
  (overview.value?.kbHealth ?? []).slice(0, 3).map((kb, index) => ({
    ...kb,
    desc: `${kb.fileCount} 个文件 · ${kb.indexNote || "暂无索引说明"}`,
    icon: index === 0 ? BookOpen : BarChart3,
    tone:
      kb.canQuery || ["ready", "partial_ready", "stale", "healthy"].includes(kb.status)
        ? "green"
        : ["indexing"].includes(kb.status)
          ? "blue"
          : "orange",
  })),
);

const systemItems = computed(() => {
  const data = overview.value;
  if (!data) return [];

  const healthyCount = data.kbHealth.filter(
    (item) => item.canQuery || ["ready", "partial_ready", "stale", "healthy"].includes(item.status),
  ).length;
  const indexedCount = data.kbHealth.length;
  const pendingCount = data.pendingBadCases.length;
  const requestCount = data.trend.reduce((sum, item) => sum + item.requests, 0);
  const healthTone = healthyCount === indexedCount ? "green" : indexedCount ? "orange" : "blue";

  return [
    {
      title: "知识库索引状态",
      desc: indexedCount
        ? `${healthyCount}/${indexedCount} 个知识库索引健康`
        : "当前没有可展示的知识库索引",
      value: indexedCount ? `${healthyCount}/${indexedCount}` : "—",
      tone: healthTone,
      icon: healthyCount === indexedCount && indexedCount ? PackageCheck : Info,
    },
    {
      title: "待处理 Bad Case",
      desc: pendingCount ? "需要人工复核后才能进入优化闭环" : "当前没有待处理的 Bad Case",
      value: `${pendingCount} 条`,
      tone: pendingCount ? "orange" : "green",
      icon: pendingCount ? TriangleAlert : PackageCheck,
    },
    {
      title: "近 7 日请求",
      desc: "基于已记录的运行 Trace 统计",
      value: `${requestCount} 次`,
      tone: "blue",
      icon: Activity,
    },
  ];
});

function formatSessionTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  return date.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function navigateTo(path: string): void {
  void router.push(path);
}

function openDialogue(question = quickQuestion.value): void {
  const query = question.trim();
  void router.push({
    path: "/dialogue",
    query: query ? { q: query } : undefined,
  });
}
</script>

<template>
  <section class="home-dashboard">
    <header class="home-topbar">
      <div />
      <div class="top-actions" aria-label="首页工具">
        <span class="live-source">运行数据</span>
        <WorkspaceIdentityActions />
      </div>
    </header>

    <div class="home-content">
      <section class="welcome-block">
        <h1>您好，{{ displayName }} <span aria-hidden="true">👋</span></h1>
        <p>欢迎使用企业智能知识助手，基于企业知识与大模型能力，助力高效问答与经营分析。</p>
      </section>

      <form class="ask-panel" aria-label="快速提问" @submit.prevent="openDialogue()">
        <label class="ask-field">
          <MessageSquare :size="18" />
          <textarea
            v-model="quickQuestion"
            rows="1"
            placeholder="输入问题后将在智能对话中处理，例如：查询上季度销售趋势"
            aria-label="输入问题"
            @keydown.enter.exact.prevent="openDialogue()"
          />
        </label>
        <div class="ask-footer">
          <div class="ask-status">
            <span v-if="overview">统计数据来自当前登录账号可访问的运行记录。</span>
            <span v-else>运行统计暂不可用；仍可进入智能对话发起问题。</span>
          </div>
          <button class="send-btn" type="submit">
            <SendHorizontal :size="15" />
            <span>进入对话</span>
          </button>
        </div>
      </form>

      <section class="feature-grid" aria-label="核心功能">
        <button
          v-for="card in featureCards"
          :key="card.title"
          class="feature-card"
          :class="`tone-${card.tone}`"
          type="button"
          @click="navigateTo(card.to)"
        >
          <span class="feature-icon"><component :is="card.icon" :size="34" /></span>
          <span class="feature-copy">
            <strong>{{ card.title }}</strong>
            <span>{{ card.desc }}</span>
          </span>
          <span class="card-arrow"><ChevronRight :size="20" /></span>
        </button>
      </section>

      <section class="system-card">
        <div class="section-head">
          <h2>系统概览</h2>
          <span class="section-note">近 7 日运行记录</span>
        </div>
        <div class="kpi-grid">
          <article
            v-for="item in kpis"
            :key="item.label"
            class="kpi-card"
            :class="`tone-${item.tone}`"
          >
            <span class="kpi-icon"><component :is="item.icon" :size="32" /></span>
            <div>
              <span class="kpi-label">{{ item.label }}</span>
              <strong>{{ item.value }}</strong>
              <small>{{ item.delta }}</small>
            </div>
          </article>
        </div>
      </section>

      <section class="bottom-grid" :class="{ 'two-column': !auth.isAdmin }">
        <article class="list-card">
          <div class="section-head compact">
            <h2>最近会话</h2>
            <button class="text-link" type="button" @click="navigateTo('/dialogue')">
              查看更多
            </button>
          </div>
          <div v-if="recentSessions.length" class="list-stack">
            <button
              v-for="item in recentSessions"
              :key="item.id"
              class="list-row"
              type="button"
              @click="navigateTo('/dialogue')"
            >
              <span class="row-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="21" /></span>
              <span class="row-copy">
                <strong>{{ item.title }}</strong>
                <small>{{ item.desc }}</small>
              </span>
              <time>{{ item.time }}</time>
            </button>
          </div>
          <p v-else class="empty-list">还没有可展示的真实会话记录。</p>
          <button class="card-bottom-link" type="button" @click="navigateTo('/dialogue')">
            查看全部会话 <ChevronRight :size="15" />
          </button>
        </article>

        <article class="list-card">
          <div class="section-head compact">
            <h2>已接入知识库</h2>
            <button class="text-link arrow-link" type="button" @click="navigateTo('/knowledge')">
              查看更多 <ChevronRight :size="13" />
            </button>
          </div>
          <div v-if="recentKbs.length" class="list-stack">
            <button
              v-for="item in recentKbs"
              :key="item.name"
              class="list-row kb-row"
              type="button"
              @click="navigateTo('/knowledge')"
            >
              <span class="row-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="21" /></span>
              <span class="row-copy">
                <strong>{{ item.name }}</strong>
                <small>{{ item.desc }}</small>
              </span>
            </button>
          </div>
          <p v-else class="empty-list">暂无可展示的知识库运行数据。</p>
          <button class="card-bottom-link" type="button" @click="navigateTo('/knowledge')">
            查看全部知识库 <ChevronRight :size="15" />
          </button>
        </article>

        <article v-if="auth.isAdmin" class="list-card status-card">
          <div class="section-head compact">
            <h2>系统状态 / 待处理事项</h2>
            <button class="text-link" type="button" @click="navigateTo('/admin/overview')">
              查看全部
            </button>
          </div>
          <div v-if="systemItems.length" class="status-stack">
            <button
              v-for="item in systemItems"
              :key="item.title"
              class="status-row"
              type="button"
              @click="navigateTo('/admin/overview')"
            >
              <span class="status-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="20" /></span>
              <span class="row-copy">
                <strong>{{ item.title }}</strong>
                <small>{{ item.desc }}</small>
              </span>
              <span class="status-value" :class="`tone-${item.tone}`">{{ item.value }}</span>
              <ChevronRight class="muted-chevron" :size="16" />
            </button>
          </div>
          <p v-else class="empty-list">运行状态暂不可用，请检查后端服务和登录权限。</p>
        </article>
      </section>
    </div>
  </section>
</template>

<style scoped>
.home-dashboard {
  --dashboard-bg: #f7f5ef;
  --dashboard-surface: #fffefa;
  --dashboard-text-primary: #20231f;
  --dashboard-text-secondary: #6f746d;
  --dashboard-text-muted: #9b9a92;
  --dashboard-border: #ebe6dd;
  --dashboard-border-strong: #e1ddd3;
  --dashboard-shadow: 0 4px 18px rgba(36, 35, 31, 0.035);
  --dashboard-shadow-card: 0 8px 24px rgba(36, 35, 31, 0.055);
  --dashboard-primary: #2f6d55;
  --dashboard-success: #2f8d63;
  --dashboard-warning: #d67c2f;
  --dashboard-danger: #d85f66;
  --dashboard-info: #587dc7;
  --dashboard-purple: #7f69d8;

  min-height: 100vh;
  background: var(--dashboard-bg);
  color: var(--dashboard-text-primary);
  font-family: var(--font-sans);
}

.home-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 60px;
  border-bottom: 1px solid var(--dashboard-border);
  background: rgba(255, 253, 248, 0.9);
  padding: 0 28px;
}

.top-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}

.live-source {
  color: var(--dashboard-primary);
  font-size: 12px;
  font-weight: 750;
}

.home-content {
  box-sizing: border-box;
  width: 100%;
  display: grid;
  grid-template-rows: auto;
  gap: 14px;
  margin: 0;
  padding: var(--workspace-pad-y) var(--workspace-pad-x) 56px;
}

.welcome-block {
  display: grid;
  gap: 6px;
  margin-bottom: 0;
}

.welcome-block h1 {
  margin: 0;
  color: var(--dashboard-text-primary);
  font-size: 30px;
  line-height: 1.2;
  font-weight: 800;
  letter-spacing: 0;
}

.welcome-block p {
  margin: 0;
  color: var(--dashboard-text-secondary);
  font-size: 14px;
  line-height: 1.6;
}

.ask-panel,
.feature-card,
.system-card,
.list-card {
  border: 1px solid var(--dashboard-border-strong);
  background: var(--dashboard-surface);
  box-shadow: var(--dashboard-shadow);
}

.ask-panel {
  min-height: 105px;
  border-radius: 13px;
  padding: 15px 18px;
  margin-bottom: 0;
}

.ask-field {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 27px;
  color: #a4a6a0;
}

.ask-field svg {
  flex: none;
  color: #b7bab4;
}

.ask-field textarea {
  width: 100%;
  min-height: 27px;
  resize: vertical;
  color: var(--dashboard-text-primary);
  background: transparent;
  border: 0;
  outline: 0;
  font: inherit;
  font-size: 14px;
  line-height: 1.6;
}

.ask-field textarea::placeholder {
  color: #a4a6a0;
  opacity: 1;
}

.ask-footer {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  margin-top: 16px;
}

.send-btn,
.ghost-filter {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--dashboard-border-strong);
  background: var(--dashboard-surface);
  color: #454842;
  font-size: 13px;
  font-weight: 650;
}

.send-btn {
  gap: 8px;
  height: 38px;
  min-width: 112px;
  border-radius: 8px;
  color: var(--dashboard-primary);
  cursor: pointer;
}

.ask-status {
  color: var(--dashboard-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 18px;
  margin-bottom: 0;
}

.feature-card {
  position: relative;
  display: grid;
  grid-template-columns: 58px 1fr;
  gap: 14px;
  min-height: 149px;
  border-radius: 13px;
  padding: 24px 42px 22px 20px;
  text-align: left;
  overflow: hidden;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease,
    border-color 0.2s ease,
    background 0.2s ease;
}

.feature-card::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: linear-gradient(135deg, rgba(47, 109, 85, 0.08), transparent 42%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.feature-card:hover,
.feature-card:focus-visible {
  transform: translateY(-6px);
  border-color: rgba(47, 118, 109, 0.42);
  background: #fffefa;
  box-shadow: 0 18px 40px rgba(36, 35, 31, 0.13);
  outline: none;
}

.feature-card:hover::before,
.feature-card:focus-visible::before {
  opacity: 1;
}

.feature-card:active {
  transform: translateY(-2px);
  box-shadow: 0 10px 22px rgba(36, 35, 31, 0.1);
}

.feature-icon {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 9999px;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease,
    background-color 0.2s ease;
}

.feature-card:hover .feature-icon,
.feature-card:focus-visible .feature-icon {
  transform: scale(1.08);
  box-shadow: 0 10px 24px rgba(36, 35, 31, 0.12);
}

.feature-copy {
  display: grid;
  align-content: center;
  gap: 7px;
  min-width: 0;
}

.feature-copy strong {
  color: var(--dashboard-text-primary);
  font-size: 17px;
  font-weight: 800;
  line-height: 1.35;
}

.feature-copy span {
  white-space: pre-line;
  color: var(--dashboard-text-secondary);
  font-size: 13px;
  line-height: 1.65;
}

.card-arrow {
  position: absolute;
  right: 20px;
  bottom: 18px;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 1px solid #d6d9d3;
  border-radius: 9999px;
  color: #6e736d;
  background: #fffefa;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    color 0.2s ease,
    background-color 0.2s ease;
}

.feature-card:hover .card-arrow,
.feature-card:focus-visible .card-arrow {
  transform: translateX(5px);
  border-color: rgba(47, 109, 85, 0.34);
  background: var(--dashboard-primary);
  color: #fff;
}

.tone-green .feature-icon,
.kpi-card.tone-green .kpi-icon {
  background: #e3f1eb;
  color: var(--dashboard-primary);
}

.tone-blue .feature-icon,
.kpi-card.tone-blue .kpi-icon {
  background: #e9eef8;
  color: var(--dashboard-info);
}

.tone-orange .feature-icon,
.kpi-card.tone-orange .kpi-icon {
  background: #fbecdc;
  color: var(--dashboard-warning);
}

.tone-purple .feature-icon,
.kpi-card.tone-purple .kpi-icon {
  background: #ece8f8;
  color: var(--dashboard-purple);
}

.kpi-card.tone-red .kpi-icon {
  background: #fae6e8;
  color: var(--dashboard-danger);
}

.system-card {
  border-radius: 13px;
  padding: 12px 16px;
  margin-bottom: 0;
}

.system-card .section-head {
  margin-bottom: 5px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}

.section-head h2 {
  margin: 0;
  color: var(--dashboard-text-primary);
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0;
}

.section-note {
  color: var(--dashboard-text-secondary);
  font-size: 12px;
}

.ghost-filter {
  gap: 8px;
  height: 32px;
  min-width: 76px;
  border-radius: 8px;
  color: #7b8079;
  font-size: 13px;
  font-weight: 500;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 15px;
}

.kpi-card {
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: 0;
  height: 90px;
  border: 1px solid var(--dashboard-border-strong);
  border-radius: 12px;
  background: var(--dashboard-surface);
  padding: 10px 22px;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease,
    border-color 0.2s ease,
    background 0.2s ease;
}

.kpi-card:hover,
.kpi-card:focus-within {
  transform: translateY(-4px);
  border-color: rgba(47, 118, 109, 0.35);
  background: #fffefa;
  box-shadow: 0 14px 30px rgba(36, 35, 31, 0.11);
}

.kpi-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 9999px;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease;
}

.kpi-card:hover .kpi-icon,
.kpi-card:focus-within .kpi-icon {
  transform: scale(1.1);
  box-shadow: 0 8px 18px rgba(36, 35, 31, 0.1);
}

.kpi-card div {
  display: grid;
  gap: 2px;
}

.kpi-label {
  color: var(--dashboard-text-secondary);
  font-size: 13px;
}

.kpi-card strong {
  color: var(--dashboard-text-primary);
  font-size: 23px;
  line-height: 1.15;
  font-weight: 800;
}

.kpi-card small {
  color: var(--dashboard-text-secondary);
  font-size: 12px;
}

.kpi-card.tone-green small,
.kpi-card.tone-blue small,
.kpi-card.tone-orange small {
  color: var(--dashboard-primary);
}

.kpi-card.tone-purple small {
  color: var(--dashboard-primary);
}

.kpi-card.tone-red small {
  color: var(--dashboard-danger);
}

.bottom-grid {
  display: grid;
  grid-template-columns: 1.04fr 0.98fr 1.18fr;
  gap: 18px;
  align-items: start;
}

.bottom-grid.two-column {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.list-card {
  min-height: 0;
  border-radius: 13px;
  overflow: hidden;
}

.section-head.compact {
  height: 42px;
  margin: 0;
  border-bottom: 1px solid var(--dashboard-border);
  padding: 0 18px;
}

.text-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: 0;
  background: transparent;
  color: var(--dashboard-text-secondary);
  font-size: 13px;
}

.list-stack,
.status-stack {
  display: grid;
}

.list-stack {
  padding: 10px 18px 0;
}

.empty-list {
  min-height: 118px;
  margin: 0;
  padding: 22px 18px;
  color: var(--dashboard-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}

.list-row,
.status-row {
  display: grid;
  width: 100%;
  border: 0;
  background: transparent;
  text-align: left;
}

.list-row {
  grid-template-columns: 32px 1fr auto;
  gap: 12px;
  align-items: center;
  min-height: 53px;
  color: #343733;
}

.kb-row {
  grid-template-columns: 32px 1fr;
}

.row-icon,
.status-icon {
  display: grid;
  place-items: center;
  width: 25px;
  height: 25px;
  border-radius: 8px;
}

.row-icon.tone-green,
.status-icon.tone-green {
  background: #e3f1eb;
  color: var(--dashboard-primary);
}

.row-icon.tone-blue,
.status-icon.tone-blue {
  background: #e9eef8;
  color: var(--dashboard-info);
}

.row-icon.tone-orange,
.status-icon.tone-orange {
  background: #fbecdc;
  color: var(--dashboard-warning);
}

.row-copy {
  display: grid;
  gap: 4px;
  min-width: 0;
}

.row-copy strong,
.row-copy small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-copy strong {
  color: var(--dashboard-text-primary);
  font-size: 13px;
  font-weight: 750;
}

.row-copy small,
.list-row time {
  color: var(--dashboard-text-secondary);
  font-size: 12px;
}

.card-bottom-link {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  height: 38px;
  border: 0;
  background: transparent;
  color: var(--dashboard-text-secondary);
  font-size: 13px;
}

.status-stack {
  padding: 1px 0 0;
}

.status-row {
  grid-template-columns: 34px 1fr auto 18px;
  align-items: center;
  gap: 10px;
  min-height: 52px;
  border-bottom: 1px solid var(--dashboard-border);
  padding: 0 18px;
}

.status-row:last-child {
  border-bottom: 0;
}

.status-value {
  font-size: 13px;
  font-weight: 750;
}

.status-value.tone-green {
  color: var(--dashboard-primary);
}

.status-value.tone-orange {
  color: var(--dashboard-warning);
}

.status-value.tone-blue {
  color: var(--dashboard-info);
}

.muted-chevron {
  color: #9ba09a;
}

@media (max-width: 1439px) {
  .home-content {
    width: 100%;
    padding: 28px 28px 40px;
  }

  .feature-grid,
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .bottom-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 900px) {
  .home-content {
    width: calc(100vw - 64px - 32px);
  }

  .ask-footer {
    align-items: stretch;
    flex-direction: column;
  }

  .feature-grid,
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}
</style>
