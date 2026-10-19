import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DataQueryRule, SalesDataQueryResponseV1 } from "@shared/dataPlatform";

const deps = vi.hoisted(() => ({ auth: null as unknown, unmount: () => {}, mount: () => {} }));
vi.mock("vue", async original => ({
  ...(await original<typeof import("vue")>()),
  onBeforeUnmount: (callback: () => void) => { deps.unmount = callback; },
  onMounted: (callback: () => void) => { deps.mount = callback; },
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/dataPlatform", () => ({ dataPlatformApi: { rules: vi.fn(), query: vi.fn() } }));
import SalesBiView from "./SalesBiView.vue";
import { dataPlatformApi } from "@/api/dataPlatform";
import { IdentityApiError } from "@/api/identity";

const rule: DataQueryRule = {
  rule_id: "sales_amount_total", source_id: "lf-source", display_name: "销售总额",
  source_version: "lf-frozen-v1", data_as_of: "2025-12-31",
  metric_id: "sales_amount_total", rule_version: "1", definition_hash: "a".repeat(64),
  enabled: true, ready: true, source_ready: true, revision: 1, can_execute: true, reason_code: "allowed",
};
const answer = {
  schema_version: "sales-data-result.v1", request_id: "synthetic-query", trace_id: "synthetic-trace",
  rule_id: "sales_amount_total", rule_version: "1", period_start: "2025-01-01",
  definition_hash: "a".repeat(64),
  period_end_exclusive: "2026-01-01", granularity: "month", source_id: "lf-source",
  answer_view: { schema_version: "answer-view-model.v2", data_as_of: "2025-12-31", blocks: [
    { kind: "metric_grid", items: [{ formatted_value: "9007199254740993.0100" }] },
  ] },
} as SalesDataQueryResponseV1;
interface Bindings {
  result: Ref<SalesDataQueryResponseV1 | null>; rules: Ref<DataQueryRule[]>; error: Ref<string>;
  selectedId: Ref<string>; startMonth: Ref<string>; endMonth: Ref<string>;
  loadRules: () => Promise<void>; queryData: () => Promise<void>; recheckAccess: () => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(): Bindings {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (SalesBiView as unknown as {
    setup(props: object, context: object): Bindings;
  }).setup({}, { expose() {} }))!;
}
async function flush(): Promise<void> { for (let index = 0; index < 5; index++) await nextTick(); }
async function openAndQuery(): Promise<Bindings> {
  const view = setup(); await flush();
  void view.queryData(); await flush();
  return view;
}
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done; }); return { promise, resolve }; }
beforeEach(() => {
  vi.clearAllMocks();
  deps.auth = reactive({
    identityRevision: 1, isAuthenticated: true, allowed: true,
    accessContext: { authorization_revision: 1 }, hasCapability() { return this.allowed; },
    loadAccessContext: vi.fn(async () => {}),
  });
  vi.mocked(dataPlatformApi.rules).mockResolvedValue([rule]);
  vi.mocked(dataPlatformApi.query).mockResolvedValue(answer);
});
afterEach(() => { deps.unmount(); scopes.splice(0).forEach(scope => scope.stop()); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("SalesBiView controlled shared query lifecycle", () => {
  it("loads only rules on entry and refresh, and waits for an explicit query", async () => {
    const view = setup(); await flush(); deps.mount();
    expect(view.selectedId.value).toBe(rule.rule_id);
    expect(view.result.value).toBeNull();
    expect(dataPlatformApi.query).not.toHaveBeenCalled();
    await view.loadRules();
    expect(dataPlatformApi.query).not.toHaveBeenCalled();
    await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(1);
    expect(view.result.value).toEqual(answer);
  });
  it("queries an exact full-month range manually without changing decimals", async () => {
    const view = await openAndQuery();
    expect(dataPlatformApi.query).toHaveBeenCalledWith({
      schema_version: "sales-data-query.v1", rule_id: "sales_amount_total", rule_version: "1",
      definition_hash: rule.definition_hash,
      period_start: "2025-01-01", period_end_exclusive: "2026-01-01", granularity: "month",
    }, expect.any(AbortSignal));
    expect(view.result.value?.answer_view).toEqual(answer.answer_view);
    view.startMonth.value = "2024-02"; view.endMonth.value = "2024-02";
    expect(view.result.value).toBeNull();
    vi.mocked(dataPlatformApi.query).mockResolvedValue({ ...answer, period_start: "2024-02-01", period_end_exclusive: "2024-03-01" });
    await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenLastCalledWith(expect.objectContaining({ period_start: "2024-02-01", period_end_exclusive: "2024-03-01" }), expect.any(AbortSignal));
  });
  it("does not query empty, disabled, unsupported or out-of-range selections", async () => {
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([{ ...rule, can_execute: false }]);
    const view = await openAndQuery();
    expect(dataPlatformApi.query).not.toHaveBeenCalled();
    view.selectedId.value = rule.rule_id; await view.queryData();
    expect(dataPlatformApi.query).not.toHaveBeenCalled();
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([rule]); await view.loadRules();
    const calls = vi.mocked(dataPlatformApi.query).mock.calls.length;
    for (const month of ["2023-12", "2026-01", "2025-13"]) {
      view.startMonth.value = month; await view.queryData();
    }
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(calls);
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([{ ...rule, rule_id: "unpublished-rule" }]); await view.loadRules();
    expect(view.rules.value).toEqual([]);
  });
  it("clears data and aborts a query on a parameter change, ignoring its late response", async () => {
    const pending = deferred<SalesDataQueryResponseV1>();
    vi.mocked(dataPlatformApi.query).mockReturnValueOnce(pending.promise);
    const view = await openAndQuery();
    const signal = vi.mocked(dataPlatformApi.query).mock.calls[0]![1]!;
    view.endMonth.value = "2025-06";
    expect(signal.aborted).toBe(true);
    pending.resolve(answer); await flush(); expect(view.result.value).toBeNull();
  });
  it("aborts old identity lists and queries when identity or authorization changes", async () => {
    const pending = deferred<SalesDataQueryResponseV1>();
    vi.mocked(dataPlatformApi.query).mockReturnValueOnce(pending.promise);
    const view = await openAndQuery();
    const signal = vi.mocked(dataPlatformApi.query).mock.calls[0]![1]!;
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([]);
    (deps.auth as { identityRevision: number }).identityRevision++;
    expect(signal.aborted).toBe(true);
    pending.resolve(answer); await flush(); expect(view.result.value).toBeNull();
    const slow = deferred<DataQueryRule[]>();
    vi.mocked(dataPlatformApi.rules).mockReturnValueOnce(slow.promise);
    const refresh = view.loadRules();
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([]);
    (deps.auth as { accessContext: { authorization_revision: number } }).accessContext.authorization_revision++;
    slow.resolve([rule]); await refresh; await flush(); expect(view.rules.value).toEqual([]);
  });
  it("clears displayed data on lost permission and never requests more data", async () => {
    const view = await openAndQuery();
    (deps.auth as { allowed: boolean }).allowed = false;
    expect(view.result.value).toBeNull(); expect(view.rules.value).toEqual([]);
    expect(dataPlatformApi.rules).toHaveBeenCalledTimes(1);
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(1);
  });
  it("clears data on failed refresh and shows authorization and conflict failures", async () => {
    const view = await openAndQuery();
    vi.mocked(dataPlatformApi.rules).mockRejectedValueOnce(new IdentityApiError("denied", 403));
    const refresh = view.loadRules(); expect(view.result.value).toBeNull();
    await refresh; expect(view.error.value).toContain("没有此规则");
    vi.mocked(dataPlatformApi.query).mockRejectedValueOnce(new IdentityApiError("conflict", 409));
    await view.loadRules(); await view.queryData(); expect(view.error.value).toContain("规则已更新");
  });
  it.each([
    { source_id: "other-source" }, { rule_id: "sales_order_count" },
    { period_start: "2024-01-01" }, { period_end_exclusive: "2025-02-01" },
    { definition_hash: "f".repeat(64) },
  ])("rejects a mismatched response %j", async mismatch => {
    vi.mocked(dataPlatformApi.query).mockResolvedValue({ ...answer, ...mismatch } as SalesDataQueryResponseV1);
    const view = await openAndQuery();
    expect(view.result.value).toBeNull(); expect(view.error.value).toContain("不一致");
  });
  it("aborts on unmount and ignores late content", async () => {
    const pending = deferred<SalesDataQueryResponseV1>();
    vi.mocked(dataPlatformApi.query).mockReturnValueOnce(pending.promise);
    const view = await openAndQuery();
    const signal = vi.mocked(dataPlatformApi.query).mock.calls[0]![1]!;
    deps.unmount(); pending.resolve(answer); await flush();
    expect(signal.aborted).toBe(true); expect(view.result.value).toBeNull();
  });

  it.each([
    [503, "feature disabled: FF_V2_CONTROLLED_DATA_API_V1", "服务暂不可用"],
    [422, "data_query_rule_disabled", "规则已停用"],
    [422, "data_query_rule_not_ready", "数据来源尚未就绪"],
  ] as const)("explains query failure %s without raw implementation errors", async (status, detail, expected) => {
    vi.mocked(dataPlatformApi.query).mockRejectedValueOnce(new IdentityApiError(detail, status));
    const view = await openAndQuery();
    expect(view.result.value).toBeNull(); expect(view.error.value).toContain(expected);
    expect(view.error.value).not.toContain("FF_V2"); expect(view.error.value).not.toContain("data_query_rule_");
  });

  it("rechecks current authority and rule metadata without repeating a business query", async () => {
    const view = await openAndQuery();
    await view.recheckAccess();
    expect((deps.auth as { loadAccessContext: unknown }).loadAccessContext).toHaveBeenCalledWith({ signal: expect.any(AbortSignal), silent: true });
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(1); expect(view.result.value).toEqual(answer);
  });

  it.each([
    { can_execute: false, enabled: false }, { definition_hash: "b".repeat(64) }, { revision: 2 },
  ])("clears old data on remotely changed rule metadata %j", async change => {
    const view = await openAndQuery();
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([{ ...rule, ...change }]);
    await view.recheckAccess();
    expect(view.result.value).toBeNull(); expect(view.error.value).toContain("原结果已清除");
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(1);
  });

  it("clears a remote functional revocation without starting another business request", async () => {
    const view = await openAndQuery();
    (deps.auth as { loadAccessContext: ReturnType<typeof vi.fn> }).loadAccessContext.mockImplementation(async () => {
      (deps.auth as { allowed: boolean }).allowed = false;
    });
    await view.recheckAccess();
    expect(view.result.value).toBeNull(); expect(view.rules.value).toEqual([]);
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(1);
  });

  it("ignores late metadata and aborts its refresh on unmount", async () => {
    const view = await openAndQuery();
    const late = deferred<DataQueryRule[]>(); vi.mocked(dataPlatformApi.rules).mockReturnValueOnce(late.promise);
    const refreshing = view.recheckAccess(); await flush();
    const signal = vi.mocked(dataPlatformApi.rules).mock.calls.at(-1)![0]!;
    deps.unmount(); late.resolve([rule]); await refreshing;
    expect(signal.aborted).toBe(true); expect(view.result.value).toBeNull();
  });

  it("does not poll while idle, preserves unchanged results on focus, and bounds permission checks", async () => {
    vi.useFakeTimers(); const windowTarget = new EventTarget(); const documentTarget = new EventTarget();
    Object.assign(documentTarget, { visibilityState: "visible" });
    vi.stubGlobal("window", windowTarget); vi.stubGlobal("document", documentTarget);
    const view = await openAndQuery(); deps.mount();
    await vi.advanceTimersByTimeAsync(300_000);
    expect(dataPlatformApi.rules).toHaveBeenCalledTimes(1); expect(dataPlatformApi.query).toHaveBeenCalledTimes(1);
    expect(view.result.value).toEqual(answer);
    const late = deferred<DataQueryRule[]>(); vi.mocked(dataPlatformApi.rules).mockReturnValueOnce(late.promise);
    windowTarget.dispatchEvent(new Event("focus")); documentTarget.dispatchEvent(new Event("visibilitychange")); await flush();
    expect(dataPlatformApi.rules).toHaveBeenCalledTimes(2);
    const signal = vi.mocked(dataPlatformApi.rules).mock.calls.at(-1)![0]!;
    await vi.advanceTimersByTimeAsync(10_000); expect(signal.aborted).toBe(true);
    late.resolve([rule]); await flush(); expect(view.result.value).toBeNull(); expect(view.error.value).toContain("复核超时");
    Object.assign(documentTarget, { visibilityState: "hidden" }); await vi.advanceTimersByTimeAsync(30_000);
    expect(dataPlatformApi.rules).toHaveBeenCalledTimes(2);
    deps.unmount(); Object.assign(documentTarget, { visibilityState: "visible" });
    windowTarget.dispatchEvent(new Event("focus")); await vi.advanceTimersByTimeAsync(30_000);
    expect(dataPlatformApi.rules).toHaveBeenCalledTimes(2);
  });
});
