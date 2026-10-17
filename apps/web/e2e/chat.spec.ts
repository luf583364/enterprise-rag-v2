import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { OperationReviewV1 } from "../../../packages/shared-types/src/operation-review";
import type { QueryLogRecord } from "../src/types/observability";

async function mockAuthenticatedUser(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("enterprise-rag-v2:session-present", "1");
  });
  // All API calls stay inside the simulated workspace; no real session is used.
  await page.route("**/*", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) {
      await route.fallback();
      return;
    }
    if (path === "/api/auth/me/access-context") {
      await route.fulfill({ json: {
        user_id: "user-e2e", status: "ACTIVE", roles: ["super_admin"],
        capabilities: ["knowledge.kb.read", "knowledge.query.execute", "business.analytics.execute",
          "system.runtime.read", "system.audit.read", "report.read"],
        authorization_revision: 1,
      } });
    } else if (path === "/api/auth/me/preferences") {
      await route.fulfill({ json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null } });
    } else if (path === "/api/knowledge-bases/accessible") {
      await route.fulfill({ json: {
        schema_version: "readable-knowledge-base-catalog.v1", authorization_revision: 1,
        evaluated_at: "2026-09-11T08:00:00+08:00", authorization_revalidate_at: null,
        catalog_visibility: "platform_manager", knowledge_bases: [], unavailable_count: 0,
      } });
    } else if (path === "/api/report-notifications") {
      await route.fulfill({ json: { items: [], unread_count: 0 } });
    } else if (path === "/api/sessions") {
      const session = { session_id: "session-e2e", session_type: "dialogue", title: "测试会话",
        message_revision: 0, created_at: "2026-09-11T08:00:00Z", updated_at: "2026-09-11T08:00:00Z" };
      await route.fulfill({ json: route.request().method() === "GET" ? [session] : session });
    } else if (["/api/sessions/session-e2e/messages", "/api/knowledge-bases", "/api/observability/query-actors"].includes(path)) {
      await route.fulfill({ json: [] });
    } else {
      await route.fulfill({ status: 404, json: { detail: "E2E_API_NOT_CONFIGURED" } });
    }
  });
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      json: {
        user_id: "user-e2e",
        username: "tester",
        display_name: "测试用户",
        email: null,
        department: "IT",
        primary_department_id: null,
        primary_department: null,
        phone: null,
        position: null,
        timezone: "Asia/Shanghai",
        language: "zh-CN",
        role: "admin",
        status: "ACTIVE",
        status_changed_at: null,
        status_changed_by: null,
        is_active: true,
        must_change_password: false,
        failed_login_count: 0,
        locked_until: null,
        last_login_at: null,
        created_at: null,
        updated_at: null,
      },
    });
  });
}

test("unauthenticated users land on the secure workspace sign-in", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveURL(/\/login\?redirect=(%2F|\/)$/);
  await expect(page.getByRole("heading", { name: "登录工作台" })).toBeVisible();
  await expect(page.getByLabel("账号", { exact: true })).toBeVisible();
  await expect(page.getByLabel("密码", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "进入工作台" })).toBeDisabled();
  await expect(page.getByText("经营分析", { exact: true })).toBeVisible();
  await expect(page.getByText("知识检索", { exact: true })).toBeVisible();
  await expect(page.getByText("受控访问", { exact: true })).toBeVisible();
});

