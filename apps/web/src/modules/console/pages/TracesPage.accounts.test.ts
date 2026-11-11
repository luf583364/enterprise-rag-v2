import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createSSRApp, onServerPrefetch, nextTick } from "vue";
import { renderToString } from "@vue/server-renderer";
import type { QueryLogRecord } from "@/types/observability";
import TracesPage from "./TracesPage.vue";

const api = vi.hoisted(() => ({
  getTraceQueries: vi.fn(), getQueryActors: vi.fn(), getQueryDetail: vi.fn(),
  getOperationSnapshot: vi.fn(), getOperationReview: vi.fn(),
}));
vi.mock("@/modules/console/api", () => ({ ...api, isConsoleApiError: (error: { kind?: string }) => Boolean(error?.kind) }));

// SSR executes the real page setup and computed bindings without a DOM dependency.
type PageState = {
  loadPage: () => Promise<void>;
  activeView: { value: "conversation" | "execution" | "quality" };
  selectedRequestId: { value: string | null };
  selectRecord: (record: QueryLogRecord) => void;
  actorFilter: { value: string };
  search: { value: string };
  records: { value: QueryLogRecord[] };
  requestQueue: { value: QueryLogRecord[] };
  requestScope: { value: "anomalies" | "all" };
};
async function settle() { for (let index = 0; index < 8; index++) await nextTick(); }
async function renderPage(interact?: (state: PageState) => Promise<void>) {
  const originalSetup = TracesPage.setup!;
  const component = {
    ...TracesPage,
    setup(props: Parameters<typeof originalSetup>[0], context: Parameters<typeof originalSetup>[1]) {
      const state = originalSetup(props, context) as unknown as PageState;
      onServerPrefetch(async () => {
        await state.loadPage();
        await settle();
        if (interact) await interact(state);
        await settle();
      });
      return state;
    },
  };
  const app = createSSRApp(component);
  app.component("AppSelect", { props: { options: Array }, template: '<select><option v-for="option in options" :key="option.value">{{ option.label }}</option></select>' });
  return renderToString(app);
}
function requestCards(html: string): string[] {
  return html.match(/<button\b[^>]*class="[^"]*\brequest-row\b[^"]*"[^>]*>[\s\S]*?<\/button>/g) ?? [];
}
function record(id: string, overrides: Partial<QueryLogRecord> = {}): QueryLogRecord {
  return {
    request_id: id, ts: "2026-09-10T02:00:00Z", route: "rag", query_type: "knowledge",
    kb_id: null, db_query_id: null, latency_ms: 42, table_fact_hits: 1,
    vector_hits: 1, rerank_hits: 1, refused: false, reason_codes: [],
    standalone_query: "报销流程是什么", answer_preview: "先填写报销单", schema_version: 6,
    ...overrides,
  };
}
const hr = record("hr-request", {
  actor_id: "hr-actor", actor_username: "zhangsan", actor_display_name: "涨三", actor_department: "人事部",
});
const admin = record("admin-request", { actor_id: "admin", actor_username: "admin", standalone_query: "销售日报" });

