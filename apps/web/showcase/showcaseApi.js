import seed from "virtual:showcase-seed";
import { fixtureFor } from "../../../scripts/fixtures/theme-suite-api.mjs";
import { fixture as services } from "../../../scripts/fixtures/data-services-catalog-sample.mjs";
import { groups, jobs, analyses } from "../../../scripts/fixtures/report-center-sample.mjs";
import { kb, at, knowledge, search, libraries } from "./knowledge.js";
import { conversation, recordedQuestion } from "./conversations.js";
import { modelReads, saveModelAssignments } from "./models.js";
import { rules, query, tradeSnapshot } from "./businessData.js";
import sample from "./trade-sample.json";
const username = import.meta.env.VITE_SHOWCASE_VISITOR,
  passphrase = import.meta.env.VITE_SHOWCASE_PASSPHRASE;
const sessionKey = "showcase.visitor.v1",
  role = { key: "super_admin", name: "演示管理员", type: "SYSTEM" };
const user = {
  ...seed.records["/api/auth/me"],
  user_id: "visitor",
  username,
  display_name: "演示访客（合成数据）",
  roles: [role],
  department: "模拟运营中心",
};
const deny = () =>
  Response.json(
    { detail: { code: "DEMO_READ_ONLY", message: "公开演示为只读模式，此操作已停用。" } },
    { status: 403 },
  );
