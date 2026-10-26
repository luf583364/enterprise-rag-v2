<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { OfficeWorkbookPlanV1, OfficeSkillPinV1, OfficeWorkbookProposalV1 } from "@shared/chat";
import { managedSkillsApi, skillError } from "@/api/managedSkills";
import type { WorkbookSuggestions, SheetSuggestion } from "@/utils/workbookStructure";

const props = defineProps<{ files: { sourceId: string; label: string }[]; disabled?: boolean; suggestions?: WorkbookSuggestions; requireConfirmation?: boolean;
  skillPin?: OfficeSkillPinV1; sessionId?: string; instruction?: string; mode?: 'trial' | 'employee' }>();
const emit = defineEmits<{ change: [value: OfficeWorkbookPlanV1 | null]; proposal: [value: { ref: string; revision: number } | null] }>();
const preparing = ref(false), preparationError = ref('');
const proposal = ref<OfficeWorkbookProposalV1 | null>(null);
const previousProposalRef = ref<string | null>(null);
let preparationController: AbortController | null = null, proposalPlanJson = '';
const operation = ref<"" | "concat" | "enrich" | "reconcile">("");
const baseline = ref("");
const writeMode = ref<"append" | "fill_empty" | "overwrite">("append");
const outputMode = ref<"new_values" | "baseline_copy">("new_values");
const selections = ref<{ sourceId: string; sheet: string; header: number | ""; firstRow: number | ""; lastRow: number | ""; firstColumn: number | ""; lastColumn: number | "" }[]>([]);
const keys = ref<{ baselineColumn: string; sourceId: string; sourceColumn: string }[]>([]);
const columns = ref<{ sourceId: string; sourceColumn: string; outputColumn: string; baselineColumn: string }[]>([]);
const options = computed(() => props.files.map(file => ({ value: file.sourceId, label: `${file.label} · ${file.sourceId.slice(-6)}` })));
const sourceOptions = computed(() => options.value.filter(file => operation.value === "concat" || file.value !== baseline.value));
const csv = (id: string) => /\.csv$/i.test(props.files.find(file => file.sourceId === id)?.label ?? "");
const confirmed = ref(false);
const applied = new Map<string, SheetSuggestion[]>();
function chooseSheet(sourceId: string, sheet: string) {
  const item = selections.value.find(item => item.sourceId === sourceId);
  if (!item) return;
  const suggestion = props.suggestions?.[sourceId]?.find(item => item.sheet === sheet);
  Object.assign(item, { sheet, header: "", firstRow: "", lastRow: "", firstColumn: "", lastColumn: "" }, suggestion?.range ?? {});
}
const selectedSuggestion = (sourceId: string, sheet: string) => props.suggestions?.[sourceId]?.find(item => item.sheet === sheet);
watch(() => props.files.map(file => file.sourceId).join("\n"), () => {
  selections.value = props.files.map(file => selections.value.find(item => item.sourceId === file.sourceId) ?? {
    sourceId: file.sourceId, sheet: csv(file.sourceId) ? "CSV" : "", header: "", firstRow: "", lastRow: "", firstColumn: "", lastColumn: "",
  });
  keys.value = keys.value.filter(item => props.files.some(file => file.sourceId === item.sourceId));
  columns.value = columns.value.filter(item => props.files.some(file => file.sourceId === item.sourceId));
  if (!props.files.some(file => file.sourceId === baseline.value)) baseline.value = "";
}, { immediate: true });
watch([() => props.suggestions, () => props.files.map(file => file.sourceId).join("\n")], () => {
  for (const id of applied.keys()) if (!props.files.some(file => file.sourceId === id)) applied.delete(id);
  for (const file of props.files) {
    const sheets = props.suggestions?.[file.sourceId];
    if (!sheets?.length || applied.get(file.sourceId) === sheets) continue;
    applied.set(file.sourceId, sheets);
    chooseSheet(file.sourceId, sheets.length === 1 ? sheets[0].sheet : "");
  }
}, { immediate: true });
watch(operation, () => { baseline.value = ""; keys.value = []; columns.value = []; writeMode.value = "append"; outputMode.value = "new_values"; });
const integer = (value: number | "", limit: number) => Number.isInteger(value) && Number(value) >= 1 && Number(value) <= limit;
const issue = computed(() => {
  if (!operation.value) return "请先选择想得到的结果：接在一起、按编号补充资料，或找出差异。";
  if (outputMode.value === "baseline_copy" && (writeMode.value === "append" || csv(baseline.value))) return "完整副本仅支持 XLSX 基准文件及已有列的填空或覆盖；不插列、不修改公式。";
  if (props.files.length < 2 || props.files.length > 15) return "请先选择 2–15 份已就绪的 XLSX 或 CSV 附件，另保留一条任务说明。";
  if (props.files.some(file => !/\.(xlsx|csv)$/i.test(file.label))) return "表格任务只接受 XLSX 或 CSV，请移除其他类型附件。";
  if (operation.value === "reconcile" && props.files.length !== 2) return "对账需要恰好两份文件。多来源补列请选择按键补列。";
  if (selections.value.some(item => !item.sheet.trim() || !integer(item.header,10000) || !integer(item.firstRow,10000) || !integer(item.lastRow,10000) || !integer(item.firstColumn,128) || !integer(item.lastColumn,128) || Number(item.header) >= Number(item.firstRow) || Number(item.firstRow) > Number(item.lastRow) || Number(item.firstColumn) > Number(item.lastColumn))) return "请填写每份文件的工作表、表头行及完整数据选区；数据首行应在表头之后。";
  if (operation.value !== "concat" && !baseline.value) return "请选择基准文件，并明确匹配键与列对应关系。";
  if (operation.value !== "concat" && (!keys.value.length || !columns.value.length)) return "请至少添加一组精确匹配键及一项补列或对账字段。";
  if (keys.value.some(item => !item.baselineColumn.trim() || !item.sourceColumn.trim() || !sourceOptions.value.some(file => file.value === item.sourceId))) return "请完整填写匹配键；组合键请添加多组。";
  if (columns.value.some(item => !item.sourceColumn.trim() || !item.outputColumn.trim() || !sourceOptions.value.some(file => file.value === item.sourceId) || (operation.value === "reconcile" && !item.baselineColumn.trim()))) return "请完整填写来源列、输出列及对账列。";
  if (operation.value !== "concat" && sourceOptions.value.some(file => !keys.value.some(item => item.sourceId === file.value) || !columns.value.some(item => item.sourceId === file.value))) return "每份来源文件都需要明确的匹配键和列对应关系。";
  if (new Set(keys.value.map(item => `${item.sourceId}\n${item.baselineColumn}`)).size !== keys.value.length || new Set(keys.value.map(item => `${item.sourceId}\n${item.sourceColumn}`)).size !== keys.value.length) return "同一来源的匹配键不能重复。";
  if (new Set(columns.value.map(item => `${item.sourceId}\n${item.sourceColumn}`)).size !== columns.value.length || new Set(columns.value.map(item => `${item.sourceId}\n${item.outputColumn}`)).size !== columns.value.length) return "同一文件的来源列和输出列不能重复映射。";
  if (operation.value === "enrich" && new Set(columns.value.map(item => item.outputColumn)).size !== columns.value.length) return "多个来源不能同时写入同一输出列。请分别命名输出列，或明确选择唯一来源，系统不会按文件顺序覆盖。";
  return "";
});
const plan = computed<OfficeWorkbookPlanV1 | null>(() => issue.value || !operation.value ? null : ({
  schema_version: "office-workbook-plan.v1", operation: operation.value, output_mode: outputMode.value,
  write_mode: operation.value === "enrich" ? writeMode.value : "append", normalization: "none",
  inputs: selections.value.map(item => ({ source_id: item.sourceId, role: item.sourceId === baseline.value ? "baseline" : "source",
    sheet: item.sheet, header_row: Number(item.header), first_row: Number(item.firstRow), last_row: Number(item.lastRow),
    first_column: Number(item.firstColumn), last_column: Number(item.lastColumn),
    ...(csv(item.sourceId) ? { csv_options: { encoding: "utf-8-sig" as const, delimiter: "comma" as const } } : {}),
  })),
  keys: keys.value.map(item => ({ baseline_column: item.baselineColumn, source_id: item.sourceId, source_column: item.sourceColumn })),
  columns: columns.value.map(item => ({ source_id: item.sourceId, source_column: item.sourceColumn, output_column: item.outputColumn,
    ...(operation.value === "reconcile" ? { baseline_column: item.baselineColumn } : {}),
  })),
}));
// Parent renders may recreate the file list without changing the confirmed request.
watch([() => JSON.stringify(plan.value), () => props.requireConfirmation], () => {
  if (proposal.value && JSON.stringify(plan.value) !== proposalPlanJson) { proposal.value = null; emit('proposal', null); }
  confirmed.value = false; emit("change", props.requireConfirmation ? null : plan.value);
}, { immediate: true, flush: "sync" });
function confirmRange() { if (plan.value && !props.disabled && !preparing.value) { confirmed.value = true; emit('proposal', proposal.value?.plan ? { ref: proposal.value.proposal_id, revision: proposal.value.revision } : null); emit("change", plan.value); } }
function invalidatePreparation() {
  preparationController?.abort(); preparing.value = false; proposal.value = null; proposalPlanJson = '';
  confirmed.value = false; emit('proposal', null); emit('change', null);
}
watch(() => JSON.stringify([props.sessionId, props.skillPin, props.files]), () => { invalidatePreparation(); previousProposalRef.value = null; });
watch(() => props.instruction, invalidatePreparation);
onBeforeUnmount(() => preparationController?.abort());
async function prepareFromInstruction() {
  if (props.disabled || preparing.value || !props.skillPin || !props.sessionId || !props.instruction?.trim()) return;
  if (props.files.length < 2 || selections.value.some(item => !item.sheet || !integer(item.header,10000) || !integer(item.firstRow,10000) || !integer(item.lastRow,10000) || !integer(item.firstColumn,128) || !integer(item.lastColumn,128))) {
    preparationError.value = '请先选择文件并核对每份文件的工作表、表头和数据范围，再整理要求。'; return;
  }
  const previous = previousProposalRef.value;
  invalidatePreparation(); preparationError.value = ''; preparing.value = true;
  const controller = new AbortController(); preparationController = controller;
  try {
    const result = await managedSkillsApi.prepareWorkbook({ skillPin: props.skillPin, sessionId: props.sessionId, message: props.instruction,
      selections: selections.value.map(item => ({ source_id: item.sourceId, role: 'source', sheet: item.sheet, header_row: Number(item.header),
        first_row: Number(item.firstRow), last_row: Number(item.lastRow), first_column: Number(item.firstColumn), last_column: Number(item.lastColumn),
        ...(csv(item.sourceId) ? { csv_options: { encoding: 'utf-8-sig' as const, delimiter: 'comma' as const } } : {}) })),
      ...(previous ? { previousProposalRef: previous } : {}) }, props.mode ?? 'employee', controller.signal);
    if (controller.signal.aborted) return;
    if (result.schema_version !== 'office-workbook-plan-proposal.v1' || !/^[a-f0-9]{64}$/.test(result.proposal_id) || result.skill_pin.content_hash !== props.skillPin.content_hash) throw new Error('候选计划身份不一致，请重新整理。');
    operation.value = result.plan?.operation ?? ''; await nextTick();
    if (result.plan) {
      const proposed = result.plan;
      if (proposed.inputs.length !== selections.value.length || proposed.inputs.some(input => {
        const selected = selections.value.find(item => item.sourceId === input.source_id);
        return !selected || input.sheet !== selected.sheet || input.header_row !== selected.header || input.first_row !== selected.firstRow
          || input.last_row !== selected.lastRow || input.first_column !== selected.firstColumn || input.last_column !== selected.lastColumn;
      })) throw new Error('候选计划与已选文件范围不一致，请重新整理。');
      baseline.value = proposed.inputs.find(input => input.role === 'baseline')?.source_id ?? '';
      writeMode.value = proposed.write_mode; outputMode.value = proposed.output_mode;
      keys.value = proposed.keys.map(key => ({ baselineColumn:key.baseline_column, sourceId:key.source_id, sourceColumn:key.source_column }));
      columns.value = proposed.columns.map(column => ({ sourceId:column.source_id, sourceColumn:column.source_column, outputColumn:column.output_column, baselineColumn:column.baseline_column ?? '' }));
      await nextTick();
      if (!plan.value) throw new Error('候选计划仍缺少有效字段关系，请核对后重新整理。');
    }
    previousProposalRef.value = result.proposal_id;
    proposalPlanJson = JSON.stringify(plan.value); proposal.value = result;
  } catch (caught) { if (!controller.signal.aborted) preparationError.value = skillError(caught); }
  finally { if (preparationController === controller) preparing.value = false; }
}
</script>

