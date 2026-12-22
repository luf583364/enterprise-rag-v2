import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { sectionEvent } from "../src/utils/__fixtures__/verifiedSection";
import type { OperationReviewV1 } from "../../../packages/shared-types/src/operation-review";
import type { QueryLogRecord } from "../src/types/observability";
import type { AnswerModelOptionV1 } from "../../../packages/shared-types/src/networkPolicy";

async function mockClarificationTurns(page: Page, failureCode?: string) {
  await mockConcurrentDialogue(page);
  await page.addInitScript(({ failureCode }) => {
    const originalFetch = window.fetch.bind(window);
    const requests: { message: string; clarification_resume?: { pending_route_state_id: string } }[] = [];
    Object.assign(window, { usabilityRequests: requests });
    window.fetch = async (input, init) => {
      if (typeof input !== 'string' || input !== '/api/chat') return originalFetch(input, init);
      const request = JSON.parse(String(init?.body));
      requests.push(request);
      const turn = requests.length, id = `usability-${turn}`;
      const events: { type: string; [key: string]: unknown }[] = [
        { type: 'start', request_id: id, session_id: request.session_id, timestamp: new Date().toISOString() },
        { type: 'context', dialogue_act: turn === 1 ? 'new_question' : 'clarify',
          inherits_previous_turn: turn > 1, standalone_query: requests[0].message + (turn > 1 ? '；已补充：' + requests.slice(1).map(r => r.message).join('、') : '') },
      ];
      if (failureCode) {
        events.push({ type: 'route', route: 'doc', reason: failureCode,
          terminal_stage: failureCode === 'permission_denied' ? 'authorization' : 'execution',
          flags: { route_plan_disposition: 'reject', reason_codes: [failureCode] } },
        { type: 'error', code: failureCode, message: '当前请求未形成可交付结果。' });
      } else if (request.message === '取消当前任务') {
        events.push({ type: 'route', route: 'chat', reason: 'CANCELLED_BY_USER',
          flags: { route_plan_disposition: 'reject', reason_codes: ['CANCELLED_BY_USER'] } },
        { type: 'answer_delta', content: '已取消当前任务。' });
      } else if (turn < 3) {
        events.push({ type: 'route', route: 'clarify', reason: 'ROUTE_PLAN_CLARIFY', flags: {},
          clarification: { pending_route_state_id: `pending-${turn}`, resume_token: String(turn).repeat(32),
            attempt: turn, max_attempts: 3, expires_at: '2099-01-01T00:00:00Z' } },
        { type: 'answer_delta', content: turn === 1 ? '请补充订单/销售日期或时间范围。' : '已收到7月份，请补充年份。' });
      } else {
        events.push({ type: 'route', route: 'doc', reason: 'ROUTE_PLAN_READY', flags: {} },
          { type: 'answer_delta', content: '以下为合成验收记录，条件为2026年7月，未访问真实资料。' },
          { type: 'table', table_name: '合成订单记录',
            columns: ['成交方式', '数量', '销售单价', '销售总额', '采购单价', '采购总额', '交期'],
            rows: [['测试方式', '100', '10', '1000', '8', '800', '2026-08-01']] });
      }
      events.push({ type: 'done', request_id: id, latency_ms: 100 });
      return new Response(events.map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(''),
        { headers: { 'Content-Type': 'text/event-stream' } });
    };
  }, { failureCode });
}

test("Enter sends the clarification and Shift+Enter keeps editing", async ({ page }) => {
  await mockClarificationTurns(page);
  await page.goto('/dialogue');
  const question = page.getByLabel('输入对话问题', { exact: true });
  await question.fill('查询销售记录');
  await question.press('Enter');
  const answer = page.getByRole('textbox', { name: '你的补充', exact: true });
  await answer.fill('销售额');
  await answer.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await answer.press('Shift+Enter');
  await expect(answer).toHaveValue('销售额\n');
  await answer.press('Enter');
  await expect.poll(() => page.evaluate(() =>
    (window as unknown as { usabilityRequests: unknown[] }).usabilityRequests,
  )).toEqual([
    expect.objectContaining({ message: '查询销售记录' }),
    expect.objectContaining({ message: '销售额', clarification_resume: expect.objectContaining({ pending_route_state_id: 'pending-1' }) }),
  ]);
});

for (const [width, grade] of [[1440, 'T03'], [1680, 'PV20']] as const) {
  test(`clarification keeps the current task and focuses the draft at ${width}px`, async ({ page }, testInfo) => {
    await mockClarificationTurns(page);
    await page.setViewportSize({ width, height: 1000 });
    await page.goto('/dialogue');
    const textarea = page.getByLabel('输入对话问题', { exact: true });
    const query = `查询牌号 ${grade} 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。`;
    await textarea.fill(query); await textarea.press('Enter');
    const card = page.getByRole('region', { name: '补充查询条件' });
    await expect(card).toContainText('还需要一点信息');
    await card.getByText('查看当前问题', { exact: true }).click();
    await expect(card).toContainText(query);
    await textarea.fill('保留的草稿');
    await card.getByRole('button', { name: '补充条件', exact: true }).click();
    await expect(textarea).toBeFocused(); await expect(textarea).toHaveValue('保留的草稿');
    expect(await page.evaluate(() => (window as unknown as { usabilityRequests: unknown[] }).usabilityRequests.length)).toBe(1);
    await textarea.fill('7月份'); await textarea.press('Enter');
    await expect(card).toContainText('还需要一点信息');
    await expect(page.getByText('已收到7月份，请补充年份。', { exact: true })).toBeVisible();
    await card.getByText('查看当前问题', { exact: true }).click();
    await expect(card).toContainText(query);
    await expect(card).toContainText('7月份');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await card.getByRole('button', { name: '补充条件', exact: true }).scrollIntoViewIfNeeded();
    await expect(card.getByRole('button', { name: '补充条件', exact: true })).toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath('clarification.png') });
    await textarea.fill('2026年'); await textarea.press('Enter');
    await expect(card).toHaveCount(0);
    await expect(page.getByRole('table')).toBeVisible();
    await expect(page.getByRole('columnheader')).toHaveCount(7);
    const requests = await page.evaluate(() => (window as unknown as { usabilityRequests: { message: string; clarification_resume?: { pending_route_state_id: string } }[] }).usabilityRequests);
    expect(requests.map(item => item.message)).toEqual([query, '7月份', '2026年']);
    expect(requests.map(item => item.clarification_resume?.pending_route_state_id)).toEqual([undefined, 'pending-1', 'pending-2']);
    await page.screenshot({ path: testInfo.outputPath('result.png') });
  });
}

for (const [code, expected] of [
  ['RECORD_ORDER_DATE_FIELD_MISSING', '资料缺少订单/销售日期'],
  ['permission_denied', '当前账号权限不足'],
  ['UNKNOWN_TEST_FAILURE', '这次回答没有完成'],
]) {
  test(`a ${code} failure explains the next step without redundant input actions`, async ({ page }, testInfo) => {
    await mockClarificationTurns(page, code);
    await page.goto('/dialogue');
    const textarea = page.getByLabel('输入对话问题', { exact: true });
    await textarea.fill('查询2026年7月牌号T03的订单记录'); await textarea.press('Enter');
    const guidance = page.locator('.message__failure-help');
    await expect(guidance).toContainText(expected);
    await textarea.fill('尚未发送的新草稿');
    await expect(guidance.getByRole('button', { name: '返回输入框', exact: true })).toHaveCount(0);
    await expect(guidance.getByRole('button', { name: '查看处理详情', exact: true })).toBeVisible();
    await expect(textarea).toHaveValue('尚未发送的新草稿');
    expect(await page.evaluate(() => (window as unknown as { usabilityRequests: unknown[] }).usabilityRequests.length)).toBe(1);
    await page.screenshot({ path: testInfo.outputPath('recovery.png') });
  });
}

async function openHistory(page: Page): Promise<void> {
  const toggle = page.getByRole("button", { name: "历史记录", exact: true });
  await expect(toggle).toBeVisible();
  if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
}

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

