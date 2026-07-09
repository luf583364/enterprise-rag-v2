<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  Building2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Clock3,
  Database,
  FileText,
  Info,
  Layers3,
  Maximize2,
  MessageCircle,
  MessageSquare,
  PackageCheck,
  SendHorizontal,
  ShieldAlert,
  TriangleAlert,
} from "@lucide/vue";

import { getOverview } from "@/modules/console/api";
import type { OverviewPayload } from "@/modules/console/api/types";

const router = useRouter();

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

const quickCommands = [
  { label: "销售数据查询", icon: Database },
  { label: "产品手册问答", icon: BookOpen },
  { label: "制度政策解读", icon: TriangleAlert },
  { label: "报表生成", icon: BarChart3 },
];

const featureCards = [
  {
    title: "智能问答",
    desc: "基于企业知识库的智能问答\n快速获取准确的答案与建议",
    icon: MessageCircle,
    tone: "green",
    to: "/qa",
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
    to: "/qa",
  },
  {
    title: "运行观测",
    desc: "监控系统运行状态\n追踪模型与检索表现",
    icon: Activity,
    tone: "purple",
    to: "/admin/overview",
  },
];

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
    { label: "知识库数量", value: kbCount > 0 ? String(kbCount) : "—", delta: "", icon: Layers3, tone: "green" },
    { label: "文件数", value: kbCount > 0 ? String(fileCount) : "—", delta: "", icon: FileText, tone: "blue" },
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
    { label: "待审核 Bad Case", value: badcase?.value ?? "0", delta: "", icon: ShieldAlert, tone: "red" },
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

const recentSessions = [
  { title: "上季度产品线销售趋势如何？", desc: "查询 2024 年 Q1 各产品线的销售额、同比与环比...", time: "10:23", icon: MessageCircle, tone: "green" },
  { title: "如何申请新增供应商？", desc: "查询供应商准入流程与所需材料清单", time: "昨天 16:45", icon: FileText, tone: "blue" },
  { title: "公司差旅报销政策有哪些要点？", desc: "差旅标准、报销范围及注意事项", time: "昨天 09:12", icon: FileText, tone: "orange" },
];

const recentKbs = [
  { name: "产品手册库", desc: "文档数 128  |  最后更新 2024-05-20 14:30", icon: BookOpen, tone: "green" },
  { name: "销售数据知识库", desc: "文档数 86  |  最后更新 2024-05-20 10:15", icon: BarChart3, tone: "blue" },
  { name: "制度文档库", desc: "文档数 54  |  最后更新 2024-05-19 17:22", icon: Building2, tone: "orange" },
];

const systemItems = [
  { title: "模型服务正常", desc: "大模型服务运行正常", value: "正常", tone: "green", icon: PackageCheck },
  { title: "向量检索正常", desc: "检索服务运行正常", value: "正常", tone: "green", icon: PackageCheck },
  { title: "待处理质量问题", desc: "6 条 Bad Case 待审核", value: "6 条", tone: "orange", icon: TriangleAlert },
  { title: "知识库待启用", desc: "1 个知识库待发布启用", value: "1 个", tone: "blue", icon: Info },
];

function navigateTo(path: string): void {
  void router.push(path);
}
</script>

