/**
 * TESTS ONLY: anonymized browser visual fixtures; never imported by the app.
 * These responses prove presentation and navigation, not live authorization,
 * ingestion, model execution, or evidence verification. All displayed work is 示例.
 * GET only. The harness must block unknown requests; no live-network fallback.
 */
const at = "2026-09-11T02:00:00Z";
const spaces = [
  ["example-product", "示例产品资料", 3, "up_to_date"],
  ["example-policy", "示例制度资料", 2, "up_to_date"],
  ["example-technical", "示例技术规范", 3, "up_to_date"],
  ["example-operations", "示例操作手册", 1, "ready"],
  ["example-training", "示例培训资料", 0, "no_content"],
].map(([kb_id, name, count, status], index) => ({
  kb_id, name, count, status, created_at: `2026-09-0${index + 1}T02:00:00Z`,
}));

const sessions = ["示例采购文件分析", "示例产品技术手册解读", "示例业务资料查询"].map((title, index) => ({
  session_id: `example-session-${index + 1}`, session_type: "dialogue", title,
  message_revision: 2, created_at: `2026-09-${String(10 - index).padStart(2, "0")}T02:00:00Z`, updated_at: at,
}));

const departments = ["示例行政部", "示例业务部"].map((display_name, index) => ({
  department_id: `example-department-${index + 1}`, department_code: `EXAMPLE-${index + 1}`,
  display_name, status: "ACTIVE", revision: 1, parent_id: null, sort_order: index,
}));
const people = ["ACTIVE", "ACTIVE", "DISABLED", "ARCHIVED"].map((status, index) => {
  const department = departments[index % departments.length];
  const role = index === 0 ? "admin" : index === 1 ? "analyst" : "viewer";
  const labels = { admin: "示例管理员", analyst: "示例分析人员", viewer: "示例只读用户" };
  const allowed = {
    edit: status !== "ARCHIVED", reset_password: status !== "ARCHIVED",
    deactivate: status === "ACTIVE", reactivate: status === "DISABLED",
    archive: status === "DISABLED", restore: status === "ARCHIVED", purge: false,
  };
  return {
    user_id: `example-person-${index + 1}`, username: `example_user_${index + 1}`,
    display_name: `示例用户 ${String.fromCharCode(65 + index)}`,
    email: `example-${index + 1}@example.invalid`, department: department.display_name,
    primary_department_id: department.department_id, primary_department: department,
    phone: null, position: null, timezone: "Asia/Shanghai", language: "zh-CN",
    role, status, is_active: status === "ACTIVE", status_changed_at: at,
    status_changed_by: "example-operator", must_change_password: false,
    failed_login_count: 0, locked_until: null, last_login_at: status === "ACTIVE" ? at : null,
    created_at: "2026-09-01T02:00:00Z", updated_at: at,
    roles: [{ key: `example-${role}`, name: labels[role], type: "CUSTOM" }], role_assignments: [],
    actions: Object.fromEntries(Object.entries(allowed).map(([action, enabled]) => [
      action, { allowed: enabled, reason: enabled ? null : "该示例账号的当前状态不支持此操作" },
    ])),
  };
});

function directory(query) {
  const status = query.get("status") ?? "ALL";
  const text = (query.get("q") ?? "").trim().toLocaleLowerCase();
  const bounded = (value, fallback, max) => Math.min(max, Math.max(1, Math.trunc(Number(value)) || fallback));
  const page = bounded(query.get("page"), 1, 1000);
  const pageSize = bounded(query.get("page_size"), 50, 100);
  const rows = people.filter((person) => (status === "ALL" || person.status === status)
    && [person.display_name, person.username, person.email, person.department]
      .some((value) => value.toLocaleLowerCase().includes(text)));
  return {
    items: structuredClone(rows.slice((page - 1) * pageSize, page * pageSize)),
    total: rows.length, page, page_size: pageSize,
    status_counts: { active: 2, disabled: 1, archived: 1 }, active_admin_count: 1, locked_count: 0,
  };
}

const sampleReport = [
  "## 结论", "",
  "**示例文件已按交付要求、验收材料与待确认事项整理。** 以下仅为界面验收的示例内容，不代表真实文件分析结果。", "",
  "## 文件概览", "",
  "这份示例资料用于展示长文本的阅读层次。正文区保留完整分析，引用详情按需展开，不影响继续提问。", "",
  "## 核心发现", "",
  "1. **交付要求**：示例条款将交付内容分为主文件与配套说明，检查时应分别确认。",
  "2. **验收材料**：示例清单区分文件版本、确认记录与补充说明，避免遗漏。",
  "3. **待确认事项**：未明确的信息单独列示，不补造日期、金额或责任主体。", "",
  "## 行动建议", "",
  "- 整理需要确认的问题，并在原文件中定位相应段落。",
  "- 核对附件版本，再开展后续审阅。", "",
  "*设计验收 · 示例数据。此处没有调用真实模型或处理用户文件。*",
].join("\n");