test("a failed bounded chat stops the timer and sends the same question again after a page reload", async ({ page }, testInfo) => {
  await mockAuthenticatedUser(page);
  await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "测试模型", model_id: "test", is_default: true },
  ]);
  const question = "回流管线是什么？请根据资料说明，并提供引用。";
  let stepReads = 0;
  await page.route("**/api/observability/spans/request-1", route => {
    stepReads++;
    if (stepReads === 2) return route.fulfill({ status: 403, json: {} });
    return route.fulfill({ json: [
      { span_id: "embed", trace_id: "request-1", name: "retrieval.request_embedding", status: "ok",
        attributes: { selected_kb_count: 4, embedding_calls: 1 } },
      { span_id: "lib", trace_id: "request-1", name: "retrieval.resource", status: "ok",
        attributes: { resource_ordinal: 3, selected_kb_count: 4, candidate_count: 15 } },
      { span_id: "fusion", trace_id: "request-1", name: "operation.started", status: "ok",
        attributes: { stage_name: "retrieval.fusion", operation_pending: true } },
    ] });
  });
  let reopened = false;
  const oldTaskRequests: string[] = [];
  await page.route("**/api/sessions", route => {
    const session = { session_id: "session-e2e", session_type: "dialogue", title: "", display_title: reopened ? "回流管线是什么" : null,
      message_revision: 1, created_at: "2026-11-17T00:00:00Z", network_binding: {
        session_id: "session-e2e", actor_id: "user-e2e", workspace_id: "workspace-default",
        data_profile_version: "profile-e2e", answer_method: "cloud", revision: 1,
        answer_model_entry_id: "model-a", recipient_set_hash: "a".repeat(64), created_at: "2026-11-17T00:00:00Z",
      } };
    return route.fulfill({ json: route.request().method() === "GET" ? [session] : session });
  });
  await page.route("**/api/chat/agent-runs**", route => {
    const url = new URL(route.request().url());
    if (url.pathname !== "/api/chat/agent-runs") oldTaskRequests.push(url.pathname);
    return route.fulfill({ json: reopened ? [{ run_id: "previous-run", request_id: "previous-request",
      status: "interrupted", deadline: null, created_at: Date.now() / 1000, model_calls: 1 }] : [] });
  });
  await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
    session_id: "session-e2e", enabled: true, mode: "primary", session_revision: 1,
    turn_state: reopened ? "in_progress" : "ready", client_history_required: false,
    client_message_writes_allowed: false, expected_revision_required: true,
  } }));
  await page.route("**/api/sessions/*/messages", route => route.fulfill({ json: reopened ? [{
    message_id: "previous-question", session_id: "session-e2e", role: "user", content: question,
    citations: [], request_id: "request-1", ordinal: 1, session_revision: 1, idempotent_replay: false,
    delivery_status: "failed", error_code: "agent_interrupted", created_at: "2026-11-17T00:00:00Z",
    structured_result: { version: "message-structured-result.v1", blocks: [], execution_progress: {
      schema_version: "execution-task-progress.v2", request_id: "request-1", agent_run_id: "run-1",
      sequence: 2, plan_revision: 1, phase: "execution", status: "running", nodes: [], elapsed_ms: 2000,
      operations: [
        { operation_id: "op-0000000000000001", ordinal: 1, kind: "analyze", status: "completed", label: "理解请求与选择操作" },
        { operation_id: "op-0000000000000002", ordinal: 2, kind: "query", status: "running", label: "查询样本资料" },
      ],
    } },
  }] : [] }));
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      if (input !== "/api/chat") return fetch(input, init);
      const sent = JSON.parse(sessionStorage.getItem("bounded-chat-test-requests") ?? "[]");
      const request = JSON.parse(String(init?.body));
      sent.push({ question: request.message, correlation: request.client_correlation_id });
      sessionStorage.setItem("bounded-chat-test-requests", JSON.stringify(sent));
      const id = `request-${sent.length}`, run = `run-${sent.length}`;
      const body = new ReadableStream<Uint8Array>({ start(controller) {
        const emit = (event: { type: string; [key: string]: unknown }) => controller.enqueue(new TextEncoder().encode(
          `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
        emit({ type: "start", request_id: id, session_id: request.session_id, timestamp: new Date().toISOString() });
        if (sent.length === 1) {
          const started = Date.now() - 2000;
          const progress = { schema_version: "execution-task-progress.v2", request_id: id, started_at: new Date(started).toISOString(),
            agent_run_id: run, plan_revision: 1, phase: "execution", status: "running", elapsed_ms: 2000, nodes: [] };
          const first = { operation_id: "op-0000000000000001", ordinal: 1, kind: "analyze", label: "理解请求与选择操作" };
          emit({ type: "task_progress", progress: { ...progress, sequence: 1, operations: [{ ...first, status: "running" }] } });
          Object.assign(window, { nextOperation: () => emit({ type: "task_progress", progress: { ...progress, sequence: 2,
            operations: [{ ...first, status: "completed", elapsed_ms: 800 }, { operation_id: "op-0000000000000002",
              ordinal: 2, kind: "query", status: "running", started_at: new Date(started + 800).toISOString(),
              label: "查询样本资料", detail: "核对测试目录中的样本记录" }] } }) });
          Object.assign(window, { failBoundedChat: () => emit({ type: "error", code: "egress_source_denied", message: "测试回答未完成" }) });
        } else {
          emit({ type: "answer_delta", content: `新回答 ${sent.length}` });
          emit({ type: "done", request_id: id, latency_ms: 20 });
          controller.close();
        }
      } });
      return new Response(body, { headers: { "Content-Type": "text/event-stream", "X-Agent-Run-ID": run } });
    };
  });

  const composer = page.getByLabel("输入对话问题", { exact: true });
  const stop = page.getByRole("button", { name: "停止回答", exact: true });
  const elapsed = page.locator(".execution-progress__summary .execution-progress__time");
  const send = async () => { await composer.fill(question); await composer.press("Enter"); };
  await page.goto("/dialogue");
  await send();
  await expect(stop).toBeVisible();
  await expect(elapsed).toContainText("已用时");
  await expect(page.locator(".conversation-title")).toHaveText("回流管线说明");
  const records = page.locator(".business-trace").getByRole("list", { name: "操作记录" });
  await expect(records.getByRole("button", { name: "理解请求与选择操作" })).toBeVisible();
  await page.evaluate(() => (window as unknown as { nextOperation(): void }).nextOperation());
  await expect(records.getByText("已完成", { exact: true })).toBeVisible();
  const spinner = records.locator(".execution-progress__spinner");
  await expect(spinner).toHaveCount(1);
  await expect(spinner).not.toHaveCSS("animation-name", "none");
  const liveTime = records.locator(".is-running .execution-progress__time");
  const firstReading = await liveTime.innerText();
  await expect(liveTime).not.toHaveText(firstReading);
  await page.locator(".execution-progress").screenshot({ path: testInfo.outputPath("running.png") });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(spinner).toHaveCSS("animation-name", "none");
  await expect(records.getByText("处理中", { exact: true })).toBeVisible();
  const operation = records.getByRole("button", { name: "查询样本资料" });
  await operation.press("Enter");
  await expect(records.getByText("核对测试目录中的样本记录")).toBeVisible();
  await operation.press("Enter");
  await expect(records.getByText("核对测试目录中的样本记录")).toBeHidden();
  await page.getByRole("button", { name: "查看完整执行记录" }).click();
  await expect(page.getByRole("heading", { name: "完整执行记录" })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "处理过程" }).locator(".operation-track")).toHaveCount(1);
  await expect(page.getByRole("dialog", { name: "处理过程" })).toContainText("800 毫秒");
  expect(stepReads).toBe(0);
  await page.getByRole("button", { name: "技术详情", exact: true }).click();
  await page.getByText("查看本次请求的执行明细", { exact: true }).click();
  const steps = page.getByRole("list", { name: "服务端执行明细" });
  await expect(steps).toContainText("选中 4 个知识库 · 查询向量调用 1 次");
  await expect(steps).toContainText("检索第 4 个知识库 · 返回 15 个候选");
  await expect(steps).toContainText("合并各库候选 · 已开始，未记录结束");
  await page.screenshot({ path: testInfo.outputPath("conversation-activity.png") });
  await page.getByRole("button", { name: "刷新执行明细" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "步骤记录暂不可读" })).toBeVisible();
  await expect(steps).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.evaluate(() => (window as unknown as { failBoundedChat(): void }).failBoundedChat());
  await expect(stop).toHaveCount(0);
  await expect(elapsed).toHaveText("用时 2 秒");
  await expect(spinner).toHaveCount(0);
  await send();
  await expect(page.getByText("新回答 2", { exact: true })).toBeVisible();

  reopened = true;
  await page.reload();
  await openHistory(page);
  await page.locator("#dialogue-history").getByText("回流管线说明", { exact: true }).click();
  await expect(page.locator(".conversation-title")).toHaveText("回流管线说明");
  await expect(page.getByText("这条提问未完成", { exact: true })).toBeVisible();
  const historyProgress = page.getByRole("article", { name: "未完成的处理记录" });
  const historyToggle = historyProgress.getByRole("button", { name: /进度已停止更新/ });
  if (await historyToggle.getAttribute("aria-expanded") === "false") await historyToggle.click();
  await expect(historyProgress.getByText("最后记录为处理中")).toBeVisible();
  await historyProgress.getByText("查看本次请求的执行明细", { exact: true }).click();
  await expect(historyProgress.getByRole("list", { name: "服务端执行明细" })).toContainText("合并各库候选 · 已开始，未记录结束");
  expect(stepReads).toBe(3);
  await composer.click();
  const card = page.locator(".composer-card");
  const idleHeight = (await card.boundingBox())!.height;
  expect(idleHeight).toBeLessThanOrEqual(84);
  await composer.fill("第一行\n第二行\n第三行\n第四行");
  await expect.poll(async () => (await card.boundingBox())!.height).toBeGreaterThan(idleHeight + 32);
  await composer.fill("");
  await expect.poll(async () => (await card.boundingBox())!.height).toBe(idleHeight);
  await page.screenshot({ path: testInfo.outputPath("interrupted-conversation.png") });
  await expect(stop).toHaveCount(0);
  await expect(page.getByRole("button", { name: "继续原任务" })).toHaveCount(0);
  await send();
  await expect(page.getByText("新回答 3", { exact: true })).toBeVisible();
  const sent: { question: string; correlation: string }[] = await page.evaluate(() => JSON.parse(sessionStorage.getItem("bounded-chat-test-requests") ?? "[]"));
  expect(sent.map(item => item.question)).toEqual([question, question, question]);
  expect(sent.every(item => item.correlation?.startsWith("turn-"))).toBe(true);
  expect(new Set(sent.map(item => item.correlation)).size).toBe(3);
  expect(oldTaskRequests).toEqual([]);
});

for (const width of [1440, 390]) {
  test(`new chat has a single entry as history opens and closes at ${width}px`, async ({ page }) => {
    await mockConcurrentDialogue(page);
    await page.setViewportSize({ width, height: 860 });
    const compact = width === 390;
    await page.goto(compact ? "/dialogue" : "/");
    if (!compact) await page.getByRole("link", { name: "智能对话", exact: true }).click();
    const card = page.locator(".main-panel.is-dialogue");
    await expect(card).toHaveCSS("border-top-left-radius", compact ? "12px" : "20px");
    await expect(card).toHaveCSS("border-bottom-right-radius", "0px");
    const frame = await card.boundingBox();
    expect(frame!.y).toBeGreaterThan(0);
    expect(frame!.x + frame!.width).toBeCloseTo(width, 0);
    expect(frame!.y + frame!.height).toBeCloseTo(860, 0);
    await expect(card.locator(".app-topbar")).toBeVisible();
    await expect(card.locator(".dialogue-main")).toBeVisible();
    const header = page.locator("#dialogue-header-start");
    const history = header.getByRole("button", { name: "历史记录" });
    const create = page.getByRole("button", { name: "新建对话", exact: true });
    const primaryToggle = page.getByRole("button", { name: "折叠侧边栏", exact: true });
    await expect(create).toHaveCount(1);
    await expect(history).toHaveAttribute("aria-expanded", String(!compact));
    if (!compact) await expect(primaryToggle).toHaveAttribute("aria-expanded", "true");
    if (compact) await expect(header.getByRole("button", { name: "新建对话" })).toBeEnabled();
    await openHistory(page);
    const panel = page.locator("#dialogue-history");
    await expect(history).toHaveAttribute("aria-expanded", "true");
    await expect(create).toHaveCount(1);
    await expect(panel.getByRole("button", { name: "新建对话" })).toBeEnabled();
    await expect(create.locator("svg.lucide-message-circle-plus")).toBeVisible();
    if (!compact) {
      await page.mouse.move(900, 500);
      const normalColor = await create.evaluate(el => getComputedStyle(el).backgroundColor);
      await create.hover();
      await expect(create).not.toHaveCSS("background-color", normalColor);
    }
    await expect(panel.locator(".rail-head button")).toHaveCount(0);
    await create.press("Escape");
    await expect(history).toBeFocused();
    await expect(panel).toBeHidden();
    await expect(header.getByRole("button", { name: "新建对话" }).locator("svg.lucide-message-circle-plus")).toBeVisible();
    await openHistory(page);
    const created = page.waitForResponse(r => new URL(r.url()).pathname === "/api/sessions" && r.request().method() === "POST");
    await create.click();
    expect((await created).ok()).toBeTruthy();
    await expect(history).toHaveAttribute("aria-expanded", String(!compact));
    if (!compact) await expect(primaryToggle).toHaveAttribute("aria-expanded", "true");
    await expect(create).toHaveCount(1);
    await expect(page.locator(".welcome-title")).toBeFocused();
    await expect(page.getByLabel("输入对话问题", { exact: true })).toBeEnabled();
  });
}

test("rename a different conversation, retry a failed save and reload history", async ({ page }) => {
  const titles: Record<string, string> = {};
  await mockConcurrentDialogue(page, titles);
  const writes: string[] = [];
  await page.route("**/api/sessions/B", route => {
    const request = route.request();
    if (request.method() !== "PATCH") return route.fallback();
    writes.push(request.postDataJSON().title);
    if (writes.length === 1) return route.fulfill({ status: 503, json: {} });
    titles.B = request.postDataJSON().title;
    return route.fulfill({ json: { session_id: "B", title: titles.B } });
  });
  await page.goto("/dialogue");
  await openHistory(page);
  const history = page.locator("#dialogue-history");
  const active = history.locator(".session-main[aria-current='true'] .session-title");
  const original = await active.innerText();
  const row = history.locator(".session-item").filter({ hasText: "会话 B" });
  const dialog = page.getByRole("dialog", { name: "重命名会话" });
  const input = dialog.getByRole("textbox", { name: "会话名称" });
  const save = dialog.getByRole("button", { name: "保存" });
  async function openRename() {
    await row.hover();
    await row.getByRole("button", { name: "更多会话操作" }).click();
    await page.getByRole("button", { name: "重命名会话" }).click();
    await expect(input).toBeFocused();
  }
  await openRename();
  await expect(input).toHaveValue("会话 B");
  await input.fill("   ");
  await expect(save).toBeDisabled();
  await input.press("Escape");
  await expect(dialog).toBeHidden();
  expect(writes).toHaveLength(0);

  await openRename();
  await input.fill("  请假制度  ");
  await input.press("Enter");
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(input).toHaveValue("  请假制度  ");
  await expect(row).toBeVisible();
  await save.click();
  await expect(dialog).toBeHidden();
  expect(writes).toEqual(["请假制度", "请假制度"]);
  await expect(active).toHaveText(original);
  await expect(history.getByText("请假制度", { exact: true })).toBeVisible();
  await page.reload();
  await openHistory(page);
  await expect(history.getByText("请假制度", { exact: true })).toBeVisible();
});

test("history emphasizes the hovered or focused row without moving the current selection", async ({ page }) => {
  await mockConcurrentDialogue(page);
  await page.addInitScript(() => localStorage.setItem("dhe.color-theme", "apricot"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/dialogue");
  await openHistory(page);

  const rows = page.locator("#dialogue-history .session-item");
  const selected = rows.filter({ has: page.locator(".session-main[aria-current='true']") });
  const row = rows.filter({ has: page.getByText("会话 B", { exact: true }) });
  const target = row.locator(".session-main");
  const menu = row.getByRole("button", { name: "更多会话操作" });
  await expect(selected).toHaveCount(1);
  await expect(row).not.toHaveClass(/\bactive\b/);
  const selectedColor = await selected.evaluate(el => getComputedStyle(el).backgroundColor);
  const restingColor = await row.evaluate(el => getComputedStyle(el).backgroundColor);

  await row.hover();
  await expect(row).not.toHaveCSS("background-color", restingColor);
  await expect(row).not.toHaveCSS("background-color", selectedColor);
  await expect(menu).toHaveCSS("opacity", "1");
  await expect(selected).toHaveCSS("background-color", selectedColor);
  await expect(row).not.toHaveClass(/\bactive\b/);

  await page.mouse.move(1000, 400);
  await expect(row).toHaveCSS("background-color", restingColor);
  await target.press("Shift+Tab");
  await page.keyboard.press("Tab");
  await expect(target).toBeFocused();
  await expect(row).not.toHaveCSS("background-color", restingColor);
  await expect(menu).toHaveCSS("opacity", "1");
});

test("conversation marks preview and jump to questions with history manually collapsed", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 720 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockAuthenticatedUser(page);
  await page.addInitScript(() => localStorage.setItem("app_workspace_sidebar_width:collapsed", "true"));
  await page.route("**/api/sessions/session-e2e/messages", route => route.fulfill({ json:
    Array.from({ length: 32 }, (_, index) => ({
      message_id: `question-${index}`, session_id: "session-e2e", role: "user",
      content: `问题 ${index + 1}：请介绍样本资料，并完整保留查询主体、时间范围、数量及来源信息。`,
      citations: [], request_id: null, ordinal: index + 1, session_revision: index + 1,
      idempotent_replay: false, delivery_status: "complete", error_code: null,
      created_at: "2026-10-16T00:00:00Z",
    })),
  }));
  await page.goto("/dialogue?notification_session=session-e2e");
  const history = page.getByRole("button", { name: "历史记录", exact: true });
  await expect(history).toHaveAttribute("aria-expanded", "false");
  await expect(history).toHaveText("");
  await expect(page.locator("#dialogue-history")).toBeHidden();

  const directory = page.getByRole("navigation", { name: "对话目录", exact: true });
  const list = directory.getByRole("list");
  const marks = directory.getByRole("button");
  await expect(marks).toHaveCount(32);
  expect(await list.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
  const middle = marks.nth(16);
  const preview = directory.locator(".conversation-navigator__preview");
  const content = page.locator(".chat-scroll");
  await expect(middle).toHaveCSS("height", "16px");
  await expect(middle).toHaveCSS("width", "28px");
  await expect(middle.locator("span")).toHaveCSS("width", "8px");
  const before = await content.evaluate(el => el.scrollTop);
  await middle.hover();
  await expect(preview).toHaveText("问题 17：请介绍样本资料，并完整保留查询主体、时间范围、数量及来源信息。");
  expect(await content.evaluate(el => el.scrollTop)).toBe(before);
  await expect(middle.locator("span")).toHaveCSS("width", "16px");
  await expect(marks.nth(15).locator("span")).toHaveCSS("width", "10px");
  await expect(marks.nth(15).locator("span")).toHaveCSS("transform", "matrix(1, 0, 0, 1, 0, 2)");
  await middle.press("Enter");
  await expect(middle).toHaveAttribute("aria-current", "location");
  await expect.poll(() => content.evaluate(el => el.scrollTop)).toBeLessThan(before);
  await page.keyboard.press("Escape");
  await expect(preview).toHaveCount(0);
  await expect(middle).toBeFocused();
  await page.mouse.move(2, 2);
  await page.keyboard.press("Tab");
  await expect(middle.locator("span")).toHaveCSS("width", "12px");

  await page.setViewportSize({ width: 390, height: 780 });
  await marks.first().click();
  await expect(marks.first()).toHaveAttribute("aria-current", "location");
  await expect.poll(() => content.evaluate(el => el.scrollTop)).toBe(0);
});

test("chat ellipsis is centered and the answer menu opens to the right without moving its trigger", async ({ page }) => {
  await mockConcurrentDialogue(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: [{
    message_id: "menu-answer", session_id: "B", role: "assistant", content: "用于菜单布局验收的合成回答。",
    citations: [], request_id: null, ordinal: 1, session_revision: 1, idempotent_replay: false,
    delivery_status: "complete", error_code: null, created_at: "2026-10-17T08:00:00Z",
    structured_result: { version: "message-structured-result.v2",
      attachment_analysis_request: { message: "整理示例资料", attachment_refs: ["att_" + "a".repeat(32)] },
      answer_view_model: {
        schema_version: "answer-view-model.v1", status: "ready", citations: [], capabilities: [], artifacts: [], reason_codes: [],
        blocks: [{ kind: "summary", block_id: "summary", order: 1, visibility: "primary", citation_ids: [],
          binding: { claim_ids: [], calculation_ids: [], data_view_ids: [], comparison_matrix_ids: [], evidence_ids: [], limitation_ids: [] },
          headline: "", body: "用于菜单布局验收的合成回答。" }],
      },
    },
  }] }));
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 B", { exact: true }).first().click();
  const trigger = page.getByRole("button", { name: "更多回答操作", exact: true });
  const menu = page.getByRole("menu", { name: "更多回答操作", exact: true });
  await openHistory(page);
  for (const width of [1440, 1920]) {
    await page.setViewportSize({ width, height: 1080 });
    await page.locator(".session-item").first().hover();
    const centers = await page.locator(".more-btn").first().evaluate(button => {
      const box = button.getBoundingClientRect(), icon = button.querySelector("svg")!.getBoundingClientRect();
      const row = button.closest(".session-item")!.getBoundingClientRect();
      return { x: icon.x + icon.width / 2 - box.x - box.width / 2,
        y: icon.y + icon.height / 2 - box.y - box.height / 2,
        rowY: box.y + box.height / 2 - row.y - row.height / 2 };
    });
    for (const delta of Object.values(centers)) expect(Math.abs(delta)).toBeLessThan(1);
    await page.locator(".message--assistant").hover();
    const anchor = (await trigger.boundingBox())!;
    await trigger.click();
    await expect(menu.getByRole("menuitem", { name: "查看处理详情" })).toBeFocused();
    await expect(menu.getByRole("menuitem", { name: "重新分析" })).toBeVisible();
    await expect.poll(async () => {
      const popup = (await menu.boundingBox())!;
      return Math.max(Math.abs(popup.x - anchor.x), Math.abs(popup.y - anchor.y - anchor.height - 6));
    }).toBeLessThan(1);
    expect((await trigger.boundingBox())!.x).toBeCloseTo(anchor.x, 0);
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(trigger).toBeFocused();
  }
  // A right-opening menu still stays visible when its trigger is near viewport edges.
  await trigger.evaluate(button => { button.style.position = "fixed"; button.style.right = "4px"; button.style.bottom = "4px"; });
  await trigger.press("ArrowDown");
  await expect(menu.getByRole("menuitem", { name: "查看处理详情" })).toBeFocused();
  await expect(menu.getByRole("menuitem", { name: "重新分析" })).toBeVisible();
  await expect.poll(async () => {
    const popup = (await menu.boundingBox())!, anchor = (await trigger.boundingBox())!;
    return Math.abs(popup.x + popup.width - (1920 - 12)) < 1 && popup.y + popup.height < anchor.y;
  }).toBe(true);
  await page.locator(".rail-head-copy").click();
  await expect(menu).toHaveCount(0);
});

test("chat prose, lists, formulas and governed summaries share the message reading column", async ({ page }, testInfo) => {
  await mockAuthenticatedUser(page);
  const copy = "这是用于阅读列验收的合成资料。介绍正文与列表、公式应跟随同一消息列，避免首段很窄、后续内容突然变宽。".repeat(4);
  const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] };
  await page.route("**/api/sessions/session-e2e/messages", route => route.fulfill({ json: [
    {
      message_id: "reading-markdown", role: "assistant", structured_result: null,
      content: `## 介绍示例\n\n${copy}\n\n$$ e^{ix}=\\cos(x)+i\\sin(x) $$\n\n- ${copy}\n\n> ${copy}`,
    },
    {
      message_id: "reading-governed", role: "assistant", content: copy,
      structured_result: { version: "message-structured-result.v2", answer_view_model: {
        schema_version: "answer-view-model.v1", view_model_id: "reading-fixture",
        delivery_plan_ref: { artifact_id: "fixture-plan", revision: 1, artifact_hash: "sha256:fixture" },
        request_id: "fixture-request", trace_id: "fixture-trace", status: "ready", locale: "zh-CN", timezone: "Asia/Shanghai",
        data_as_of: null, citations: [], artifacts: [], capabilities: [], reason_codes: [],
        created_at: "2026-10-16T00:00:00Z", content_hash: "sha256:fixture",
        blocks: [
          { block_id: "summary", kind: "summary", order: 1, binding, citation_ids: [], visibility: "primary", headline: "资料介绍（合成数据）", body: copy },
          { block_id: "findings", kind: "key_findings", order: 2, binding, citation_ids: [], visibility: "primary", items: [
            { finding_id: "finding", claim_id: "fixture-claim", text: copy, statement_kind: "fact", evidence_ids: [], citation_ids: [] },
          ] },
        ],
      } },
    },
  ].map((message, index) => ({
    ...message, session_id: "session-e2e", citations: [], request_id: null,
    ordinal: index + 1, session_revision: index + 1, idempotent_replay: false,
    delivery_status: "complete", error_code: null, created_at: "2026-10-16T00:00:00Z",
  })) }));
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/dialogue");
  await page.getByText("测试会话", { exact: true }).first().click();
  await expect(page.locator(".message--assistant")).toHaveCount(2);
  await expect(page.locator(".katex")).toHaveCount(1);
  await page.evaluate(() => document.fonts.ready);
  for (const width of [1440, 1680, 1920, 2560, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    const geometry = await page.evaluate(() => {
      const markdown = document.querySelector(".message--assistant .safe-markdown")!;
      const right = markdown.getBoundingClientRect().right;
      const contentEdges = [...markdown.children].map(el => Math.abs(right - el.getBoundingClientRect().right));
      const narrativeEdges = [...document.querySelectorAll(".summary-copy,.finding-copy")].map(el => {
        const parent = el.parentElement!, style = getComputedStyle(parent);
        return Math.abs(parent.getBoundingClientRect().right - parseFloat(style.paddingRight)
          - parseFloat(style.borderRightWidth) - el.getBoundingClientRect().right);
      });
      const messages = [...document.querySelectorAll(".message--assistant")].map(el => el.getBoundingClientRect().width);
      const list = document.querySelector(".message-list")!.getBoundingClientRect();
      const composer = document.querySelector(".dialogue-composer .composer-card")!.getBoundingClientRect();
      const title = document.querySelector(".conversation-title")!.getBoundingClientRect();
      return { contentEdges, narrativeEdges, messages, listWidth: list.width,
        composerEdges: [Math.abs(list.left - composer.left), Math.abs(list.right - composer.right), Math.abs(list.left - title.left)],
        overflow: document.documentElement.scrollWidth - innerWidth };
    });
    expect(geometry.contentEdges).toHaveLength(5);
    expect(geometry.narrativeEdges).toHaveLength(2);
    for (const delta of [...geometry.contentEdges, ...geometry.narrativeEdges, ...geometry.composerEdges]) expect(delta, JSON.stringify({ width, ...geometry })).toBeLessThan(1);
    expect(Math.abs(geometry.messages[0] - geometry.messages[1])).toBeLessThan(1);
    expect(geometry.listWidth).toBeLessThanOrEqual(900);
    expect(geometry.overflow).toBeLessThanOrEqual(1);
    if (width === 1920) await page.screenshot({ path: testInfo.outputPath("chat-reading-column.png") });
  }
});

