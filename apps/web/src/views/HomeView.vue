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
  ArrowUpRight,
  Paperclip,
  ShieldAlert,
} from "@lucide/vue";

import { listAccessibleKnowledgeBases, type ReadableKnowledgeBase } from "@/api/knowledgeBases";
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
  () => auth.hasCapability("knowledge.kb.read") && auth.hasCapability("knowledge.query.execute"),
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
  accessibleKnowledgeCatalogVisibility.value === "platform_manager"
    ? "已发布知识库"
    : "已授权知识库",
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
  accessibleKnowledgeBases.value.slice(0, 5).map((kb) => ({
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

function resumeSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, sessions.isHydrating || Boolean(sessions.hydrationError))) {
    navigateTo("/dialogue");
  }
}

function openKnowledge(kbId: string): void {
  if (accessibleKnowledgeBases.value.some((kb) => kb.kb_id === kbId)) {
    void router.push({ path: "/knowledge", query: { kb: kbId } });
  }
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
    <div class="home-content">
      <header class="welcome-block">
        <span class="welcome-kicker">DHE 企业智能工作台</span>
        <div class="welcome-heading">
          <h1>工作台</h1>
          <span class="heading-rule" aria-hidden="true" />
          <span class="welcome-name">您好，{{ displayName }}</span>
        </div>
        <p>{{ dialogueGuide.subtitle }}</p>
      </header>
      <div class="home-workspace" :class="{ 'single-column': !canUseKnowledge }">
        <main class="work-column">
          <section class="home-query-stage" aria-labelledby="new-analysis-title">
            <div class="section-head">
              <h2 id="new-analysis-title">开始新分析</h2>
              <span class="section-note">从一个问题开始</span>
            </div>
            <form class="ask-panel" aria-label="快速提问" @submit.prevent="openDialogue()">
              <label class="ask-field">
                <span class="sr-only">输入问题</span>
                <textarea
                  v-model="quickQuestion"
                  rows="2"
                  :placeholder="dialogueGuide.placeholder"
                  aria-label="输入问题"
                  @keydown.enter.exact.prevent="openDialogue()"
                />
              </label>
              <div class="ask-footer">
                <button class="attachment-entry" type="button" @click="openDialogue()">
                  <Paperclip :size="17" aria-hidden="true" /><span>进入对话上传</span>
                </button>
                <span class="file-formats">PDF、Word、Excel、图片</span>
                <button class="send-btn" type="submit">
                  <span>进入对话</span><ArrowUpRight :size="17" aria-hidden="true" />
                </button>
              </div>
            </form>
            <p class="ask-status">{{ dialogueGuide.scopeNote }}</p>
            <div class="ask-examples" aria-label="示例问题">
              <span>也可以试试：</span>
              <button
                v-for="question in exampleQuestions"
                :key="question"
                type="button"
                @click="quickQuestion = question"
              >
                {{ question }}
              </button>
            </div>
          </section>
          <section class="recent-card" aria-labelledby="recent-work-title">
            <div class="section-head">
              <h2 id="recent-work-title">最近工作</h2>
              <button class="text-link" type="button" @click="navigateTo('/dialogue')">
                全部会话 <ArrowUpRight :size="15" aria-hidden="true" />
              </button>
            </div>
            <div v-if="recentSessions.length" class="list-stack">
              <button
                v-for="item in recentSessions"
                :key="item.id"
                class="list-row"
                type="button"
                @click="resumeSession(item.id)"
              >
                <span class="row-copy">
                  <strong>{{ item.title }}</strong>
                  <small class="work-meta">
                    <span><MessageCircle :size="14" aria-hidden="true" />{{ item.desc }}</span>
                    <time :datetime="item.createdAt">创建于 {{ item.time }}</time>
                  </small>
                </span>
                <span class="row-tail">
                  <span>继续工作</span>
                  <ArrowUpRight :size="17" aria-hidden="true" />
                </span>
              </button>
            </div>
            <div v-else class="empty-list" aria-live="polite">
              <Clock3 :size="22" aria-hidden="true" />
              <strong>{{
                sessions.isHydrating
                  ? "正在恢复历史会话"
                  : sessions.hydrationError
                    ? "历史会话暂未加载"
                    : "从第一次提问开始"
              }}</strong>
              <p>{{ sessions.hydrationError || "还没有可展示的真实会话记录。" }}</p>
              <button
                v-if="sessions.hydrationError"
                class="text-link"
                type="button"
                @click="navigateTo('/dialogue')"
              >
                进入对话重试 <ChevronRight :size="14" aria-hidden="true" />
              </button>
            </div>
          </section>
        </main>
        <aside
          v-if="canUseKnowledge"
          class="knowledge-card"
          aria-labelledby="knowledge-index-title"
        >
          <div class="section-head">
            <h2 id="knowledge-index-title">知识索引</h2>
            <BookOpen :size="18" aria-hidden="true" />
          </div>
          <p class="knowledge-scope">{{ accessibleKnowledgeTitle }}</p>
          <div v-if="recentKbs.length" class="knowledge-list">
            <button
              v-for="item in recentKbs"
              :key="item.kb_id"
              class="kb-row"
              type="button"
              @click="openKnowledge(item.kb_id)"
            >
              <span class="book-cover" aria-hidden="true"><b>DHE</b><span>KNOWLEDGE</span><i /><i /><i /></span>
              <span class="row-copy"><strong>{{ item.name }}</strong><small v-if="item.description" class="knowledge-description">{{
                item.description
              }}</small><small>{{ item.desc }}</small></span>
              <ArrowUpRight :size="17" aria-hidden="true" />
            </button>
          </div>
          <div v-else-if="accessibleKnowledgeLoading" class="empty-list" aria-live="polite">
            <BookOpen :size="22" aria-hidden="true" />
            <p>正在读取当前账号的授权知识库…</p>
          </div>
          <div
            v-else
            class="empty-list knowledge-empty"
            :class="{ 'is-error': accessibleKnowledgeError }"
            aria-live="polite"
          >
            <BookOpen :size="22" aria-hidden="true" /><strong>{{
              accessibleKnowledgeError ? "授权知识库加载失败" : "当前没有可访问的知识库"
            }}</strong>
            <p v-if="accessibleKnowledgeError">不会回退到全量知识库或示例数据，请稍后重试。</p>
            <p v-else-if="accessibleKnowledgeUnavailableCount">
              有 {{ accessibleKnowledgeUnavailableCount }} 个已授权知识库尚未发布或暂不可用。
            </p>
            <p v-else>如需访问企业知识，请联系管理员配置资源授权。</p>
            <button
              v-if="accessibleKnowledgeError"
              class="text-link"
              type="button"
              @click="loadAccessibleKnowledgeBases"
            >
              重新加载
            </button>
          </div>
          <div class="knowledge-footer">
            <span v-if="recentKbs.length">已展示 {{ recentKbs.length }} / {{ accessibleKnowledgeBases.length }} 个</span>
            <button class="text-link knowledge-more" type="button" @click="navigateTo('/knowledge')">
              进入知识库 <ArrowUpRight :size="15" aria-hidden="true" />
            </button>
          </div>
        </aside>
      </div>
      <nav class="feature-links" aria-label="常用入口">
        <button
          v-for="card in featureCards"
          :key="card.title"
          type="button"
          :title="card.desc"
          @click="navigateTo(card.to)"
        >
          <component :is="card.icon" class="feature-icon" :size="22" aria-hidden="true" />
          <span class="feature-copy"><strong>{{ card.title }}</strong><small>{{ card.desc }}</small></span>
          <ChevronRight class="feature-arrow" :size="15" aria-hidden="true" />
        </button>
      </nav>
      <section v-if="canViewRuntime" class="system-card" aria-labelledby="system-overview-title">
        <div class="section-head">
          <h2 id="system-overview-title"><Activity :size="19" aria-hidden="true" />运行摘要</h2>
          <span class="section-note">近 7 日运行记录</span>
        </div>
        <div v-if="overview" class="kpi-grid">
          <article v-for="item in kpis" :key="item.label" class="kpi-card">
            <span class="kpi-label"><component :is="item.icon" :size="15" aria-hidden="true" />{{ item.label }}</span>
            <strong>{{ item.value }}</strong><small>{{ item.delta }}</small>
          </article>
        </div>
        <div
          v-else
          class="overview-state"
          :class="{ 'is-error': overviewError }"
          aria-live="polite"
        >
          <span>{{
            overviewLoading ? "正在读取运行统计…" : overviewError || "运行统计暂不可用。"
          }}</span>
          <button v-if="!overviewLoading" class="text-link" type="button" @click="loadOverview">
            重新加载
          </button>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.home-dashboard {
  min-height: 100%;
  color: var(--c-text);
  background: transparent;
}
.home-content {
  width: 100%;
  padding: var(--workspace-pad-y) var(--workspace-pad-x) 38px;
}
.welcome-block {
  margin-bottom: 24px;
}
.welcome-kicker {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  letter-spacing: 0.13em;
  font-weight: var(--weight-semibold);
}
.welcome-heading {
  display: flex;
  align-items: center;
  gap: 24px;
  margin: 10px 0 8px;
}
.welcome-heading h1 {
  flex: none;
  margin: 0;
  font-family: var(--font-display, var(--font-sans));
  font-size: clamp(28px, 2.2vw, 32px);
  line-height: 1.2;
  letter-spacing: -0.03em;
}
.heading-rule {
  flex: 1;
  height: 1px;
  background: var(--c-border-strong);
}
.welcome-name {
  color: var(--c-text-sub);
  font-size: var(--text-label);
}
.welcome-block p {
  margin: 0;
  max-width: 920px;
  font-size: var(--text-body);
  line-height: 1.7;
  color: var(--c-text-sub);
}
.home-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(280px, 1fr);
  gap: clamp(24px, 3vw, 48px);
  align-items: stretch;
}
.home-workspace.single-column {
  grid-template-columns: minmax(0, 1fr);
}
.work-column {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 22px;
  min-width: 0;
}
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.section-head h2 {
  position: relative;
  margin: 0;
  padding-top: 16px;
  font-family: var(--font-display, var(--font-sans));
  font-size: 20px;
  font-weight: var(--weight-semibold);
  line-height: 1.3;
}
.section-head h2::before {
  content: "";
  position: absolute;
  top: 0;
  left: 0;
  width: 26px;
  height: 3px;
  background: var(--c-brand);
}
.section-note {
  color: var(--c-text-sub);
  font-size: var(--text-label);
}
.ask-panel {
  border: 1px solid var(--c-border-strong);
  border-top: 2px solid var(--c-brand);
  border-radius: 22px;
  background: var(--c-surface-soft);
  padding: 16px 18px 12px;
  box-shadow: var(--panel-shadow-soft);
}
.ask-panel:focus-within {
  border-color: var(--c-brand);
  box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb, 47, 109, 85), 0.1);
}
.ask-field {
  display: block;
  padding: 0 5px;
}
.ask-field textarea {
  display: block;
  width: 100%;
  min-height: 72px;
  max-height: 240px;
  field-sizing: content;
  resize: vertical;
  background: transparent;
  border: 0;
  color: var(--c-text);
  font-family: var(--font-sans);
  font-size: var(--text-chat);
  line-height: 1.8;
  outline: none;
}
.ask-field textarea::placeholder {
  color: var(--c-text-sub);
  opacity: 1;
}
.ask-footer {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-top: 12px;
  margin-top: 10px;
  border-top: 1px solid var(--c-border);
}
.attachment-entry,
.text-link,
.ask-examples button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: 0;
  background: transparent;
  color: var(--c-brand-link);
  cursor: pointer;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}