const logs = sample.questions.map((row, i) => ({
  request_id: "demo-query-" + i,
  ts: at,
  actor_id: user.user_id,
  route: "doc",
  query_type: "document",
  kb_id: kb,
  db_query_id: null,
  latency_ms: 28 + i * 7,
  table_fact_hits: 0,
  vector_hits: 0,
  rerank_hits: 0,
  refused: false,
  reason_codes: ["demo_lexical"],
  answer_preview: row.question,
  schema_version: 1,
}));
const bad = {
  case_id: "demo-case-1",
  status: "pending",
  query: "查一下上次那批货",
  label: "context_resolution",
  metadata: { route: "clarify", top_reason: "缺少订单标识" },
  created_at: at,
  promoted_at: null,
  schema_version: 1,
};
const announcement = {
  id: "demo-welcome",
  kind: "update",
  title: "演示样本已就绪",
  body: "在智能对话选择合成场景，可体验跨库检索、多 Agent 经营报告、模型切换及问题澄清。",
  published_at: at,
};
const notice = {
  id: announcement.id,
  kind: "system",
  status: "info",
  title: announcement.title,
  description: announcement.body,
  occurred_at: at,
  target_id: announcement.id,
  session_id: null,
  announcement_kind: "update",
  read: true,
};
const reportNotice = {
  delivery_record_id: "demo-delivery",
  delivery_revision: 1,
  opened_at: at,
  body: {
    report_name: groups[0].title,
    period: groups[0].period_label,
    data_as_of: at,
    status: "complete",
    material_limitations: ["合成报告示例"],
    secure_link: "/admin/exports",
  },
};
const ref = {
  artifact_id: "demo-monthly",
  artifact_schema_version: "standard-report-definition.v1",
  schema_version: "versioned-artifact-ref.v1",
  revision: 1,
  artifact_hash: seed.sampleHash,
};
const schedule = {
  schedule_id: "demo-monthly",
  revision: 1,
  organization_id: "demo",
  owner_actor_id: "visitor",
  definition_ref: ref,
  template_ref: ref,
  recipient_revision_ref: ref,
  timezone: "Asia/Shanghai",
  recurrence: { frequency: "monthly", local_time: "09:00", day_of_month: 1 },
  readiness_deadline_minutes: 30,
  retry_policy: { max_attempts: 1, retry_delay_seconds: 0 },
  backfill_policy: "latest_only",
  status: "paused",
  created_at: at,
};
const dbSources = ["sales", "logistics"].map((id, i) => ({
  source_id: id,
  display_name: ["演示销售库", "演示物流库"][i],
  status: "enabled",
  source_kind: "analytics_source",
  capabilities: ["QUERY"],
}));
const feedback = {
  feedback_id: "demo-feedback",
  revision: 1,
  value: "like",
  reason: null,
  correction: "",
  updated_at: at,
  request_id: logs[0].request_id,
  question_preview: logs[0].answer_preview,
  case_id: null,
};
const attachments = sample.documents.map((doc, i) => ({
  attachment_ref: doc.id,
  file_name: doc.title + ".txt",
  content_type: "text/plain",
  source_type: "document",
  size_bytes: new TextEncoder().encode(doc.paragraphs.join("\n\n")).length,
  created_at: at,
  source_session_id: "demo-session-" + Math.min(i, sample.questions.length - 1),
  source_session_title: sample.questions[i]?.question ?? "演示资料",
  status: "ready",
}));
function operation(record, review) {
  const hit = search(record.answer_preview)[0];
  const stages = ["query_routing", "execution", "evidence", "analysis", "delivery"].map(
    (layer) => ({
      layer,
      status: "succeeded",
      authority: "primary",
      source_kinds: ["runtime_span"],
      duration_ms: null,
      artifact_refs: [],
      metrics: [],
      reason_codes: ["synthetic_example"],
    }),
  );
  if (review)
    return {
      schema_version: "operation-review.v1",
      request_id: record.request_id,
      generated_at: at,
      query: {
        ...record,
        standalone_query: record.answer_preview,
        answer_preview: hit?.preview_text ?? record.answer_preview,
        disposition: "proceed",
        terminal_stage: "delivery",
        execution_invoked: true,
        retrieval_invoked: true,
      },
      comparison: {
        verdict: "aligned",
        reason_codes: [],
        rows: stages.map((s) => ({
          layer: s.layer,
          expected: "primary_succeeded",
          actual_status: s.status,
          actual_authority: s.authority,
          assessment: "match",
          duration_ms: null,
          metric_count: 0,
          artifact_count: 0,
          reason_codes: [],
        })),
      },
      quality: {
        verdict: "not_assessable",
        checks: [],
        evidence_count: hit ? 1 : 0,
        citation_count: hit ? 1 : 0,
        evidence: hit ? [hit] : [],
        linked_bad_case: null,
        reason_codes: ["synthetic_example"],
      },
    };
  return {
    schema_version: "operation-snapshot.v1",
    request_id: record.request_id,
    trace_id: record.request_id,
    generated_at: at,
    overall_status: "complete",
    runtime: {
      release_id: "demo-v1",
      index_versions: [],
      data_profile_version: "demo-2025",
      configuration_version: null,
      capability_registry_version: null,
      source_binding_version: null,
      policy_snapshot_version: null,
    },
    stages,
    availability: [],
    audit_summary: {
      record_count: 0,
      allowed_count: 0,
      denied_count: 0,
      failed_count: 0,
      reason_codes: [],
    },
  };
}
const reads = {
  ...seed.records,
  "/api/auth/me": user,
  "/api/auth/me/access-context": {
    user_id: user.user_id,
    status: "ACTIVE",
    roles: [role],
    capabilities: seed.capabilities.filter((item) => item !== "model_access.publish"),
    authorization_revision: 1,
  },
  "/api/data/query-rules": rules,
  "/api/admin/sales/publication": { enabled: false, data_version: null, refreshed_at: null },
  "/api/admin/knowledge-base-operations/jobs": [],
  "/api/admin/data-services/catalog": services,
  "/api/chat/agent-runs": [],
  "/api/chat/attachment-assets/capability": {
    schema_version: "chat-attachment-catalog.v1",
    enabled: true,
  },
  "/api/admin/network-policy/egress-grants/sources": {
    schema_version: "network-grant-selection.v1",
    items: [],
    next_cursor: null,
  },
  "/api/admin/network-policy/egress-grants/recipients": {
    schema_version: "network-grant-selection.v1",
    items: [],
    model_access_release_id: "demo-local-v1",
  },
  ...Object.fromEntries(libraries.map(({ kb_id, name }) => ["/api/admin/knowledge-bases/" + kb_id + "/access-control", {
    knowledge_base: {
      kb_id,
      name,
      owner_department_id: null,
      classification_status: "CONFIRMED",
      governance_revision: 1,
    },
    grants: [],
  }])),
  "/api/admin/data-query-rules": rules,
  "/api/admin/database-sources": dbSources,
  "/api/admin/datasources": dbSources.map((s) => ({
    name: s.display_name,
    dialect: "合成快照",
    hostMasked: "浏览器内",
    status: "configured",
  })),
  "/api/admin/query-catalog": rules.map((r) => ({
    queryId: r.rule_id,
    queryType: r.display_name,
    description: "对合成记录按期间统计",
    requiredSlots: ["期间"],
    allowedRoles: ["演示访客"],
    datasource: "demo-2025",
  })),
  "/api/observability/queries": logs,
  "/api/observability/query-actors": [
    { actor_id: "visitor", display_name: user.display_name, username },
  ],
  "/api/observability/answer-feedback": {
    likes: 1,
    dislikes: 0,
    reasons: {},
    total: 1,
    items: [feedback],
  },
  "/api/observability/audit": [],
  "/api/observability/badcases": [bad],
  "/api/observability/bad-candidates": [],
  "/api/admin/overview": {
    metrics: [
      {
        id: "requests",
        icon: "route",
        label: "示例请求数",
        value: String(logs.length),
        delta: "合成样本",
        deltaUp: true,
        tone: "blue",
      },
    ],
    trend: logs.map((l, i) => ({
      date: "12-" + (20 + i),
      requests: 1,
      p95: l.latency_ms,
      avg: l.latency_ms,
    })),
    routeShare: [{ route: "doc", label: "文档检索", value: 100 }],
    anomalies: [],
    pendingBadCases: [bad],
    kbHealth: [
      {
        kbId: kb,
        name: "贸易运营知识库",
        status: "healthy",
        fileCount: 4,
        indexNote: "12 个演示段落",
      },
    ],
  },
  "/api/reports/analysis-outputs": { items: analyses },
  "/api/reports/export-jobs": {
    items: jobs.filter((j) => j.format === "csv" || j.format === "html"),
  },
  "/api/report-notifications": { items: [reportNotice], unread_count: 0 },
  "/api/report-schedules": {
    items: [
      {
        schedule,
        definition_name: "演示销售月报",
        pinned_template_ref: ref,
        version_count: 1,
        can_manage: false,
        latest_run: null,
      },
    ],
  },
  "/api/report-schedules/demo-monthly/runs": { items: [] },
  "/api/notifications/capability": { enabled: true },
  "/api/notifications": {
    schema_version: "notification-center.v1",
    enabled: true,
    items: [notice],
    unread_count: 0,
    truncated: false,
    unavailable_sources: [],
  },
  "/api/notifications/announcements/demo-welcome": announcement,
};
function respond(path, method, input, params) {
  if (path === "/api/auth/login" && method === "POST") {
    if (input.username !== username || input.password !== passphrase)
      return Response.json({ detail: "账号或口令不正确" }, { status: 401 });
    sessionStorage.setItem(sessionKey, "1");
    return { user };
  }
  if (path === "/api/auth/logout" && method === "POST") {
    sessionStorage.removeItem(sessionKey);
    return { ok: true, detail: "已退出" };
  }
  if (sessionStorage.getItem(sessionKey) !== "1")
    return Response.json({ detail: "请先登录演示账号" }, { status: 401 });
  if (path === "/api/model-access/v1/draft" && method === "PUT") return saveModelAssignments(input);
  if (method === "GET" && Object.hasOwn(modelReads, path)) return modelReads[path];
  const chat = conversation(path, method, input, params);
  if (chat !== undefined) return chat;
  const corpus = knowledge(path, method, input);
  if (corpus !== undefined) return corpus;
  if (path === "/api/admin/authorization/explain" && method === "POST") {
    const known =
      input.resource_type === "KNOWLEDGE_BASE"
        ? libraries.some((item) => item.kb_id === input.resource_id)
        : input.resource_type === "DATABASE_SOURCE"
          ? dbSources.some((s) => s.source_id === input.resource_id)
          : input.resource_type === "DATA_QUERY_RULE" &&
            rules.some((r) => r.rule_id === input.resource_id);
    const allowed = known && input.user_id === user.user_id && input.action === "QUERY";
    return {
      actor_id: input.user_id,
      resource_type: input.resource_type,
      resource_id: input.resource_id,
      action: "QUERY",
      decision: allowed ? "ALLOW" : "DENY",
      runtime_mode: "enforce",
      authorization_revision: 1,
      effective_decision_source: "V2",
      account_status: input.user_id === user.user_id ? "ACTIVE" : "UNKNOWN",
      functional_capability:
        input.resource_type === "KNOWLEDGE_BASE"
          ? "knowledge.query.execute"
          : "business.analytics.execute",
      functional_capability_allowed: allowed,
      roles: allowed ? [{ role_id: role.key, role_key: role.key, name: role.name }] : [],
      memberships: [],
      v1_allowed: allowed,
      v2_allowed: allowed,
      resource_available: known,
      availability_reason: null,
      resource_sources: [],
      reason_codes: ["synthetic_example"],
      evaluated_at: at,
    };
  }
  if (method === "POST" && path === "/api/business/analytics") {
    const freight = /运单|发运|物流|配送/.test(input.message),
      label = freight ? "发运量（吨）" : "销售额（元）";
    const data = freight ? sample.shipments : sample.orders;
    const monthly = new Map();
    for (const row of data) {
      const month = (row.date ?? row.depart).slice(0, 7);
      monthly.set(month, (monthly.get(month) ?? 0) + (freight ? row.tonnes : row.amount));
    }
    const total = [...monthly.values()].reduce((a, b) => a + b, 0);
    const narrative =
      "演示按 2025 全年样本汇总，" + label + "合计 " + total.toLocaleString("zh-CN") + "。";
    return {
      decision: {
        capability: "descriptive_analytics",
        confidence: "rule",
        plan: null,
        reason: "synthetic_monthly_overview",
      },
      result: {
        plan_id: "demo-annual",
        generated_at: at,
        data_as_of: at,
        kpis: [{ metric_id: label, value: String(total) }],
        charts: [],
        tables: [{ title: "合成月度明细", columns: ["月份", label], rows: [...monthly] }],
        row_count: data.length,
        source_query_ids: ["demo-annual"],
        narrative_facts: {},
      },
      narrative,
      narrative_mode: "template",
      fallback_used: false,
      warnings: [],
      source: {
        source_profile: "validation_snapshot",
        source_name: "2025 年合成业务数据",
        production_binding_enabled: false,
        limitations: ["此页提供整年概览，指定期间请使用销售或物流看板。"],
      },
    };
  }
  if (
    method === "POST" &&
    ["/api/data/sales/query", "/api/data/logistics/query", "/api/data/period/query"].includes(path)
  ) {
    const rule = rules.find((r) => r.rule_id === input.rule_id);
    if (
      !rule ||
      input.rule_version !== rule.rule_version ||
      input.definition_hash !== rule.definition_hash ||
      !/^20\d\d-\d\d-\d\d$/.test(input.period_start) ||
      !/^20\d\d-\d\d-\d\d$/.test(input.period_end_exclusive) ||
      input.period_start >= input.period_end_exclusive
    )
      return Response.json({ detail: "查询条件与演示规则不符" }, { status: 422 });
    return query(input);
  }
  if (path === "/api/notifications/read" && method === "POST")
    return new Response(null, { status: 204 });
  if (path === "/api/report-notifications/demo-delivery/open" && method === "POST")
    return {
      notification: reportNotice,
      report_snapshot_id: "report-0",
      report_snapshot_revision: 2,
      secure_report_path: "/admin/exports",
    };
  if (method !== "GET") return deny();
  if (path === "/api/chat/attachment-assets") {
    const items = attachments.filter(
      (a) =>
        (!params.get("q") || a.file_name.includes(params.get("q"))) &&
        (!params.get("session_id") || params.get("session_id") === a.source_session_id) &&
        (!params.get("status") || a.status === params.get("status")) &&
        (!params.get("created_from") || a.created_at >= params.get("created_from")) &&
        (!params.get("created_to") ||
          a.created_at.slice(0, 10) <= params.get("created_to").slice(0, 10)),
    );
    return { schema_version: "chat-attachment-catalog.v1", items, next_cursor: null };
  }
  const asset = path.match(/^\/api\/chat\/attachment-assets\/(KB-\d+)\/content$/);
  if (asset && attachments.some((a) => a.attachment_ref === asset[1]))
    return knowledge("/api/admin/files/" + asset[1] + "/download", "GET", {});
  if (/^\/api\/admin\/(database-sources|data-query-rules)\/[^/]+\/grants$/.test(path)) return [];
  const trace = path.match(/^\/api\/admin\/operations\/requests\/([^/]+)(\/review)?$/);
  if (trace) {
    const record = logs.find((r) => r.request_id === trace[1]);
    if (record) return operation(record, trace[2]);
    const question = recordedQuestion(trace[1]);
    if (question) return operation({ ...logs[0], request_id: trace[1], answer_preview: question }, trace[2]);
  }
  if (path === "/api/reports/center") {
    const items = groups.filter(
      (g) =>
        (!params.get("q") || g.title.includes(params.get("q"))) &&
        (!params.get("family") || g.report_family === params.get("family")),
    );
    return {
      items,
      total_groups: items.length,
      total_versions: items.length * 2,
      page: 1,
      page_size: 12,
      integrity_failure_count: 0,
    };
  }
  if (path.startsWith("/api/reports/") && path.endsWith("/preview.html")) {
    const g = groups.find((g) => path.split("/").includes(g.report_id));
    if (g)
      return new Response(
        "<!doctype html><meta charset=utf-8><h1>" +
          g.title +
          "（合成示例）</h1><p>2025 年样本共 " +
          sample.orders.length +
          " 笔订单、" +
          sample.shipments.length +
          " 票发运。</p>",
        { headers: { "Content-Type": "text/html;charset=utf-8" } },
      );
  }
  if (path === "/api/data/foreign-trade/snapshot") return tradeSnapshot();
  const download = path.match(/^\/api\/reports\/([^/]+)\/export\/([^/]+)\/download$/);
  if (download) {
    const job = jobs.find(
      (j) => j.report_id === download[1] && j.artifact_id === download[2] && j.status === "ready",
    );
    if (job?.format === "html")
      return respond("/api/reports/" + job.report_id + "/preview.html", "GET", {}, params);
    if (job?.format === "csv") {
      const lines = [
        ["订单", "日期", "产品", "吨数", "金额（元）"],
        ...sample.orders.map((r) => [r.id, r.date, r.product, r.tonnes, r.amount]),
      ];
      return new Response("\uFEFF" + lines.map((row) => row.join(",")).join("\r\n"), {
        headers: {
          "Content-Type": "text/csv;charset=utf-8",
          "Content-Disposition": "attachment; filename=synthetic-sales.csv",
        },
      });
    }
  }
  if (/^\/api\/admin\/users\/example-[^/]+\/memberships$/.test(path)) return [];
  if (path.startsWith("/api/observability/queries/")) {
    const query = logs.find((l) => path.endsWith("/" + l.request_id));
    if (query) return { query, audit: [] };
  }
  if (path in reads) return reads[path];
  const existing = fixtureFor(path + "?" + params);
  if (existing !== undefined) return existing;
  console.warn("[showcase] missing GET " + path);
  return Response.json({ detail: "演示快照没有这条记录" }, { status: 404 });
}
export function installShowcaseApi() {
  const native = window.fetch.bind(window);
  window.fetch = async (resource, init = {}) => {
    const req = resource instanceof Request ? resource : null;
    const url = new URL(req?.url ?? resource, location.href);
    if (url.origin !== location.origin) return deny();
    const method = (init.method ?? req?.method ?? "GET").toUpperCase();
    if (!url.pathname.startsWith("/api/")) {
      if (method === "GET" && /^\/(assets\/|favicon\.svg$)/.test(url.pathname))
        return native(resource, init);
      return deny();
    }
    (init.signal ?? req?.signal)?.throwIfAborted();
    const body = init.body ?? (req && method !== "GET" ? await req.clone().text() : null);
    let input = {};
    if (typeof body === "string" && body) {
      try {
        input = JSON.parse(body);
      } catch {
        return Response.json({ detail: "无效请求" }, { status: 400 });
      }
    }
    const result = respond(url.pathname, method, input, url.searchParams);
    return result instanceof Response ? result : Response.json(result);
  };
}