test("screenshots and pasted images remain on the user message after transcript reload", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  const items: { attachment_ref: string; file_name: string; content_type: string; size_bytes: number; source_type: string; created_at: string }[] = [];
  let history: unknown[] = [];
  const images = new Map<string, Buffer>();
  let denyContent = false;
  let releaseUpload!: () => void;
  const uploadGate = new Promise<void>(resolve => { releaseUpload = resolve; });
  await page.route("**/api/chat/attachments**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/capability")) return route.fulfill({ json: { mode: "sync_v1" } });
    if (url.pathname.endsWith("/content")) return denyContent
      ? route.fulfill({ status: 403, json: { detail: "Attachment unavailable" } })
      : route.fulfill({ contentType: "image/png", body: images.get(url.pathname.split("/").at(-2)!)! });
    if (route.request().method() === "POST") {
      await uploadGate;
      const multipart = route.request().postDataBuffer()!;
      const start = multipart.indexOf("\r\n\r\n", multipart.indexOf('name="file"')) + 4;
      const bytes = multipart.subarray(start, multipart.indexOf("\r\n--", start));
      expect([...bytes.subarray(0, 8)]).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
      const item = { attachment_ref: `att-image-${items.length + 1}`, file_name: `截图-${items.length + 1}.png`,
        content_type: "image/png", size_bytes: bytes.length, source_type: "image", created_at: "2026-10-16T00:00:00Z" };
      images.set(item.attachment_ref, bytes);
      items.push(item);
      return route.fulfill({ json: { ...item, status: "ready", content_truncated: false } });
    }
    return route.fulfill({ json: url.searchParams.get("session_id") === "A" ? items : [] });
  });
  await page.route("**/api/sessions/A/messages", route => route.fulfill({ json: history }));
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const input = page.getByLabel("输入对话问题", { exact: true });
  await expect(page.getByRole("button", { name: "截图", exact: true })).toHaveCount(0);
  const png = await page.evaluate(() => {
    const canvas = document.createElement("canvas"); canvas.width = 160; canvas.height = 100;
    const context = canvas.getContext("2d")!; context.fillStyle = "#e7f2ed"; context.fillRect(0, 0, 160, 100);
    context.fillStyle = "#285b49"; context.font = "14px sans-serif"; context.fillText("Uploaded screenshot", 8, 52);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  await page.locator('input[type="file"]').setInputFiles({ name: "screenshot.png", mimeType: "image/png", buffer: Buffer.from(png, "base64") });
  await expect(page.locator(".attachment-card img")).toHaveCount(1);
  await expect(page.locator(".attachment-card.is-uploading")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "发送消息", exact: true })).toBeDisabled();
  await page.locator(".composer-card").screenshot({ path: testInfo.outputPath("attachment-uploading.png") });
  releaseUpload();
  await expect(page.locator(".attachment-card.is-ready")).toHaveCount(1);
  const pasteImage = () => input.evaluate(async element => {
    const canvas = document.createElement("canvas"); canvas.width = 160; canvas.height = 100;
    const context = canvas.getContext("2d")!; context.fillStyle = "#e5eaf3"; context.fillRect(0, 0, 160, 100);
    context.fillStyle = "#46566e"; context.font = "14px sans-serif"; context.fillText("Pasted screenshot", 12, 52);
    const blob = await new Promise<Blob>(resolve => canvas.toBlob(blob => resolve(blob!), "image/png"));
    const clipboard = new DataTransfer(); clipboard.items.add(new File([blob], "系统截图.png", { type: "image/png" }));
    element.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: clipboard }));
  });
  await pasteImage();
  await expect(page.locator(".attachment-card img")).toHaveCount(2);
  await pasteImage();
  await expect(page.locator(".attachment-card img")).toHaveCount(3);
  await page.getByRole("button", { name: "移除附件 截图-3.png", exact: true }).click();
  await expect(page.locator(".attachment-card img")).toHaveCount(2);
  await expect(page.locator(".attachment-card.is-ready")).toHaveCount(2);
  await input.fill("请查看这两张截图");
  for (const width of [1440]) {
    await page.setViewportSize({ width, height: 1000 });
    await expect.poll(async () => (await page.locator(".composer-card").boundingBox())!.width).toBeGreaterThan(220);
    const shelf = page.getByRole("group", { name: "已选择的附件", exact: true });
    const shelfBounds = await shelf.boundingBox(), editorBounds = await input.boundingBox();
    expect(shelfBounds!.y + shelfBounds!.height).toBeLessThanOrEqual(editorBounds!.y);
    const composerBounds = await page.locator(".composer-card").boundingBox();
    const sendBounds = await page.locator(".send-btn").boundingBox();
    expect(sendBounds!.x + sendBounds!.width).toBeLessThanOrEqual(composerBounds!.x + composerBounds!.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await expect(input).toHaveValue("请查看这两张截图");
    await page.screenshot({ path: testInfo.outputPath(`attachments-above-editor-${width}.png`), animations: "disabled" });
  }
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.locator(".send-btn").click();
  const thumbnails = page.locator(".message--user .message-file img");
  await expect(thumbnails).toHaveCount(2);
  const imageBounds = await page.locator(".message--user .message-attachments").boundingBox();
  const bubbleBounds = await page.locator(".message--user .safe-markdown").boundingBox();
  expect(imageBounds!.y + imageBounds!.height).toBeLessThanOrEqual(bubbleBounds!.y);
  await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  await expect(page.locator(".message--assistant").last()).toContainText("A 完成");
  const refs = await page.evaluate(() => (window as unknown as { dialogueTestRequests: { attachment_refs: string[] }[] }).dialogueTestRequests[0].attachment_refs);
  expect(refs).toEqual(["att-image-1", "att-image-2"]);
  history = [{ message_id: "image-question", session_id: "A", role: "user", content: "请查看这两张截图", citations: [],
    structured_result: { version: "message-structured-result.v1", blocks: [{ kind: "attachments", payload: { attachment_refs: refs } }] },
    request_id: "request-A", delivery_status: "complete", created_at: "2026-10-16T00:00:00Z" }];
  await page.reload();
  await page.getByText("会话 A", { exact: true }).first().click();
  await expect(thumbnails).toHaveCount(2);
  await page.getByRole("button", { name: "预览图片 截图-1.png", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "图片预览" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "图片预览" })).not.toBeVisible();
  await expect(page.getByRole("button", { name: "预览图片 截图-1.png", exact: true })).toBeFocused();
  await page.screenshot({ path: testInfo.outputPath("screenshots-restored.png") });
  denyContent = true;
  await page.reload();
  await page.getByText("会话 A", { exact: true }).first().click();
  await expect(page.getByText("不可用", { exact: true })).toHaveCount(2);
  await expect(thumbnails).toHaveCount(0);
  await page.getByText("会话 B", { exact: true }).first().click();
  await expect(page.locator(".attachment-card img,.message-file img")).toHaveCount(0);
  expect(items).toHaveLength(3);
});

test("document card opens the stored attachment excerpt on its user message", async ({ page }) => {
  await mockConcurrentDialogue(page);
  const ref = "att-document";
  const name = "产品手册.docx";
  await page.route("**/api/chat/attachments**", route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/capability")) return route.fulfill({ json: { mode: "sync_v1" } });
    if (url.pathname.endsWith("/preview")) {
      expect(url.searchParams.get("session_id")).toBe("A");
      return route.fulfill({ json: "产品说明\n产品用于换热设备。" });
    }
    return route.fulfill({ json: [{ attachment_ref: ref, file_name: name, source_type: "document" }] });
  });
  await page.route("**/api/sessions/A/messages", route => route.fulfill({ json: [{
    message_id: "document-question", session_id: "A", role: "user", content: "请总结文件", citations: [],
    structured_result: { version: "message-structured-result.v1", blocks: [{ kind: "attachments", payload: { attachment_refs: [ref] } }] },
    request_id: "request-A", delivery_status: "complete", created_at: "2026-10-16T00:00:00Z",
  }] }));
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const card = page.locator(".message--user").getByRole("button", { name: `预览文档 ${name}` });
  await expect(card).toContainText("产品说明");
  await card.click();
  const dialog = page.getByRole("dialog", { name: "文档预览" });
  await expect(dialog).toContainText("产品用于换热设备。");
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(card).toBeFocused();
});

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

