import { describe, expect, it, vi } from "vitest";
import { effectScope, nextTick, reactive, type Ref } from "vue";
import type { OfficeWorkbookPlanV1, OfficeWorkbookProposalV1, OfficeSkillPinV1 } from "@shared/chat";
import { managedSkillsApi } from "@/api/managedSkills";
import WorkbookPlanEditor from "./WorkbookPlanEditor.vue";
import type { WorkbookSuggestions } from "@/utils/workbookStructure";

vi.mock("vue", async original => ({ ...(await original<typeof import("vue")>()), useSSRContext: () => ({ modules: new Set() }), onBeforeUnmount: vi.fn() }));

interface Binding {
  outputMode: Ref<"new_values" | "baseline_copy">;
  writeMode: Ref<"append" | "fill_empty" | "overwrite">;
  operation: Ref<"" | "concat" | "enrich" | "reconcile">;
  baseline: Ref<string>;
  selections: Ref<Array<{ sourceId: string; sheet: string; header: number | ""; firstRow: number | ""; lastRow: number | ""; firstColumn: number | ""; lastColumn: number | "" }>>;
  keys: Ref<Array<{ baselineColumn: string; sourceId: string; sourceColumn: string }>>;
  columns: Ref<Array<{ sourceId: string; sourceColumn: string; outputColumn: string; baselineColumn: string }>>;
  plan: Ref<OfficeWorkbookPlanV1 | null>;
  issue: Ref<string>;
  confirmRange: () => void;
  chooseSheet: (sourceId: string, sheet: string) => void;
  prepareFromInstruction: () => Promise<void>;
  proposal: Ref<OfficeWorkbookProposalV1 | null>;
  preparationError: Ref<string>;
}
interface Props { files: { sourceId: string; label: string }[]; suggestions: WorkbookSuggestions; requireConfirmation: boolean; skillPin?: OfficeSkillPinV1; sessionId?: string; instruction?: string }
async function exercise(test: (binding: Binding, props: Props, emit: ReturnType<typeof vi.fn>) => Promise<void> | void) {
  const props = reactive<Props>({ files: [{ sourceId: "base-ref", label: "基准.xlsx" }, { sourceId: "source-ref", label: "来源.csv" }], suggestions: {}, requireConfirmation: false });
  const scope = effectScope(), emit = vi.fn();
  try {
    const binding = scope.run(() => (WorkbookPlanEditor as unknown as { setup(props: object, context: object): Binding }).setup(props, { emit, expose: () => {} }))!;
    await test(binding, props, emit);
  } finally { scope.stop(); vi.restoreAllMocks(); }
}
function fillRanges(binding: Binding) {
  binding.selections.value.forEach(item => Object.assign(item, { sheet: item.sourceId === "source-ref" ? "CSV" : "数据", header: 1, firstRow: 2, lastRow: 8, firstColumn: 1, lastColumn: 4 }));
}
function fillMatch(binding: Binding) {
  binding.baseline.value = "base-ref";
  binding.keys.value = [{ baselineColumn: "订单号", sourceId: "source-ref", sourceColumn: "订单编号" }];
  binding.columns.value = [{ sourceId: "source-ref", sourceColumn: "金额", outputColumn: "来源金额", baselineColumn: "基准金额" }];
}
describe("explicit workbook scope", () => {
  it("fills a semantic proposal but only submits its identity after explicit confirmation; edits invalidate it", async () => exercise(async (binding, props, emit) => {
    props.requireConfirmation = true;
    props.skillPin = { skill_id:'table', revision:1, skill_version:'1.0.0', content_hash:'a'.repeat(64) };
    props.sessionId = 'owned'; props.instruction = '按订单号补资料，只填空白';
    fillRanges(binding); binding.operation.value = 'enrich'; await nextTick(); fillMatch(binding);
    binding.writeMode.value = 'fill_empty';
    const expected = binding.plan.value!;
    const response = { schema_version:'office-workbook-plan-proposal.v1', proposal_id:'b'.repeat(64), revision:1,
      skill_pin:props.skillPin, plan:expected, missing_slots:[], clarifications:[], session_id:'owned' } as unknown as OfficeWorkbookProposalV1;
    const api = vi.spyOn(managedSkillsApi, 'prepareWorkbook').mockResolvedValue(response);
    await binding.prepareFromInstruction();
    expect(api.mock.calls[0][0]).toMatchObject({ sessionId:'owned', message:props.instruction });
    expect(binding.plan.value).toEqual(expected);
    expect(emit).toHaveBeenLastCalledWith('change', null);
    binding.confirmRange();
    expect(emit).toHaveBeenCalledWith('proposal', { ref:response.proposal_id, revision:1 });
    expect(emit).toHaveBeenLastCalledWith('change', expected);
    props.instruction = '改成覆盖'; await nextTick();
    expect(binding.proposal.value).toBeNull(); expect(emit).toHaveBeenLastCalledWith('change', null);
  }));
  it("keeps ambiguous goals unselected and rejects a response that changes a range", async () => exercise(async (binding, props) => {
    props.skillPin = { skill_id:'table', revision:1, skill_version:'1.0.0', content_hash:'a'.repeat(64) };
    props.sessionId='owned'; props.instruction='合并'; fillRanges(binding); await nextTick();
    const response = { schema_version:'office-workbook-plan-proposal.v1', proposal_id:'b'.repeat(64), revision:1,
      skill_pin:props.skillPin, plan:null, missing_slots:['operation'], clarifications:['上下接还是按键补？'] } as unknown as OfficeWorkbookProposalV1;
    const api = vi.spyOn(managedSkillsApi, 'prepareWorkbook').mockResolvedValue(response);
    await binding.prepareFromInstruction();
    expect(binding.operation.value).toBe(''); expect(binding.proposal.value?.clarifications).toHaveLength(1);
    binding.operation.value='concat'; await nextTick();
    const plan = binding.plan.value!;
    api.mockResolvedValue({ ...response, plan:{...plan,inputs:plan.inputs.map((input,index)=>index?input:{...input,last_row:9})} });
    await binding.prepareFromInstruction();
    expect(binding.proposal.value).toBeNull(); expect(binding.preparationError.value).toContain('范围不一致');
  }));
  it("keeps recognized ranges as suggestions until confirmation and invalidates after edits", async () => exercise(async (binding, props, emit) => {
    binding.operation.value = "concat";
    props.requireConfirmation = true;
    const range = { header: 1, firstRow: 2, lastRow: 3, firstColumn: 1, lastColumn: 3 };
    props.suggestions = { "base-ref": [{ sheet: "数据", range, headers: ["订单", "客户", "数量"], warning: "" }], "source-ref": [{ sheet: "CSV", range, headers: ["订单", "客户", "数量"], warning: "" }] };
    await nextTick();
    expect(binding.plan.value?.inputs[0]).toMatchObject({ sheet: "数据", first_row: 2, last_row: 3 });
    expect(emit).toHaveBeenLastCalledWith("change", null);
    binding.confirmRange(); expect(emit).toHaveBeenLastCalledWith("change", binding.plan.value);
    props.files = props.files.map(file => ({ ...file })); await nextTick();
    expect(emit).toHaveBeenLastCalledWith("change", binding.plan.value);
    binding.selections.value[0].lastRow = 2;
    expect(emit).toHaveBeenLastCalledWith("change", null);
    binding.confirmRange(); expect(emit).toHaveBeenLastCalledWith("change", binding.plan.value);
    props.files.pop(); await nextTick(); expect(emit).toHaveBeenLastCalledWith("change", null);
  }));
  it("requires selecting one sheet and does not overwrite manual edits when another file arrives", async () => exercise(async (binding, props) => {
    const range = { header: 2, firstRow: 3, lastRow: 6, firstColumn: 1, lastColumn: 3 };
    const sheets = [{ sheet: "甲", range, headers: [], warning: "" }, { sheet: "乙", range: null, headers: [], warning: "隐藏内容" }];
    props.suggestions = { "base-ref": sheets }; await nextTick();
    expect(binding.selections.value[0].sheet).toBe("");
    binding.chooseSheet("base-ref", "甲"); expect(binding.selections.value[0].header).toBe(2);
    binding.selections.value[0].lastRow = 5;
    props.suggestions = { ...props.suggestions, "source-ref": [] }; await nextTick();
    expect(binding.selections.value[0].lastRow).toBe(5);
    binding.chooseSheet("base-ref", "乙"); expect(binding.selections.value[0].header).toBe("");
  }));
  it("requires existing-column updates for a full XLSX copy and rejects CSV baseline", async () => exercise(async (binding, props) => {
    fillRanges(binding); binding.operation.value = "enrich"; await nextTick(); fillMatch(binding);
    binding.outputMode.value = "baseline_copy";
    expect(binding.plan.value).toBeNull();
    binding.writeMode.value = "fill_empty";
    expect(binding.plan.value?.output_mode).toBe("baseline_copy");
    props.files[0].label = "基准.csv";
    expect(binding.plan.value).toBeNull();
  }));
  it("requires every range and sheet, then emits only exact selected attachment references", async () => exercise(async (binding, _props, emit) => {
    expect(binding.plan.value).toBeNull();
    expect(binding.operation.value).toBe("");
    expect(binding.selections.value[0].sheet).toBe("");
    fillRanges(binding);
    expect(binding.plan.value).toBeNull();
    binding.operation.value = "concat";
    fillRanges(binding);
    await nextTick();
    expect(binding.plan.value).toMatchObject({ operation: "concat", write_mode: "append", normalization: "none", keys: [], columns: [], inputs: [
      { source_id: "base-ref", role: "source", sheet: "数据", header_row: 1, first_row: 2, last_row: 8, first_column: 1, last_column: 4 },
      { source_id: "source-ref", role: "source", sheet: "CSV", csv_options: { encoding: "utf-8-sig", delimiter: "comma" } },
    ] });
    expect(emit).toHaveBeenLastCalledWith("change", binding.plan.value);
    binding.selections.value[1].lastRow = "";
    await nextTick();
    expect(emit).toHaveBeenLastCalledWith("change", null);
  }));
  it.each(["enrich", "reconcile"] as const)("requires explicit keys and mapped columns for %s", async operation => exercise(async binding => {
    fillRanges(binding); binding.operation.value = operation; await nextTick();
    expect(binding.plan.value).toBeNull();
    fillMatch(binding);
    expect(binding.plan.value).toMatchObject({ operation, write_mode: "append", output_mode: "new_values", keys: [{ baseline_column: "订单号", source_id: "source-ref", source_column: "订单编号" }] });
    expect(binding.plan.value?.columns[0].baseline_column).toBe(operation === "reconcile" ? "基准金额" : undefined);
    binding.keys.value.push({ ...binding.keys.value[0] });
    expect(binding.plan.value).toBeNull();
    expect(binding.issue.value).toContain("不能重复");
  }));
  it("invalidates removed inputs and blocks a third file in two-table operations", async () => exercise(async (binding, props) => {
    fillRanges(binding); binding.operation.value = "reconcile"; await nextTick(); fillMatch(binding);
    expect(binding.plan.value).not.toBeNull();
    props.files.push({ sourceId: "third", label: "third.xlsx" }); await nextTick();
    expect(binding.plan.value).toBeNull(); expect(binding.issue.value).toContain("两份文件");
    props.files = props.files.filter(file => file.sourceId !== "source-ref"); await nextTick();
    expect(binding.keys.value).toEqual([]); expect(binding.columns.value).toEqual([]);
    expect(binding.plan.value).toBeNull();
  }));
  it("clears matching semantics when changing back to concat and rejects bounds", async () => exercise(async binding => {
    fillRanges(binding); binding.operation.value = "enrich"; await nextTick(); fillMatch(binding);
    binding.operation.value = "concat"; await nextTick();
    expect(binding.plan.value?.inputs.every(item => item.role === "source")).toBe(true);
    expect(binding.plan.value?.keys).toEqual([]);
    binding.selections.value[0].lastColumn = 129;
    expect(binding.plan.value).toBeNull();
  }));
  it("requires each enrichment source to have its own keys and mappings", async () => exercise(async (binding, props) => {
    props.files.push({ sourceId: "third", label: "third.xlsx" }); await nextTick();
    fillRanges(binding); binding.operation.value = "enrich"; await nextTick(); fillMatch(binding);
    expect(binding.plan.value).toBeNull(); expect(binding.issue.value).toContain("每份来源文件");
    binding.keys.value.push({ baselineColumn: "订单号", sourceId: "third", sourceColumn: "订单编号" });
    binding.columns.value.push({ sourceId: "third", sourceColumn: "数量", outputColumn: "来源数量", baselineColumn: "" });
    expect(binding.plan.value?.inputs).toHaveLength(3);
    expect(binding.plan.value?.keys).toHaveLength(2);
  }));
});
