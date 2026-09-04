<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  Activity,
  BookOpen,
  ChevronRight,
  Clock3,
  Database,
  FileText,
  Layers3,
  MessageCircle,
  MessageSquare,
  SendHorizontal,
  ShieldAlert,
} from "@lucide/vue";

import WorkspaceIdentityActions from "@/components/WorkspaceIdentityActions.vue";
import {
  listAccessibleKnowledgeBases,
  type ReadableKnowledgeBase,
} from "@/api/knowledgeBases";
import { getOverview } from "@/modules/console/api";
import type { OverviewPayload } from "@/modules/console/api/types";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import { buildDialoguePersonalization } from "@/utils/dialoguePersonalization";

const router = useRouter();
const auth = useAuthStore();
const sessions = useSessionsStore();
const quickQuestion = ref("");

const canViewRuntime = computed(() => auth.hasCapability("system.runtime.read"));
const canUseAnalytics = computed(() => auth.hasCapability("business.analytics.execute"));
const canUseKnowledge = computed(
  () =>
    auth.hasCapability("knowledge.kb.read") && auth.hasCapability("knowledge.query.execute"),
);
const canManageKnowledge = computed(
  () => auth.hasUsableApiKey && auth.hasCapability("knowledge.kb.manage"),
);
const dialogueGuide = computed(() =>
  buildDialoguePersonalization({
    departmentName: auth.user?.primary_department?.display_name,
    canUseKnowledge: canUseKnowledge.value,
    canUseAnalytics: canUseAnalytics.value,
  }),
);
const exampleQuestions = computed(() => {
  if (canUseKnowledge.value && canUseAnalytics.value) {
    return [
      "上季度销售趋势如何？",
      "公司有哪些常用制度？",
      "产品文档更新了哪些内容？",
      "主要客户合同到期提醒",
    ];
  }
  if (canUseAnalytics.value) {
    return [
      "上季度销售趋势如何？",
      "各地区客户增长情况对比",
      "近 7 天业务指标有什么变化？",
      "主要客户合同到期提醒",
    ];
  }
  if (canUseKnowledge.value) {
    return [
      "公司有哪些常用制度？",
      "请总结已授权知识中的重点内容",
      "查找与当前工作相关的流程说明",
      "知识库中有哪些常见问题？",
    ];
  }
  return ["如何申请开通知识查询权限？"];
});

// Runtime statistics and authorized knowledge are loaded from their respective
// server-side authorization boundaries. The home page never substitutes one
// data source for another when a caller lacks permission.
const overview = ref<OverviewPayload | null>(null);
const overviewLoading = ref(false);
const overviewError = ref("");
const accessibleKnowledgeBases = ref<ReadableKnowledgeBase[]>([]);
const accessibleKnowledgeLoading = ref(false);
const accessibleKnowledgeError = ref("");
const accessibleKnowledgeUnavailableCount = ref(0);
const accessibleKnowledgeCatalogVisibility = ref<"granted" | "platform_manager">("granted");
const accessibleKnowledgeTitle = computed(() =>
  accessibleKnowledgeCatalogVisibility.value === "platform_manager" ? "已发布知识库" : "已授权知识库",
);

onMounted(() => {
  if (canViewRuntime.value) void loadOverview();
  if (canUseKnowledge.value) void loadAccessibleKnowledgeBases();
});

async function loadOverview(): Promise<void> {
  if (!canViewRuntime.value) return;
  overviewLoading.value = true;
  overviewError.value = "";
  try {
    overview.value = await getOverview();
  } catch (caught) {
    overview.value = null;
    overviewError.value = caught instanceof Error ? caught.message : "运行统计暂时无法加载。";
  } finally {
    overviewLoading.value = false;
  }
}

async function loadAccessibleKnowledgeBases(): Promise<void> {
  if (!canUseKnowledge.value) return;
  accessibleKnowledgeLoading.value = true;
  accessibleKnowledgeError.value = "";
  try {
    const catalog = await listAccessibleKnowledgeBases();
    accessibleKnowledgeBases.value = catalog.knowledge_bases;
    accessibleKnowledgeUnavailableCount.value = catalog.unavailable_count;
    accessibleKnowledgeCatalogVisibility.value = catalog.catalog_visibility;
  } catch (caught) {
    accessibleKnowledgeBases.value = [];
    accessibleKnowledgeUnavailableCount.value = 0;
    accessibleKnowledgeCatalogVisibility.value = "granted";
    accessibleKnowledgeError.value =
      caught instanceof Error ? caught.message : "已授权知识库暂时无法加载。";
  } finally {
    accessibleKnowledgeLoading.value = false;
  }
}