test("dialogue entry restores history and creates a session only on explicit new", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  let creates = 0;
  await page.route("**/api/sessions", async route => {
    if (route.request().method() === "POST") creates += 1;
    await route.fallback();
  });
  await page.route("**/api/sessions/A/messages", route => route.fulfill({ json: [{
    message_id: "entry-history", session_id: "A", role: "user", content: "已有会话应恢复",
    citations: [], request_id: null, ordinal: 1, session_revision: 1,
    idempotent_replay: false, delivery_status: "complete", error_code: null,
    created_at: "2026-11-05T00:00:00Z",
  }] }));
  // The signed-in login entry uses the same default redirect as a successful sign-in.
  await page.goto("/login");
  await expect(page).toHaveURL(/\/dialogue$/);
  await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  expect(creates).toBe(0);
  const input = page.getByLabel("输入对话问题", { exact: true });
  await input.fill("返回后保留的草稿");
  const navigation = page.getByRole("navigation", { name: "一级导航" });
  await navigation.getByRole("link", { name: "企业知识库", exact: true }).click();
  await expect(page).toHaveURL(/\/knowledge$/);
  await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  await expect(page).toHaveURL(/\/dialogue$/);
  expect(errors).toEqual([]);
  await expect(input).toHaveValue("返回后保留的草稿");
  await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  expect(creates).toBe(0);
  await page.reload();
  await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  expect(creates).toBe(0);
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await expect.poll(() => creates).toBe(1);
  await expect(page.getByRole("heading", { name: "今天有什么需要一起完成？" })).toBeVisible();
  await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  await expect(input).toHaveValue("");
  expect(creates).toBe(1);
  expect(errors).toEqual([]);
});

async function mockConcurrentDialogue(page: Page, titles: Record<string, string> = {}, startWithText = true): Promise<void> {
  await mockAuthenticatedUser(page);
  await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "测试模型", model_id: "test", is_default: true },
  ]);
  const session = (id: string) => ({ session_id: id, session_type: "dialogue", title: titles[id] ?? `会话 ${id}`,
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
  await page.addInitScript(startWithText => {
    const originalFetch = window.fetch.bind(window);
    const streams = new Map<string, ReadableStreamDefaultController<Uint8Array>>();
    const requests: { session_id: string; message: string; expected_network_binding_revision: number }[] = [];
    const encoder = new TextEncoder();
    const emit = (id: string, event: { type: string; [key: string]: unknown }) =>
      streams.get(id)!.enqueue(encoder.encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
    const cancelled: string[] = [];
    Object.assign(window, { dialogueTestRequests: requests, dialogueTestCancelled: cancelled, emitDialogueTestEvent: emit,
      progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed") {
        emit(id, { type: "task_progress", progress: {
          schema_version: "execution-task-progress.v2", request_id: `request-${id}`, agent_run_id: `run-${id}`,
          sequence, plan_revision: 1, phase: "analysis", status,
          nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }],
        } });
      }, finishDialogueTestStream(id: string, suffix = `；${id} 完成`) {
      if (suffix) emit(id, { type: "answer_delta", content: suffix });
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
        if (startWithText) {
          emit(request.session_id, { type: "answer_delta", content: `${request.session_id} 正在回答` });
        }
      }, cancel() {
        cancelled.push(request.session_id);
        streams.delete(request.session_id);
      } });
      return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
    };
  }, startWithText);
}

test("PC conversation controls stop the active response and preserve drafts and queued input", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 1080 });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("读取资料并归纳"); await editor.press("Enter");
  await expect(page.getByRole("button", { name: "停止回答", exact: true })).toBeVisible();
  await editor.fill("下一件事");
  await expect(page.locator(".keyboard-hint")).toContainText("Enter 暂存提问");
  await editor.press("Enter");
  await expect(page.locator(".queued-messages")).toContainText("下一件事");
  await editor.fill("保留这份草稿");
  await page.getByRole("button", { name: "停止回答", exact: true }).click();
  await expect(page.getByRole("button", { name: "停止回答", exact: true })).toHaveCount(0);
  await expect(editor).toHaveValue("保留这份草稿");
  await expect(page.locator(".queued-messages")).toContainText("下一件事");
  await expect(page.locator(".message__stopped-label")).toContainText("已停止");
  await expect(page.locator(".message__failure-help")).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => (window as unknown as { dialogueTestCancelled: string[] }).dialogueTestCancelled)).toEqual(["A"]);
  await expect(page.locator(".message--assistant")).not.toContainText("A 完成");
  expect(await page.evaluate(() => (window as unknown as { dialogueTestRequests: unknown[] }).dialogueTestRequests.length)).toBe(1);
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(await page.locator(".dialogue-page").evaluate(el => getComputedStyle(el).backgroundImage)).toBe("none");
    await page.screenshot({ path: testInfo.outputPath(`conversation-stopped-${width}.png`) });
  }
  expect(errors).toEqual([]);
});

test("PC pending-task cancellation uses its credential and leaves the next draft untouched", async ({ page }) => {
  await mockClarificationTurns(page);
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("查询资料中的记录"); await editor.press("Enter");
  await expect(page.locator(".composer-continuation")).toContainText("继续当前问题");
  await editor.fill("下一条草稿");
  await page.getByRole("button", { name: "取消当前任务", exact: true }).click();
  await expect(page.locator(".composer-continuation")).toHaveCount(0);
  await expect(editor).toHaveValue("下一条草稿");
  await expect(page.locator(".message--assistant").last()).toContainText("已取消当前任务");
  const requests = await page.evaluate(() => (window as unknown as { usabilityRequests: { message: string; clarification_resume?: { pending_route_state_id: string } }[] }).usabilityRequests);
  expect(requests).toHaveLength(2);
  expect(requests[1].message).toBe("取消当前任务");
  expect(requests[1].clarification_resume?.pending_route_state_id).toBe("pending-1");
});

test("PC clarification pauses the queue and accepts a supplement through the composer", async ({ page }) => {
  await mockConcurrentDialogue(page);
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("查询资料"); await editor.press("Enter");
  await expect(page.getByText("A 正在回答", { exact: true })).toBeVisible();
  await editor.fill("另一个问题"); await editor.press("Enter");
  await page.evaluate(() => {
    const api = window as unknown as { emitDialogueTestEvent(id: string, event: unknown): void; finishDialogueTestStream(id: string): void };
    api.emitDialogueTestEvent("A", { type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
      clarification: { pending_route_state_id: "pending-queue", resume_token: "q".repeat(32),
        attempt: 1, max_attempts: 3, expires_at: "2099-01-01T00:00:00Z" } });
    api.finishDialogueTestStream("A");
  });
  await expect(page.locator(".queued-message-actions").getByRole("button", { name: "发送", exact: true })).toBeDisabled();
  await editor.fill("补充实际条件"); await editor.press("Enter");
  await expect.poll(() => page.evaluate(() => (window as unknown as { dialogueTestRequests: unknown[] }).dialogueTestRequests.length)).toBe(2);
  const request = await page.evaluate(() => (window as unknown as { dialogueTestRequests: { message: string; clarification_resume?: { pending_route_state_id: string } }[] }).dialogueTestRequests[1]);
  expect(request.message).toBe("补充实际条件");
  expect(request.clarification_resume?.pending_route_state_id).toBe("pending-queue");
  await expect(page.locator(".queued-messages")).toContainText("另一个问题");
  await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
});

test("an untitled network conversation summarizes its first question and retains the title after reload", async ({ page }) => {
  await mockConcurrentDialogue(page);
  const session = {
    session_id: "C", session_type: "dialogue", title: "", message_revision: 0,
    created_at: "2026-10-17T03:00:00Z", updated_at: "2026-10-17T03:00:00Z",
    network_binding: { session_id: "C", actor_id: "user-e2e", workspace_id: "workspace-default",
      data_profile_version: "profile-e2e", answer_method: "cloud", revision: 1,
      answer_model_entry_id: "model-a", recipient_set_hash: "a".repeat(64), created_at: "2026-10-17T03:00:00Z" },
  };
  let created = false;
  const questions: string[] = [];
  await page.route("**/api/sessions", async route => {
    if (route.request().method() === "POST") {
      created = true;
      await route.fulfill({ status: 201, json: session });
    } else if (created) await route.fulfill({ json: [session] });
    else await route.fallback();
  });
  await page.route("**/api/sessions/C/generated-title?**", async route => {
    expect(route.request().method()).toBe("POST");
    questions.push(route.request().postDataJSON().first_message);
    session.title = "东华能源概况";
    await route.fulfill({ json: session });
  });
  await page.goto("/dialogue");
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await openHistory(page);

  const textarea = page.getByLabel("输入对话问题", { exact: true });
  await textarea.fill("介绍一下东华能源");
  await textarea.press("Enter");
  await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
  expect(questions).toEqual([]);
  await page.evaluate(() => (window as unknown as {
    finishDialogueTestStream(id: string): void;
  }).finishDialogueTestStream("C"));
  const titles = page.getByLabel("会话列表", { exact: true }).locator(".session-title");
  await expect(titles.filter({ hasText: "东华能源概况" })).toHaveCount(1);
  expect(questions).toEqual(["介绍一下东华能源"]);
  await expect.poll(() => session.title).toBe("东华能源概况");
  await page.reload();
  await openHistory(page);
  await expect(titles.filter({ hasText: "东华能源概况" })).toHaveCount(1);
  expect(questions).toHaveLength(1);
});

test("thinking motion continues in the progress row and stops at a terminal outcome", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const textarea = page.getByLabel("输入对话问题", { exact: true });
  await textarea.fill("介绍一下测试公司");
  await textarea.press("Enter");
  await expect(page.getByText("A 正在回答", { exact: true })).toBeVisible();
  await expect(page.locator(".message__processing[data-writing]")).toContainText("正在回答");
  await expect(page.locator(".message__processing .thinking-orb")).toBeVisible();
  await page.evaluate(() => (window as unknown as {
    progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed"): void;
  }).progressDialogueTestStream("A", 1, "running"));
  const orb = page.locator(".execution-progress .thinking-orb");
  await expect(orb).toHaveAttribute("data-orb-state", "solving");
  await expect(page.locator(".thinking-orb")).toHaveCount(1);
  const frame = () => orb.evaluate(el => (el as HTMLCanvasElement).toDataURL());
  const firstFrame = await frame();
  await expect.poll(frame).not.toBe(firstFrame);
  await expect(page.locator(".execution-progress__summary .execution-progress__time")).toContainText(/\d+ 秒/);
  for (const width of [1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(async () => (await page.locator(".message--assistant").boundingBox())!.width).toBeGreaterThan(200);
    await expect(orb).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath(`thinking-${width}.png`), animations: "disabled" });
  }
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(null)))));
  const stillFrame = await frame();
  await page.waitForTimeout(180);
  expect(await frame()).toBe(stillFrame);
  await page.evaluate(() => (window as unknown as {
    progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed"): void;
  }).progressDialogueTestStream("A", 2, "failed"));
  await expect(page.locator(".thinking-orb")).toHaveCount(0);
  await expect(page.locator(".execution-progress__summary")).toContainText("处理未完成");
  await expect(page.locator(".message--assistant")).not.toContainText("正在生成");
  await expect(page.locator(".message__failure-help")).toHaveCount(0);
  const duration = page.locator(".execution-progress__summary .execution-progress__time");
  const frozenDuration = await duration.innerText();
  await page.waitForTimeout(1200);
  expect(await duration.innerText()).toBe(frozenDuration);
  await page.evaluate(() => {
    const emit = (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent;
    emit("A", { type: "route", route: "clarify", reason: "GOVERNED_ANALYTICS_CONTRACT_INVALID", terminal_stage: "execution",
      flags: { route_plan_disposition: "reject", reason_codes: ["GOVERNED_ANALYTICS_CONTRACT_INVALID"] } });
    emit("A", { type: "answer_delta", content: "接口一致性校验未通过，请核对接口版本与授权绑定。" });
    emit("A", { type: "done", request_id: "request-A", latency_ms: 13000 });
  });
  await expect(page.locator(".execution-progress__summary")).toContainText("处理未完成");
  await expect(page.locator(".message__failure-help")).toContainText("业务分析接口校验未通过");
  await expect(page.getByRole("button", { name: "停止回答", exact: true })).toHaveCount(0);
  await expect(page.locator(".message--assistant")).toContainText("接口一致性校验未通过");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: testInfo.outputPath("terminal-reason.png"), animations: "disabled" });
});