async function mockConcurrentDialogue(page: Page): Promise<void> {
  await mockAuthenticatedUser(page);
  await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "测试模型", model_id: "test", is_default: true },
  ]);
  const session = (id: string) => ({ session_id: id, session_type: "dialogue", title: `会话 ${id}`,
    message_revision: 0, created_at: "2026-10-13T08:00:00Z", updated_at: "2026-10-13T08:00:00Z",
    network_binding: { session_id: id, actor_id: "user-e2e", workspace_id: "workspace-default",
      data_profile_version: "profile-e2e", answer_method: "cloud", revision: 1,
      answer_model_entry_id: "model-a", recipient_set_hash: "a".repeat(64), created_at: "2026-10-13T08:00:00Z" },
  });
  await page.route("**/api/sessions", route => route.fulfill({ json:
    route.request().method() === "GET" ? [session("A"), session("B")] : session("C"),
  }));
  await page.route("**/api/sessions/*/messages", route => route.fulfill({ json: [] }));
  await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
    session_id: new URL(route.request().url()).pathname.split("/")[3], enabled: true, mode: "primary",
    session_revision: 0, turn_state: "ready", client_history_required: false,
    client_message_writes_allowed: false, expected_revision_required: true,
  } }));
  // Real page/store/SSE parser; only the API boundary is simulated, with
  // independently controlled streams. This does not validate server/model concurrency.
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    const streams = new Map<string, ReadableStreamDefaultController<Uint8Array>>();
    const requests: { session_id: string; message: string; expected_network_binding_revision: number }[] = [];
    const encoder = new TextEncoder();
    const emit = (id: string, event: { type: string; [key: string]: unknown }) =>
      streams.get(id)!.enqueue(encoder.encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
    Object.assign(window, { dialogueTestRequests: requests, finishDialogueTestStream(id: string) {
      emit(id, { type: "answer_delta", content: `；${id} 完成` });
      emit(id, { type: "done", request_id: `request-${id}`, latency_ms: 100 });
      streams.get(id)!.close(); streams.delete(id);
    } });
    window.fetch = async (input, init) => {
      if (typeof input !== "string" || input !== "/api/chat") return originalFetch(input, init);
      const request = JSON.parse(String(init?.body));
      requests.push(request);
      const body = new ReadableStream<Uint8Array>({ start(controller) {
        streams.set(request.session_id, controller);
        emit(request.session_id, { type: "start", request_id: `request-${request.session_id}`,
          session_id: request.session_id, timestamp: new Date().toISOString() });
        emit(request.session_id, { type: "answer_delta", content: `${request.session_id} 正在回答` });
      } });
      return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
    };
  });
}