const featureCards = computed(() => {
  const cards = [
    {
      title: "智能对话",
      desc: canUseKnowledge.value
        ? canUseAnalytics.value
          ? "问知识、查数据，系统自动选择处理方式"
          : "从当前账号已授权的企业知识开始提问"
        : canUseAnalytics.value
          ? "查询获授权的经营数据并进行分析"
          : "查看当前账号可用的工作能力",
      icon: MessageCircle,
      tone: "green",
      to: "/dialogue",
    },
  ];

  if (canManageKnowledge.value) {
    cards.push({
      title: "知识库管理",
      desc: "管理知识资产、文件与发布版本",
      icon: BookOpen,
      tone: "blue",
      to: "/knowledge",
    });
  } else if (canUseKnowledge.value) {
    cards.push({
      title: "文件解读",
      desc: "上传图片、PDF、Word 或 Excel 文档并提炼内容",
      icon: FileText,
      tone: "blue",
      to: "/dialogue",
    });
  }

  if (canUseAnalytics.value) {
    cards.push({
      title: "业务分析",
      desc: "查询获授权的经营数据并生成分析",
      icon: Database,
      tone: "orange",
      to: "/dialogue",
    });
  }

  if (canViewRuntime.value) {
    cards.push({
      title: "运行观测",
      desc: "查看系统运行、检索与审核状态",
      icon: Activity,
      tone: "purple",
      to: "/admin/overview",
    });
  }

  return cards;
});