<template>
  <fieldset class="workbook-plan" :disabled="disabled || preparing">
    <legend>{{ requireConfirmation ? '3. 确认处理计划与范围' : '表格处理范围' }}</legend>
    <section v-if="skillPin && sessionId" class="selection" aria-label="自然语言计划准备">
      <strong>用你的要求整理处理计划</strong>
      <p>例如：按订单号，把物流表的承运商和发货日期补到销售表，只填空白，另存结果。先核对下面的文件范围，再点击整理。</p>
      <button type="button" :disabled="!instruction?.trim() || preparing" @click="prepareFromInstruction">{{ preparing ? '正在整理要求…' : '从我的要求整理计划' }}</button>
      <p v-if="preparationError" role="alert" class="warning">{{ preparationError }}</p>
      <p v-for="question in proposal?.clarifications" :key="question" role="status">{{ question }}</p>
      <p v-if="proposal">{{ proposal.plan ? '候选计划已填入下方，请核对后确认；尚未执行文件处理。' : '请在任务要求中补充上述信息，再重新整理；不会默认选择拼接。' }}</p>
    </section>
    <label>你想得到什么结果？<AppSelect v-model="operation" aria-label="表格处理操作" placeholder="请选择处理目标" :options="[{value:'concat',label:'把同类表接在一起'},{value:'enrich',label:'按编号补充资料'},{value:'reconcile',label:'找出两份表的差异'}]" /></label>
    <p v-if="operation === 'concat'" class="warning">将选定记录上下拼接，行数增加；不会把相同订单号合成一行。给销售表补物流信息，请选择“按编号补充资料”。</p>
    <p v-else-if="operation === 'enrich'">例如按订单号给销售表补承运商和发货日期。基准表行数、顺序保持；未匹配的记录留空并说明原因。</p>
    <p v-else-if="operation === 'reconcile'">逐项比较两份表，找出仅一方存在、字段不同和不能可靠匹配的记录。</p>
    <p>仅处理您明确填写的选区；列名按表头原文精确匹配，不自动清洗、不去重。空值与 0、false 分别处理。</p>
    <p>最多 15 份文件，每份不超过 8 MiB；选区到第 10000 行、第 128 列，结果最多 10 万单元格。还需通过内容及处理预算检查，大表不保证可执行。</p>
    <label v-if="operation && operation !== 'concat'">{{ operation === 'enrich' ? '要补充的表（保留它的行数和顺序）' : '作为对照基准的表' }}<AppSelect v-model="baseline" aria-label="基准文件" :options="options" placeholder="请选择基准文件" /></label>
    <p v-if="operation === 'enrich'">各来源分别设置匹配键与列映射；始终按原基准键匹配，不用前一次补列结果改变后续匹配。</p>
    <section v-for="(item,index) in selections" :key="item.sourceId" class="selection">
      <strong>{{ files[index]?.label }} · {{ item.sourceId.slice(-6) }}</strong>
      <label v-if="suggestions?.[item.sourceId]?.length">已识别工作表<AppSelect :model-value="item.sheet" :aria-label="`文件 ${index + 1} 选择工作表`" :disabled="disabled" :options="suggestions[item.sourceId].map(sheet => ({value:sheet.sheet,label:sheet.sheet}))" placeholder="存在多个工作表，请选择一个" @update:model-value="chooseSheet(item.sourceId, String($event))" /></label>
      <p v-if="selectedSuggestion(item.sourceId,item.sheet)?.warning" class="warning">{{ selectedSuggestion(item.sourceId,item.sheet)?.warning }}</p>
      <p v-if="selectedSuggestion(item.sourceId,item.sheet)?.headers.length" class="headers">识别表头：{{ selectedSuggestion(item.sourceId,item.sheet)?.headers.join(' · ') }}</p>
      <p v-if="requireConfirmation && item.header && item.firstRow && item.lastRow">待确认：表头第 {{ item.header }} 行 · 数据第 {{ item.firstRow }}–{{ item.lastRow }} 行 · 第 {{ item.firstColumn }}–{{ item.lastColumn }} 列（{{ Number(item.lastRow) - Number(item.firstRow) + 1 }} 行数据）</p>
      <details :open="!requireConfirmation || !item.header"><summary>手动核对或修改范围</summary>
      <label>工作表<input v-model="item.sheet" :readonly="csv(item.sourceId)" maxlength="256" :aria-label="`文件 ${index + 1} 工作表`" placeholder="按原文件填写工作表名称"></label>
      <p v-if="csv(item.sourceId)">CSV：UTF-8（可带 BOM）、逗号分隔；引号内换行保留。其他编码或分隔符暂不开放。</p>
      <div class="range">
        <label>表头行<input v-model.number="item.header" type="number" min="1" max="10000" :aria-label="`文件 ${index + 1} 表头行`"></label>
        <label>数据首行<input v-model.number="item.firstRow" type="number" min="1" max="10000" :aria-label="`文件 ${index + 1} 数据首行`"></label>
        <label>数据末行<input v-model.number="item.lastRow" type="number" min="1" max="10000" :aria-label="`文件 ${index + 1} 数据末行`"></label>
        <label>首列序号<input v-model.number="item.firstColumn" type="number" min="1" max="128" :aria-label="`文件 ${index + 1} 首列序号`"></label>
        <label>末列序号<input v-model.number="item.lastColumn" type="number" min="1" max="128" :aria-label="`文件 ${index + 1} 末列序号`"></label>
      </div>
      </details>
    </section>
    <template v-if="operation && operation !== 'concat'">
      <strong>精确匹配键</strong>
      <div v-for="(item,index) in keys" :key="index" class="mapping">
        <input v-model="item.baselineColumn" maxlength="256" aria-label="基准匹配列" placeholder="基准匹配列名">
        <AppSelect v-model="item.sourceId" :options="sourceOptions" aria-label="匹配来源文件" placeholder="来源文件" />
        <input v-model="item.sourceColumn" maxlength="256" aria-label="来源匹配列" placeholder="来源匹配列名">
        <button type="button" @click="keys.splice(index,1)">移除匹配键</button>
      </div>
      <button type="button" :disabled="keys.length >= 128" @click="keys.push({baselineColumn:'',sourceId:'',sourceColumn:''})">添加匹配键</button>
    </template>
    <strong v-if="operation">{{ operation === 'enrich' ? '要补充哪些字段？' : '列对应关系' }}</strong><p v-if="operation === 'concat'">不填写映射时，使用原表头列名合并；异名列需要您明确指定同一个输出列名。</p>
    <div v-for="(item,index) in columns" :key="index" class="mapping">
      <AppSelect v-model="item.sourceId" :options="sourceOptions" aria-label="映射来源文件" placeholder="来源文件" />
      <input v-model="item.sourceColumn" maxlength="256" aria-label="来源列名" placeholder="来源列名">
      <input v-if="operation === 'reconcile'" v-model="item.baselineColumn" maxlength="256" aria-label="基准对账列名" placeholder="基准对账列名">
      <input v-model="item.outputColumn" maxlength="256" aria-label="输出列名" placeholder="输出列名">
      <button type="button" @click="columns.splice(index,1)">移除列映射</button>
    </div>
    <button v-if="operation" type="button" :disabled="columns.length >= 2048" @click="columns.push({sourceId:'',sourceColumn:'',outputColumn:'',baselineColumn:''})">添加列映射</button>
    <template v-if="operation === 'enrich'">
      <label>交付方式<AppSelect v-model="outputMode" aria-label="交付方式" :options="[{value:'new_values',label:'新建选区结果表'},{value:'baseline_copy',label:'完整基准工作簿副本'}]" /></label>
      <label>已有内容怎么处理？<AppSelect v-model="writeMode" aria-label="写入方式" :options="[{value:'append',label:'另加结果列，保留原来的列'},{value:'fill_empty',label:'只填空白，已有内容保留'},{value:'overwrite',label:'更新指定列，覆盖已有内容'}]" /></label>
      <p v-if="writeMode === 'overwrite'" role="status">输出副本中所选目标列的已有值将被覆盖；原文件保持不变。</p>
      <p v-if="outputMode === 'new_values'">生成新的选区纯值表，原件保持不变。</p>
      <p v-else>仅修改选区内已有目标单元格，保留完整基准工作簿。首版不支持未物化空白格、插列、图表、宏等复杂特性。公式保留但未重算，计算结果未验证；暂不提供可能触发重算的预览。需当前账号拥有完整原件权限。</p>
    </template>
    <section v-if="plan" class="selection" aria-label="处理计划确认">
      <strong>确认本次会得到什么</strong>
      <p v-if="operation === 'concat'">将 {{ plan.inputs.length }} 份文件的选定记录上下拼接，预计结果 {{ plan.inputs.reduce((total, input) => total + input.last_row - input.first_row + 1, 0) }} 行；不会按编号关联。</p>
      <p v-else-if="operation === 'enrich'">以 {{ files.find(file => file.sourceId === baseline)?.label }} 为准，结果保留 {{ plan.inputs.filter(input => input.role === 'baseline').reduce((total, input) => total + input.last_row - input.first_row + 1, 0) }} 条选区记录及原顺序；按明确的匹配键补充 {{ plan.columns.map(column => column.output_column).join('、') }}。</p>
      <p v-else>按指定键与比较字段进行两表对账，分别说明缺失、差异及不可靠匹配。</p>
      <p v-if="operation === 'enrich'">{{ writeMode === 'fill_empty' ? '只填空白，已有内容保留。' : writeMode === 'overwrite' ? '将覆盖指定目标列的已有内容。' : '新增结果列，不覆盖已有列。' }}未匹配或冲突不自动填零、取首条或扩行。</p>
      <p>原文件保持不变。{{ outputMode === 'baseline_copy' ? '交付完整基准副本，公式未重算，计算结果未验证。' : '交付新建的选区结果文件，不承诺保留整本原工作簿。' }}匹配与异常数量将在执行核验后给出。</p>
    </section>
    <p role="status">{{ issue || '范围已明确。基准重复键不增行；来源冲突及异常保留在结果中。输出为 XLSX 新文件。' }}</p>
    <template v-if="requireConfirmation"><button type="button" :disabled="disabled || !plan || confirmed" @click="confirmRange">{{ confirmed ? '已确认工作表和范围' : '确认以上范围与对应关系' }}</button><p role="status">{{ confirmed ? '已确认本次计划，可以提交任务。修改要求、范围或对应关系后需重新确认。' : '识别结果只是建议，确认后才可提交任务；不会自动执行。' }}</p></template>
  </fieldset>
</template>

<style scoped>
.workbook-plan,.selection { display:grid; gap:10px; min-width:0; border:1px solid var(--c-border); border-radius:10px; padding:12px; }
.workbook-plan { margin:12px 0; } label { display:grid; gap:5px; min-width:0; }.range,.mapping { display:flex; flex-wrap:wrap; gap:8px; }.range label { flex:1; min-width:90px; }.mapping>* { flex:1; min-width:120px; }
summary { cursor:pointer; color:var(--c-brand-link); font-size:var(--text-caption); margin-bottom:8px; } details > label { margin-bottom:8px; }.headers { overflow-wrap:anywhere; }.warning { color:var(--c-warning); }
input { box-sizing:border-box; width:100%; min-width:0; padding:8px; border:1px solid var(--c-border); border-radius:7px; color:var(--c-text); background:var(--c-surface); font:inherit; } p { margin:0; font-size:var(--text-caption); color:var(--c-text-sub); line-height:1.6; } button { padding:7px; border:1px solid var(--c-border); border-radius:7px; color:var(--c-text); background:var(--c-surface); cursor:pointer; } button:disabled { opacity:.5; cursor:not-allowed; } input:focus-visible,button:focus-visible { outline:var(--focus-outline); outline-offset:2px; }
</style>