test("dialogue isolates concurrent sessions, preserves drafts and shows running sessions", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockConcurrentDialogue(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/dialogue");
  const rail = page.getByLabel("会话列表", { exact: true });
  const item = (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` });
  const textarea = page.getByLabel("输入对话问题", { exact: true });
  const finish = (id: string) => page.evaluate(id =>
    (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream(id), id);
  await textarea.fill("A 的问题");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(item("A").getByLabel("正在处理", { exact: true })).toBeVisible();
  await expect(textarea).toBeEnabled();
  await textarea.fill("A 下一条草稿");
  await expect(page.getByRole("button", { name: "暂存提问", exact: true })).toBeEnabled();
  await expect(page.getByLabel("回答方式", { exact: true })).toHaveAttribute("aria-disabled", "true");
  await item("B").locator(".session-main").click();
  await expect(textarea).toHaveValue("");
  await textarea.fill("B 的问题");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(2);
  await textarea.fill("B 下一条草稿");
  await expect(page.getByText("B 正在回答", { exact: true })).toBeVisible();
  await page.mouse.move(1200, 100);
  await page.screenshot({ path: testInfo.outputPath("two-running-sessions.png") });
  await finish("A");
  await expect(item("A").getByLabel("正在处理", { exact: true })).toHaveCount(0);
  await expect(item("A").getByLabel("有未读回答")).toBeVisible();
  await expect(item("B").getByLabel("正在处理", { exact: true })).toBeVisible();
  await expect(textarea).toHaveValue("B 下一条草稿");
  await expect(page.getByRole("button", { name: "暂存提问", exact: true })).toBeEnabled();
  await expect(page.getByTitle("新建业务对话")).toBeEnabled();
  await page.getByTitle("新建业务对话").click();
  await expect(textarea).toHaveValue("");
  await textarea.fill("C 的问题");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(item("C").getByLabel("正在处理", { exact: true })).toBeVisible();
  await textarea.fill("C 下一条草稿");
  await item("A").locator(".session-main").click();
  await expect(textarea).toHaveValue("A 下一条草稿");
  await expect(page.getByText("A 正在回答；A 完成", { exact: true })).toBeVisible();
  await expect(page.getByText("B 正在回答", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "发送消息", exact: true })).toBeEnabled();
  await finish("B");
  await expect(item("B").getByLabel("正在处理", { exact: true })).toHaveCount(0);
  await item("C").locator(".session-main").click();
  await expect(textarea).toHaveValue("C 下一条草稿");
  await expect(item("C")).toHaveClass(/active/);
  await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
  await expect(item("C").getByLabel("正在处理", { exact: true })).toBeVisible();
  await page.mouse.move(1200, 100);
  await page.screenshot({ path: testInfo.outputPath("session-isolation.png") });
  await finish("C");
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(0);
  const requests = await page.evaluate(() =>
    (window as unknown as { dialogueTestRequests: { session_id: string; message: string; expected_network_binding_revision: number }[] }).dialogueTestRequests);
  expect(requests.map(request => [request.session_id, request.message, request.expected_network_binding_revision]))
    .toEqual([["A", "A 的问题", 1], ["B", "B 的问题", 1], ["C", "C 的问题", 1]]);
  expect(errors).toEqual([]);
});

test("dialogue buffers editable text and dispatches it in its original session", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/dialogue");
  const textarea = page.getByLabel("输入对话问题", { exact: true });
  const rail = page.getByLabel("会话列表", { exact: true });
  const select = (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` }).locator(".session-main").click();
  const finish = (id: string) => page.evaluate(id =>
    (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream(id), id);
  const requests = () => page.evaluate(() =>
    (window as unknown as { dialogueTestRequests: { session_id: string; message: string }[] }).dialogueTestRequests);
  await textarea.fill("A 当前提问");
  await textarea.press("Enter");
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(1);
  const spinner = rail.getByLabel("正在处理", { exact: true }).locator("svg");
  await expect(rail.getByText("处理中", { exact: true })).toHaveCount(0);
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await spinner.evaluate(element => getComputedStyle(element).animationName)).toBe("none");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await textarea.fill("A 待发送提问");
  await textarea.press("Enter");
  const queued = page.getByRole("region", { name: "待发送提问" });
  await expect(queued.getByText("A 待发送提问", { exact: true })).toBeVisible();
  await expect(textarea).toHaveValue("");
  expect((await requests()).length).toBe(1);
  await queued.getByRole("button", { name: "编辑待发送提问 1" }).click();
  await queued.getByRole("textbox", { name: "编辑待发送提问 1" }).fill("A 修改后的提问");
  await queued.getByRole("button", { name: "保存", exact: true }).click();
  await textarea.fill("要删除的提问");
  await textarea.press("Enter");
  await queued.getByRole("button", { name: "删除待发送提问 2" }).click();
  await expect(queued.getByText("要删除的提问", { exact: true })).toHaveCount(0);
  const card = page.locator(".composer-card");
  expect(await queued.evaluate(element => element.closest("form"))).toBeNull();
  for (const width of [1440, 1680, 1920, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(async () => {
      const queuedBounds = await queued.boundingBox();
      const cardBounds = await card.boundingBox();
      expect(queuedBounds!.y + queuedBounds!.height).toBeLessThan(cardBounds!.y);
      expect(Math.abs(queuedBounds!.x - cardBounds!.x)).toBeLessThan(1);
      expect(queuedBounds!.height).toBeLessThan(60);
    }).toPass();
    await expect(queued.getByRole("button", { name: "删除待发送提问 1" })).toBeInViewport();
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.mouse.move(1200, 100);
  await page.screenshot({ path: testInfo.outputPath("queued-message.png") });
  await page.locator(".dialogue-composer").screenshot({ path: testInfo.outputPath("queued-composer.png") });
  await select("B");
  await expect(queued).toHaveCount(0);
  await textarea.fill("B 当前提问");
  await textarea.press("Enter");
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(2);
  await finish("A");
  await expect.poll(async () => (await requests()).map(item => [item.session_id, item.message])).toEqual([
    ["A", "A 当前提问"], ["B", "B 当前提问"], ["A", "A 修改后的提问"],
  ]);
  const sentQuestion = page.locator(".message--user").getByText("A 修改后的提问", { exact: true });
  await expect(sentQuestion).toHaveCount(0);
  await select("A");
  await expect(sentQuestion).toBeVisible();
  await expect(queued).toHaveCount(0);
  await finish("A");
  await finish("B");
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(0);
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("knowledge-only HR users see the minimal welcome without sales claims", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("enterprise-rag-v2:session-present", "1");
  });
  let analyticsCapabilityRequests = 0;
  await page.route("**/*", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) {
      await route.fallback();
      return;
    }
    if (path === "/api/auth/me") {
      await route.fulfill({
        json: {
          user_id: "hr-viewer-e2e",
          username: "hr-viewer",
          display_name: "人事用户",
          email: null,
          department: "人事部",
          primary_department_id: "department-hr",
          primary_department: {
            department_id: "department-hr",
            department_code: "hr",
            display_name: "人事部",
          },
          phone: null,
          position: null,
          timezone: "Asia/Shanghai",
          language: "zh-CN",
          role: "viewer",
          status: "ACTIVE",
          is_active: true,
          status_changed_at: null,
          status_changed_by: null,
          must_change_password: false,
          failed_login_count: 0,
          locked_until: null,
          last_login_at: null,
          created_at: null,
          updated_at: null,
        },
      });
      return;
    }
    if (path === "/api/auth/me/access-context") {
      await route.fulfill({
        json: {
          user_id: "hr-viewer-e2e",
          status: "ACTIVE",
          roles: ["viewer"],
          capabilities: ["knowledge.kb.read", "knowledge.query.execute", "report.read"],
          authorization_revision: 1,
        },
      });
      return;
    }
    if (path === "/api/business/analytics/capabilities") {
      analyticsCapabilityRequests += 1;
      await route.fulfill({ status: 403, json: { detail: "CAPABILITY_DENIED" } });
      return;
    }
    if (path === "/api/auth/me/preferences") {
      await route.fulfill({
        json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null },
      });
      return;
    }
    await route.fulfill({ json: [] });
  });

  await page.goto("/dialogue");

  await expect(page.getByRole("heading", { name: "今天想解决什么问题？" })).toBeVisible();
  await expect(page.locator(".welcome-logo")).toBeVisible();
  await expect(page.locator(".empty-card .subtitle")).toHaveCount(0);
  await expect(page.getByLabel("输入对话问题")).toHaveAttribute(
    "placeholder",
    "输入问题，或上传文件…",
  );
  await expect(page.getByText(/销售|订单|经营数据/)).toHaveCount(0);
  expect(analyticsCapabilityRequests).toBe(0);
});

