import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DataQueryResponseV1, DataQueryRule, SalesDataQueryResponseV1 } from "@shared/dataPlatform";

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
  comparisonResult: Ref<DataQueryResponseV1 | null>; comparisonError: Ref<string>; comparisonStart: Ref<string>;
  logisticsResults: Ref<DataQueryResponseV1[]>;
  result: Ref<SalesDataQueryResponseV1 | null>; rules: Ref<DataQueryRule[]>; error: Ref<string>;
  selectedId: Ref<string>; startMonth: Ref<string>; endMonth: Ref<string>;
  loadRules: () => Promise<void>; queryData: () => Promise<void>; recheckAccess: () => Promise<void>;
  applyPeriod: (start: string, end: string) => void;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup(props = {}): Bindings {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (SalesBiView as unknown as {
    setup(props: object, context: object): Bindings;
  }).setup(props, { expose() {} }))!;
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
  function monthlySetup(month = "2025-12") {
    vi.mocked(dataPlatformApi.query).mockImplementation(async input => ({
      ...answer, ...input, schema_version: "sales-data-result.v1",
      answer_view: { ...answer.answer_view, blocks: [{ kind: "metric_grid", items: [{ metric_id: "monthly_summary.mean" }] }] },
    } as SalesDataQueryResponseV1));
    const view = setup();
    view.startMonth.value = month; view.endMonth.value = month;
    return view;
  }
  it("loads a separate same-rule six-month comparison for a single month without changing the selected range", async () => {
    const view = monthlySetup(); await flush(); await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(2);
    expect(vi.mocked(dataPlatformApi.query).mock.calls.map(([input]) => input.period_start)).toEqual(["2025-12-01", "2025-07-01"]);
    expect(view.result.value?.period_start).toBe("2025-12-01");
    expect(view.comparisonResult.value?.period_start).toBe("2025-07-01");
    expect([view.startMonth.value, view.endMonth.value]).toEqual(["2025-12", "2025-12"]);
    view.startMonth.value = "2025-11";
    expect(view.result.value).toBeNull(); expect(view.comparisonResult.value).toBeNull();
  });
  it("clamps comparison coverage to the allowed boundary and skips an identical comparison", async () => {
    const view = monthlySetup("2024-02"); await flush(); await view.queryData();
    expect(view.comparisonResult.value?.period_start).toBe("2024-01-01");
    view.startMonth.value = "2024-01"; view.endMonth.value = "2024-01";
    await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(3);
    expect(view.result.value?.period_start).toBe("2024-01-01"); expect(view.comparisonResult.value).toBeNull();
  });
  it.each([
    { source_id: "other-source" }, { period_start: "2025-06-01" }, { definition_hash: "wrong" },
  ])("rejects mismatched comparison bindings while retaining the valid monthly result: %j", async mismatch => {
    const view = monthlySetup(); await flush();
    const original = vi.mocked(dataPlatformApi.query).getMockImplementation()!;
    vi.mocked(dataPlatformApi.query).mockImplementation(async (input, signal) => ({
      ...await original(input, signal), ...(input.period_start === "2025-07-01" ? mismatch : {}),
    } as DataQueryResponseV1));
    await view.queryData();
    expect(view.result.value?.period_start).toBe("2025-12-01"); expect(view.comparisonResult.value).toBeNull();
    expect(view.comparisonError.value).toContain("不一致");
  });
  it("withholds comparisons from a different data cutoff", async () => {
    const view = monthlySetup(); await flush();
    const original = vi.mocked(dataPlatformApi.query).getMockImplementation()!;
    vi.mocked(dataPlatformApi.query).mockImplementation(async (input, signal) => {
      const response = await original(input, signal);
      return input.period_start === "2025-07-01" ? { ...response, answer_view: { ...response.answer_view, data_as_of: "2025-12-30" } } : response;
    });
    await view.queryData();
    expect(view.result.value).not.toBeNull(); expect(view.comparisonResult.value).toBeNull();
    expect(view.comparisonError.value).toContain("截止时间");
  });
  it.each([
    [401, "denied"], [403, "denied"], [409, "conflict"], [503, "unavailable"],
    [422, "data_query_rule_disabled"], [422, "data_query_rule_not_ready"],
  ] as const)("handles comparison failure %s %s without leaving unauthorized or misleading data", async (status, code) => {
    const view = monthlySetup(); await flush();
    const original = vi.mocked(dataPlatformApi.query).getMockImplementation()!;
    vi.mocked(dataPlatformApi.query).mockImplementation(async (input, signal) => {
      if (input.period_start === "2025-07-01") throw new IdentityApiError(code, status);
      return original(input, signal);
    });
    await view.queryData();
    expect(view.comparisonResult.value).toBeNull();
    if (status === 503) { expect(view.result.value).not.toBeNull(); expect(view.comparisonError.value).not.toBe(""); }
    else { expect(view.result.value).toBeNull(); expect(view.error.value).not.toBe(""); }
  });
  it("aborts and ignores a late comparison after a filter change", async () => {
    const view = monthlySetup(); await flush();
    const original = vi.mocked(dataPlatformApi.query).getMockImplementation()!;
    const pending = deferred<DataQueryResponseV1>();
    vi.mocked(dataPlatformApi.query).mockImplementation((input, signal) => input.period_start === "2025-07-01" ? pending.promise : original(input, signal));
    const querying = view.queryData(); await flush();
    expect(view.result.value).not.toBeNull();
    const [input, signal] = vi.mocked(dataPlatformApi.query).mock.calls[1]!;
    view.startMonth.value = "2025-11";
    expect(signal!.aborted).toBe(true);
    pending.resolve(await original(input, signal)); await querying;
    expect(view.comparisonResult.value).toBeNull(); expect(view.result.value).toBeNull();
  });
  function logisticsSetup() {
    const entries = ["shipment_count", "delivery_quantity_total"].map(id => ({
      ...rule, rule_id: id, metric_id: id, source_id: "logistics_lf_2024_2025",
    }));
    vi.mocked(dataPlatformApi.rules).mockResolvedValue(entries);
    vi.mocked(dataPlatformApi.query).mockImplementation(async input => ({
      ...answer, ...input, schema_version: "logistics-data-result.v1", source_id: entries[0]!.source_id,
    } as DataQueryResponseV1));
    return { view: setup({ domain: "logistics" }), entries };
  }
  it("queries both authorized logistics metrics for one period and preserves exact results", async () => {
    const { view } = logisticsSetup(); await flush(); await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(2);
    expect(view.logisticsResults.value.map(result => result.rule_id)).toEqual(["shipment_count", "delivery_quantity_total"]);
    expect(view.logisticsResults.value[1]!.answer_view).toEqual(answer.answer_view);
    view.startMonth.value = "2025-06"; expect(view.logisticsResults.value).toEqual([]);
  });
  it("clears the whole overview when the nonselected rule is revoked", async () => {
    const { view, entries } = logisticsSetup(); await flush(); await view.queryData();
    expect(view.selectedId.value).toBe("delivery_quantity_total");
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([{ ...entries[0]!, can_execute: false }, entries[1]!]);
    await view.recheckAccess();
    expect(view.logisticsResults.value).toEqual([]); expect(view.result.value).toBeNull();
    expect(view.error.value).toContain("原结果已清除");
  });
  it("withholds both logistics results when either response has the wrong binding", async () => {
    const { view } = logisticsSetup(); await flush();
    vi.mocked(dataPlatformApi.query).mockImplementation(async input => ({
      ...answer, ...input, schema_version: "logistics-data-result.v1",
      source_id: input.rule_id === "delivery_quantity_total" ? "unexpected-source" : "logistics_lf_2024_2025",
    } as DataQueryResponseV1));
    await view.queryData();
    expect(view.logisticsResults.value).toEqual([]); expect(view.result.value).toBeNull();
    expect(view.error.value).toContain("不一致");
  });
  it("discards the whole overview on a failed request and ignores the other late response", async () => {
    const { view } = logisticsSetup(); await flush();
    const pending = deferred<DataQueryResponseV1>();
    vi.mocked(dataPlatformApi.query).mockRejectedValueOnce(new IdentityApiError("denied", 403))
      .mockReturnValueOnce(pending.promise);
    await view.queryData();
    expect(view.logisticsResults.value).toEqual([]); expect(view.error.value).toContain("没有此规则");
    expect(vi.mocked(dataPlatformApi.query).mock.calls[1]![1]!.aborted).toBe(true);
    pending.resolve({ ...answer, schema_version: "logistics-data-result.v1", rule_id: "delivery_quantity_total", source_id: "logistics_lf_2024_2025" });
    await flush(); expect(view.logisticsResults.value).toEqual([]);
  });
  it("applies a confirmed cross-year range and queries it exactly once", async () => {
    const view = await openAndQuery();
    vi.mocked(dataPlatformApi.query).mockResolvedValue({ ...answer, period_start: "2024-11-01", period_end_exclusive: "2025-03-01" });
    view.applyPeriod("2024-11", "2025-02");
    expect([view.startMonth.value, view.endMonth.value]).toEqual(["2024-11", "2025-02"]);
    expect(view.result.value).toBeNull(); expect(dataPlatformApi.query).toHaveBeenCalledTimes(2);
    expect(dataPlatformApi.query).toHaveBeenLastCalledWith(expect.objectContaining({ period_start: "2024-11-01", period_end_exclusive: "2025-03-01" }), expect.any(AbortSignal));
    await flush();
    expect(view.result.value).not.toBeNull();
    view.applyPeriod("2023-12", "2025-12"); view.applyPeriod("2025-12", "2024-01");
    expect([view.startMonth.value, view.endMonth.value]).toEqual(["2024-11", "2025-02"]);
    expect(view.result.value).not.toBeNull();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(2);
  });
  it("queries an unchanged confirmed range and keeps the existing error and manual retry flow", async () => {
    const view = await openAndQuery();
    vi.mocked(dataPlatformApi.query).mockRejectedValueOnce(new Error("查询暂不可用"));
    view.applyPeriod("2025-01", "2025-12"); await flush();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(2);
    expect(view.error.value).toBe("查询暂不可用"); expect(view.result.value).toBeNull();
    await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledTimes(3);
    expect(view.error.value).toBe(""); expect(view.result.value).toEqual(answer);
  });
  it("keeps logistics rules and response identity separate from sales", async () => {
    const logisticsRule = { ...rule, rule_id: "shipment_count", metric_id: "shipment_count", source_id: "logistics_lf_2024_2025", display_name: "发货票数" };
    vi.mocked(dataPlatformApi.rules).mockResolvedValue([rule, logisticsRule]);
    const response = { ...answer, schema_version: "logistics-data-result.v1" as const, rule_id: "shipment_count" as const, source_id: logisticsRule.source_id };
    vi.mocked(dataPlatformApi.query).mockResolvedValue(response);
    const view = setup({ domain: "logistics" }); await flush();
    expect(view.rules.value.map(rule => rule.rule_id)).toEqual(["shipment_count"]);
    await view.queryData();
    expect(dataPlatformApi.query).toHaveBeenCalledWith(expect.objectContaining({ schema_version: "logistics-data-query.v1", rule_id: "shipment_count" }), expect.any(AbortSignal));
    expect(view.result.value).toEqual(response);
    vi.mocked(dataPlatformApi.query).mockResolvedValue(answer);
    await view.queryData();
    expect(view.result.value).toBeNull();
    expect(view.error.value).toContain("查询结果与当前规则或期间不一致");
  });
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

  it("shows the specific provider failure on the sales page", async () => {
    const message = "业务端尚未发布可核验的销售额快照";
    vi.mocked(dataPlatformApi.query).mockRejectedValueOnce(new IdentityApiError(message, 409, "SALES_PROVIDER_SNAPSHOT_NOT_READY"));
    const view = await openAndQuery();
    expect(view.error.value).toBe(message);
    expect(view.result.value).toBeNull();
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
