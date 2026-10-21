import { computed, effectScope, reactive, type Ref } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AnswerViewModelV2 } from "@shared/answer-view-model";
vi.mock("vue", async original => ({ ...(await original<typeof import("vue")>()), useSSRContext: () => ({ modules: new Set() }) }));
vi.mock("@/composables/useColorTheme", () => ({ useColorTheme: () => ({ colorTheme: computed(() => "original") }) }));
import SalesBiMonthlyDetail from "./SalesBiMonthlyDetail.vue";
const scopes: ReturnType<typeof effectScope>[] = [];
interface Bindings {
  previousValue: Ref<unknown>; change: Ref<unknown>; unavailable: Ref<string>; changeNote: Ref<string>;
  amount: (value: unknown) => { value: string; scale: string };
}
function setup(categories = ["2025-11", "2025-12"], values: (string | null)[] = ["100", "120"], hasChange = true) {
  const props = reactive({
    month: "2025-12", comparisonStart: "2025-07", metricId: "sales_amount_total", comparisonLoading: false, comparisonError: "",
    view: { blocks: [{ kind: "metric_grid", items: [{ metric_id: "sales_amount_total", value: "120", unit: "CNY" }] }] } as AnswerViewModelV2,
    comparison: { blocks: [
      { kind: "chart", chart_type: "line", categories, series: [{ values }] },
      { kind: "metric_grid", items: hasChange ? [{ metric_id: "monthly_summary.latest_change", value: "20", formatted_value: "20.00%", unit: "percent" }] : [] },
    ] } as AnswerViewModelV2 | undefined,
  });
  const scope = effectScope(); scopes.push(scope);
  const view = scope.run(() => (SalesBiMonthlyDetail as unknown as { setup(props: object, context: object): Bindings }).setup(props, { expose() {} }))!;
  return { props, view };
}
afterEach(() => scopes.splice(0).forEach(scope => scope.stop()));
describe("single-month comparison presentation", () => {
  it("uses the actual previous calendar month, never the previous available observation", () => {
    const { view } = setup(["2025-10", "2025-12"]);
    expect(view.previousValue.value).toBeUndefined();
    expect(view.change.value).toBeUndefined();
    expect(view.unavailable.value).toContain("未提供上月");
  });
  it("preserves zero and never invents a rate for a zero or unavailable baseline", () => {
    const { view } = setup(undefined, ["0", "120"], false);
    expect(view.previousValue.value).toBe("0");
    expect(view.amount(view.previousValue.value)).toEqual({ value: "0", scale: "元" });
    expect(view.change.value).toBeUndefined(); expect(view.changeNote.value).toContain("不计算变化率");
    const missing = setup(undefined, [null, "120"]);
    expect(missing.view.change.value).toBeUndefined();
  });
  it("does not display a comparison for a different target month", () => {
    const { view } = setup(["2025-10", "2025-11"]);
    expect(view.previousValue.value).toBeUndefined(); expect(view.change.value).toBeUndefined();
  });
  it("distinguishes pending, failed and boundary-limited comparisons", () => {
    const { props, view } = setup();
    props.comparison = undefined; props.comparisonLoading = true;
    expect(view.unavailable.value).toContain("正在加载");
    props.comparisonLoading = false; props.comparisonError = "unavailable";
    expect(view.unavailable.value).toContain("重试");
    props.comparisonError = ""; props.comparisonStart = props.month;
    expect(view.unavailable.value).toContain("范围起点");
  });
  it("keeps authoritative decimal strings intact and labels order counts correctly", () => {
    const { props, view } = setup(undefined, ["9007199254740993.0100", "9007199254740994.0100"]);
    expect(view.previousValue.value).toBe("9007199254740993.0100");
    props.metricId = "sales_order_count";
    props.view = { blocks: [{ kind: "metric_grid", items: [{ metric_id: "sales_order_count", value: "12", unit: "count" }] }] } as AnswerViewModelV2;
    expect(view.amount("12")).toEqual({ value: "12", scale: "单" });
  });
});