async function mockGovernedAnswerModelBinding(
  page: Page,
  models: { model_entry_id: string; display_name: string; model_id: string; is_default: boolean }[],
): Promise<{ expected_binding_revision: number; network_preference: { answer_model_entry_id?: string } }[]> {
  const writes: { expected_binding_revision: number; network_preference: { answer_model_entry_id?: string } }[] = [];
  await page.route("**/api/model-access/v1/availability**", async (route) => {
    await route.fulfill({ json: {
      contract_version: "model-access.v1", availability_revision: "availability-e2e",
      default_answer_method: "cloud",
      methods: [
        { answer_method: "intranet", available: false, reason_code: "purpose_model_unavailable", recipients: [], model_summary: [] },
        { answer_method: "cloud", available: true, reason_code: null,
          recipients: [{ destination_id: "glm", destination_revision: 1, display_name: "智谱 GLM",
            service_host: "open.bigmodel.cn", purposes: ["answer"] }],
          model_summary: [{ purpose_id: "answer", display_name: "glm-5.1" }], answer_model_options: models },
        { answer_method: "web_search", available: false, reason_code: "web_search_unavailable", recipients: [], model_summary: [] },
      ],
    } });
  });
  await page.route("**/api/sessions/session-e2e/network-binding", async (route) => {
    expect(route.request().method()).toBe("PUT");
    const body = route.request().postDataJSON();
    expect(body.network_preference).toMatchObject({
      contract_version: "network-policy.v1", answer_method: "cloud",
      expected_availability_revision: "availability-e2e",
    });
    expect(models.some((model) => model.model_entry_id === body.network_preference.answer_model_entry_id)).toBe(true);
    expect(body.expected_binding_revision).toBe(writes.length);
    writes.push(body);
    await route.fulfill({ json: {
      session_id: "session-e2e", session_type: "dialogue", title: "测试会话", message_revision: 0,
      created_at: "2026-09-11T08:00:00Z", updated_at: "2026-09-11T08:01:00Z",
      network_binding: {
        session_id: "session-e2e", actor_id: "user-e2e", workspace_id: "workspace-default",
        data_profile_version: "profile-e2e", answer_method: "cloud", revision: writes.length,
        answer_model_entry_id: body.network_preference.answer_model_entry_id,
        recipient_set_hash: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        created_at: "2026-09-11T08:01:00Z",
      },
    } });
  });
  await page.route("**/api/business/analytics/capabilities", async (route) => {
    await route.fulfill({ json: { recommended_questions: [] } });
  });
  return writes;
}

