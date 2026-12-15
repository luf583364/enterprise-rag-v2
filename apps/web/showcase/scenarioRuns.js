import sample from "./trade-sample.json";
import { findCitation, libraries, search } from "./knowledge.js";

const labels = { none: "关闭", low: "轻量 Low", high: "增强 High", max: "深度 Max" };
const number = (value) => value.toLocaleString("zh-CN");
const amount = (rows) => rows.reduce((sum, row) => sum + row.amount, 0);
const synthetic = "本次处理使用合成快照，日期和数值均供演示。";
const forQuarter = (rows, dates, field) => rows.filter((row) => row[field] >= dates[0] && row[field] < dates[1]);
const periods = {
  q3: ["2025-07-01", "2025-10-01"],
  q4: ["2025-10-01", "2026-01-01"],
};
const finance = "演示销售快照";
const shipping = "演示物流快照";

function observation(id, name, text) {
  return { citation_id: id, source_type: "db_row", file_name: name,
    source_span: "2025 年合成数据快照", preview_text: text };
}

export function scenarioFor(question, precedingQuestion = "") {
  const scenario = sample.scenarios.find((item) => item.question === question.trim());
  if (scenario) return scenario.id;
  if (/销售额/.test(precedingQuestion) && /^(?:2025\s*年\s*)?(?:第四季度|四季度|Q4)[。？?]?$/i.test(question.trim())) return "sales-q4";
  return null;
}

export function describeRun(question, scenario) {
  const goal = (type, after = []) => ({ type, after });
  const options = {
    "cross-library": () => {
      const items = ["KB-02-1", "KB-05-3"].map(findCitation);
      return { route: "doc", items, goals: [goal("knowledge.question_answer")],
        answer: `### 延误怎么处理\n\n${items[0].preview_text} [1]\n\n### 月报怎么记录\n\n${items[1].preview_text} 保留异常记录编号，便于追踪。 [2]` };
    },
    "quarter-report": () => {
      const sales = forQuarter(sample.orders, periods.q4, "date");
      const shipments = forQuarter(sample.shipments, periods.q4, "depart");
      const tonnes = shipments.reduce((sum, row) => sum + row.tonnes, 0);
      const inTransit = shipments.filter((row) => row.status === "在途").length;
      const salesFact = `第四季度销售额 **${number(amount(sales))} 元**，共 **${sales.length} 笔订单**。`;
      const freightFact = `第四季度发运 **${number(tonnes)} 吨**，共 **${shipments.length} 票**，截至 12 月 31 日 **${inTransit} 票在途**。`;
      return { route: "hybrid",
        items: [observation("demo-q4-sales", finance, salesFact), observation("demo-q4-logistics", shipping, freightFact), findCitation("KB-05-1"), findCitation("KB-05-3")],
        goals: [goal("business.descriptive_analysis"), goal("business.descriptive_analysis"), goal("knowledge.question_answer"), goal("delivery.report_request", [1, 2, 3])],
        answer: `## 2025 年第四季度经营报告\n\n统计期间 2025-10-01 至 2025-12-31，数据截至 2025-12-31。 [3]\n\n| 模块 | 核对结果 |\n| --- | --- |\n| 销售 | ${salesFact} [1] |\n| 物流 | ${freightFact} [2] |\n\n### 跟进事项\n\n对仍在途的批次保留到货计划和负责岗位，取得签收凭证后再更新签收状态。 [4]\n\n${synthetic}` };
    },
    "sales-comparison": () => {
      const q3 = forQuarter(sample.orders, periods.q3, "date");
      const q4 = forQuarter(sample.orders, periods.q4, "date");
      const prior = amount(q3), current = amount(q4), change = (100 * (current - prior) / prior).toFixed(1);
      const fact = `第三季度 ${number(prior)} 元，第四季度 ${number(current)} 元，环比变化 ${change}%。`;
      return { route: "hybrid", items: [observation("demo-sales-qoq", finance, fact), findCitation("KB-03-1")],
        goals: [goal("business.comparison"), goal("knowledge.question_answer")],
        answer: `### 销售额对比\n\n${fact} [1]\n\n按订单日期归属季度，以人民币计价，运费独立核算。 [2]` };
    },
    "sales-q4": () => {
      const rows = forQuarter(sample.orders, periods.q4, "date");
      const answer = `2025 年第四季度销售额合计 **${number(amount(rows))} 元**，共 ${rows.length} 笔合成订单。 [1]`;
      return { route: "db", items: [observation("demo-q4-sales", finance, answer)], goals: [goal("business.descriptive_analysis")], answer };
    },
    "missing-period": () => ({
      route: "clarify", items: [], goals: [goal("business.descriptive_analysis")],
      answer: "你想查哪个期间的销售额？这批合成数据覆盖 2025 年，可以直接回复「2025 年第四季度」。",
    }),
  };
  if (scenario && options[scenario]) return options[scenario]();
  if (/全年|总共|合计|总计/.test(question) && /销售|运单|外贸/.test(question)) {
    const data = question.includes("外贸") ? sample.trades : question.includes("运单") ? sample.shipments : sample.orders;
    const answer = `2025 年合成样本共 ${data.length} 条记录。` +
      (data === sample.orders ? `销售金额合计 ${number(amount(data))} 元。` : "");
    return { route: "db", items: [observation("demo-annual", "演示业务快照", answer)], goals: [], answer };
  }
  const top = search(question)[0];
  return top
    ? { route: "doc", items: [top], goals: [goal("knowledge.question_answer")], answer: top.preview_text + " [1]" }
    : { route: "clarify", items: [], goals: [], answer: "没有在演示资料里找到依据。可以试问“运输延误怎么处理？”或“销售额如何计算？”。" };
}

