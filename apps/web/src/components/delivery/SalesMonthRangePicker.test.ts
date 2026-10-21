import { effectScope, h, nextTick, reactive, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, describe, expect, it, vi } from "vitest";
vi.mock("vue", async original => ({
  ...(await original<typeof import("vue")>()), onMounted: () => {}, onBeforeUnmount: () => {},
  useSSRContext: () => ({ modules: new Set() }),
}));
import SalesMonthRangePicker from "./SalesMonthRangePicker.vue";

interface Props { startMonth: string; endMonth: string; min: string; max: string; disabled?: boolean }
interface Bindings {
  opened: Ref<boolean>; draftStart: Ref<string>; draftEnd: Ref<string>; canConfirm: Ref<boolean>; years: Ref<number[]>;
  presets: Ref<{ label: string; start: string; end: string }[]>;
  show: () => Promise<void>; pick: (month: string) => void; confirm: () => void; close: () => void;
  chooseRange: (start: string, end: string) => void;
  navigateYear: (year: number) => void; revealMonth: (month: string) => void;
  monthKey: (event: KeyboardEvent, month: string) => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const defaults = { startMonth: "2025-01", endMonth: "2025-12", min: "2024-01", max: "2025-12" };
function setup(overrides: Partial<Props> = {}) {
  const props = reactive({ ...defaults, ...overrides });
  const emit = vi.fn(), scope = effectScope(); scopes.push(scope);
  const view = scope.run(() => (SalesMonthRangePicker as unknown as {
    setup: (props: Props, context: object) => Bindings;
  }).setup(props, { emit, expose() {} }))!;
  return { view, props, emit };
}
afterEach(() => scopes.splice(0).forEach(scope => scope.stop()));

describe("sales month range draft", () => {
  it("shows at most two years across ten-year coverage and preserves the selection while paging", async () => {
    const { view, emit } = setup({ min: "2016-03", max: "2025-12", startMonth: "2024-01" }); await view.show();
    expect(view.years.value).toEqual([2024, 2025]);
    view.navigateYear(2016); expect(view.years.value).toEqual([2016, 2017]);
    view.pick("2016-04"); expect(view.canConfirm.value).toBe(false);
    for (const year of [2018, 2020, 2022, 2024]) {
      view.navigateYear(year); expect(view.years.value).toEqual([year, year + 1]);
      expect(view.draftStart.value).toBe("2016-04"); expect(emit).not.toHaveBeenCalled();
    }
    view.pick("2025-10"); view.confirm();
    expect(emit).toHaveBeenLastCalledWith("confirm", "2016-04", "2025-10");
    await view.show(); expect(view.years.value).toEqual([2024, 2025]);
    view.navigateYear(2019); expect(view.years.value).toEqual([2019, 2020]);
    for (const year of [NaN, 2015, 2025, 2020.5]) view.navigateYear(year);
    expect(view.years.value).toEqual([2019, 2020]);
  });
  it("pages keyboard focus and preset endpoints into view without applying the range", async () => {
    const { view, emit } = setup({ min: "2016-01", max: "2025-12", startMonth: "2016-01" }); await view.show();
    view.pick("2016-11");
    await view.monthKey({ key: "ArrowRight", preventDefault() {} } as KeyboardEvent, "2017-12");
    expect(view.years.value).toEqual([2018, 2019]); expect(view.draftStart.value).toBe("2016-11");
    view.revealMonth("2025-12"); expect(view.years.value).toEqual([2024, 2025]);
    expect(emit).not.toHaveBeenCalled(); view.close(); await view.show();
    expect(view.years.value).toEqual([2016, 2017]);
  });
  it("renders only one year for single-year coverage", () => {
    const { view } = setup({ min: "2025-03", max: "2025-11" });
    expect(view.years.value).toEqual([2025]);
  });
  it("keeps clicks and shortcuts local, and applies only a complete confirmed range", async () => {
    const { view, props, emit } = setup(); await view.show();
    view.pick("2024-11"); view.confirm();
    expect(view.canConfirm.value).toBe(false); expect(emit).not.toHaveBeenCalled();
    view.pick("2025-02");
    expect([view.draftStart.value, view.draftEnd.value]).toEqual(["2024-11", "2025-02"]);
    expect([props.startMonth, props.endMonth]).toEqual(["2025-01", "2025-12"]);
    expect(emit).not.toHaveBeenCalled();
    view.confirm(); expect(emit).toHaveBeenCalledTimes(1); expect(emit).toHaveBeenLastCalledWith("confirm", "2024-11", "2025-02");
    expect(view.opened.value).toBe(false);
  });
  it("normalizes a reverse cross-year selection and supports a single month", async () => {
    const { view, emit } = setup(); await view.show();
    view.pick("2025-03"); view.pick("2024-12"); view.confirm();
    expect(emit).toHaveBeenLastCalledWith("confirm", "2024-12", "2025-03");
    await view.show(); view.pick("2024-02"); view.pick("2024-02"); view.confirm();
    expect(emit).toHaveBeenLastCalledWith("confirm", "2024-02", "2024-02");
  });
  it("discards cancelled drafts on reopening and closes on external changes", async () => {
    const { view, props, emit } = setup(); await view.show();
    view.chooseRange("2024-01", "2025-12"); view.close();
    expect(emit).not.toHaveBeenCalled(); await view.show();
    expect([view.draftStart.value, view.draftEnd.value]).toEqual([props.startMonth, props.endMonth]);
    props.disabled = true; await nextTick(); expect(view.opened.value).toBe(false);
    view.pick("2024-02"); view.confirm(); expect(emit).not.toHaveBeenCalled();
  });
  it("derives years, full-year and recent-six-month shortcuts from supplied coverage", async () => {
    const { view, emit } = setup({ startMonth: "2027-12", endMonth: "2028-03", min: "2027-11", max: "2028-03" });
    expect(view.years.value).toEqual([2027, 2028]);
    expect(view.presets.value).toEqual([
      { label: "全部数据", start: "2027-11", end: "2028-03" },
      { label: "2028全年", start: "2028-01", end: "2028-03" },
      { label: "上半年", start: "2028-01", end: "2028-03" },
      { label: "下半年", start: "2028-07", end: "2028-03" },
      { label: "最近6个月", start: "2027-11", end: "2028-03" },
    ]);
    await view.show(); view.chooseRange("2027-11", "2028-03"); expect(emit).not.toHaveBeenCalled();
    view.confirm(); expect(emit).toHaveBeenCalledWith("confirm", "2027-11", "2028-03");
  });
  it("rejects invalid coverage, out-of-range clicks and malformed or reversed presets", async () => {
    const { view } = setup(); await view.show();
    for (const month of ["2023-12", "2026-01", "2025-13", "2025-2", ""]) view.pick(month);
    view.chooseRange("2025-12", "2024-01"); view.chooseRange("2023-12", "2025-12");
    expect([view.draftStart.value, view.draftEnd.value]).toEqual(["2025-01", "2025-12"]);
    const invalid = setup({ min: "invalid" }); await invalid.view.show();
    expect(invalid.view.years.value).toEqual([]); expect(invalid.view.opened.value).toBe(false);
  });
  it("renders a single accessible trigger with an unapplied state", async () => {
    const html = await renderToString(h(SalesMonthRangePicker, defaults));
    expect(html).toContain('aria-haspopup="dialog"'); expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("统计月份，2025 年 01 月 — 2025 年 12 月");
    expect(html).not.toContain('type="month"');
  });
});