test("shared dropdown renders governed answer models and supports keyboard selection", async ({ page }) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
    { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
  ]);
  await page.goto("/dialogue");
  await expect.poll(() => writes.length).toBe(1);
  const modelPicker = page.getByRole("combobox", { name: "回答模型" });
  await expect(modelPicker).toHaveText(/Model A/);
  await modelPicker.click();
  const selectedOption = page.getByRole("option", { name: "Model A" });
  await expect(selectedOption).toHaveAttribute("aria-selected", "true");
  await expect(selectedOption.locator("svg")).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect.poll(() => writes.length).toBe(2);
  expect(writes[1].network_preference.answer_model_entry_id).toBe("model-b");
  await expect(modelPicker).toHaveText(/Model B/);
  await expect(page.getByRole("listbox", { name: "回答模型" })).toHaveCount(0);
});

test("answer method menu keeps the dialogue composer to three simple controls", async ({ page }) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "glm-5.1", model_id: "glm-5.1", is_default: true },
  ]);
  await page.goto("/dialogue");
  await expect.poll(() => writes.length).toBe(1);
  await expect(page.getByTitle("新建业务对话")).toBeEnabled();
  const composer = page.locator(".dialogue-composer");
  const methodPicker = composer.locator(".answer-method-picker > summary");
  await expect(composer.locator(".paperclip-btn, .answer-method-picker, .send-btn")).toHaveCount(3);
  await expect(composer.locator(".attachment-actions")).toHaveCount(0);
  await expect(composer.getByRole("combobox", { name: "回答模型" })).toHaveCount(0);
  const uploadButton = composer.getByRole("button", { name: "上传图片或文件" });
  await expect(composer.getByLabel("输入对话问题", { exact: true })).toBeEnabled();
  await expect(uploadButton).toBeVisible();
  await expect(uploadButton).toBeEnabled();
  await expect(methodPicker).toContainText("云端问答");
  await expect(composer.getByRole("button", { name: "发送消息" })).toBeVisible();
  await expect(composer.getByText("将发送至 智谱 GLM", { exact: true })).toBeVisible();
  await methodPicker.click();
  const menu = composer.getByLabel("选择回答方式");
  await expect(menu.getByRole("button")).toHaveCount(3);
  await expect(menu.getByText("内网问答", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /内网问答/ })).toBeDisabled();
  await expect(menu.getByText("云端问答", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /云端问答/ })).toBeEnabled();
  await expect(menu.getByText("联网搜索", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /联网搜索/ })).toBeDisabled();
  await expect(menu.getByText("模型由管理员配置，按任务自动选择。", { exact: true })).toBeVisible();
  await page.screenshot({
    path: "../../docs/design/previews/model-access-2026-09-14/08-chat-answer-method-live.png",
    animations: "disabled",
  });
});

test("workspace identity actions stay in the shared shell across home and console", async ({ page }) => {
  await mockAuthenticatedUser(page);
  await page.route("**/api/admin/overview", async (route) => {
    await route.fulfill({
      json: {
        metrics: [],
        trend: [],
        routeShare: [],
        anomalies: [],
        pendingBadCases: [],
        kbHealth: [],
      },
    });
  });

  await page.goto("/");

  const topbar = page.locator(".app-topbar");
  const sidebar = page.locator(".app-shell > .sidebar");
  await expect(topbar).toHaveCount(1);
  await expect(topbar.getByRole("button", { name: /测试用户/ })).toBeVisible();
  await expect(sidebar.getByRole("link", { name: /测试用户/ })).toHaveAttribute("href", "/admin/profile");
  await expect(sidebar.getByRole("button", { name: "退出登录" })).toBeVisible();
  await expect(page.getByRole("button", { name: "平台配置", exact: true })).toBeVisible();

  await page.goto("/admin/overview");

  await expect(page.getByRole("heading", { name: "总览" })).toBeVisible();
  await expect(topbar).toHaveCount(1);
  await expect(topbar.getByRole("button", { name: /测试用户/ })).toHaveCount(0);
  await expect(sidebar.getByRole("link", { name: /测试用户/ })).toBeVisible();
  await expect(sidebar.getByRole("link", { name: /测试用户/ })).toHaveAttribute("href", "/admin/profile");
  await expect(sidebar.getByRole("button", { name: "退出登录" })).toBeVisible();
  await expect(page.locator(".ai-console .main > header.topbar")).toHaveCount(0);
});