test("dialogue isolates concurrent sessions, preserves drafts and shows running sessions", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockConcurrentDialogue(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/dialogue");
  await openHistory(page);
  const rail = page.getByLabel("会话列表", { exact: true });
  const item = (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` });
  const textarea = page.getByLabel("输入对话问题", { exact: true });
  const finish = (id: string) => page.evaluate(id =>
    (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream(id), id);
  await item("A").locator(".session-main").click();
  await textarea.fill("A 的问题");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(item("A").getByLabel("正在处理", { exact: true })).toBeVisible();
  await expect(textarea).toBeEnabled();
  await textarea.fill("A 下一条草稿");
  await expect(page.getByRole("button", { name: "停止回答", exact: true })).toBeEnabled();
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
  await expect(page.getByRole("button", { name: "停止回答", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "新建对话", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await openHistory(page);

  await expect(textarea).toHaveValue("");
  await textarea.fill("C 的问题");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect(item("C").getByLabel("正在处理", { exact: true })).toBeVisible();
  await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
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
  await openHistory(page);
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
  for (const width of [1440, 1680, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(async () => {
      const queuedBounds = await queued.boundingBox();
      const cardBounds = await card.boundingBox();
      expect(queuedBounds!.y + queuedBounds!.height).toBeLessThan(cardBounds!.y);
      expect(Math.abs(queuedBounds!.x - cardBounds!.x)).toBeLessThan(1);
      const rowBounds = await queued.locator(".queued-message").boundingBox();
      expect(rowBounds!.height).toBeLessThan(60);
      await expect(queued.locator(".queue-caption")).toBeVisible();
      expect(queuedBounds!.height).toBeLessThan(90);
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

test("desktop trace follows actual branches, retains choices and keeps details in the drawer", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page, { A: "订单交付分析" });
  await page.setViewportSize({ width: 1440, height: 920 });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("订单交付分析", { exact: true }).first().click();
  await page.getByRole("button", { name: "历史记录", exact: true }).click();
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("请结合销售和物流记录，核对本月的订单交付情况。");
  await editor.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const update = async (sequence: number) => page.evaluate(n => {
    const api = window as unknown as { emitDialogueTestEvent(id: string, event: object): void };
    const parent = "op-0000000000000001";
    api.emitDialogueTestEvent("A", { type: "task_progress", progress: {
      schema_version: "execution-task-progress.v2", request_id: "request-A", agent_run_id: "run-A",
      sequence: n, plan_revision: 1, phase: "execution", status: n === 3 ? "limited" : "running",
      nodes: [], elapsed_ms: n * 2000, operations: [
        { operation_id: parent, ordinal: 1, actor: "supervisor", kind: "query", tool_name: "execute_plan_goals",
          label: "执行原计划就绪任务", status: n === 3 ? "completed" : "running" },
        { operation_id: "op-0000000000000002", parent_operation_id: parent, ordinal: 2, kind: "query", actor: "sales",
          tool_name: "lf_customer_order_detail_v1", label: "执行销售目标", detail: "按订单编号核对销售记录",
          observation: n > 1 ? { kind: "orders", count: 47 } : null, status: n > 1 ? "completed" : "running" },
        { operation_id: "op-0000000000000003", parent_operation_id: parent, ordinal: 3, kind: "query", actor: "logistics",
          tool_name: "lf_order_shipment_detail_v1", label: "执行物流目标", status: n === 3 ? "blocked" : "running" },
      ],
    } });
  }, sequence);
  await update(1);
  const summary = page.locator(".execution-progress__summary");
  const trace = page.locator(".business-trace");
  await expect(summary).toContainText("核对订单交付情况");
  await expect(trace.locator(".branch.is-running")).toHaveCount(2);
  await expect(trace).not.toContainText("执行原计划");
  await trace.getByRole("button", { name: "查询销售订单" }).press("Enter");
  await update(2);
  await expect(trace.locator(".is-running")).toHaveCount(1);
  await expect(trace).toContainText("按订单编号核对销售记录");
  await expect(trace).toContainText("查到 47 笔销售订单");
  await expect(trace).not.toContainText("328");
  await expect(trace.locator(".is-running .shine")).toHaveCSS("animation-duration", "1.8s");
  await expect(trace).toContainText("查询物流记录");
  await page.screenshot({ path: testInfo.outputPath("desktop-trace.png"), animations: "disabled" });
  await summary.click();
  await update(3);
  await expect(summary).toContainText("部分完成");
  await expect(trace).toHaveCount(0);
  await summary.click();
  await expect(trace).toContainText("本步受限");
  await expect(trace).not.toContainText("暂不可执行");
  await expect(trace.locator(".execution-progress__spinner")).toHaveCount(0);
  await trace.getByRole("button", { name: "查看完整执行记录" }).click();
  const drawer = page.getByRole("dialog", { name: "处理过程" });
  await expect(drawer).toContainText("执行原计划就绪任务");
  await expect(drawer).toContainText("物流子助手");
  await expect(drawer.getByRole("button", { name: "执行概览" })).toHaveAttribute("aria-pressed", "true");
  await drawer.getByRole("button", { name: "调用记录" }).click();
  await expect(drawer).toContainText("查到 47 笔销售订单");
  await drawer.getByRole("button", { name: "技术详情", exact: true }).click();
  await expect(drawer).toContainText("lf_customer_order_detail_v1");
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(trace.getByText("按订单编号核对销售记录")).toBeVisible();
});

test("recitation completes the trace before the last line and waits to show answer actions", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page, { A: "《出师表》时序复现" }, false);
  await page.route("**/api/auth/me/access-context", route => route.fulfill({ json: {
    user_id: "user-e2e", status: "ACTIVE", roles: ["member"],
    capabilities: ["knowledge.kb.read", "knowledge.query.execute"], authorization_revision: 1,
  } }));
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("给我背一下，出师表");
  await editor.press("Enter");
  const reply = page.locator(".message--assistant");
  const summary = reply.locator(".execution-progress__summary");
  const lastLine = "今当远离，临表涕零，不知所言。";
  await expect(reply).toBeVisible();
  await page.evaluate(lastLine => {
    const api = window as unknown as {
      emitDialogueTestEvent(id: string, event: object): void;
      finishDialogueTestStream(id: string, suffix?: string): void;
    };
    const emit = (event: object) => api.emitDialogueTestEvent("A", event);
    const progress = {
      schema_version: "execution-task-progress.v2", request_id: "request-A", agent_run_id: "run-A",
      plan_revision: 1, phase: "analysis", nodes: [],
    };
    const verify = { operation_id: "op-0000000000000001", ordinal: 1, kind: "verify", label: "核对原文与分析结果" };
    sessionStorage.setItem("execution-progress-view:request-A", JSON.stringify({ all: true }));
    emit({ type: "task_progress", progress: { ...progress, sequence: 1, status: "running",
      operations: [{ ...verify, status: "running" }] } });
    emit({ type: "answer_delta", content: ["", "《出师表》诸葛亮",
      "先帝创业未半而中道崩殂，今天下三分，益州疲弊，此诚危急存亡之秋也。然侍卫之臣不懈于内，忠志之士忘身于外者，盖追先帝之殊遇，欲报之于陛下也。",
      "诚宜开张圣听，以光先帝遗德，恢弘志士之气，不宜妄自菲薄，引喻失义，以塞忠谏之路也。",
      "宫中府中，俱为一体，陟罚臧否，不宜异同。若有作奸犯科及为忠善者，宜付有司论其刑赏，以昭陛下平明之理，不宜偏私，使内外异法也。",
      "臣本布衣，躬耕于南阳，苟全性命于乱世，不求闻达于诸侯。先帝不以臣卑鄙，猥自枉屈，三顾臣于草庐之中，咨臣以当世之事，由是感激，遂许先帝以驱驰。",
      lastLine].join("\n\n") });
    emit({ type: "task_progress", progress: { ...progress, sequence: 2, status: "completed", elapsed_ms: 26000,
      operations: [{ ...verify, status: "completed", elapsed_ms: 6000 }] } });
    api.finishDialogueTestStream("A", "");
  }, lastLine);
  await expect(summary).toBeVisible();
  await expect(reply.locator(".safe-markdown.is-streaming")).toBeVisible();
  await expect(reply.locator(".safe-markdown")).not.toContainText(lastLine);
  const early = await summary.innerText();
  await testInfo.attach("status-before-last-line", { body: early, contentType: "text/plain" });
  await page.screenshot({ path: testInfo.outputPath("recitation-revealing.png") });
  // Execution can finish before the typewriter has caught up with the received answer.
  expect(early).toContain("已完成");
  expect(early).toContain("26 秒");
  await expect(reply.locator(".answer-footer")).toHaveCount(0);
  await expect(reply.locator(".safe-markdown")).toContainText(lastLine, { timeout: 10000 });
  await expect(summary).toContainText("已完成");
  await expect(summary).toContainText("26 秒");
  const [status, prose] = await Promise.all([summary.boundingBox(), reply.locator(".safe-markdown").boundingBox()]);
  expect(status!.y + status!.height).toBeLessThanOrEqual(prose!.y);
  await expect(summary).toHaveAttribute("aria-expanded", "true");
  await expect(reply.locator(".business-trace")).toContainText("核对原文与分析结果");
  await summary.click();
  await expect(reply.locator(".business-trace")).toHaveCount(0);
  await expect(reply.locator(".report-source-trigger")).toHaveCount(0);
  await reply.hover();
  const more = reply.getByRole("button", { name: "更多回答操作" });
  await expect(more).toBeVisible();
  await more.click();
  await page.getByRole("menuitem", { name: "查看处理详情" }).click();
  const record = page.getByRole("dialog", { name: "处理过程" });
  await expect(record).toContainText("核对原文与分析结果");
  await expect(record.getByText("查看本次请求的执行明细")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("recitation-complete.png") });
});

test("desktop history keeps compact answer sources linked to the original evidence", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1440, height: 960 });
  const source = { citation_id: "guide", source_type: "chunk", file_name: "会议室使用指南.pdf",
    page: 4, preview_text: "预约人可以在「我的预约」里修改会议时间。" };
  const messages = [
    { role: "user", content: "怎么预约一间带视频设备的会议室？" },
    { role: "assistant", content: "在工作台打开「会议室预约」，选好日期和时段，勾选「视频会议」。列表会只显示这个时段空闲、配有视频设备的会议室。\n\n选中房间后，填入会议主题和参会人，点击「确认预约」。" },
    { role: "user", content: "如果临时换了时间呢？" },
    { role: "assistant", content: "打开「我的预约」，找到这场会议，点击「修改时间」。保存后，参会人会收到更新通知。\n\n如果原来的房间在新时段已被占用，可以在同一页换一间，保留原有的参会人名单。" },
  ];
  await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: messages.map((message, i) => ({
    ...message, session_id: "B", message_id: `guide-${i}`, ordinal: i + 1, session_revision: i + 1,
    citations: message.role === "assistant" ? [source] : [], request_id: null, structured_result: null,
    delivery_status: "complete", error_code: null, created_at: "2026-10-16T00:00:00Z", idempotent_replay: false,
  })) }));
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 B", { exact: true }).first().click();
  await page.getByRole("button", { name: "历史记录", exact: true }).click();
  const links = page.getByRole("button", { name: "查看 1 项依据，会议室使用指南.pdf" });
  await expect(links).toHaveCount(2);
  await expect(page.locator(".message--assistant .safe-markdown.is-streaming")).toHaveCount(0);
  await page.locator(".message--assistant").last().hover();
  await expect(page.locator(".answer-footer__right").last()).toHaveCSS("opacity", "1");
  await page.screenshot({ path: testInfo.outputPath("desktop-conversation.png") });
  await links.last().click();
  const drawer = page.getByRole("dialog", { name: "引用详情" });
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText(source.file_name);
  await expect(drawer.getByText("第 4 页", { exact: true })).toBeVisible();
  await expect(drawer.locator(".citation-excerpt")).toHaveText(source.preview_text);
  await drawer.getByText("展开原文", { exact: true }).click();
  await expect(drawer.locator(".citation-full-text")).toBeVisible();
  await expect(drawer.locator(".citation-full-text")).toHaveText(source.preview_text);
  await expect(drawer.getByText("完整执行记录")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("citation-details.png"), animations: "disabled" });
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(links.last()).toBeFocused();
});

test("a live answer opens both original sources in its processing drawer", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page, { A: "会议室资料问答验收" }, false);
  await page.setViewportSize({ width: 1440, height: 920 });
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("视频会议室怎么预约，设备坏了找谁？");
  await editor.press("Enter");
  await expect(page.getByRole("button", { name: "停止回答" })).toBeVisible();
  await page.waitForFunction(() => (window as unknown as {
    dialogueTestRequests: { session_id: string }[];
  }).dialogueTestRequests.some(request => request.session_id === "A"));
  await page.evaluate(() => {
    const api = window as unknown as {
      emitDialogueTestEvent(id: string, event: object): void;
      finishDialogueTestStream(id: string, suffix: string): void;
    };
    api.emitDialogueTestEvent("A", { type: "answer_delta", content: "在工作台的会议室预约页选择带视频设备的房间。设备故障可联系行政服务台。" });
    api.emitDialogueTestEvent("A", { type: "citations", items: [
      { citation_id: "booking", source_type: "chunk", file_name: "会议室使用指南.pdf", page: 4, preview_text: "预约时可筛选带视频设备的房间。" },
      { citation_id: "support", source_type: "chunk", file_name: "会议设备支持手册.pdf", page: 2, preview_text: "会议室设备故障请联系行政服务台。" },
    ] });
    api.finishDialogueTestStream("A", "");
  });
  const sources = page.getByRole("button", { name: "查看 2 项依据" });
  const drawer = page.getByRole("dialog", { name: "处理过程" });
  await expect(sources).toBeVisible();
  await expect(drawer).toHaveCount(0);
  await sources.click();
  await expect(drawer.getByRole("heading", { name: "引用来源（2）" })).toBeVisible();
  await expect(drawer.getByText("会议室使用指南.pdf", { exact: true })).toBeVisible();
  await expect(drawer.getByText("会议设备支持手册.pdf", { exact: true })).toBeVisible();
  const support = drawer.locator(".citation-detail").filter({ hasText: "第 2 页" });
  await support.locator("summary").click();
  await expect(support.locator(".citation-full-text")).toBeVisible();
  await expect(support.locator(".citation-full-text")).toHaveText("会议室设备故障请联系行政服务台。");
  await expect(support.locator(".citation-identity")).toContainText("support");
  await expect(drawer).not.toContainText(/完整执行记录|模型调用/);
  await page.screenshot({ path: testInfo.outputPath("live-citation-details.png"), animations: "disabled" });
});

test("desktop pins a new question, gives selection priority and resumes on request", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("上一轮的问题");
  await editor.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  await expect(page.locator(".message--assistant")).toContainText("A 完成");
  await editor.fill("请继续说明这个问题");
  await editor.press("Enter");
  const scroll = page.locator(".chat-scroll");
  const inset = () => scroll.evaluate(el => el.querySelectorAll(".question-anchor")[1].getBoundingClientRect().top - el.getBoundingClientRect().top);
  await expect(page.locator(".question-anchor")).toHaveCount(2);
  await expect.poll(inset).toBeCloseTo(28, 0);
  const last = page.locator(".message--assistant").last();
  await expect(last).toContainText("A 正在回答");
  await last.locator(".safe-markdown").evaluate(el => window.getSelection()!.selectAllChildren(el));
  await page.evaluate(() => (window as unknown as { emitDialogueTestEvent(id: string, event: object): void })
    .emitDialogueTestEvent("A", { type: "answer_delta", content: "\n\n" + "资料中的段落。\n\n".repeat(35) }));
  await expect(page.locator(".scroll-bottom-btn")).toBeVisible();
  await expect(last).toContainText("资料中的段落。".repeat(35), { timeout: 10000 });
  expect(await inset()).toBeCloseTo(28, 0);
  await page.evaluate(() => window.getSelection()?.removeAllRanges());
  await page.locator(".scroll-bottom-btn").click();
  await expect.poll(() => scroll.evaluate(el => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(2);
  await page.screenshot({ path: testInfo.outputPath("reading-resumed.png") });
});

test("typing follows growing lines without scroll animation jitter and respects reading position", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  const input = page.getByLabel("输入对话问题", { exact: true });
  await input.fill("连续输出长回答");
  await input.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  await page.evaluate(() => {
    (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent("A", {
      type: "answer_delta", content: "\n\n" + "这是连续输出的合成测试内容，用于检查换行时的滚动位置和阅读稳定性。\n\n".repeat(45),
    });
  });
  const scroll = page.locator(".chat-scroll");
  await expect.poll(() => scroll.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(100);
  const samples = await scroll.evaluate(async el => {
    const result: { top: number; gap: number; width: number }[] = [];
    for (let i = 0; i < 100; i++) {
      await new Promise(requestAnimationFrame);
      result.push({ top: el.scrollTop, gap: el.scrollHeight - el.clientHeight - el.scrollTop,
        width: el.querySelector(".safe-markdown")!.getBoundingClientRect().width });
    }
    return result;
  });
  await testInfo.attach("scroll-samples", { body: JSON.stringify(samples), contentType: "application/json" });
  // New lines can open a temporary gap. Require intermediate positions, without snapping a whole line.
  const line = await scroll.locator(".safe-markdown p").last().evaluate(el => parseFloat(getComputedStyle(el).lineHeight));
  expect(Math.max(...samples.map(sample => sample.gap))).toBeLessThan(3 * line);
  expect(samples.filter((sample, i) => i && sample.top > samples[i - 1].top && sample.gap > 1).length).toBeGreaterThan(10);
  expect(Math.max(...samples.slice(1).map((sample, i) => sample.top - samples[i].top))).toBeLessThan(line);
  expect(new Set(samples.map(sample => sample.width)).size).toBe(1);
  for (let i = 1; i < samples.length; i++) expect(samples[i].top).toBeGreaterThanOrEqual(samples[i - 1].top);
  const nonContentHeight = await scroll.evaluate(el => el.scrollHeight - el.querySelector(".message--assistant .safe-markdown")!.getBoundingClientRect().height);
  await scroll.hover();
  const beforeWheel = await scroll.evaluate(el => el.scrollTop);
  await page.mouse.wheel(0, -500);
  await expect(page.locator(".scroll-bottom-btn")).toBeVisible();
  await expect.poll(() => scroll.evaluate(el => el.scrollTop)).toBeLessThanOrEqual(Math.max(0, beforeWheel - 500) + 12);
  await expect.poll(() => scroll.evaluate(async el => {
    const start = el.scrollTop;
    await new Promise(resolve => setTimeout(resolve, 120));
    return el.scrollTop - start;
  })).toBe(0);
  expect(await scroll.evaluate(el => el.scrollHeight - el.querySelector(".message--assistant .safe-markdown")!.getBoundingClientRect().height)).toBeCloseTo(nonContentHeight, 0);
  const readingTop = await scroll.evaluate(el => el.scrollTop);
  const lengthBefore = await page.locator(".message--assistant .safe-markdown").textContent();
  await expect.poll(() => page.locator(".message--assistant .safe-markdown").textContent()).not.toBe(lengthBefore);
  await page.waitForTimeout(350);
  expect(await scroll.evaluate(el => el.scrollTop)).toBeCloseTo(readingTop, 0);
  await page.locator(".scroll-bottom-btn").click();
  await expect.poll(() => scroll.evaluate(el => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(3);
  await page.screenshot({ path: testInfo.outputPath("stable-stream.png") });
});

test("paced SSE keeps the message footer stable between chunks and only emphasizes headings", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1240, height: 995 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  await page.getByLabel("输入对话问题", { exact: true }).fill("检查连续出字");
  await page.getByLabel("输入对话问题", { exact: true }).press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const samples = await page.locator(".chat-scroll").evaluate(async el => {
    const emit = (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent;
    const progress = { schema_version: "execution-task-progress.v2", request_id: "request-A", agent_run_id: "run-A",
      sequence: 1, plan_revision: 1, phase: "delivery", status: "running",
      nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }] };
    emit("A", { type: "task_progress", progress });
    await new Promise(resolve => setTimeout(resolve, 100));
    const frames: { height: number; top: number }[] = [];
    let sampling = true;
    const sample = () => {
      frames.push({ height: el.querySelector(".message--assistant")!.getBoundingClientRect().height, top: el.scrollTop });
      if (sampling) requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
    for (let i = 0; i < 15; i++) {
      emit("A", { type: "answer_delta", content: "测试文字" });
      await new Promise(resolve => setTimeout(resolve, 120));
    }
    emit("A", { type: "task_progress", progress: { ...progress, sequence: 2, status: "completed" } });
    for (let i = 0; i < 150 && !el.querySelector(".execution-progress")?.textContent?.includes("已完成"); i++) {
      await new Promise(resolve => setTimeout(resolve, 20));
    }
    await new Promise(requestAnimationFrame);
    sampling = false;
    return frames;
  });
  await testInfo.attach("paced-sse-message-frames", { body: JSON.stringify(samples), contentType: "application/json" });
  await expect(page.locator(".execution-progress")).toContainText("已完成");
  expect(Math.max(...samples.slice(1).map((frame, i) => samples[i].height - frame.height))).toBeLessThan(1);
  await page.evaluate(() => {
    const api = window as unknown as { emitDialogueTestEvent(id: string, event: object): void; finishDialogueTestStream(id: string): void };
    api.emitDialogueTestEvent("A", { type: "answer_delta", content: "\n\n## 小节标题\n\n**普通句子**，仍然是正文。" });
    api.finishDialogueTestStream("A");
  });
  const prose = page.locator(".message--assistant .safe-markdown p").last();
  await expect(prose).toContainText("仍然是正文。");
  const weights = await prose.evaluate(el => ({ prose: getComputedStyle(el).fontWeight,
    emphasis: getComputedStyle(el.querySelector("strong")!).fontWeight,
    heading: getComputedStyle(el.parentElement!.querySelector("h2")!).fontWeight }));
  expect(weights.emphasis).toBe(weights.prose);
  expect(Number(weights.heading)).toBeGreaterThan(Number(weights.prose));
});

test("verified batches reveal in order and keep a waiting cue until completion", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("总结附件"); await editor.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const send = async (events: ReturnType<typeof sectionEvent>[]) => page.evaluate(items => {
    const api = window as unknown as { emitDialogueTestEvent(id: string, event: object): void };
    for (const item of items) api.emitDialogueTestEvent("A", item);
  }, events);
  const first = sectionEvent("request-A");
  first.section.finding.text = "第一段核验内容。".repeat(24);
  const second = sectionEvent("request-A", 2);
  await send([first, second]);
  const section = page.getByLabel("已核验内容");
  const paragraphs = section.locator(".content-item");
  await expect(paragraphs.first()).toContainText("第一段");
  expect((await paragraphs.first().innerText()).length).toBeLessThan(first.section.finding.text.length);
  await expect(paragraphs).toHaveCount(1);
  await expect(section.getByRole("status")).toContainText("正在继续回答");
  await expect(section.getByRole("status")).toContainText("还在处理中", { timeout: 10_000 });
  const dots = section.locator(".batch-status__dots > span");
  await expect(dots).toHaveCount(3);
  expect(await dots.evaluateAll(items => items.map(dot => getComputedStyle(dot).animationDelay))).toEqual(["0s", "0.18s", "0.36s"]);
  expect(await dots.first().evaluate(dot => dot.getAnimations().length)).toBe(1);
  await expect(section.getByRole("button", { name: /查看依据/ })).toHaveCount(2);
  await expect(paragraphs.last()).toContainText(second.section.finding.text);
  await page.clock.install();
  await page.clock.fastForward(15_000);
  await expect(section.getByRole("status")).toContainText("还在处理中");
  await page.screenshot({ path: testInfo.outputPath("between-verified-batches.png") });
  const third = sectionEvent("request-A", 3);
  third.section.finding.text = "下一批到达。".repeat(24);
  await send([third]);
  await expect(section.getByRole("status")).toContainText("正在继续回答");
  await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  await expect(section).toHaveCount(0);
  await expect(page.locator(".message--assistant")).toContainText("A 完成");
});

test("reduced-motion batches appear at once and stop clears the waiting cue", async ({ page }) => {
  await mockConcurrentDialogue(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/dialogue");
  const editor = page.getByLabel("输入对话问题", { exact: true });
  await editor.fill("读取附件"); await editor.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const item = sectionEvent("request-A");
  item.section.finding.text = "已核验内容。".repeat(80);
  await page.evaluate(event => (window as unknown as { emitDialogueTestEvent(id: string, event: object): void })
    .emitDialogueTestEvent("A", event), item);
  const sections = page.getByLabel("已核验内容");
  await expect(sections.getByRole("status")).toContainText("还在处理中", { timeout: 1500 });
  expect(await sections.locator(".batch-status__dots").evaluate(el => el.getAnimations({ subtree: true }).length)).toBe(0);
  await expect(sections.locator(".safe-markdown")).toHaveText(item.section.finding.text);
  await page.getByRole("button", { name: "停止回答", exact: true }).click();
  await expect(sections).toHaveCount(0);
});

test("streaming Markdown does not shrink as list, heading and formula markers finish", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  await page.getByLabel("输入对话问题", { exact: true }).fill("混合排版稳定性");
  await page.getByLabel("输入对话问题", { exact: true }).press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const body = "\n\n" + "用于检查真实排版边界的完整段落，保持前文的位置。\n\n".repeat(12)
    + ("**计算示例**\n\n* **已知条件**：直角边分别为三和四。\n* **求解结果**：斜边为五。\n\n"
      + "$$\\sqrt{3^2+4^2}=5$$\n\n---\n\n").repeat(7)
    + "检查结束。";
  const sampling = page.locator(".chat-scroll").evaluate(async el => {
    const result: { height: number; top: number; length: number }[] = [];
    while (result.length < 1500) {
      await new Promise(requestAnimationFrame);
      const md = el.querySelector(".message--assistant .safe-markdown")!;
      result.push({ height: md.getBoundingClientRect().height, top: el.scrollTop, length: md.textContent?.length ?? 0 });
      if (md.textContent?.includes("检查结束。")) break;
    }
    return result;
  });
  await page.evaluate(body => {
    (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent("A", {
      type: "answer_delta", content: body,
    });
    (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A");
  }, body);
  const samples = await sampling;
  await testInfo.attach("mixed-markdown-frames", { body: JSON.stringify(samples), contentType: "application/json" });
  await expect(page.locator(".message--assistant")).toContainText("检查结束。");
  const drops = samples.slice(1).map((sample, index) => samples[index].height - sample.height);
  expect(Math.max(...drops)).toBeLessThan(1);
});

for (const governed of [false, true, "analytics"] as const) {
test(`bursty SSE text keeps typing after done (governed=${governed})`, async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/dialogue");
  const input = page.getByLabel("输入对话问题", { exact: true });
  await input.fill("它的碳纤维有什么优势？");
  await input.press("Enter");
  await expect(page.locator(".message--assistant")).toContainText("A 正在回答");
  const body = "这是合成验收资料中的成本与技术优势，仅用于验证连续输出，不代表真实经营结论。".repeat(10);
  await page.evaluate(({ body, governed }) => {
    const emit = (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent;
    emit("A", { type: "answer_delta", content: `\n\n${body}` });
    if (governed) emit("A", { type: "answer_view", view_model: {
      schema_version: governed === "analytics" ? "answer-view-model.v2" : "answer-view-model.v1",
      revision: 1, view_model_id: "typing-view",
      delivery_plan_ref: { artifact_id: "typing-plan", revision: 1, artifact_hash: "a".repeat(64),
        ...(governed === "analytics" ? { schema_version: "versioned-artifact-ref.v1", artifact_schema_version: "delivery-plan.v2" } : {}) },
      request_id: "request-A", trace_id: "request-A", status: "ready", locale: "zh-CN", timezone: "Asia/Shanghai",
      data_as_of: null, citations: [], artifacts: [], capabilities: [], reason_codes: [],
      created_at: "2026-10-17T00:00:00Z", content_hash: "a".repeat(64), blocks: [{
        block_id: "summary", kind: "summary", order: 1, citation_ids: [], visibility: "primary",
        binding: { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] },
        headline: "碳纤维优势（合成资料）", body,
      }],
    } });
    (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A");
  }, { body, governed });
  await expect(page.locator(".message--assistant .answer-view")).toHaveCount(0);
  const lengths = await page.locator(".message--assistant").evaluate(async element => {
    const samples: number[] = [];
    for (let index = 0; index < 24; index++) {
      samples.push(element.querySelector(".safe-markdown")?.textContent?.length ?? 0);
      await new Promise(resolve => setTimeout(resolve, 40));
    }
    return samples;
  });
  expect(new Set(lengths).size).toBeGreaterThan(12);
  expect(lengths.at(-1)).toBeLessThan(body.length);
  for (let index = 1; index < lengths.length; index++) {
    expect(lengths[index] - lengths[index - 1]).toBeGreaterThanOrEqual(0);
    expect(lengths[index] - lengths[index - 1]).toBeLessThan(40);
  }
  await page.screenshot({ path: testInfo.outputPath("typing-in-progress.png") });
  await expect(page.locator(".message--assistant")).toContainText(body);
  await expect(page.locator(".message--assistant .answer-view")).toHaveCount(governed ? 1 : 0);
  await expect(page.getByRole("button", { name: "复制助手回答", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("typing-complete.png") });
});
}

for (const reducedMotion of ["no-preference", "reduce"] as const) {
test(`first message keeps its composer and transitions into chat (${reducedMotion})`, async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.emulateMedia({ reducedMotion });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 A", { exact: true }).first().click();
  const input = page.getByLabel("输入对话问题", { exact: true });
  await expect(page.locator(".dialogue-main")).toHaveClass(/is-welcome/);
  const original = await input.elementHandle();
  await page.evaluate(() => {
    const animate = Element.prototype.animate;
    const motions: Animation[] = [];
    Object.assign(window, { composerMotions: motions });
    Element.prototype.animate = function (frames, options) {
      const motion = animate.call(this, frames, options);
      if (this.matches(".composer-card")) { motions.push(motion); motion.pause(); }
      return motion;
    };
  });
  await input.fill("介绍一下东华能源");
  await input.press("Enter");
  await expect(page.locator(".message--user")).toContainText("介绍一下东华能源");
  await expect(page.locator(".dialogue-composer")).toHaveCount(1);
  expect(await input.evaluate((element, previous) => element === previous, original)).toBe(true);
  await expect(input).toBeFocused();
  const motions = await page.evaluate(() => (window as unknown as { composerMotions: Animation[] }).composerMotions.map(motion => ({
    frames: (motion.effect as KeyframeEffect).getKeyframes(), duration: motion.effect!.getTiming().duration,
  })));
  expect(motions).toHaveLength(reducedMotion === "reduce" ? 0 : 1);
  if (motions.length) {
    expect(motions[0].duration).toBe(320);
    expect(motions[0].frames[0].transform).toMatch(/translateY\(-[\d.]+px\)/);
    expect(parseFloat(String(motions[0].frames[1].width))).toBeGreaterThanOrEqual(parseFloat(String(motions[0].frames[0].width)));
    await page.evaluate(() => { (window as unknown as { composerMotions: Animation[] }).composerMotions[0].currentTime = 100; });
    await page.screenshot({ path: testInfo.outputPath("composer-in-transition.png") });
    await page.evaluate(() => { (window as unknown as { composerMotions: Animation[] }).composerMotions[0].finish(); });
  }
  await expect.poll(async () => (await page.locator(".composer-card").boundingBox())!.y).toBeGreaterThan(800);
  await page.screenshot({ path: testInfo.outputPath("first-message.png") });
  await input.fill("下一条草稿");
  await page.getByText("会话 B", { exact: true }).first().click();
  await expect(input).toHaveValue("");
  await expect(page.locator(".dialogue-main")).toHaveClass(/is-welcome/);
  await page.getByText("会话 A", { exact: true }).first().click();
  await expect(input).toHaveValue("下一条草稿");
});
}

test("answer copy keeps the original source number, limits and cutoff for the visible result", async ({ page }) => {
  await mockConcurrentDialogue(page);
  const binding = { claim_ids: [], calculation_ids: [], data_view_ids: [], comparison_matrix_ids: [], evidence_ids: [], limitation_ids: [] };
  const citations = [1, 2].map(page => ({
    schema_version: "citation-item.v2", citation_id: `src-${page}`, evidence_id: `ev-${page}`,
    source_type: "chunk", file_name: "物料清单.pdf", file_id: "materials", page,
  }));
  await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: [{
    message_id: "copy-scope", session_id: "B", role: "assistant", content: "", citations: [],
    request_id: null, ordinal: 1, session_revision: 1, idempotent_replay: false,
    delivery_status: "complete", error_code: null, created_at: "2026-01-01T00:00:00Z",
    structured_result: { version: "message-structured-result.v2", answer_view_model: {
      schema_version: "answer-view-model.v1", view_model_id: "goal-answer-copy", status: "ready",
      delivery_plan_ref: { artifact_id: "copy-plan", revision: 1, artifact_hash: "a".repeat(64) },
      request_id: "copy-request", trace_id: "copy-trace", locale: "zh-CN", timezone: "Asia/Shanghai",
      data_as_of: "2026-01-01T00:00:00Z", citations, capabilities: [], artifacts: [], reason_codes: [],
      created_at: "2026-01-01T00:00:00Z", content_hash: "a".repeat(64),
      blocks: [{
        block_id: "goal-table-copy", kind: "data_table", order: 1, label: "物料", visibility: "primary",
        binding: { ...binding, evidence_ids: citations.map(c => c.evidence_id), data_view_ids: ["items"] },
        citation_ids: citations.map(c => c.citation_id), data_view_id: "items",
        columns: [{ column_id: "item", label: "编号", value_type: "string", width_hint: "normal" }],
        rows: citations.map(c => ({ row_id: c.evidence_id, cells: [{
          column_id: "item", value: `样品-${c.page}`, status: "supported", citation_ids: [c.citation_id],
        }] })),
        row_count: 2, preview_row_count: 2, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
      }, {
        block_id: "extra", kind: "summary", order: 2, visibility: "details", label: "补充资料",
        binding: { ...binding, claim_ids: ["detail"], evidence_ids: ["ev-1"] }, citation_ids: ["src-1"],
        body: "未展开的补充信息。",
      }, {
        block_id: "limits", kind: "limitations", order: 3, visibility: "secondary", citation_ids: [],
        binding: { ...binding, limitation_ids: ["scope", "date"] },
        items: [
          { limitation_id: "scope", severity: "warning", code: "SCOPE", message: "仅含已盘点样品。" },
          { limitation_id: "date", severity: "blocking", code: "DATE", message: "请勿按当前库存使用。" },
        ],
      }],
    } },
  }] }));
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => { document.body.dataset.copied = text; },
    } });
  });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 B", { exact: true }).first().click();
  await page.getByRole("searchbox", { name: "筛选表格" }).fill("样品-2");
  const copy = page.getByRole("button", { name: "复制助手回答" });
  await copy.click();
  const copied = () => page.locator("body").getAttribute("data-copied");
  await expect.poll(copied).toContain("[2] 物料清单.pdf · p.2");
  const text = await copied();
  expect(text).toContain("样品-2[2]");
  expect(text).toContain("仅含已盘点样品。");
  expect(text?.match(/请勿按当前库存使用。/g)).toHaveLength(1);
  expect(text?.match(/数据截止/g)).toHaveLength(1);
  expect(text).not.toMatch(/样品-1|\[1\]|未展开的补充信息|复制表格|查看详情/);
  const details = page.locator("details.document-disclosure").first();
  await expect(details).not.toHaveAttribute("open");
  await details.locator("summary").click();
  await copy.click();
  await expect.poll(copied).toContain("未展开的补充信息。");
  expect(await copied()).toContain("[1] 物料清单.pdf · p.1");
  await expect(details).toHaveAttribute("open");
});

test("chat tables keep bold headers and copy their own displayed cells", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const binding = { claim_ids: [], data_view_ids: [], comparison_matrix_ids: [], calculation_ids: [], limitation_ids: [], evidence_ids: [] };
  const columns = ["销售订单", "关联运单", "登记状态"];
  const rows = [["RD000000000001", "EP000000000001", "已送达"], ["RD000000000002", "首行\n次行", '已送达 "验收"']];
  const messages = [{
    content: "## 表格复制示例\n\n| 项目 | 状态 |\n| --- | --- |\n| 示例订单 | 已送达 |\n\n| 项目 | 一月 | 二月 | 单位 |\n| --- | --- | --- | --- |\n| 示例数量 | 12 | 18 | 吨 |",
    structured_result: null,
  }, {
    content: "",
    structured_result: { version: "message-structured-result.v2", answer_view_model: {
      schema_version: "answer-view-model.v1", view_model_id: "copy-fixture",
      delivery_plan_ref: { artifact_id: "copy-plan", revision: 1, artifact_hash: "a".repeat(64) },
      request_id: "copy-request", trace_id: "copy-trace", status: "ready", locale: "zh-CN", timezone: "Asia/Shanghai",
      data_as_of: null, citations: [], artifacts: [], reason_codes: [],
      capabilities: [{ capability_id: "attachment-document.v2", enabled: true }],
      created_at: "2026-11-07T00:00:00Z", content_hash: "a".repeat(64),
      blocks: [{ block_id: "copy-table", kind: "data_table", label: "订单与关联运单（示例数据）", order: 1,
        binding: { ...binding, claim_ids: ["copy-claim"] }, citation_ids: [], visibility: "primary", data_view_id: "copy-data",
        columns: columns.map((label, index) => ({ column_id: `col-${index}`, label, value_type: "string", width_hint: "normal" })),
        rows: [...rows, ["RD000000000003", "隐藏的原始值", "已脱敏"]].map((row, rowIndex) => ({
          row_id: `row-${rowIndex}`, cells: row.map((value, index) => ({
            column_id: `col-${index}`, value, status: rowIndex === 2 && index === 1 ? "masked" : "supported", citation_ids: [],
          })),
        })),
        row_count: 3, preview_row_count: 3, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
      }],
    } },
  }];
  await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: messages.map((message, index) => ({
    ...message, message_id: `copy-${index}`, session_id: "B", role: "assistant", citations: [], request_id: null,
    ordinal: index + 1, session_revision: index + 1, idempotent_replay: false,
    delivery_status: "complete", error_code: null, created_at: "2026-11-07T00:00:00Z",
  })) }));
  await page.addInitScript(() => {
    const clipboard = { text: "", denied: false };
    Object.assign(window, { tableCopyTest: clipboard });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => {
        if (clipboard.denied) throw new Error("Clipboard denied");
        clipboard.text = text;
      },
    } });
    document.execCommand = () => false;
  });
  await page.setViewportSize({ width: 1680, height: 1050 });
  await page.goto("/dialogue");
  await openHistory(page);
  await page.getByText("会话 B", { exact: true }).first().click();
  await page.getByRole("button", { name: "历史记录", exact: true }).click();
  const tables = page.locator(".message--assistant .result-table");
  await expect(tables).toHaveCount(3);
  const copied = () => page.evaluate(() => (window as unknown as { tableCopyTest: { text: string } }).tableCopyTest.text);
  for (const table of await tables.all()) {
    await page.mouse.move(2, 2);
    await expect(table.locator(".result-table__actions")).toHaveCSS("opacity", "0");
    await table.hover();
    await expect(table.locator(".result-table__actions")).toHaveCSS("opacity", "1");
    await expect(table.getByRole("button", { name: "复制表格", exact: true })).toBeVisible();
    for (const header of await table.getByRole("columnheader").all()) await expect(header).toHaveCSS("font-weight", "700");
  }
  await tables.nth(0).hover();
  await tables.nth(0).getByRole("button", { name: "复制表格", exact: true }).click();
  expect(await copied()).toBe('"项目"\t"状态"\n"示例订单"\t"已送达"');
  await page.mouse.move(2, 2);
  await expect(tables.nth(0).locator(".result-table__actions")).toHaveCSS("opacity", "0");
  await tables.nth(1).hover();
  await tables.nth(1).getByRole("button", { name: "复制表格", exact: true }).click();
  expect(await copied()).toBe('"项目"\t"一月"\t"二月"\t"单位"\n"示例数量"\t"12"\t"18"\t"吨"');
  const documentTable = tables.nth(2);
  await expect(documentTable).toHaveClass(/result-table--document/);
  const copyButton = documentTable.getByRole("button", { name: "复制表格", exact: true });
  await page.mouse.move(2, 2);
  await documentTable.locator(".result-table__scroll").focus();
  await page.keyboard.press("Shift+Tab");
  await expect(copyButton).toBeFocused();
  await expect(documentTable.locator(".result-table__actions")).toHaveCSS("opacity", "1");
  await copyButton.press("Enter");
  expect(await copied()).toBe('"销售订单"\t"关联运单"\t"登记状态"\n"RD000000000001"\t"EP000000000001"\t"已送达"\n"RD000000000002"\t"首行\n次行"\t"已送达 ""验收"""\n"RD000000000003"\t"已脱敏"\t"已脱敏"');
  await expect(copyButton).toHaveText("已复制");
  await documentTable.getByRole("button", { name: "展开表格", exact: true }).click();
  const expanded = page.getByRole("dialog");
  await expanded.locator(".result-table").hover();
  await expect(expanded.getByRole("button", { name: "复制表格", exact: true })).toBeVisible();
  await expanded.getByRole("button", { name: "复制表格", exact: true }).click();
  await expect(expanded.getByRole("button", { name: "复制表格", exact: true })).toHaveText("已复制");
  await page.keyboard.press("Escape");
  await page.evaluate(() => { (window as unknown as { tableCopyTest: { denied: boolean } }).tableCopyTest.denied = true; });
  await copyButton.click();
  await expect(copyButton).toHaveText("重试复制");
  await expect(documentTable.getByRole("status")).toHaveText("复制失败，请重试");
  await page.evaluate(() => { (window as unknown as { tableCopyTest: { denied: boolean } }).tableCopyTest.denied = false; });
  await copyButton.click();
  await expect(copyButton).toHaveText("已复制");
  await documentTable.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("table-copy-desktop.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await copyButton.scrollIntoViewIfNeeded();
  await expect(copyButton).toBeInViewport();
  await documentTable.hover();
  await copyButton.click();
  await expect(copyButton).toHaveText("已复制");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("table-copy-mobile.png") });
});

for (const touch of [false, true]) {
test.describe(`contextual chat controls (touch=${touch})`, () => {
  test.use({ hasTouch: touch, isMobile: touch });
  test("reveals only the relevant controls and keeps keyboard access", async ({ page }, testInfo) => {
    await mockConcurrentDialogue(page);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: touch ? 390 : 1440, height: 1000 });
    await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: ["user", "assistant"].map((role, index) => ({
      message_id: `hover-${role}`, session_id: "B", role,
      content: role === "user" ? "显示这份示例表格" : "| 项目 | 状态 |\n| --- | --- |\n| 示例订单 | 已送达 |",
      citations: role === "user" ? [] : [{ citation_id: "source", source_type: "chunk", file_name: "示例资料.pdf" }],
      request_id: null, ordinal: index + 1, session_revision: index + 1, idempotent_replay: false,
      delivery_status: "complete", error_code: null, created_at: "2026-11-07T00:00:00Z", structured_result: null,
    })) }));
    await page.goto("/dialogue");
    await openHistory(page);
    await page.getByText("会话 B", { exact: true }).first().click();
    await page.getByRole("button", { name: "历史记录", exact: true }).click();
    const user = page.locator(".message--user");
    const assistant = page.locator(".message--assistant");
    const userActions = user.locator(".message__actions");
    const answerActions = assistant.locator(".answer-footer__right");
    const tableActions = assistant.locator(".result-table__actions");
    await expect(assistant.locator(".answer-footer__left")).toBeVisible();
    if (touch) {
      for (const actions of [userActions, answerActions, tableActions]) {
        await expect(actions).toHaveCSS("opacity", "1");
        await expect(actions).toHaveCSS("pointer-events", "auto");
      }
      await assistant.getByRole("button", { name: "展开表格", exact: true }).tap();
      await expect(page.getByRole("dialog")).toBeVisible();
      await page.getByRole("button", { name: "关闭表格", exact: true }).tap();
    } else {
      await page.mouse.move(2, 2);
      for (const actions of [userActions, answerActions, tableActions]) await expect(actions).toHaveCSS("opacity", "0");
      const before = await assistant.boundingBox();
      await user.hover();
      await expect(userActions).toHaveCSS("opacity", "1");
      await expect(answerActions).toHaveCSS("opacity", "0");
      await assistant.locator("table").hover();
      await expect(answerActions).toHaveCSS("opacity", "1");
      await expect(tableActions).toHaveCSS("opacity", "1");
      await expect(userActions).toHaveCSS("opacity", "0");
      const after = (await assistant.boundingBox())!;
      expect({ y: after.y, height: after.height }).toEqual({ y: before!.y, height: before!.height });
      await page.screenshot({ path: testInfo.outputPath("controls-on-hover.png") });
      await page.mouse.move(2, 2);
      await expect(answerActions).toHaveCSS("opacity", "0");
      await page.keyboard.press("Tab");
      await user.getByRole("button", { name: "复制用户问题", exact: true }).focus();
      await expect(userActions).toHaveCSS("opacity", "1");
      await assistant.getByRole("button", { name: "复制助手回答", exact: true }).focus();
      await expect(answerActions).toHaveCSS("opacity", "1");
      const more = assistant.getByRole("button", { name: "更多回答操作", exact: true });
      await more.press("ArrowDown");
      await page.mouse.move(2, 2);
      await expect(page.getByRole("menu", { name: "更多回答操作", exact: true })).toBeVisible();
      await expect(answerActions).toHaveCSS("opacity", "1");
      await page.keyboard.press("Escape");
      await expect(more).toBeFocused();
      await page.getByLabel("输入对话问题", { exact: true }).focus();
      await expect(answerActions).toHaveCSS("opacity", "0");
    }
    await page.screenshot({ path: testInfo.outputPath("controls-at-rest.png") });
  });
});
}

test("new and historical conversations share the selected theme canvas", async ({ page }, testInfo) => {
  await mockConcurrentDialogue(page);
  await page.addInitScript(() => localStorage.setItem("dhe.workspace-background", "gradient"));
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/sessions/B/messages", route => route.fulfill({ json: [{
    message_id: "theme-history", session_id: "B", role: "user", content: "历史会话主题检查",
    citations: [], request_id: null, ordinal: 1, session_revision: 1,
    idempotent_replay: false, delivery_status: "complete", error_code: null,
    created_at: "2026-10-17T00:00:00Z",
  }] }));
  await page.goto("/dialogue");
  await page.addStyleTag({ content: "*, *::before, *::after { transition: none !important; animation: none !important; }" });
  const main = page.locator(".dialogue-main");
  await openHistory(page);
  const rail = page.getByLabel("会话列表", { exact: true });
  const selectSession = async (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` }).locator(".session-main").click();
  const canvas = () => page.locator(".main-panel").evaluate(element => {
    const { backgroundColor, backgroundImage } = getComputedStyle(element);
    return { backgroundColor, backgroundImage };
  });
  const backgrounds: Awaited<ReturnType<typeof canvas>>[] = [];
  for (const [index, theme] of ["original", "slate", "apricot", "violet", "celadon"].entries()) {
    await page.locator(".theme-picker__trigger").click();
    await page.getByRole("group", { name: "配色方案" }).getByRole("button").nth(index).click();
    await expect(page.locator("html")).toHaveAttribute("data-color-theme", theme);
    await expect(main).toHaveClass(/is-welcome/);
    await expect(main).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    await expect(main).toHaveCSS("background-image", "none");
    const welcomeCanvas = await canvas();
    expect(welcomeCanvas.backgroundColor).toMatch(/^rgb/);
    expect(welcomeCanvas.backgroundImage).toContain("gradient(");
    backgrounds.push(welcomeCanvas);
    await page.screenshot({ path: testInfo.outputPath(`welcome-${theme}.png`) });
    await selectSession("B");
    await expect(main).not.toHaveClass(/is-welcome/);
    await expect(main).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
    expect(await canvas()).toEqual(welcomeCanvas);
    await selectSession("A");
    await expect(main).toHaveClass(/is-welcome/);
  }
  expect(new Set(backgrounds.map(background => background.backgroundImage)).size).toBe(backgrounds.length);
  await page.getByRole("button", { name: "新建对话", exact: true }).click();
  await openHistory(page);

  await expect(main).toHaveClass(/is-welcome/);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-color-theme", "celadon");
  await expect(main).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  expect(await canvas()).toEqual(backgrounds.at(-1));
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

  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "今天有什么需要一起完成？", exact: true })).toBeVisible();
  await expect(page.locator(".empty-card .subtitle")).toHaveCount(0);
  await expect(page.getByLabel("输入对话问题")).toHaveAttribute(
    "placeholder",
    "输入问题，或拖入文件…",
  );
  await expect(page.getByText(/销售|订单|经营数据/)).toHaveCount(0);
  expect(analyticsCapabilityRequests).toBe(0);
});