const kpis = computed(() => {
  const data = overview.value;
  if (!data) return [];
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
  accessibleKnowledgeBases.value.slice(0, 3).map((kb) => ({
    ...kb,
    desc: `${kb.published_document_count} 个已发布文件 · ${
      accessibleKnowledgeCatalogVisibility.value === "platform_manager"
        ? "管理员全览"
        : knowledgeGrantLabel(kb)
    }`,
    icon: BookOpen,
    tone: "green",
  })),
);

function knowledgeGrantLabel(kb: ReadableKnowledgeBase): string {
  if (kb.grant_sources.includes("organization")) return "全员授权";
  if (kb.grant_sources.includes("direct_user")) return "管理员直接授权";
  if (kb.grant_sources.includes("department")) return "部门授权";
  return "资源授权";
}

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
      <div class="home-context" aria-label="当前页面">
        <strong>企业智能工作台</strong>
        <span>首页</span>
      </div>
      <div class="top-actions" aria-label="首页工具">
        <div class="runtime-status" :class="{ 'is-muted': !overview }" aria-live="polite">
          <span class="runtime-dot" aria-hidden="true" />
          <span class="runtime-copy">
            <strong>{{ overview ? "系统运行正常" : "运行数据暂不可用" }}</strong>
            <small>{{ overview ? "当前账户可访问实时记录" : "可以继续使用智能对话" }}</small>
          </span>
        </div>
        <WorkspaceIdentityActions />
      </div>
    </header>

    <div class="home-content">
      <section class="home-query-stage" aria-label="工作台入口">
        <section class="welcome-block">
          <span class="welcome-kicker">DHE 企业智能工作台</span>
          <h1>您好，{{ displayName }} <span aria-hidden="true">👋</span></h1>
          <p>{{ dialogueGuide.subtitle }}</p>
        </section>

        <form class="ask-panel" aria-label="快速提问" @submit.prevent="openDialogue()">
          <label class="ask-field">
            <MessageSquare :size="18" />
            <textarea
              v-model="quickQuestion"
              rows="1"
              :placeholder="dialogueGuide.placeholder"
              aria-label="输入问题"
              @keydown.enter.exact.prevent="openDialogue()"
            />
          </label>
          <div class="ask-footer">
            <div class="ask-status">
              <span v-if="canViewRuntime && overview">统计数据来自当前登录账号可访问的运行记录。</span>
              <span v-else-if="canViewRuntime">运行统计暂不可用；仍可进入智能对话发起问题。</span>
              <span v-else>{{ dialogueGuide.scopeNote }}</span>
            </div>
            <button class="send-btn" type="submit">
              <SendHorizontal :size="15" />
              <span>进入对话</span>
            </button>
          </div>
          <div class="ask-examples" aria-label="示例问题">
            <span class="ask-examples-label">试试这样问：</span>
            <button
              v-for="question in exampleQuestions"
              :key="question"
              type="button"
              @click="quickQuestion = question"
            >
              {{ question }}
            </button>
          </div>
        </form>
      </section>

      <section class="feature-section" aria-labelledby="feature-section-title">
        <div class="section-head feature-head">
          <h2 id="feature-section-title">常用入口</h2>
          <span class="section-note">按当前账号权限显示</span>
        </div>
        <div class="feature-grid">
          <button
            v-for="card in featureCards"
            :key="card.title"
            class="feature-card"
            :class="`tone-${card.tone}`"
            type="button"
            @click="navigateTo(card.to)"
          >
            <span class="feature-icon"><component :is="card.icon" :size="28" /></span>
            <span class="feature-copy">
              <strong>{{ card.title }}</strong>
              <span>{{ card.desc }}</span>
            </span>
            <span class="card-arrow" aria-hidden="true"><ChevronRight :size="17" /></span>
          </button>
        </div>
      </section>

      <section v-if="canViewRuntime" class="system-card" aria-labelledby="system-overview-title">
        <div class="section-head">
          <h2 id="system-overview-title">系统概览</h2>
          <span class="section-note">近 7 日运行记录</span>
        </div>
        <div v-if="overview" class="kpi-grid">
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
        <div v-else class="overview-state" :class="{ 'is-error': overviewError }" aria-live="polite">
          <span>{{ overviewLoading ? "正在读取运行统计…" : overviewError || "运行统计暂不可用。" }}</span>
          <button v-if="!overviewLoading" type="button" @click="loadOverview">重新加载</button>
        </div>
      </section>

      <section
        class="bottom-grid"
        :class="{ 'single-column': !canUseKnowledge }"
      >
        <article class="list-card recent-card">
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
        </article>

        <article v-if="canUseKnowledge" class="list-card knowledge-card">
          <div class="section-head compact">
            <h2>{{ accessibleKnowledgeTitle }}</h2>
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
          <p v-else-if="accessibleKnowledgeLoading" class="empty-list" aria-live="polite">
            正在读取当前账号的授权知识库…
          </p>
          <div v-else class="empty-list knowledge-empty" :class="{ 'is-error': accessibleKnowledgeError }">
            <strong>{{ accessibleKnowledgeError ? "授权知识库加载失败" : "当前没有可访问的知识库" }}</strong>
            <span v-if="accessibleKnowledgeError">不会回退到全量知识库或示例数据，请稍后重试。</span>
            <span v-else-if="accessibleKnowledgeUnavailableCount">
              有 {{ accessibleKnowledgeUnavailableCount }} 个已授权知识库尚未发布或暂不可用。
            </span>
            <span v-else>如需访问企业知识，请联系管理员配置资源授权。</span>
            <button v-if="accessibleKnowledgeError" type="button" @click="loadAccessibleKnowledgeBases">
              重新加载
            </button>
          </div>
        </article>
      </section>
    </div>
  </section>
</template>

<style scoped>
.home-dashboard {
  --dashboard-bg: #f4f1e9;
  --dashboard-surface: rgba(255, 254, 250, 0.92);
  --dashboard-text-primary: #20231f;
  --dashboard-text-secondary: #6f746d;
  --dashboard-text-muted: #9b9a92;
  --dashboard-border: #ebe6dd;
  --dashboard-border-strong: #e1ddd3;
  --dashboard-shadow: 0 8px 22px rgba(36, 35, 31, 0.04);
  --dashboard-shadow-card: 0 14px 34px rgba(36, 35, 31, 0.055);
  --dashboard-primary: #2f6d55;
  --dashboard-success: #2f8d63;
  --dashboard-warning: #d67c2f;
  --dashboard-danger: #d85f66;
  --dashboard-info: #587dc7;
  --dashboard-purple: #7f69d8;

  min-height: 100%;
  position: relative;
  isolation: isolate;
  overflow: hidden;
  background: transparent;
  color: var(--dashboard-text-primary);
  font-family: var(--font-sans);
}

.home-background {
  display: none;
}

.home-background::before {
  content: "";
  position: absolute;
  inset: -20%;
  background:
    radial-gradient(circle at 16% 34%, rgba(119, 171, 143, 0.25), transparent 28%),
    radial-gradient(circle at 78% 8%, rgba(216, 204, 174, 0.18), transparent 24%),
    radial-gradient(circle at 58% 88%, rgba(170, 199, 183, 0.14), transparent 30%);
  filter: blur(24px);
  animation: home-ambient-drift 22s ease-in-out infinite alternate;
}

.home-background::after {
  content: "";
  position: absolute;
  inset: 0;
  background:
    linear-gradient(rgba(47, 109, 85, 0.026) 1px, transparent 1px),
    linear-gradient(90deg, rgba(47, 109, 85, 0.026) 1px, transparent 1px),
    linear-gradient(115deg, rgba(255, 255, 252, 0.05), transparent 40%),
    radial-gradient(circle at 48% 48%, transparent 0 42%, rgba(247, 243, 233, 0.24) 92%);
  background-size: 92px 92px, 92px 92px, auto, auto;
}

.home-halo {
  position: absolute;
  border: 1px solid rgba(47, 109, 85, 0.14);
  border-radius: 50%;
  box-shadow: 0 0 0 22px rgba(47, 109, 85, 0.025), 0 0 54px rgba(47, 109, 85, 0.08);
  opacity: 0.34;
  animation: home-halo-breathe 18s ease-in-out infinite alternate;
}

.home-halo-left {
  top: -25%;
  left: -19%;
  width: min(46vw, 680px);
  aspect-ratio: 1;
}

.home-halo-right {
  right: -15%;
  bottom: -28%;
  width: min(38vw, 560px);
  aspect-ratio: 1;
  animation-delay: -7s;
}

.home-contours {
  position: absolute;
  inset: 0;
  opacity: 0.62;
}

.home-contour {
  position: absolute;
  display: block;
  width: 78vw;
  height: 25vw;
  border: 1px solid rgba(47, 109, 85, 0.18);
  border-radius: 50%;
  transform: rotate(-12deg);
  animation: home-contour-drift 24s ease-in-out infinite alternate;
}

.home-contour-top {
  top: -18vw;
  right: -16vw;
}

.home-contour-bottom {
  bottom: -18vw;
  left: -22vw;
  opacity: 0.7;
  animation-delay: -11s;
}

.home-node {
  position: absolute;
  display: block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: rgba(47, 109, 85, 0.45);
  box-shadow: 0 0 0 5px rgba(47, 109, 85, 0.06), 0 0 20px rgba(47, 109, 85, 0.16);
  animation: home-node-pulse 6s ease-in-out infinite;
}

.home-node-one {
  top: 16%;
  left: 28%;
}

.home-node-two {
  top: 28%;
  right: 24%;
  animation-delay: -2.3s;
}

.home-node-three {
  bottom: 18%;
  left: 11%;
  animation-delay: -4.5s;
}

.home-topbar {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 60px;
  border-bottom: 1px solid var(--dashboard-border);
  background: rgba(255, 253, 248, 0.72);
  backdrop-filter: blur(10px);
  padding: 0 28px;
}

.home-context {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
}

.home-context strong {
  overflow: hidden;
  color: var(--dashboard-text-primary);
  font-size: 13px;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.home-context span {
  color: var(--dashboard-text-muted);
  font-size: 12px;
}

.top-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}

.runtime-status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 154px;
  color: var(--dashboard-text-secondary);
}

