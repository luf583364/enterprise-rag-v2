import { expect, test, type Page } from "@playwright/test";

const root = "/api/admin/entity-registry";
const rule = { rule_id: "sales", display_name: "销售月报", rule_version: 2, revision: 4, source_id: "销售数据库", enabled: true, source_ready: true, reason_code: "allowed", can_execute: true };
const grant = { grant_id: "g1", subject_type: "DEPARTMENT", subject_id: "sales", resource_id: "sales", status: "ACTIVE", revision: 1 };
const section = { status: "empty", items: [], observed_at: null, reason_code: null };
const records = [1, 2].map(version => ({
  release_id: String(version), release_version: version, entity_content_version: "demo-" + version, entities: [],
  published_by: "测试管理员", published_at: "2026-10-21T00:00:00Z", change_summary: "测试版本",
}));
const association = {
  association_id: "test", display_name: "订单与运单", state: "confirmed", basis: "订单编号", source_versions: {},
  result_relation: { source_capability: "销售订单", target_capability: "物流运单", cardinality: "one_to_many",
    entity_namespace: "订单", source_fields: ["订单号"], target_fields: ["订单号"], source_grain: ["订单"], target_grain: ["运单"] },
};
async function setup(page: Page, extraCapabilities: string[] = []) {
  const writes: unknown[] = [];
  page.on("pageerror", error => { throw error; });
  const data: Record<string, unknown> = {
    "/api/auth/me": { user_id: "admin", username: "admin", status: "ACTIVE", role: "admin", must_change_password: false },
    "/api/auth/me/access-context": { user_id: "admin", status: "ACTIVE", roles: [], authorization_revision: 1,
      capabilities: ["system.platform.manage", "system.entity_registry.read", "authorization.grant.read", "authorization.grant.manage",
        "identity.department.read", "business.analytics.execute", "system.data_policy.read", "knowledge.kb.manage", ...extraCapabilities] },
    "/api/knowledge-bases": [],
    "/api/auth/me/preferences": {}, "/api/sessions": [],
    "/api/admin/query-catalog": [{ queryId: "sales", queryType: "report", description: "销售月报", requiredSlots: [], allowedRoles: ["admin"], datasource: "销售数据库" }],
    "/api/admin/data-query-rules": [rule],
    "/api/admin/data-query-rules/sales/grants": [grant, { ...grant, grant_id: "g2", subject_id: "former", status: "REVOKED" }],
    "/api/admin/departments": [{ department_id: "sales", display_name: "销售部", status: "ACTIVE" }],
    "/api/admin/data-services/catalog": { schema_version: "data-service-hub.catalog.v0.1", request_id: "test-only", generated_at: "2026-10-21T00:00:00Z",
      consistency: "per_authority", resources: section, services: section, mappings: section },
    [root]: { runtime_state: { active_release_id: "2", active_release_version: 2, updated_at: records[1].published_at },
      preview: { validation: { valid: true, blocking_issues: [] }, added_entity_ids: [], changed_entity_ids: ["a"], removed_entity_ids: [] } },
    [root + "/entities"]: [{ entity_id: "a", canonical_name: "测试产品", entity_type: "产品", aliases: [], source_bindings: [], revision: 3 }],
    [root + "/binding-options"]: [], [root + "/binding-sources"]: [], [root + "/releases"]: records,
    [root + "/association-catalog"]: { active_release_id: "2", capabilities: [], limitations: [],
      associations: [{ draft: { definition: association, revision: 3 }, publication: "published", validation: "valid", reason_codes: [] }] },
  };
  await page.addInitScript(() => localStorage.setItem("enterprise-rag-v2:session-present", "1"));
  await page.route("**/api/**", route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (!path.startsWith("/api/")) return route.fallback();
    if (path === "/api/sessions" && req.method() === "POST") return route.fulfill({ json: req.postDataJSON() });
    if (req.method() !== "GET") {
      writes.push(req.postDataJSON());
      return route.fulfill({ json: grant });
    }
    return route.fulfill({ status: path in data ? 200 : 404, json: data[path] ?? {} });
  });
  return writes;
}

