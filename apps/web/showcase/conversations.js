import sample from "./trade-sample.json";
import { at, search } from "./knowledge.js";
const key = "showcase.local.conversations.v1";
const stamp = () => new Date().toISOString();
function message(session_id, role, content, ordinal, citations = null) {
  return {
    session_id,
    message_id: crypto.randomUUID(),
    ordinal,
    session_revision: ordinal,
    role,
    content,
    citations,
    structured_result: null,
    request_id: null,
    idempotent_replay: false,
    delivery_status: "complete",
    error_code: null,
    created_at: at,
  };
}
function initial() {
  return sample.questions.map((q, i) => {
    const id = "demo-session-" + i,
      hit = search(q.question)[0];
    return {
      session: {
        session_id: id,
        session_type: "dialogue",
        network_binding: bind(id, 1),
        title: q.question,
        message_revision: 2,
        created_at: at,
        updated_at: at,
      },
      messages: [
        message(id, "user", q.question, 1),
        message(id, "assistant", hit.preview_text, 2, [hit]),
      ],
    };
  });
}
function load() {
  try {
    return JSON.parse(sessionStorage.getItem(key)) ?? initial();
  } catch {
    return initial();
  }
}
const sessions = load();
function save() {
  sessionStorage.setItem(key, JSON.stringify(sessions));
}
export const availability = {
  contract_version: "model-access.v1",
  availability_revision: "demo-local-v1",
  default_answer_method: "intranet",
  methods: ["intranet", "cloud", "web_search"].map((answer_method) => ({
    answer_method,
    available: answer_method === "intranet",
    reason_code: answer_method === "intranet" ? null : "purpose_model_unavailable",
    recipients: [],
    model_summary:
      answer_method === "intranet" ? [{ purpose_id: "answer", display_name: "离线合成样本" }] : [],
  })),
};
function bind(id, rev) {
  return {
    session_id: id,
    actor_id: "visitor",
    workspace_id: "showcase",
    data_profile_version: "demo-v1",
    answer_method: "intranet",
    revision: rev,
    recipient_set_hash: "0".repeat(64),
    created_at: stamp(),
  };
}
export function conversation(path, method, input, params) {
  if (path === "/api/chat" && method === "POST") {
    const id = crypto.randomUUID(),
      q = String(input.message ?? ""),
      hits = search(q),
      top = hits[0];
    let answer = top
      ? top.preview_text
      : "这批合成资料没有匹配的内容。可以试问“运输延误怎么处理？”或“销售额如何计算？”。";
    let items = top ? [top] : [];
    if (/全年|总共|合计|总计/.test(q) && /销售|运单|外贸/.test(q)) {
      const data = q.includes("外贸")
        ? sample.trades
        : q.includes("运单")
          ? sample.shipments
          : sample.orders;
      answer = `2025 年合成样本共 ${data.length} 条记录。`;
      if (data === sample.orders)
        answer += `销售金额合计 ${data.reduce((s, r) => s + r.amount, 0).toLocaleString("zh-CN")} 元。`;
      items = [
        {
          citation_id: "demo-dataset",
          source_type: "db_row",
          file_name: "trade-sample.json",
          preview_text: answer,
        },
      ];
    }
    const row = sessions.find((r) => r.session.session_id === input.session_id);
    if (!row) return Response.json({ detail: "演示会话不存在" }, { status: 404 });
    if (
      input.expected_session_revision != null &&
      row.session.message_revision !== input.expected_session_revision
    )
      return Response.json({ detail: { code: "session_revision_conflict" } }, { status: 409 });
    row.messages.push(message(input.session_id, "user", q, row.messages.length + 1), {
      ...message(input.session_id, "assistant", answer, row.messages.length + 2, items),
      request_id: id,
    });
    row.session.message_revision = row.messages.length;
    row.session.updated_at = stamp();
    save();
    const events = [
      { type: "start", request_id: id, session_id: input.session_id, timestamp: stamp() },
      {
        type: "route",
        route: items.length ? "doc" : "clarify",
        reason: "offline_sample",
        flags: {},
      },
      { type: "answer_delta", content: answer },
      { type: "citations", items },
      { type: "done", request_id: id, latency_ms: 0 },
    ];
    return new Response(
      events.map((e) => "event: " + e.type + "\ndata: " + JSON.stringify(e) + "\n\n").join(""),
      { headers: { "Content-Type": "text/event-stream" } },
    );
  }
  if (path === "/api/sessions") {
    if (method === "GET")
      return sessions
        .filter(
          (row) =>
            !params.has("session_type") || row.session.session_type === params.get("session_type"),
        )
        .map((row) => row.session);
    if (method === "POST") {
      const id = input.session_id || crypto.randomUUID(),
        existing = sessions.find((row) => row.session.session_id === id);
      if (existing) return existing.session;
      const session = {
        session_id: id,
        session_type: input.session_type || "dialogue",
        title: input.title || "新对话",
        message_revision: 0,
        created_at: stamp(),
        updated_at: stamp(),
        network_binding: bind(id, 1),
      };
      sessions.unshift({ session, messages: [] });
      save();
      return session;
    }
  }
  const m = /^\/api\/sessions\/([^/]+)(?:\/(.*))?$/.exec(path);
  if (!m) return;
  const row = sessions.find((r) => r.session.session_id === m[1]);
  if (!row) return;
  const id = m[1],
    op = m[2],
    session = row.session;
  if (method === "GET") {
    if (!op) return session;
    if (op === "messages") return row.messages;
    if (op === "memory-capability")
      return {
        session_id: id,
        enabled: true,
        mode: "primary",
        session_revision: session.message_revision,
        turn_state: "ready",
        client_history_required: false,
        client_message_writes_allowed: false,
        expected_revision_required: true,
      };
    if (op === "pending-task") return { session_id: id, pending_task: null };
    if (op.endsWith("/feedback")) return { enabled: true, feedback: null };
  }
  if (method === "POST" && op === "title-suggestion")
    return { title: String(input.first_message || "新对话").slice(0, 24), source: "fallback" };
  if ((method === "PATCH" && !op) || (method === "POST" && op === "generated-title")) {
    session.title = String(input.title || input.first_message || session.title).slice(0, 80);
    save();
    return session;
  }
  if (
    method === "PUT" &&
    op === "network-binding" &&
    input.network_preference?.answer_method === "intranet"
  ) {
    session.network_binding = bind(id, (session.network_binding?.revision ?? 0) + 1);
    save();
    return session;
  }
}