.runtime-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--dashboard-success);
  box-shadow: 0 0 0 4px rgba(47, 141, 99, 0.1);
}

.runtime-copy {
  display: grid;
  gap: 1px;
}

.runtime-copy strong {
  color: var(--dashboard-text-primary);
  font-size: 12px;
  font-weight: 750;
  line-height: 1.25;
}

.runtime-copy small {
  color: var(--dashboard-text-muted);
  font-size: 10px;
  line-height: 1.25;
  white-space: nowrap;
}

.runtime-status.is-muted .runtime-dot {
  background: #a8aaa3;
  box-shadow: 0 0 0 4px rgba(168, 170, 163, 0.12);
}

.runtime-status.is-muted .runtime-copy strong {
  color: var(--dashboard-text-secondary);
}

.home-content {
  position: relative;
  z-index: 1;
  box-sizing: border-box;
  width: 100%;
  max-width: var(--workspace-wide, 1680px);
  display: grid;
  grid-template-rows: auto;
  gap: var(--workspace-gap-lg, 20px);
  margin: 0 auto;
  padding: clamp(18px, 1.7vw, 28px) var(--workspace-pad-x) 48px;
}

.home-topbar {
  display: none;
}

.home-query-stage {
  display: grid;
  grid-template-columns: 1fr;
  align-items: stretch;
  gap: 12px;
  padding: 0;
}