test("five-layer comparison keeps the selected request and long identifier readable", async ({ page }) => {
  await mockAuthenticatedUser(page);
  await page.setViewportSize({ width: 1920, height: 1080 });
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.stack ?? error.message));

  const longRequestId = "req-5f2f99-82ff-4a84-b509-a4660162a7c5-with-an-extra-long-unbroken-suffix";
  const record: QueryLogRecord = {
    request_id: longRequestId, ts: "2026-09-11T02:00:00Z", route: "rag",
    query_type: "knowledge", kb_id: "kb-e2e", db_query_id: null,
    standalone_query: "公司的报销制度是什么？", answer_preview: "请按已批准的制度提交报销。",
    latency_ms: 42, table_fact_hits: 0, vector_hits: 1, rerank_hits: 1,
    refused: false, reason_codes: [], schema_version: 6,
  };
  const review: OperationReviewV1 = {
    schema_version: "operation-review.v1", request_id: longRequestId,
    generated_at: "2026-09-11T02:00:01Z",
    query: {
      route: record.route, query_type: record.query_type,
      standalone_query: record.standalone_query!, answer_preview: record.answer_preview,
      latency_ms: 42, disposition: "proceed", terminal_stage: "delivery",
      refused: false, execution_invoked: true, retrieval_invoked: true, reason_codes: [],
    },
    comparison: {
      verdict: "aligned", reason_codes: [],
      rows: (["query_routing", "execution", "evidence", "analysis", "delivery"] as const).map((layer) => ({
        layer, expected: "primary_succeeded", actual_status: "succeeded", actual_authority: "primary",
        assessment: "match", duration_ms: 8, metric_count: 1, artifact_count: 1, reason_codes: [],
      })),
    },
    quality: {
      verdict: "pass", checks: [], evidence_count: 1, citation_count: 1,
      evidence: [], linked_bad_case: null, reason_codes: [],
    },
  };
  const reviewRequests: string[] = [];

  await page.route("**/api/observability/queries?*", async (route) => {
    await route.fulfill({ json: [record] });
  });
  await page.route(`**/api/observability/queries/${longRequestId}`, async (route) => {
    await route.fulfill({ json: { query: record, audit: [], conversation: null } });
  });
  await page.route("**/api/admin/operations/requests/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/review")) {
      reviewRequests.push(url.pathname);
      await route.fulfill({ json: review });
      return;
    }
    await route.fulfill({ status: 404, json: { detail: "operation_snapshot_not_found" } });
  });

  await page.goto("/admin/traces");
  await page.getByRole("button", { name: /执行链路对比/ }).click();
  const card = page.locator(".review-card");
  const requestId = card.locator(".request-strip .mono");
  await expect(requestId).toHaveText(longRequestId);
  await expect(card.getByText("五层一致", { exact: true })).toBeVisible();
  await expect(card.locator(".comparison-row")).toHaveCount(5);
  expect(reviewRequests).toEqual([`/api/admin/operations/requests/${longRequestId}/review`]);

  for (const width of [1920, 1100]) {
    await page.setViewportSize({ width, height: 1080 });
    const layout = await requestId.evaluate((element) => {
      const field = element.parentElement!;
      const next = field.nextElementSibling!;
      const box = element.getBoundingClientRect();
      const fieldBox = field.getBoundingClientRect();
      const nextBox = next.getBoundingClientRect();
      return {
        fullyReadable: element.scrollWidth <= element.clientWidth + 1 && element.scrollHeight <= element.clientHeight + 1,
        contained: box.right <= fieldBox.right && box.bottom <= fieldBox.bottom,
        noOverlap: fieldBox.right <= nextBox.left || fieldBox.bottom <= nextBox.top,
        whiteSpace: getComputedStyle(element).whiteSpace,
        overflowWrap: getComputedStyle(element).overflowWrap,
      };
    });
    expect(layout).toEqual({ fullyReadable: true, contained: true, noOverlap: true, whiteSpace: "normal", overflowWrap: "anywhere" });
  }
  expect(pageErrors).toEqual([]);
});