test("knowledge publication keeps settings and scroll position while reviewing topics", async ({ page }) => {
  await setup(page, ["network.egress_grant.manage", "network.external_model.use"]);
  const kb = { kb_id: "policy", name: "企业制度知识库", file_count: 14, created_at: "2026-01-02T00:00:00Z" };
  const names = ["考勤管理制度.pdf", "出差审批流程.png", "员工请假申请表.docx", "员工手册.pdf",
    "差旅报销标准.xlsx", "考勤管理制度补充说明与跨部门调休申请细则（修订版）.pdf", "调休申请表.docx", "入职须知.pdf",
    "出差登记表.xlsx", "加班申请表.docx", "薪酬制度.pdf", "福利制度.pdf", "休假办法.pdf", "考勤记录.png"];
  const documents = names.map((display_name, i) => ({
    display_name, document_id: "d" + i, revision_id: "r" + i, revision_number: 2, content_hash: "h" + i,
    enabled: true, media_type: "application/octet-stream", byte_size: 1024, created_at: kb.created_at, status: "active", chunk_count: 3, reviewed_validity_term: null,
  }));
  const base = "/api/admin/knowledge-base-operations/kb/policy";
  const data: Record<string, unknown> = {
    "/api/admin/kb": [kb], "/api/admin/kb/policy/files": [], "/api/admin/vector/collections": [],
    "/api/admin/knowledge-base-operations/jobs": [],
    [base + "/documents"]: { kb_id: kb.kb_id, content_version_id: "v", documents, document_count: 14 },
    [base + "/publish-readiness"]: { status: "ready", candidate_content_version_id: "v", candidate_content_manifest_hash: "hash",
      active_document_count: 13, candidate_document_count: 14, business_date_review_enabled: true,
      document_topic_review_enabled: true, document_topic_suggestion_enabled: true, document_topic_confirmation_enabled: true },
    "/api/model-access/v1/state": { active_release_id: "live" },
    "/api/model-access/v1/releases/live": { models: [{ model_entry_id: "e", display_name: "Embedding-3" }],
      purpose_bindings: [{ purpose_id: "embedding", network_mode: "intranet", model_entry_id: "e" }] },
  };
  const confirmations: string[] = [];
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path in data) return route.fulfill({ json: data[path] });
    if (path === base + "/publish") return route.fulfill({ status: 409, json: {} });
    if (path !== base + "/topic-suggestions") return route.fallback();
    const { review } = request.postDataJSON();
    const response = { content_version_id: "v", content_manifest_hash: "hash", next_offset: null, document_topics: [] };
    if (!review) return route.fulfill({ json: response });
    if (review.document_id === "d0") return route.fulfill({ status: 409, json: {
      detail: { code: "KNOWLEDGE_BASE_TOPIC_TEXT_INCOMPLETE", message: "请检查文件解析和 OCR 状态。" },
    } });
    if (review.confirmation_id) {
      confirmations.push(review.confirmation_id);
      return route.fulfill({ json: { ...response, document_topics: [{ ...review, topics: ["考勤"] }] } });
    }
    return route.fulfill({ json: { ...response, disclosure: { ...review, model: "GLM", recipient: "测试服务",
      full_text: "考勤记录\n本月出勤情况以部门审核记录为准。", confirmation_id: "review-1" } } });
  });
  await page.goto("/knowledge");
  await page.getByRole("heading", { name: kb.name }).click();
  await page.getByRole("button", { name: "发布更新" }).click();
  const dialog = page.getByRole("dialog", { name: "发布更新" });
  await expect(dialog.getByRole("button", { name: "确认并发布" })).toBeInViewport();
  await expect(dialog.getByRole("searchbox")).toBeHidden();
  await dialog.getByRole("button", { name: "批量生效日" }).click();
  await expect(page.getByRole("dialog", { name: "批量生效日 · 选择日期" })).toBeVisible();
  await page.keyboard.press("Escape");
  await dialog.getByRole("combobox", { name: "批量有效期" }).click();
  await page.getByRole("option", { name: "永久" }).click();
  await dialog.getByRole("button", { name: "单独调整文件" }).click();
  await dialog.getByRole("combobox", { name: "员工手册.pdf 有效期" }).click();
  await page.getByRole("option", { name: "一年" }).click();
  await dialog.getByRole("button", { name: "单独调整文件" }).click();
  await dialog.getByRole("button", { name: /主题标签/ }).click();
  await dialog.getByRole("button", { name: "预览全文 考勤管理制度.pdf" }).click();
  await expect(dialog.getByText("请检查文件解析和 OCR 状态。")).toBeVisible();
  const search = dialog.getByRole("searchbox");
  await search.fill("请假");
  await expect(dialog.getByPlaceholder("添加标签")).toHaveCount(1);
  await dialog.getByPlaceholder("添加标签").fill("请假，审批");
  await search.clear();
  const preview = dialog.getByRole("button", { name: "预览全文 考勤记录.png" });
  await preview.click();
  await expect(page.getByRole("dialog", { name: "预览全文" })).toContainText("本月出勤情况");
  await page.getByRole("button", { name: "返回列表" }).click();
  await expect(preview).toBeInViewport();
  await expect(preview).toBeFocused();
  expect(confirmations).toEqual([]);
  await preview.click();
  await page.getByRole("button", { name: "确认发送全文并生成标签" }).click();
  await expect(dialog.getByLabel("考勤记录.png 主题标签")).toHaveValue("考勤");
  expect(confirmations).toEqual(["review-1"]);
  await dialog.getByRole("button", { name: "发布设置" }).click();
  await expect(dialog.getByRole("combobox", { name: "批量有效期" })).toContainText("永久");
  const sent = page.waitForRequest(request => request.url().endsWith("/publish"));
  await dialog.getByRole("button", { name: "确认并发布" }).click();
  const payload = (await sent).postDataJSON();
  expect(payload.business_dates).toHaveLength(14);
  expect(payload.business_dates).toContainEqual(expect.objectContaining({ document_id: "d3", validity_term: "one_year" }));
  expect(payload.document_topics).toContainEqual({ document_id: "d2", revision_id: "r2", content_hash: "h2", topics: ["审批", "请假"] });
  await expect(dialog.getByRole("alert")).toBeVisible();
});