.attachment-entry {
  padding: 8px 2px;
  white-space: nowrap;
}
.file-formats {
  padding-left: 12px;
  border-left: 1px solid var(--c-border);
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.send-btn {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-left: auto;
  border: 1px solid var(--c-brand);
  border-radius: 7px;
  background: var(--c-brand);
  color: var(--c-on-brand, #fff);
  padding: 11px 18px;
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}
.send-btn:hover {
  background: var(--c-brand-hover);
  border-color: var(--c-brand-hover);
}
.ask-status {
  margin: 10px 3px 0;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.6;
}
.ask-examples {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-top: 13px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.ask-examples button {
  padding: 2px 0;
  font-size: var(--text-caption);
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 4px;
  text-decoration-color: var(--c-border-strong);
}
.ask-examples button:hover,
.text-link:hover {
  color: var(--c-brand-hover);
  text-decoration: underline;
  text-underline-offset: 4px;
}
.recent-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.list-stack {
  flex: 1;
  display: grid;
  grid-auto-rows: minmax(80px, 1fr);
  border-block: 1px solid var(--c-border-strong);
}
.list-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 16px;
  justify-content: space-between;
  width: 100%;
  padding: 14px 18px;
  border: 0;
  border-bottom: 1px solid var(--c-border);
  background: transparent;
  color: var(--c-text);
  text-align: left;
  transition: background-color 220ms ease;
}
.list-row:last-child {
  border-bottom: 0;
}
.list-row::before {
  position: absolute;
  content: "";
  left: 0;
  top: 20px;
  bottom: 20px;
  width: 3px;
  background: var(--c-brand);
  border-radius: 2px;
  opacity: 0;
  transform: scaleY(0.4);
  transition: transform 220ms ease, opacity 180ms ease;
}
.list-row:hover,
.list-row:focus-visible {
  background: rgba(var(--c-brand-rgb, 47, 109, 85), 0.065);
}
.list-row:hover::before,
.list-row:focus-visible::before {
  opacity: 1;
  transform: scaleY(1);
}
.list-row:active:not(:disabled) {
  transform: none;
}
.row-copy {
  display: grid;
  min-width: 0;
  gap: 7px;
}
.row-copy strong {
  color: var(--c-text);
  font-family: var(--font-display, var(--font-sans));
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.row-copy small {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--c-text-sub);
  font-size: var(--text-label);
  line-height: 1.6;
}
.row-copy small svg {
  flex: none;
}
.row-copy .work-meta {
  flex-wrap: wrap;
  gap: 6px 16px;
  font-size: var(--text-label);
}
.work-meta > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.work-meta time {
  padding-left: 16px;
  border-left: 1px solid var(--c-border-strong);
}
.row-tail {
  display: flex;
  flex: none;
  align-items: center;
  gap: 10px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}
.row-tail > span {
  opacity: 0;
  transform: translateX(-4px);
  transition: opacity 180ms ease, transform 220ms ease;
}
.row-tail svg {
  transition: transform 220ms ease;
}
.list-row:hover .row-tail > span,
.list-row:focus-visible .row-tail > span {
  opacity: 1;
  transform: none;
}
.list-row:hover .row-tail svg,
.list-row:focus-visible .row-tail svg {
  transform: translate(2px, -2px);
}
time {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.feature-links {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  margin-top: 26px;
  padding-block: 14px;
  border-block: 1px solid var(--c-border);
}
.feature-links button {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) 15px;
  align-items: center;
  gap: 16px;
  min-width: 0;
  padding: 12px 22px;
  border: 0;
  border-left: 1px solid var(--c-border);
  background: transparent;
  color: var(--c-brand-link);
  text-align: left;
}
.feature-links button:first-child {
  border-left: 0;
}
.feature-links button:hover,
.feature-links button:focus-visible {
  background: var(--c-brand-soft);
}
.feature-copy {
  display: grid;
  gap: 5px;
}
.feature-copy strong {
  color: var(--c-text);
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}
.feature-copy small {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.6;
  font-weight: var(--weight-regular);
}
.feature-arrow {
  transition: transform 180ms ease;
}
.feature-links button:hover .feature-arrow,
.feature-links button:focus-visible .feature-arrow {
  transform: translateX(3px);
}
.knowledge-card {
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--c-border-strong);
  padding-left: clamp(22px, 2.6vw, 38px);
  min-width: 0;
}
.knowledge-card .section-head {
  margin-bottom: 8px;
}
.knowledge-card .section-head > svg {
  color: var(--c-text-sub);
}
.knowledge-scope {
  color: var(--c-text-sub);
  margin: 0 0 12px;
  font-size: var(--text-label);
}
.knowledge-list {
  flex: 1;
  display: grid;
  align-content: start;
  grid-auto-rows: minmax(116px, auto);
}
.kb-row {
  position: relative;
  display: grid;
  grid-template-columns: 54px minmax(0, 1fr) 17px;
  gap: 16px;
  align-items: center;
  width: 100%;
  padding: 16px 10px;
  margin-inline: -10px;
  border: 0;
  border-bottom: 1px solid var(--c-border);
  border-radius: 12px;
  outline: 1px solid transparent;
  text-align: left;
  background: transparent;
  color: var(--c-brand-link);
  transition:
    background-color 180ms ease,
    box-shadow 220ms ease,
    outline-color 180ms ease,
    transform 220ms ease;
}
.kb-row:hover .row-copy strong,
.kb-row:focus-visible .row-copy strong {
  color: var(--c-brand-deep);
}
.kb-row:hover,
.kb-row:focus-visible {
  background: var(--c-interactive-hover);
  box-shadow: 0 14px 26px rgba(var(--c-interactive-shadow-rgb), 0.16);
  outline-color: var(--c-interactive-border);
  transform: translateX(5px);
}
.kb-row:hover .book-cover,
.kb-row:focus-visible .book-cover {
  border-left-color: var(--c-brand-hover);
  box-shadow: 8px 10px 19px rgba(var(--c-interactive-shadow-rgb), 0.22);
  transform: translateY(-2px) rotate(-1deg);
}
.kb-row:hover > svg,
.kb-row:focus-visible > svg {
  color: var(--c-brand-deep);
  transform: translate(3px, -3px);
}
.kb-row .row-copy {
  gap: 4px;
}
.kb-row .row-copy strong {
  font-size: 17px;
}
.kb-row .row-copy small {
  font-size: var(--text-caption);
}
.knowledge-description {
  display: -webkit-box !important;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.book-cover {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 54px;
  height: 78px;
  padding: 10px 7px 8px 9px;
  border-left: 5px solid var(--c-brand);
  background: var(--c-surface-soft);
  color: var(--c-text-sub);
  box-shadow: 4px 6px 12px rgba(0, 0, 0, 0.07);
  transition:
    border-color 180ms ease,
    box-shadow 220ms ease,
    transform 220ms ease;
}
.book-cover::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 3px;
  width: 1px;
  background: var(--c-border-strong);
}
.book-cover b {
  font-family: var(--font-display, var(--font-sans));
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}
.book-cover > span {
  margin: 2px 0 8px;
  font-size: 4px;
  letter-spacing: 0.06em;
}
.book-cover i {
  width: 24px;
  height: 1px;
  margin: 2px 0;
  background: var(--c-border-strong);
}
.book-cover i:last-child {
  width: 17px;
}
.kb-row > svg {
  transition:
    color 180ms ease,
    transform 220ms ease;
}
.knowledge-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: auto;
  padding-top: 16px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.knowledge-more {
  margin-left: auto;
  padding: 0;
}
.empty-list {
  display: grid;
  justify-items: start;
  gap: 10px;
  padding: 24px 0;
  color: var(--c-text-sub);
  font-size: var(--text-label);
  line-height: 1.7;
}
.empty-list strong {
  color: var(--c-text);
}
.empty-list p {
  margin: 0;
}
.empty-list.is-error strong {
  color: var(--c-danger);
}
.system-card {
  display: grid;
  grid-template-columns: minmax(130px, 0.65fr) minmax(0, 5fr);
  align-items: center;
  gap: 24px;
  margin-top: 22px;
  padding: 24px 28px;
  border: var(--panel-border);
  border-radius: 16px;
  background: var(--panel-bg);
}
.system-card .section-head {
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
}
.system-card .section-head h2 {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0;
  color: var(--c-text);
  font-family: var(--font-display, var(--font-sans));
  font-size: 20px;
  font-weight: var(--weight-semibold);
}
.system-card .section-head h2 svg {
  color: var(--c-brand-link);
}
.system-card .section-head h2::before {
  display: none;
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 0;
}
.kpi-card {
  display: grid;
  grid-template-rows: auto 42px 18px;
  align-content: start;
  gap: 4px;
  padding-inline: clamp(14px, 1.5vw, 26px);
  border-left: 1px solid var(--c-border);
}
.kpi-card > span,
.kpi-card small {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.kpi-label {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 20px;
}
.kpi-label svg {
  flex: none;
}
.kpi-card strong {
  align-self: center;
  font-size: 30px;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.035em;
  color: var(--c-text);
  font-weight: var(--weight-semibold);
}
.overview-state {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.overview-state.is-error {
  color: var(--c-danger);
}
.home-dashboard button:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 4px;
}
@media (prefers-reduced-motion: reduce) {
  .list-row,
  .list-row::before,
  .row-tail > span,
  .row-tail svg,
  .feature-arrow,
  .kb-row,
  .book-cover,
  .kb-row > svg {
    transition: none;
  }
  .list-row::before,
  .row-tail > span,
  .list-row:hover .row-tail svg,
  .list-row:focus-visible .row-tail svg,
  .feature-links button:hover .feature-arrow,
  .feature-links button:focus-visible .feature-arrow {
    transform: none;
  }
  .kb-row:hover,
  .kb-row:focus-visible {
    box-shadow: none;
  }
}
@media (max-width: 1180px) {
  .home-workspace {
    grid-template-columns: minmax(0, 1.7fr) minmax(240px, 1fr);
    gap: 24px;
  }
  .file-formats {
    display: none;
  }
  .kb-row {
    grid-template-columns: 54px minmax(0, 1fr) 14px;
    gap: 12px;
  }
  .book-cover {
    height: 78px;
  }
  .system-card {
    grid-template-columns: minmax(0, 1fr);
    gap: 18px;
  }
  .system-card .section-head {
    flex-direction: row;
    align-items: center;
  }
  .kpi-card:first-child {
    border-left: 0;
    padding-left: 0;
  }
}
@media (max-width: 940px) {
  .home-workspace {
    grid-template-columns: 1fr;
  }
  .knowledge-card {
    border-left: 0;
    border-top: 1px solid var(--c-border-strong);
    padding: 24px 0 0;
  }
  .knowledge-list {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
    gap: 20px;
  }
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .feature-links {
    grid-auto-flow: row;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 580px) {
  .home-content {
    padding: 22px 18px 30px;
  }
  .welcome-heading {
    gap: 12px;
  }
  .welcome-name {
    font-size: var(--text-caption);
  }
  .welcome-block {
    margin-bottom: 26px;
  }
  .section-head h2 {
    font-size: 22px;
  }
  .ask-panel {
    padding: 17px 14px 12px;
    border-radius: 17px;
  }
  .ask-field textarea {
    font-size: 15px;
    min-height: 130px;
  }
  .ask-footer {
    flex-wrap: wrap;
    gap: 8px;
  }
  .attachment-entry {
    font-size: var(--text-caption);
  }
  .send-btn {
    padding: 10px 13px;
    font-size: var(--text-label);
    gap: 6px;
  }
  .list-row {
    align-items: flex-start;
    gap: 12px;
    padding-left: 13px;
  }
  .row-tail {
    align-self: center;
  }
  .row-tail > span,
  .row-tail time {
    display: none;
  }
  .row-copy strong {
    font-size: 17px;
  }
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