beforeEach(() => {
  vi.resetAllMocks();
  api.getTraceQueries.mockImplementation(async (_limit, actorId) => [hr, admin].filter((row) => !actorId || row.actor_id === actorId));
  api.getQueryActors.mockResolvedValue([hr, admin]);
  api.getQueryDetail.mockResolvedValue({ query: hr, audit: [], conversation: { question: "完整的报销流程问题", answer: "完整回答包含附件要求及审核流程" } });
  api.getOperationSnapshot.mockRejectedValue(new Error("legacy"));
  api.getOperationReview.mockRejectedValue(new Error("legacy"));
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("admin account question records", () => {
  it("shows failure cause, stage and invocation without opening a details panel", async () => {
    const failed = record("attachment-request", { refused: true, disposition: "reject",
      terminal_stage: "analysis", authorization_outcome: "full", execution_invoked: true, retrieval_invoked: true,
      reason_codes: ["ATTACHMENT_PRIMARY_ANALYSIS_FAILED", "MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED"] });
    api.getTraceQueries.mockResolvedValue([failed]);
    api.getQueryDetail.mockResolvedValue({ query: failed, audit: [], conversation: null });
    const html = await renderPage();
    const visible = html.slice(html.indexOf('class="diagnostic-hero'), html.indexOf('class="detail-tabs'));
    expect(visible).toContain("附件来源绑定数量超过允许上限");
    expect(visible).toContain("分析 · 处理失败");
    expect(visible).toContain("授权通过");
    expect(visible).toContain("已调用（不代表成功）");
    expect(visible).not.toContain("refused / clarify");
  });
  it("falls back to recorded total duration without inventing stage timings", async () => {
    const html = await renderPage();
    expect(html).toContain("已记录请求总耗时：42 ms");
    expect(html).not.toContain('class="timeline"');
    expect(html).toContain("不估算缺失阶段的状态或耗时");
  });
  it("shows account ownership and complete persisted question and answer", async () => {
    const html = await renderPage(async state => { state.activeView.value = "conversation"; });
    expect(html).toContain("涨三（zhangsan） · 人事部");
    expect(html).toContain("完整的报销流程问题");
    expect(html).toContain("完整回答包含附件要求及审核流程");
    expect(html).not.toContain("此记录未关联可读取的完整会话");
  });

  it("loads account-filtered records from the backend and can switch back", async () => {
    const html = await renderPage(async (state) => {
      state.requestScope.value = "all";
      state.actorFilter.value = "hr-actor";
      await state.loadPage();
      expect(state.records.value.map(row => row.request_id)).toEqual(["hr-request"]);
    });
    expect(api.getTraceQueries).toHaveBeenLastCalledWith(200, "hr-actor");
    const filteredCards = requestCards(html);
    expect(filteredCards).toHaveLength(1);
    expect(filteredCards[0]).toContain("涨三（zhangsan） · 人事部");
    expect(filteredCards[0]).toContain("报销流程是什么");
    expect(html).not.toContain("销售日报");
    const all = await renderPage(async (state) => {
      state.requestScope.value = "all";
      state.actorFilter.value = "hr-actor";
      await state.loadPage();
      expect(state.records.value.map(row => row.request_id)).toEqual(["hr-request"]);
      state.actorFilter.value = "";
      await state.loadPage();
      expect(state.records.value.map(row => row.request_id)).toEqual(["hr-request", "admin-request"]);
    });
    expect(api.getTraceQueries).toHaveBeenLastCalledWith(200, undefined);
    const allCards = requestCards(all);
    expect(allCards).toHaveLength(2);
    expect(allCards[0]).toContain("报销流程是什么");
    expect(allCards[1]).toContain("销售日报");
    expect(allCards[1]).toContain('title="admin"');
  });

  it("searches account names, departments, and question text in the rendered records", async () => {
    for (const [keyword, expected, excluded] of [
      ["涨三", hr, admin], ["人事部", hr, admin], ["报销流程", hr, admin],
      ["admin", admin, hr], ["销售日报", admin, hr],
    ] as const) {
      const html = await renderPage(async (state) => {
        state.requestScope.value = "all";
        state.search.value = keyword;
        expect(state.requestQueue.value.map(row => row.request_id)).toEqual([expected.request_id]);
      });
      const cards = requestCards(html);
      expect(cards).toHaveLength(1);
      expect(cards[0]).toContain(expected.standalone_query);
      expect(cards[0]).toContain(expected.actor_username);
      expect(cards[0]).not.toContain(excluded.standalone_query);
      expect(cards[0]).not.toContain(excluded.actor_username);
    }
  });

  it("keeps legacy previews and does not present imported zero metrics as a failed request", async () => {
    api.getTraceQueries.mockResolvedValue([record("old", {
      record_source: "session_history", latency_ms: 0, table_fact_hits: 0, vector_hits: 0, rerank_hits: 0,
    })]);
    api.getQueryActors.mockRejectedValue(new Error("unavailable"));
    api.getQueryDetail.mockResolvedValue({ query: record("old"), audit: [], conversation: null });
    const html = await renderPage(async state => { state.activeView.value = "conversation"; });
    expect(html).toContain("历史记录未记录账号");
    expect(html).toContain("历史补录 · 耗时未知");
    expect(html).toContain("此记录未关联可读取的完整会话");
    expect(html).toContain("账号列表暂不可用");
    expect(html.match(/<header class="diagnostic-hero[\s\S]*?<\/header>/)?.[0]).not.toContain("无检索命中");
    expect(requestCards(html)).toHaveLength(1);
    expect(html).toContain("历史补录");
  });
});


describe("request detail workspace", () => {
  it("keeps the request queue available when snapshot permission is denied", async () => {
    api.getOperationSnapshot.mockRejectedValue({ kind: "permission-denied", status: 403 });
    const html = await renderPage();
    expect(requestCards(html)).toHaveLength(2);
    expect(html).toContain("运行快照权限不足");
    expect(html).not.toContain('class="stage-rail"');
    expect(html).not.toContain("导出诊断信息");
  });
  it("keeps the request queue and selection when switching to unavailable quality review", async () => {
    const html = await renderPage(async state => {
      state.activeView.value = "quality";
      expect(state.selectedRequestId.value).toBe("hr-request");
    });
    expect(requestCards(html)).toHaveLength(2);
    expect(html).toContain("质量复核暂不可用");
    expect(html).toContain("技术详情");
  });
  it("preserves the selected request when refreshing and clears it for an empty account", async () => {
    await renderPage(async state => {
      state.selectRecord(admin);
      await state.loadPage();
      expect(state.selectedRequestId.value).toBe(admin.request_id);
      state.actorFilter.value = "no-records";
      await state.loadPage();
      expect(state.selectedRequestId.value).toBeNull();
    });
  });
  it("does not attach a late answer to the newly selected request", async () => {
    let finish!: (value: unknown) => void;
    const html = await renderPage(async state => {
      api.getQueryDetail.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
      state.selectRecord(hr);
      api.getQueryDetail.mockResolvedValueOnce({ query: admin, audit: [], conversation: { question: "新请求", answer: "新回答" } });
      state.selectRecord(admin);
      await settle();
      finish({ query: hr, audit: [], conversation: { question: "旧请求", answer: "迟到的旧回答" } });
      await settle();
      state.activeView.value = "conversation";
    });
    expect(html).toContain("新回答");
    expect(html).not.toContain("迟到的旧回答");
  });
});