.welcome-block {
  display: grid;
  align-content: center;
  gap: 8px;
  margin-bottom: 0;
  padding: 2px;
}

.welcome-kicker {
  color: var(--dashboard-primary);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.welcome-block h1 {
  margin: 0;
  color: var(--dashboard-text-primary);
  font-family: "Songti SC", "STSong", serif;
  font-size: clamp(25px, 2vw, 31px);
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
  min-height: 92px;
  border-radius: 7px;
  padding: 11px 14px 10px;
  margin-bottom: 0;
  box-shadow: 0 12px 30px rgba(36, 35, 31, 0.055);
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

.ask-examples {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid rgba(225, 221, 211, 0.78);
}

.ask-examples-label {
  color: var(--dashboard-primary);
  font-size: 12px;
  font-weight: 750;
  white-space: nowrap;
}

.ask-examples button {
  border: 1px solid rgba(225, 221, 211, 0.95);
  border-radius: 999px;
  background: rgba(255, 254, 250, 0.56);
  color: var(--dashboard-text-secondary);
  padding: 6px 11px;
  font-size: 12px;
  line-height: 1;
  transition:
    border-color 0.2s ease,
    background-color 0.2s ease,
    color 0.2s ease,
    transform 0.2s ease;
}

.ask-examples button:hover,
.ask-examples button:focus-visible {
  border-color: rgba(47, 109, 85, 0.34);
  background: #fffefa;
  color: var(--dashboard-primary);
  transform: translateY(-1px);
  outline: none;
}

.feature-section {
  display: grid;
  gap: 8px;
}

.feature-head {
  margin-bottom: 0;
  padding: 0 2px;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr));
  gap: 12px;
  margin-bottom: 0;
}

.feature-card {
  position: relative;
  display: grid;
  grid-template-columns: 34px 1fr;
  align-items: center;
  gap: 11px;
  min-height: 80px;
  border-radius: 8px;
  padding: 11px 34px 11px 13px;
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
  transform: translateY(-2px);
  border-color: rgba(47, 118, 109, 0.3);
  background: #fffefa;
  box-shadow: 0 10px 24px rgba(36, 35, 31, 0.075);
  outline: none;
}

.feature-card:hover::before,
.feature-card:focus-visible::before {
  opacity: 1;
}

.feature-card:active {
  transform: translateY(0);
  box-shadow: 0 6px 16px rgba(36, 35, 31, 0.07);
}

.feature-icon {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  transition:
    transform 0.2s ease,
    box-shadow 0.2s ease,
    background-color 0.2s ease;
}

.feature-card:hover .feature-icon,
.feature-card:focus-visible .feature-icon {
  transform: translateY(-1px);
  box-shadow: 0 6px 14px rgba(36, 35, 31, 0.08);
}

.feature-copy {
  display: grid;
  align-content: center;
  gap: 3px;
  min-width: 0;
}

.feature-copy strong {
  color: var(--dashboard-text-primary);
  font-size: 15px;
  font-weight: 800;
  line-height: 1.35;
}