test("knowledge archive requires confirmation, supports restore and blocks unsafe purge", async ({ page }) => {
  await setup(page);
  const kb = { kb_id: "kb-111", name: "采购制度", created_at: "2026-01-02T00:00:00Z", file_count: 1 };
  let archived = false, purged = false, blocked = true;
  await page.route("**/api/admin/vector/collections", route => route.fulfill({ json: [] }));
  const actions: string[] = [];
  await page.route("**/api/admin/kb**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/admin/kb" && request.method() === "POST") {
      expect(request.postDataJSON()).toEqual({ kb_id: kb.kb_id, name: kb.kb_id });
      return route.fulfill({ status: 409, json: { detail: "kb already exists" } });
    }
    if (path === "/api/admin/kb") return route.fulfill({ json: archived || purged ? [] : [kb] });
    if (path === "/api/admin/kb/archived") return route.fulfill({ json: archived ? [
      { ...kb, archived_at: kb.created_at, row_version: 3, purging: false },
    ] : [] });
    if (request.method() === "GET") return route.fallback();
    expect(request.method()).toBe("POST");
    const action = path.split("/").pop()!;
    actions.push(action);
    if (action === "purge") {
      expect(request.postDataJSON()).toEqual({ row_version: 3, confirm_kb_id: kb.kb_id });
      if (blocked) return route.fulfill({ status: 409, json: { detail: "历史会话仍在引用此知识库。" } });
      purged = true;
    }
    archived = action === "archive";
    return route.fulfill({ json: { ok: true, fields: { kb_id: kb.kb_id } } });
  });
  await page.goto("/knowledge");
  const dialog = page.getByRole("dialog");
  async function startArchive() {
    await page.getByRole("button", { name: "更多操作：采购制度", exact: true }).click();
    await page.getByRole("menuitem", { name: "归档知识库" }).click();
    await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
  }
  async function archive() {
    await startArchive();
    await dialog.getByRole("button", { name: "归档", exact: true }).click();
    await expect(page.getByRole("heading", { name: kb.name })).toHaveCount(0);
    await page.getByRole("button", { name: "已归档" }).click();
  }
  await startArchive();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  expect(actions).toEqual([]);
  await archive();
  await page.getByRole("button", { name: "恢复" }).click();
  await dialog.getByRole("button", { name: "恢复" }).click();
  await expect(page.getByText("暂无已归档的知识库")).toBeVisible();
  await page.getByRole("button", { name: "知识库列表" }).click();
  await archive();
  await page.getByRole("button", { name: "彻底删除" }).click();
  const input = dialog.getByRole("textbox");
  await input.fill("wrong");
  await input.press("Enter");
  await expect(dialog.getByRole("alert")).toContainText("不匹配");
  expect(actions).toEqual(["archive", "restore", "archive"]);
  await input.fill(kb.kb_id);
  await dialog.getByRole("button", { name: "彻底删除" }).click();
  await expect(dialog.getByRole("alert")).toContainText("仍在引用");
  blocked = false;
  await dialog.getByRole("button", { name: "彻底删除" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("暂无已归档的知识库")).toBeVisible();
  expect(actions).toEqual(["archive", "restore", "archive", "purge", "purge"]);
  await page.getByRole("button", { name: "知识库列表" }).click();
  await page.getByRole("button", { name: "新建知识库" }).click();
  await dialog.getByLabel("知识库 ID").fill(kb.kb_id);
  await dialog.getByRole("button", { name: "创建知识库" }).click();
  await expect(dialog.getByRole("alert")).toContainText("此 ID 已被占用");
});

