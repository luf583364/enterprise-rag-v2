import sample from "./trade-sample.json";
import { at } from "./knowledge.js";
import { answerOptions } from "./models.js";
import { describeRun, replay, scenarioFor } from "./scenarioRuns.js";
const key = "showcase.local.conversations.v2";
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
  return [...sample.questions, ...sample.scenarios].map((q, i) => {
    const id = "demo-session-" + i;
    const run = describeRun(q.question, q.id);
    const request = crypto.randomUUID();
    const { final } = replay(run, request, answerOptions[0], null);
    return {
      session: {
        session_id: id,
        session_type: "dialogue",
        network_binding: bind(id, 1),
        title: q.label ? `演示 · ${q.label}` : q.question,
        message_revision: 2,
        created_at: at,
        updated_at: at,
      },
      messages: [
        message(id, "user", q.question, 1),
        { ...message(id, "assistant", run.answer, 2, run.items), request_id: request,
          structured_result: { version: "message-structured-result.v1", blocks: [], execution_progress: final } },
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
export function recordedQuestion(requestId) {
  for (const row of sessions) {
    const index = row.messages.findIndex((item) => item.request_id === requestId);
    if (index > 0) return row.messages[index - 1].content;
  }
}
function save() {
  sessionStorage.setItem(key, JSON.stringify(sessions));
}
function bind(id, rev, modelId) {
  return {
    session_id: id,
    actor_id: "visitor",
    workspace_id: "showcase",
    data_profile_version: "demo-v1",
    answer_method: "intranet",
    answer_model_entry_id: answerOptions.find((item) => item.model_entry_id === modelId)?.model_entry_id ?? answerOptions[0].model_entry_id,
    revision: rev,
    recipient_set_hash: "0".repeat(64),
    created_at: stamp(),
  };
}
export function conversation(path, method, input, params) {
  if (path === "/api/chat" && method === "POST") {
    const id = crypto.randomUUID(), q = String(input.message ?? "");
    const row = sessions.find((r) => r.session.session_id === input.session_id);
    if (!row) return Response.json({ detail: "演示会话不存在" }, { status: 404 });
    if (
      input.expected_session_revision != null &&
      row.session.message_revision !== input.expected_session_revision
    )
      return Response.json({ detail: { code: "session_revision_conflict" } }, { status: 409 });
    const previous = row.messages.at(-2)?.content;
    const scenario = scenarioFor(q, previous);
    const run = describeRun(q, scenario);
    const clarification = scenario === "missing-period" ? {
      pending_route_state_id: id, resume_token: "showcase-" + id, attempt: 1,
      max_attempts: 2, expires_at: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
    } : null;
    const model = answerOptions.find((item) => item.model_entry_id === row.session.network_binding.answer_model_entry_id)
      ?? answerOptions[0];
    const { events: progress, final } = replay(run, id, model, input.reasoning_effort);
    const events = [
      { type: "start", request_id: id, session_id: input.session_id, timestamp: stamp() },
      {
        type: "route",
        route: run.route,
        reason: "offline_sample",
        flags: {},
        clarification,
      },
      ...progress,
      { type: "citations", items: run.items },
      ...run.answer.split(/(?<=\n)/).map((content) => ({ type: "answer_delta", content })),
      { type: "task_progress", progress: final },
      { type: "done", request_id: id, latency_ms: final.elapsed_ms },
    ];
    const encoder = new TextEncoder();
    let timer, index = 0;
    const stream = new ReadableStream({
      pull(controller) {
        const event = events[index++];
        if (event.type === "done") {
          row.messages.push(message(input.session_id, "user", q, row.messages.length + 1), {
            ...message(input.session_id, "assistant", run.answer, row.messages.length + 2, run.items),
            request_id: id,
            structured_result: { version: "message-structured-result.v1", blocks: [], execution_progress: final },
          });
          row.session.message_revision = row.messages.length;
          row.session.updated_at = stamp();
          save();
        }
        controller.enqueue(encoder.encode("event: " + event.type + "\ndata: " + JSON.stringify(event) + "\n\n"));
        if (index === events.length) controller.close();
        else return new Promise((resolve) => { timer = setTimeout(resolve, event.type === "task_progress" ? 320 : 30); });
      },
      cancel() { clearTimeout(timer); },
    });
    return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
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
        network_binding: bind(id, 1, input.network_preference?.answer_model_entry_id),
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
    if (op?.endsWith("/feedback")) return { enabled: true, feedback: null };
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
    session.network_binding = bind(id, (session.network_binding?.revision ?? 0) + 1, input.network_preference.answer_model_entry_id);
    save();
    return session;
  }
}