.feature-copy span {
  color: var(--dashboard-text-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.card-arrow {
  position: absolute;
  top: 50%;
  right: 11px;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: 9999px;
  color: #6e736d;
  background: transparent;
  opacity: 0;
  transform: translate(-3px, -50%);
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    color 0.2s ease,
    background-color 0.2s ease,
    opacity 0.16s ease;
}

.feature-card:hover .card-arrow,
.feature-card:focus-visible .card-arrow {
  opacity: 1;
  transform: translate(0, -50%);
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

.feature-card .feature-icon {
  background: #e7f1ec;
  color: var(--dashboard-primary);
}

.kpi-card.tone-red .kpi-icon {
  background: #fae6e8;
  color: var(--dashboard-danger);
}

.system-card {
  border-radius: 7px;
  padding: 12px 0 0;
  margin-bottom: 0;
  overflow: hidden;
}

.system-card .section-head {
  margin-bottom: 10px;
  padding: 0 16px;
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
  border-top: 1px solid var(--dashboard-border);
}

.kpi-card {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 0;
  height: 74px;
  border: 0;
  border-right: 1px solid var(--dashboard-border);
  border-radius: 0;
  background: transparent;
  padding: 10px 15px;
}

.kpi-card:last-child {
  border-right: 0;
}

.kpi-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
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
  font-size: 20px;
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

.overview-state {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 64px;
  border-top: 1px solid var(--dashboard-border);
  padding: 12px 16px;
  color: var(--dashboard-text-secondary);
  font-size: 13px;
}

.overview-state.is-error {
  color: var(--dashboard-danger);
}

.overview-state button,
.knowledge-empty button {
  flex: none;
  border: 1px solid var(--dashboard-border-strong);
  border-radius: 7px;
  background: #fffefa;
  padding: 6px 10px;
  color: var(--dashboard-primary);
  cursor: pointer;
  font-size: 12px;
}

.bottom-grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: var(--workspace-gap-lg, 20px);
  align-items: stretch;
}

.bottom-grid > .recent-card {
  grid-column: span 6;
}

.bottom-grid > .knowledge-card {
  grid-column: span 6;
}

.bottom-grid.single-column {
  grid-template-columns: 1fr;
}

.bottom-grid.single-column > .list-card {
  grid-column: 1 / -1;
}

.list-card {
  min-height: clamp(172px, 12vw, 210px);
  height: 100%;
  border-radius: 7px;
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
  cursor: pointer;
  font-size: 13px;
}

.list-stack {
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

.knowledge-empty {
  display: grid;
  align-content: center;
  justify-items: start;
  gap: 6px;
}

.knowledge-empty strong {
  color: var(--dashboard-text-primary);
  font-size: 13px;
}

.knowledge-empty.is-error strong {
  color: var(--dashboard-danger);
}

.knowledge-empty button {
  margin-top: 4px;
}

.list-row {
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

.row-icon {
  display: grid;
  place-items: center;
  width: 25px;
  height: 25px;
  border-radius: 8px;
}

.row-icon.tone-green {
  background: #e3f1eb;
  color: var(--dashboard-primary);
}

.row-icon.tone-blue {
  background: #e9eef8;
  color: var(--dashboard-info);
}

.row-icon.tone-orange {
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

@keyframes home-ambient-drift {
  from {
    transform: translate3d(-1%, -1%, 0) scale(1);
  }
  to {
    transform: translate3d(3%, 2%, 0) scale(1.05);
  }
}

@keyframes home-halo-breathe {
  from {
    transform: scale(0.98) rotate(-5deg);
    opacity: 0.24;
  }
  to {
    transform: scale(1.04) rotate(4deg);
    opacity: 0.46;
  }
}

@keyframes home-contour-drift {
  from {
    transform: translate3d(-1%, 1%, 0) rotate(-12deg) scale(0.98);
  }
  to {
    transform: translate3d(2%, -1%, 0) rotate(-9deg) scale(1.03);
  }
}

@keyframes home-node-pulse {
  0%,
  100% {
    opacity: 0.28;
    transform: scale(0.76);
  }
  50% {
    opacity: 0.86;
    transform: scale(1);
  }
}

@media (prefers-reduced-motion: reduce) {
  .home-background::before,
  .home-halo,
  .home-contour,
  .home-node {
    animation: none;
  }

  .home-background::before {
    transform: none;
  }
}

@media (max-width: 1439px) {
  .home-content {
    width: 100%;
    padding: 28px 28px 40px;
  }

  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .kpi-card {
    border-bottom: 1px solid var(--dashboard-border);
  }

  .kpi-card:nth-child(2n) {
    border-right: 0;
  }
}

@media (max-width: 1180px) {
  .bottom-grid {
    grid-template-columns: 1fr;
  }

  .bottom-grid > .recent-card,
  .bottom-grid > .knowledge-card {
    grid-column: 1 / -1;
  }
}

@media (max-width: 900px) {
  .home-query-stage {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .home-content {
    width: 100%;
    padding: 22px 20px 36px;
  }

  .ask-footer {
    align-items: stretch;
    flex-direction: column;
  }

  .feature-grid,
  .kpi-grid {
    grid-template-columns: 1fr;
  }

  .kpi-card {
    border-right: 0;
  }

  .home-contour {
    width: 130vw;
    height: 48vw;
  }

  .home-halo-left {
    left: -52%;
  }

  .home-halo-right {
    right: -48%;
  }
}
</style>