function documents(space) {
  return Array.from({ length: space.count }, (_, index) => ({
    schema_version: "knowledge-base-document-catalog-item.v1",
    document_id: `${space.kb_id}-document-${index + 1}`,
    revision_id: `${space.kb_id}-revision-${index + 1}`, revision_number: 1,
    display_name: `${space.name}-${index + 1}.pdf`, media_type: "application/pdf",
    byte_size: 124000 + index * 8000, content_hash: "0".repeat(64), enabled: true,
    status: space.status === "up_to_date" ? "active" : "pending_activation",
    chunk_count: space.status === "up_to_date" ? 12 : null, created_at: space.created_at,
  }));
}

/** Return a JSON response body, or undefined for unsupported/read-write requests. */
export function fixtureFor(pathname, method = "GET") {
  if (method.toUpperCase() !== "GET") return undefined;
  const [path, search = ""] = pathname.split("?");
  if (path === "/api/admin/users") return directory(new URLSearchParams(search));
  if (path === "/api/admin/departments") return structuredClone(departments);
  if (path === "/api/sessions") return structuredClone(sessions);
  const sessionMatch = path.match(/^\/api\/sessions\/(example-session-\d+)\/(messages|memory-capability)$/);
  if (sessionMatch) {
    const session = sessions.find((item) => item.session_id === sessionMatch[1]);
    if (!session) return undefined;
    if (sessionMatch[2] === "memory-capability") return {
      session_id: session.session_id, enabled: false, mode: "disabled", session_revision: 2,
      turn_state: "ready", client_history_required: true,
      client_message_writes_allowed: true, expected_revision_required: false,
    };
    return ["user", "assistant"].map((role, index) => ({
      message_id: `${session.session_id}-message-${index + 1}`, session_id: session.session_id,
      role, content: role === "user" ? "请整理这份示例资料，先给结论，再说明核心发现与行动建议。" : sampleReport,
      citations: null, structured_result: null, request_id: null, ordinal: index + 1,
      session_revision: index + 1, idempotent_replay: false,
      delivery_status: "complete", error_code: null, created_at: session.created_at,
    }));
  }
  if (path === "/api/chat/attachments") return [];
  if (path === "/api/chat/attachments/capability") return { mode: "sync_v1" };
  if (path === "/api/admin/kb") return spaces.map((space) => ({
    kb_id: space.kb_id, name: space.name, file_count: space.count,
    owner_actor_id: "example-user", owner_display_name: "示例用户",
    created_at: space.created_at, updated_at: at,
  }));
  if (path === "/api/admin/vector/collections") return spaces.filter((s) => s.status === "up_to_date").map((space) => ({
    collection: `example-collection-${space.kb_id}`, vector_count: space.count * 12,
  }));
  if (path === "/api/knowledge-bases") return spaces.map((space) => ({
    kb_id: space.kb_id, name: space.name, owner_actor_id: "example-user",
    owner_display_name: "示例用户", collection_name: `example-collection-${space.kb_id}`,
    created_at: space.created_at, updated_at: at,
  }));
  if (path === "/api/knowledge-bases/accessible") return {
    schema_version: "readable-knowledge-base-catalog.v1", authorization_revision: 1,
    evaluated_at: at, authorization_revalidate_at: null, catalog_visibility: "granted",
    knowledge_bases: spaces.filter((space) => space.status === "up_to_date").map((space) => ({
      kb_id: space.kb_id, name: space.name, description: "仅供界面验证的示例知识资料。",
      business_domains: ["示例资料"], entity_types: [], active_release_id: `${space.kb_id}-release-1`,
      release_ready_at: at, published_document_count: space.count, grant_sources: ["direct_user"],
    })), unavailable_count: 2,
  };
  if (path === "/api/admin/knowledge-base-operations/jobs") return [];
  const kbMatch = path.match(/^\/api\/admin\/(?:knowledge-base-operations\/kb|kb)\/([^/]+)\/(publish-readiness|documents|files)$/);
  if (!kbMatch) return undefined;
  const space = spaces.find((item) => item.kb_id === kbMatch[1]);
  if (!space) return undefined;
  const active = space.status === "up_to_date";
  const releaseId = active ? `${space.kb_id}-release-1` : null;
  const contentVersionId = space.count ? `${space.kb_id}-content-1` : null;
  if (kbMatch[2] === "publish-readiness") return {
    schema_version: "knowledge-base-publish-readiness.v1", kb_id: space.kb_id, status: space.status,
    expected_active_release_id: releaseId, expected_row_version: 1,
    candidate_content_version_id: contentVersionId,
    candidate_content_manifest_hash: space.count ? "0".repeat(64) : null,
    candidate_document_count: space.count, active_document_count: active ? space.count : 0,
    profile_required: false,
  };
  if (kbMatch[2] === "documents") return {
    schema_version: "knowledge-base-document-catalog.v1", kb_id: space.kb_id,
    content_version_id: contentVersionId, active_release_id: releaseId,
    document_count: space.count, chunk_count: active ? space.count * 12 : null,
    documents: documents(space),
  };
  return documents(space).map((document) => ({
    file_id: document.document_id, kb_id: space.kb_id, filename: document.display_name,
    content_type: document.media_type, size_bytes: document.byte_size,
    status: active ? "ready" : "pending_activation", enabled: true, error: null,
    chunk_count: document.chunk_count, stage: active ? "current_release" : "pending_activation",
    progress: 100, created_at: space.created_at, uploaded_at: space.created_at, updated_at: at,
  }));
}