async function mockGovernedAnswerModelBinding(
  page: Page,
  models: AnswerModelOptionV1[],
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

for (const width of [1440, 1920]) {
  test(`simplified welcome keeps recipients and history accessible at ${width}px`, async ({ page }, testInfo) => {
    await mockAuthenticatedUser(page);
    await page.addInitScript(() => localStorage.setItem('dhe.color-theme', 'butter'));
    await mockGovernedAnswerModelBinding(page, [{ model_entry_id: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek Flash', provider_key: 'deepseek', is_default: true, reasoning_levels: ['none', 'low', 'high', 'max'] }]);
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/dialogue');
    await expect(page.getByRole('heading', { name: '今天有什么需要一起完成？' })).toBeVisible();
    await expect(page.getByRole('group', { name: '提问起点' })).toHaveCount(0);
    await expect(page.locator('.attachment-policy-notice')).toHaveCount(0);
    await expect(page.getByRole('region', { name: '会话列表', exact: true })).toBeVisible();
    await expect(page.getByLabel('回答方式', { exact: true })).toContainText('云端 · 1 个服务');
    await page.screenshot({ path: testInfo.outputPath('welcome.png') });
    await page.getByLabel('回答方式', { exact: true }).click();
    await expect(page.getByText('智谱 GLM · open.bigmodel.cn', { exact: true })).toBeHidden();
    await page.locator('.method-recipients > summary').click();
    await expect(page.getByText('智谱 GLM · open.bigmodel.cn', { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('recipients.png') });
    await page.getByLabel('回答方式', { exact: true }).press('Escape');
    const history = page.getByRole('button', { name: '历史记录', exact: true });
    await openHistory(page);
    await expect(page.getByRole('region', { name: '会话列表', exact: true })).toBeVisible();
    await expect.poll(async () => (await page.locator('#dialogue-history').boundingBox())?.width ?? 0).toBeGreaterThanOrEqual(244);
    await page.screenshot({ path: testInfo.outputPath('history.png') });
    await page.getByRole('searchbox', { name: '搜索已加载的对话' }).press('Escape');
    await expect(history).toBeFocused();
    await expect(history).toHaveAttribute('aria-expanded', 'false');
    await page.getByLabel('输入对话问题', { exact: true }).fill('保留的草稿');
    await history.click();
    await history.click();
    await expect(page.getByLabel('输入对话问题', { exact: true })).toHaveValue('保留的草稿');
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("reasoning selection is sent with the next chat request", async ({ page }, testInfo) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "DeepSeek", model_id: "deepseek-flash", is_default: true,
      reasoning_levels: ["none", "low", "high", "max"], reasoning_effort: "low" },
  ]);
  let submitted: Record<string, unknown> | undefined;
  await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
    session_id: "session-e2e", enabled: true, mode: "primary", session_revision: 0, turn_state: "ready",
    client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true,
  } }));
  await page.route("**/api/chat", async route => {
    submitted = route.request().postDataJSON();
    await route.fulfill({ status: 503, json: { detail: "Synthetic transport capture" } });
  });
  await page.goto("/dialogue");
  await expect.poll(() => writes.length).toBe(1);
  await page.getByRole("button", { name: "回答模型", exact: true }).click();
  const selector = page.getByRole("menuitem", { name: /推理等级/ });
  await expect(selector).toContainText("轻量 Low");
  await selector.click();
  await page.getByRole("menuitemradio", { name: "深度 Max", exact: true }).click();
  await expect(selector).toContainText("深度 Max");
  await page.screenshot({ path: testInfo.outputPath("reasoning-picker.png") });
  await page.keyboard.press("Escape");
  await page.getByLabel("输入对话问题", { exact: true }).fill("Synthetic reasoning selection");
  await page.getByRole("button", { name: "发送消息", exact: true }).click();
  await expect.poll(() => submitted?.reasoning_effort).toBe("max");
});