function signature(requestId) {
  // Stable opaque ID for the demo stream; no claim of a real service trace.
  return requestId.replaceAll("-", "").repeat(2).slice(0, 64);
}

export function replay(run, requestId, model, effort) {
  const { items, route, goals } = run;
  const hash = signature(requestId), agentId = "showcase-" + requestId;
  const sources = libraries.filter((item) => items.some((citation) => citation.kb_id === item.kb_id));
  const sourceNames = sources.map((item) => item.name).join("、");
  const selected = sources.map((item) => ({ resource_id: item.kb_id, name: item.name }));
  const ids = selected.map((item) => item.resource_id);
  const operations = [];
  const add = (kind, actor, label, detail, source_name) => {
    const ordinal = operations.length + 1;
    operations.push({ operation_id: "op-" + ordinal.toString(16).padStart(16, "0"),
      parent_operation_id: ordinal === 1 ? null : operations[0].operation_id,
      ordinal, kind, actor, label, detail, source_name });
  };
  add("analyze", "supervisor", "主 Agent 拆分任务与选择模型",
    `分析规划使用示例 Planner。回答生成使用${model.display_name}，推理等级为${labels[effort] ?? "默认"}。本次为浏览器内合成回放。`);
  if (sources.length) {
    add("read", "rag", "从授权目录自动选择知识库",
      `比较 ${libraries.length} 个候选库的业务范围，选中${sourceNames}。检索固定在对应的已发布演示版本。`);
    add("query", "rag", "知识子助手检索与整理引用",
      `从选中库提取 ${items.filter((item) => item.kb_id).length} 条合成文档证据，并保留原文段落。`, sourceNames);
  }
  if (items.some((item) => item.file_name === finance) || route === "db")
    add("query", "sales", "销售子助手计算期间指标", "按订单日期限定范围，汇总销售额并按订单号核对笔数。", finance);
  if (items.some((item) => item.file_name === shipping))
    add("query", "logistics", "物流子助手汇总发运与在途", "按发运日筛选合成运单，分别统计吨数、运单数与在途数。", shipping);
  if (goals.some((goal) => goal.type === "delivery.report_request"))
    add("write", "supervisor", "委派报表子助手生成经营报告", "等待销售、物流和知识任务完成，再为统计口径、数据截止日期及异常跟进生成报告段落。");
  if (items.length)
    add("verify", "supervisor", "核对数字和引用后交付", "复核快照期间、金额单位及引用，合并成一条可追溯回答。");
  else
    add("verify", "supervisor", "补齐查询条件", "当前条件不足以查询或提供有依据的回答，请补充期间或问题范围。");

  const projected = goals.map((goal, index) => ({
    schema_version: "supervisor-goal-projection.v1", ordinal: index + 1,
    requirement_id: `requirement-${index + 1}`, goal_id: `goal-${index + 1}`,
    goal_type: goal.type, depends_on_goal_ids: goal.after.map((id) => `goal-${id}`),
  }));
  const progress = (completed, final = false) => ({
    schema_version: "execution-task-progress.v2", request_id: requestId, agent_run_id: agentId,
    plan_revision: 1, sequence: completed + 1, phase: final ? "delivery" : completed ? "execution" : "planning",
    status: final ? "completed" : "running", elapsed_ms: completed * 320, nodes: [],
    operations: operations.map((operation, index) => ({
      ...operation, status: final || index < completed ? "completed" : index === completed ? "running" : "pending",
      elapsed_ms: final || index < completed ? 320 : null,
    })),
    supervisor_plan: { schema_version: "supervisor-task-plan-projection.v1", plan_hash: hash, plan_revision: 1, goals: projected },
  });
  const events = operations.map((_, index) => ({ type: "task_progress", progress: progress(index) }));
  if (selected.length) events.splice(3, 0, {
    type: "retrieval", planner: "showcase_local_lexical", table_fact_hits: 0, vector_hits: 0, rerank_hits: 0,
    resource_selection: {
      schema_version: "resource-selection-trace.v1", selection_mode: "auto", strategy: "deterministic_ranked",
      outcome: "selected", selector_version: "demo-v2", catalog_hash: hash, hard_scope_applied: false,
      candidate_count: libraries.length, selected_count: selected.length, max_selected: 2,
      selected_resources: selected, searched_resource_ids: ids, hit_resource_ids: ids, failed_resource_ids: [],
      reason_codes: ["synthetic_catalog_match"], duration_ms: 320,
    },
  });
  const final = progress(operations.length, true);
  return { events, final };
}