test("rule settings isolate the grant form and retain its revision", async ({ page }, info) => {
  const writes = await setup(page);
  await page.goto("/admin/query-catalog");
  await expect(page.locator(".subjects")).toContainText("销售部");
  await expect(page.locator(".subjects")).not.toContainText("former");
  await expect(page.getByLabel("操作原因")).toHaveCount(0);
  const open = page.getByRole("button", { name: "设置权限" });
  await page.screenshot({ path: info.outputPath("catalog.png"), animations: "disabled" });
  await open.click();
  const dialog = page.getByRole("dialog", { name: "设置权限" });
  await dialog.getByRole("combobox", { name: "操作原因" }).click();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  await page.getByRole("button", { name: "授权记录" }).click();
  await expect(page.getByRole("dialog")).toContainText("已撤销");
  await page.keyboard.press("Escape");
  await open.click();
  for (const [name, option] of [["操作原因", "日常业务查询"], ["规则授权对象", "销售部"]]) {
    await dialog.getByRole("combobox", { name, exact: true }).click();
    await page.getByRole("option", { name: option, exact: true }).click();
  }
  await page.screenshot({ path: info.outputPath("query.png") });
  expect(writes).toEqual([]);
  await dialog.getByRole("button", { name: "保存规则授权" }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toEqual([expect.objectContaining({ expected_revision: 1, subject_id: "sales", valid_until: null })]);
});

test("dictionary history switches to activation without stacking or publishing", async ({ page }, info) => {
  const writes = await setup(page);
  await page.goto("/admin/dictionaries");
  const history = page.getByRole("button", { name: "发布历史" });
  await expect(history).toBeEnabled();
  await page.screenshot({ path: info.outputPath("dictionary.png"), animations: "disabled" });
  await history.click();
  await page.screenshot({ path: info.outputPath("history.png"), animations: "disabled" });
  await expect(page.getByRole("button", { name: "激活历史版本 v2" })).toBeDisabled();
  await page.getByRole("button", { name: "激活历史版本 v1" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toHaveCount(1);
  await expect(dialog.getByRole("button", { name: "确认激活" })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveAccessibleName("发布历史");
  await page.keyboard.press("Escape");
  for (const name of ["快速新增", "批量粘贴", "发布版本"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(dialog).toHaveCount(1);
    await page.keyboard.press("Escape");
  }
  expect(writes).toEqual([]);
});

test("association edits can be discarded and publication stays explicit", async ({ page }, info) => {
  const writes = await setup(page);
  await page.goto("/admin/data-services");
  await expect(page.getByRole("button", { name: "状态说明" })).toHaveCount(0);
  await page.getByRole("tab", { name: "业务映射" }).click();
  await page.getByRole("button", { name: "关联", exact: true }).click();
  await page.getByRole("button", { name: "关联资料", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "关联知识资料" })).toBeVisible();
  await page.keyboard.press("Escape");
  const edit = page.getByRole("table").getByRole("button", { name: "订单与运单" });
  await edit.click();
  await page.getByLabel("关联名称").fill("未保存");
  await page.keyboard.press("Escape");
  await edit.click();
  await expect(page.getByLabel("关联名称")).toHaveValue("订单与运单");
  await page.screenshot({ path: info.outputPath("association.png") });
  await page.keyboard.press("Escape");
  for (const name of ["版本记录", "预览发布"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("实体字典");
    await page.keyboard.press("Escape");
  }
  expect(writes).toEqual([]);
});
