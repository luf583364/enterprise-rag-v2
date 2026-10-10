import { effectScope, type ComputedRef, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import HomeView from "./HomeView.vue";
import source from "./HomeView.vue?raw";
import type { ReadableKnowledgeBase, ReadableKnowledgeBaseCatalog } from "@/api/knowledgeBases";
import type { OverviewPayload } from "@/modules/console/api/types";

const mocks = vi.hoisted(() => ({
  capabilities: new Set<string>(),
  push: vi.fn(),
  getOverview: vi.fn(),
  listAccessibleKnowledgeBases: vi.fn(),
  selectSession: vi.fn(),
  sessions: [
    { id: "default", type: "dialogue", title: "默认会话", createdAt: new Date(0).toISOString() },
    { id: "saved", type: "dialogue", title: "已保存的工作", createdAt: "2026-09-10T02:00:00Z" },
  ],
}));

vi.mock("vue", async (load) => ({
  ...(await load<typeof import("vue")>()),
  useSSRContext: () => ({ modules: new Set<string>() }),
  onMounted: vi.fn(),
}));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: mocks.push }) }));
vi.mock("@/stores/auth", () => ({
  useAuthStore: () => ({
    hasCapability: (key: string) => mocks.capabilities.has(key),
    hasUsableApiKey: true,
    user: { display_name: "测试账号", primary_department: { display_name: "测试部门" } },
  }),
}));
vi.mock("@/stores/sessions", () => ({
  useSessionsStore: () => ({
    sessionsByType: () => mocks.sessions,
    isHydrating: false,
    hydrationError: null,
    selectSession: mocks.selectSession,
  }),
}));
vi.mock("@/modules/console/api", () => ({ getOverview: mocks.getOverview }));
vi.mock("@/api/knowledgeBases", () => ({
  listAccessibleKnowledgeBases: mocks.listAccessibleKnowledgeBases,
}));

interface HomeState {
  quickQuestion: Ref<string>;
  overview: Ref<OverviewPayload | null>;
  overviewError: Ref<string>;
  overviewLoading: Ref<boolean>;
  accessibleKnowledgeError: Ref<string>;
  accessibleKnowledgeLoading: Ref<boolean>;
  accessibleKnowledgeUnavailableCount: Ref<number>;
  accessibleKnowledgeTitle: ComputedRef<string>;
  recentKbs: ComputedRef<Array<ReadableKnowledgeBase & { desc: string }>>;
  recentSessions: ComputedRef<Array<{ id: string }>>;
  featureCards: ComputedRef<Array<{ title: string }>>;
  loadOverview: () => Promise<void>;
  loadAccessibleKnowledgeBases: () => Promise<void>;
  openDialogue: (question?: string) => void;
  resumeSession: (sessionId: string) => void;
  openKnowledge: (kbId: string) => void;
}

const scopes: ReturnType<typeof effectScope>[] = [];
function setup(): HomeState {
  const scope = effectScope();
  scopes.push(scope);
  return scope.run(() =>
    (HomeView as unknown as { setup: (props: object, context: object) => HomeState }).setup(
      {},
      { expose: vi.fn() },
    ),
  )!;
}

beforeEach(() => {
  mocks.selectSession.mockImplementation((id, locked) => !locked && mocks.sessions.some(session => session.id === id));
  mocks.capabilities = new Set();
  mocks.sessions = [
    { id: "default", type: "dialogue", title: "默认会话", createdAt: new Date(0).toISOString() },
    { id: "saved", type: "dialogue", title: "已保存的工作", createdAt: "2026-09-10T02:00:00Z" },
  ];
  mocks.getOverview.mockResolvedValue({ trend: [], metrics: [], kbHealth: [] });
  mocks.listAccessibleKnowledgeBases.mockResolvedValue({
    knowledge_bases: [],
    unavailable_count: 0,
    catalog_visibility: "granted",
  });
});
afterEach(() => {
  scopes.splice(0).forEach((scope) => scope.stop());
  vi.clearAllMocks();
});