<template>
  <section class="home-dashboard">
    <header class="home-topbar">
      <div />
      <div class="top-actions" aria-label="首页工具">
        <button class="icon-action has-badge" type="button" title="通知">
          <Bell :size="21" />
          <span>6</span>
        </button>
        <button class="icon-action" type="button" title="帮助">
          <CircleHelp :size="21" />
        </button>
        <button class="icon-action" type="button" title="全屏">
          <Maximize2 :size="20" />
        </button>
      </div>
    </header>

    <div class="home-content">
      <section class="welcome-block">
        <h1>您好，Admin <span aria-hidden="true">👋</span></h1>
        <p>欢迎使用企业智能知识助手，基于企业知识与大模型能力，助力高效问答与经营分析。</p>
      </section>

      <section class="ask-panel" aria-label="快速提问">
        <div class="ask-placeholder">
          <MessageSquare :size="18" />
          <span>请输入问题或使用快捷指令，例如：查询上季度销售趋势</span>
        </div>
        <div class="ask-footer">
          <div class="command-row">
            <button v-for="item in quickCommands" :key="item.label" class="command-chip" type="button">
              <component :is="item.icon" :size="15" />
              <span>{{ item.label }}</span>
            </button>
          </div>
          <button class="send-btn" type="button" @click="navigateTo('/qa')">
            <SendHorizontal :size="15" />
            <span>回车 发送</span>
          </button>
        </div>
      </section>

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
          <button class="ghost-filter" type="button">
            <span>今日</span>
            <ChevronDown :size="14" />
          </button>
        </div>
        <div class="kpi-grid">
          <article v-for="item in kpis" :key="item.label" class="kpi-card" :class="`tone-${item.tone}`">
            <span class="kpi-icon"><component :is="item.icon" :size="32" /></span>
            <div>
              <span class="kpi-label">{{ item.label }}</span>
              <strong>{{ item.value }}</strong>
              <small>{{ item.delta }}</small>
            </div>
          </article>
        </div>
      </section>

      <section class="bottom-grid">
        <article class="list-card">
          <div class="section-head compact">
            <h2>最近会话</h2>
            <button class="text-link" type="button" @click="navigateTo('/dialogue')">查看更多</button>
          </div>
          <div class="list-stack">
            <button v-for="item in recentSessions" :key="item.title" class="list-row" type="button" @click="navigateTo('/qa')">
              <span class="row-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="21" /></span>
              <span class="row-copy">
                <strong>{{ item.title }}</strong>
                <small>{{ item.desc }}</small>
              </span>
              <time>{{ item.time }}</time>
            </button>
          </div>
          <button class="card-bottom-link" type="button" @click="navigateTo('/dialogue')">
            查看全部会话 <ChevronRight :size="15" />
          </button>
        </article>

        <article class="list-card">
          <div class="section-head compact">
            <h2>最近访问知识库</h2>
            <button class="text-link arrow-link" type="button" @click="navigateTo('/knowledge')">
              查看更多 <ChevronRight :size="13" />
            </button>
          </div>
          <div class="list-stack">
            <button v-for="item in recentKbs" :key="item.name" class="list-row kb-row" type="button" @click="navigateTo('/knowledge')">
              <span class="row-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="21" /></span>
              <span class="row-copy">
                <strong>{{ item.name }}</strong>
                <small>{{ item.desc }}</small>
              </span>
            </button>
          </div>
          <button class="card-bottom-link" type="button" @click="navigateTo('/knowledge')">
            查看全部知识库 <ChevronRight :size="15" />
          </button>
        </article>

        <article class="list-card status-card">
          <div class="section-head compact">
            <h2>系统状态 / 待处理事项</h2>
            <button class="text-link" type="button" @click="navigateTo('/admin/overview')">查看全部</button>
          </div>
          <div class="status-stack">
            <button v-for="item in systemItems" :key="item.title" class="status-row" type="button" @click="navigateTo('/admin/overview')">
              <span class="status-icon" :class="`tone-${item.tone}`"><component :is="item.icon" :size="20" /></span>
              <span class="row-copy">
                <strong>{{ item.title }}</strong>
                <small>{{ item.desc }}</small>
              </span>
              <span class="status-value" :class="`tone-${item.tone}`">{{ item.value }}</span>
              <ChevronRight class="muted-chevron" :size="16" />
            </button>
          </div>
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
  gap: 24px;
}

.icon-action {
  position: relative;
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border: 0;
  background: transparent;
  color: #151716;
  padding: 0;
}

.icon-action span {
  position: absolute;
  top: -8px;
  right: -8px;
  display: grid;
  place-items: center;
  min-width: 16px;
  height: 16px;
  border-radius: 9999px;
  background: #db4b4b;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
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

.ask-placeholder {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 27px;
  color: #a4a6a0;
  font-size: 14px;
}

.ask-placeholder svg {
  color: #b7bab4;
}

.ask-footer {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  margin-top: 16px;
}

.command-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.command-chip,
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

.command-chip {
  gap: 7px;
  height: 32px;
  border-radius: 8px;
  padding: 0 13px;
}

.command-chip svg {
  color: #60655f;
}

.send-btn {
  gap: 8px;
  height: 38px;
  min-width: 112px;
  border-radius: 8px;
  color: #aaaea8;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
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
  transition: transform 0.2s ease, box-shadow 0.2s ease;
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