for (const width of [1440, 390]) {
  test(`compact model and reasoning menu stays within the viewport at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await mockAuthenticatedUser(page);
    const writes = await mockGovernedAnswerModelBinding(page, [
      { model_entry_id: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek V4.1 Flash · 1017', provider_key: 'deepseek', provider_display_name: 'DeepSeek', is_default: true, reasoning_levels: ['none', 'low', 'high', 'max'], reasoning_effort: 'high' },
      ...['5.1', '5.3', '5.2', '5'].map(version => ({ model_entry_id: `glm-${version}`, model_id: `glm-${version}`, display_name: `GLM-${version}`, provider_key: 'glm', provider_display_name: '智谱 AI', is_default: false, reasoning_levels: [] })),
    ]);
    await page.goto('/dialogue');
    await expect.poll(() => writes.length).toBe(1);
    const picker = page.getByRole('button', { name: '回答模型', exact: true });
    await picker.click();
    const menu = page.locator('.answer-model-menu');
    await expect(page.getByRole('menuitem')).toHaveCount(2);
    await expect(page.getByRole('menuitemradio')).toHaveCount(0);
    const bounds = await menu.boundingBox();
    expect(bounds!.height).toBeLessThan(160);
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
    expect(bounds!.y).toBeGreaterThanOrEqual(0);
    await page.screenshot({ path: testInfo.outputPath('compact-summary.png') });
    await page.getByRole('menuitem', { name: /推理等级/ }).click();
    await expect(page.getByRole('menuitemradio', { name: /默认/ })).toHaveAttribute('aria-checked', 'true');
    await page.screenshot({ path: testInfo.outputPath('compact-reasoning.png') });
    await page.getByRole('menuitemradio', { name: '深度 Max', exact: true }).click();
    await expect(picker).toContainText('Max');
    await expect(page.getByRole('menuitem', { name: /推理等级/ })).toBeFocused();
    await page.getByRole('menuitem', { name: /推理等级/ }).click();
    await page.getByRole('menuitemradio', { name: /默认/ }).click();
    await expect(picker).toContainText('High');
    await page.getByRole('menuitem', { name: /模型 DeepSeek/ }).click();
    await expect(page.getByRole('textbox', { name: '搜索模型' })).toBeFocused();
    await page.screenshot({ path: testInfo.outputPath('compact-models.png') });
    await page.keyboard.press('Escape');
    await expect(page.getByRole('menuitem', { name: /模型 DeepSeek/ })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(picker).toBeFocused();
    await expect(menu).toHaveCount(0);
    await picker.click();
    await page.locator('.app-topbar').click({ position: { x: 5, y: 5 } });
    await expect(menu).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("shared dropdown renders governed answer models and supports keyboard selection", async ({ page }) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
    { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
  ]);
  await page.goto("/dialogue");
  await expect.poll(() => writes.length).toBe(1);
  const modelPicker = page.getByRole("button", { name: "回答模型", exact: true });
  await expect(modelPicker).toHaveText(/Model A/);
  await modelPicker.click();
  await expect(page.getByRole('menuitem', { name: /推理等级/ })).toHaveCount(0);
  await page.getByRole('menuitem', { name: /模型 Model A/ }).click();
  const selectedOption = page.getByRole("menuitemradio", { name: /Model A/ });
  await expect(selectedOption).toHaveAttribute("aria-checked", "true");
  await expect(selectedOption.locator("svg").first()).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect.poll(() => writes.length).toBe(2);
  expect(writes[1].network_preference.answer_model_entry_id).toBe("model-b");
  await expect(modelPicker).toHaveText(/Model B/);
  await expect(page.getByRole("menu", { name: "选择回答模型" })).toHaveCount(0);
});

test("answer method stays independent and a single published model remains visible", async ({ page }, testInfo) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, [
    { model_entry_id: "model-a", display_name: "glm-5.1", model_id: "glm-5.1", is_default: true },
  ]);
  await page.goto("/dialogue");
  await expect.poll(() => writes.length).toBe(1);
  await expect(page.getByRole('button', { name: '新建对话', exact: true })).toBeEnabled();
  const composer = page.locator(".dialogue-composer");
  const methodPicker = composer.locator(".answer-method-picker > summary");
  await expect(composer.getByRole("button", { name: "截图", exact: true })).toHaveCount(0);
  await expect(composer.locator(".attachment-actions")).toHaveCount(0);
  await expect(composer.getByRole("button", { name: "回答模型", exact: true })).toHaveText(/glm-5.1/);
  const uploadButton = composer.getByRole("button", { name: "上传图片或文件" });
  await expect(composer.getByLabel("输入对话问题", { exact: true })).toBeEnabled();
  await expect(uploadButton).toBeVisible();
  await expect(uploadButton).toBeEnabled();
  await expect(methodPicker).toContainText("云端 · 1 个服务");
  await expect(composer.getByRole("button", { name: "发送消息" })).toBeVisible();
  await methodPicker.click();
  await expect(composer.getByText("智谱 GLM · open.bigmodel.cn", { exact: true })).toBeHidden();
  await expect(composer.getByText("查看接收方", { exact: true })).toBeVisible();
  const menu = composer.getByLabel("选择回答方式");
  await expect(menu.getByRole("button")).toHaveCount(3);
  await expect(menu.getByText("内网问答", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /内网问答/ })).toBeDisabled();
  await expect(menu.getByText("云端问答", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /云端问答/ })).toBeEnabled();
  await expect(menu.getByText("联网搜索", { exact: true })).toBeVisible();
  await expect(menu.getByRole("button", { name: /联网搜索/ })).toBeDisabled();
  await expect(menu.getByText("模型由管理员配置，按任务自动选择。", { exact: true })).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath('answer-method.png'),
    animations: "disabled",
  });
});

test("model menu searches and returns focus without exposing administration", async ({ page }, testInfo) => {
  await mockAuthenticatedUser(page);
  const writes = await mockGovernedAnswerModelBinding(page, Array.from({ length: 6 }, (_, index) => ({
    model_entry_id: `model-${index}`, model_id: `test-${index}`, display_name: `测试模型 ${index}`,
    is_default: index === 0, provider_key: 'glm', provider_display_name: '测试模型服务',
    logo_asset_id: index === 0 ? 'a'.repeat(32) : null,
  })));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.route('**/api/sessions/session-e2e/messages', route => route.fulfill({ json: [
    { message_id: 'question-preview', session_id: 'session-e2e', role: 'user', content: '请说明模型服务接入后的使用方式。', citations: [], request_id: null, ordinal: 1, session_revision: 1, idempotent_replay: false, delivery_status: 'complete', error_code: null, created_at: '2026-10-16T00:00:00Z' },
    { message_id: 'answer-preview', session_id: 'session-e2e', role: 'assistant', content: '选择回答方式后，可以在输入框右下角查看当前模型。切换模型会从下一次发送开始生效。\n\n模型连接、测试和发布由管理员管理，当前对话仍遵守既有的资料授权范围。', citations: [], request_id: null, ordinal: 2, session_revision: 2, idempotent_replay: false, delivery_status: 'complete', error_code: null, created_at: '2026-10-16T00:00:01Z' },
  ] }));
  await page.goto('/dialogue');
  await expect.poll(() => writes.length).toBe(1);
  const picker = page.getByRole('button', { name: '回答模型', exact: true });
  await expect(picker.locator('img')).toHaveCount(0); // Missing uploaded image uses the neutral fallback.
  await picker.click();
  await page.getByRole('menuitem', { name: /模型 测试模型 0/ }).click();
  await expect(page.getByRole('textbox', { name: '搜索模型' })).toBeFocused();
  await page.getByRole('textbox', { name: '搜索模型' }).fill('不存在的型号');
  await expect(page.getByText('没有匹配的模型', { exact: true })).toBeVisible();
  await page.getByRole('textbox', { name: '搜索模型' }).fill('测试模型 4');
  await expect(page.getByRole('menuitemradio')).toHaveCount(1);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => writes.length).toBe(2);
  expect(writes[1].network_preference.answer_model_entry_id).toBe('model-4');
  await expect(picker).toBeFocused();
  await picker.click();
  await expect(page.getByRole('link', { name: '管理模型' })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('dialogue-model-menu.png') });
  await page.keyboard.press('Escape');
  await expect(picker).toBeFocused();
});

test("model menu Tab navigation reaches the authorized settings link", async ({ page }) => {
  await mockAuthenticatedUser(page);
  await page.route('**/api/auth/me/access-context', route => route.fulfill({ json: {
    user_id: 'user-e2e', status: 'ACTIVE', roles: ['super_admin'],
    capabilities: ['knowledge.query.execute', 'knowledge.kb.read', 'model_access.read'], authorization_revision: 1,
  } }));
  await mockGovernedAnswerModelBinding(page, [{ model_entry_id: 'only', model_id: 'only', display_name: '唯一模型', is_default: true }]);
  await page.goto('/dialogue');
  const picker = page.getByRole('button', { name: '回答模型', exact: true });
  await expect(picker).toBeEnabled();
  await picker.click();
  await expect(page.getByRole('menuitem', { name: /模型 唯一模型/ })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: '管理模型' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(picker).toBeFocused();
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
  await page.route(`**/api/observability/spans/${longRequestId}`, route => route.fulfill({ json: [
    { span_id: "routing-step", name: "chat.query_routing", status: "ok", duration_ms: 20, attributes: {} },
    { span_id: "answer-step", name: "model.provider_call", status: "ok", duration_ms: 420, attributes: {} },
  ] }));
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
  await page.locator(".request-detail").getByText("技术详情", { exact: true }).click();
  await page.locator(".record-check > summary").click();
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
  await page.getByText("中间步骤记录", { exact: true }).click();
  const records = page.getByLabel("中间步骤记录列表");
  await expect(records).toContainText("chat.query_routing");
  await expect(records).toContainText("model.provider_call");
  expect(pageErrors).toEqual([]);
});