describe("HomeView approved content layout", () => {
  it("resumes the chosen stored session and ignores a session that is no longer available", () => {
    const page = setup();
    page.resumeSession("missing");
    expect(mocks.push).not.toHaveBeenCalled();
    page.resumeSession("saved");
    expect(mocks.selectSession).toHaveBeenLastCalledWith("saved", false);
    expect(mocks.push).toHaveBeenCalledWith("/dialogue");
  });

  it("opens only knowledge bases present in the current authorized catalog", async () => {
    mocks.capabilities = new Set(["knowledge.kb.read", "knowledge.query.execute"]);
    mocks.listAccessibleKnowledgeBases.mockResolvedValue({
      knowledge_bases: [{ kb_id: "authorized", name: "授权资料", published_document_count: 2, grant_sources: [] }],
      unavailable_count: 0, catalog_visibility: "granted",
    });
    const page = setup();
    await page.loadAccessibleKnowledgeBases();
    page.openKnowledge("unknown");
    expect(mocks.push).not.toHaveBeenCalled();
    page.openKnowledge("authorized");
    expect(mocks.push).toHaveBeenCalledWith({ path: "/knowledge", query: { kb: "authorized" } });
  });

  it("uses one content workspace without a duplicate shell or fabricated evidence", () => {
    expect(source).toContain('class="home-workspace"');
    expect(source).toContain("开始新分析");
    expect(source).toContain("最近工作");
    expect(source).toContain("知识索引");
    expect(source).toContain('class="book-cover" aria-hidden="true"');
    expect(source).not.toContain("<WorkspaceIdentityActions");
    expect(source).not.toContain('class="home-topbar"');
    expect(source).not.toContain("系统运行正常");
    expect(source).not.toContain("fallbackKpis");
    expect(source).not.toContain("示例附件");
    expect(source).toContain("var(--font-display, var(--font-sans))");
    expect(source).toContain("var(--c-on-brand, #fff)");
    expect(source).toContain("@media (max-width: 940px)");
    expect(source).toContain(".home-workspace.single-column");
  });

  it("keeps independent runtime and knowledge capability checks", async () => {
    const page = setup();
    await Promise.all([page.loadOverview(), page.loadAccessibleKnowledgeBases()]);
    expect(mocks.getOverview).not.toHaveBeenCalled();
    expect(mocks.listAccessibleKnowledgeBases).not.toHaveBeenCalled();
    expect(page.featureCards.value.map((card) => card.title)).toEqual(["智能对话"]);
    expect(source).toContain('v-if="canViewRuntime"');
    expect(source).toContain('v-if="canUseKnowledge"');
  });

  it("does not substitute runtime resources into the authorized knowledge index", async () => {
    mocks.capabilities = new Set([
      "system.runtime.read",
      "knowledge.kb.read",
      "knowledge.query.execute",
    ]);
    mocks.getOverview.mockResolvedValue({
      trend: [],
      metrics: [],
      kbHealth: [{ name: "运行范围专属资料", fileCount: 99 }],
    });
    mocks.listAccessibleKnowledgeBases.mockResolvedValue({
      catalog_visibility: "granted",
      unavailable_count: 1,
      knowledge_bases: [
        {
          kb_id: "granted",
          name: "已授权资料",
          description: "目录说明",
          published_document_count: 3,
          grant_sources: ["department"],
        },
      ],
    });
    const page = setup();
    await Promise.all([page.loadOverview(), page.loadAccessibleKnowledgeBases()]);
    expect(page.recentKbs.value.map((kb) => kb.name)).toEqual(["已授权资料"]);
    expect(page.recentKbs.value[0].desc).toBe("3 个已发布文件 · 部门授权");
    expect(page.accessibleKnowledgeUnavailableCount.value).toBe(1);
    expect(page.accessibleKnowledgeTitle.value).toBe("已授权知识库");
  });

  it("uses the server catalog visibility for platform-manager wording", async () => {
    mocks.capabilities = new Set(["knowledge.kb.read", "knowledge.query.execute"]);
    mocks.listAccessibleKnowledgeBases.mockResolvedValue({
      knowledge_bases: [],
      unavailable_count: 0,
      catalog_visibility: "platform_manager",
    });
    const page = setup();
    await page.loadAccessibleKnowledgeBases();
    expect(page.accessibleKnowledgeTitle.value).toBe("已发布知识库");
    expect(mocks.getOverview).not.toHaveBeenCalled();
  });

  it.each([0, 2, 5, 7])(
    "shows up to five authorized knowledge bases without padding a catalog of %i entries",
    async (count) => {
      mocks.capabilities = new Set(["knowledge.kb.read", "knowledge.query.execute"]);
      const catalog: ReadableKnowledgeBaseCatalog = {
        schema_version: "readable-knowledge-base-catalog.v1",
        authorization_revision: 1,
        evaluated_at: "2026-09-11T02:00:00Z",
        authorization_revalidate_at: null,
        catalog_visibility: "granted",
        unavailable_count: 2,
        knowledge_bases: Array.from({ length: count }, (_, index) => ({
          kb_id: `authorized-${index}`,
          name: `授权资料 ${index + 1}`,
          description: `授权目录说明 ${index + 1}`,
          business_domains: [],
          entity_types: [],
          active_release_id: `release-${index}`,
          release_ready_at: "2026-09-10T02:00:00Z",
          published_document_count: index + 1,
          grant_sources: ["department"],
        })),
      };
      mocks.listAccessibleKnowledgeBases.mockResolvedValue(catalog);
      const page = setup();
      await page.loadAccessibleKnowledgeBases();

      expect(page.recentKbs.value).toHaveLength(Math.min(count, 5));
      expect(page.recentKbs.value.map((kb) => kb.kb_id)).toEqual(
        catalog.knowledge_bases.slice(0, 5).map((kb) => kb.kb_id),
      );
      expect(page.accessibleKnowledgeUnavailableCount.value).toBe(2);
      expect(mocks.listAccessibleKnowledgeBases).toHaveBeenCalledOnce();
      expect(mocks.getOverview).not.toHaveBeenCalled();
    },
  );

  it("retains independent error and loading outcomes without example fallback", async () => {
    mocks.capabilities = new Set([
      "system.runtime.read",
      "knowledge.kb.read",
      "knowledge.query.execute",
    ]);
    mocks.getOverview.mockRejectedValue(new Error("运行接口不可用"));
    mocks.listAccessibleKnowledgeBases.mockRejectedValue(new Error("授权目录不可用"));
    const page = setup();
    await Promise.all([page.loadOverview(), page.loadAccessibleKnowledgeBases()]);
    expect(page.overview.value).toBeNull();
    expect(page.overviewError.value).toBe("运行接口不可用");
    expect(page.overviewLoading.value).toBe(false);
    expect(page.recentKbs.value).toEqual([]);
    expect(page.accessibleKnowledgeError.value).toBe("授权目录不可用");
    expect(page.accessibleKnowledgeLoading.value).toBe(false);
    expect(source).toContain("不会回退到全量知识库或示例数据");
    expect(source).toContain("sessions.hydrationError");
    expect(source).toContain('aria-live="polite"');
  });

  it("preserves typed text when entering the existing dialogue and upload workflow", () => {
    const page = setup();
    page.quickQuestion.value = "  请分析这份资料  ";
    page.openDialogue();
    expect(mocks.push).toHaveBeenCalledWith({ path: "/dialogue", query: { q: "请分析这份资料" } });
    page.openDialogue(" ");
    expect(mocks.push).toHaveBeenLastCalledWith({ path: "/dialogue", query: undefined });
    expect(source).toContain('class="attachment-entry" type="button" @click="openDialogue()"');
    expect(source).toContain("进入对话上传");
    expect(source).not.toContain('type="file"');
    expect(source).not.toContain("uploadChatAttachment");
    expect(source).not.toContain("new FormData");
  });

  it("keeps file-analysis and management shortcuts capability-gated", () => {
    mocks.capabilities = new Set(["knowledge.kb.read", "knowledge.query.execute"]);
    const reader = setup();
    expect(reader.featureCards.value.map((card) => card.title)).toEqual(["智能对话", "文件解读"]);
    mocks.capabilities.add("knowledge.kb.manage");
    const manager = setup();
    expect(manager.featureCards.value.map((card) => card.title)).toEqual([
      "智能对话",
      "知识库管理",
    ]);
  });

  it("renders only dated sessions from the existing store", () => {
    const page = setup();
    expect(page.recentSessions.value.map((session) => session.id)).toEqual(["saved"]);
    expect(source).toContain("创建于 {{ item.time }}");
    expect(source).not.toContain("上次打开");
  });

  it("keeps the store order and three-session limit without promoting or inventing recent work", () => {
    mocks.sessions = [
      { id: "default", type: "dialogue", title: "默认会话", createdAt: new Date(0).toISOString() },
      { id: "older", type: "dialogue", title: "较早的工作", createdAt: "2026-07-27T08:25:00Z" },
      { id: "newer", type: "dialogue", title: "较新的工作", createdAt: "2026-09-10T09:43:00Z" },
      { id: "third", type: "dialogue", title: "第三项工作", createdAt: "2026-07-21T07:22:00Z" },
      { id: "fourth", type: "dialogue", title: "第四项工作", createdAt: "2026-09-11T01:00:00Z" },
    ];
    const page = setup();
    expect(page.recentSessions.value.map((session) => session.id)).toEqual([
      "older", "newer", "third",
    ]);
    expect(source).toContain('v-for="item in recentSessions"');
    expect(source).toContain("创建于 {{ item.time }}");
    expect(source).not.toContain('v-if="index === 0"');
  });

  it("emphasizes the hovered or keyboard-focused row without a permanently featured first row", () => {
    expect(source).not.toContain("is-featured");
    expect(source).toContain(".list-row:hover");
    expect(source).toContain(".list-row:focus-visible");
    expect(source).toContain(".list-row::before");
    expect(source).toContain(".list-row:hover::before");
    expect(source).toContain(".list-row:focus-visible::before");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
    const reducedMotion = source.slice(source.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reducedMotion).toContain(".list-row");
    expect(reducedMotion).toContain("transition: none");
  });

  it("gives knowledge-index rows a stronger themed hover and keyboard response", () => {
    expect(source).toContain(".kb-row:hover");
    expect(source).toContain(".kb-row:focus-visible");
    expect(source).toContain("background: var(--c-interactive-hover)");
    expect(source).toContain("outline-color: var(--c-interactive-border)");
    expect(source).toContain("transform: translateX(5px)");
    expect(source).toContain(".kb-row:hover .book-cover");
    expect(source).toContain(".kb-row:hover > svg");
  });
});
