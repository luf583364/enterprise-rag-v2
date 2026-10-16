import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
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

for (const [width, grade] of [[1440, 'T03'], [390, 'PV20']] as const) {
  test(`clarification keeps the current task and focuses the draft at ${width}px`, async ({ page }, testInfo) => {
    await mockClarificationTurns(page);
    await page.setViewportSize({ width, height: 1000 });
    await page.goto('/dialogue');
    const textarea = page.getByLabel('输入对话问题', { exact: true });
    const query = `查询牌号 ${grade} 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。`;
    await textarea.fill(query); await textarea.press('Enter');
    const card = page.getByRole('region', { name: '补充查询条件' });
    await expect(card).toContainText('等待你补充');
    await card.getByText('查看当前问题', { exact: true }).click();
    await expect(card).toContainText(query);
    await textarea.fill('保留的草稿');
    await card.getByRole('button', { name: '补充条件', exact: true }).click();
    await expect(textarea).toBeFocused(); await expect(textarea).toHaveValue('保留的草稿');
    expect(await page.evaluate(() => (window as unknown as { usabilityRequests: unknown[] }).usabilityRequests.length)).toBe(1);
    await textarea.fill('7月份'); await textarea.press('Enter');
    await expect(card).toContainText('等待你补充');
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
  ['UNKNOWN_TEST_FAILURE', '本次处理未完成'],
]) {
  test(`a ${code} failure explains the next step without automatic retry`, async ({ page }, testInfo) => {
    await mockClarificationTurns(page, code);
    await page.goto('/dialogue');
    const textarea = page.getByLabel('输入对话问题', { exact: true });
    await textarea.fill('查询2026年7月牌号T03的订单记录'); await textarea.press('Enter');
    const guidance = page.locator('.message__failure-help');
    await expect(guidance).toContainText(expected);
    await textarea.fill('尚未发送的新草稿');
    await guidance.getByRole('button', { name: '返回输入框', exact: true }).click();
    await expect(textarea).toBeFocused(); await expect(textarea).toHaveValue('尚未发送的新草稿');
    expect(await page.evaluate(() => (window as unknown as { usabilityRequests: unknown[] }).usabilityRequests.length)).toBe(1);
    await page.screenshot({ path: testInfo.outputPath('recovery.png') });
  });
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

test("conversation directory keeps fixed dimensions and scrolls its questions internally", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockAuthenticatedUser(page);
  let questionCount = 1;
  await page.route("**/api/sessions/session-e2e/messages", route => route.fulfill({ json:
    Array.from({ length: questionCount }, (_, index) => ({
      message_id: `question-${index}`, session_id: "session-e2e", role: "user",
      content: `问题 ${index + 1}：请介绍样本资料，并完整保留查询主体、时间范围、数量及来源信息。`,
      citations: [], request_id: null, ordinal: index + 1, session_revision: index + 1,
      idempotent_replay: false, delivery_status: "complete", error_code: null,
      created_at: "2026-10-16T00:00:00Z",
    })),
  }));
  const directory = page.getByRole("complementary", { name: "对话目录", exact: true });
  for (const count of [1, 4, 32]) {
    questionCount = count;
    await page.goto("/dialogue");
    await page.getByText("测试会话", { exact: true }).first().click();
    await expect(page.locator(".directory-toggle")).toHaveAttribute("aria-expanded", "false");
    await expect(directory).toHaveCount(0);
    await page.locator(".directory-toggle").click();
    await expect(directory.locator(".conversation-navigator__entry")).toHaveCount(count);
    const bounds = await directory.boundingBox();
    expect(bounds!.width).toBe(304);
    expect(bounds!.height).toBe(392);
  }
  const list = directory.locator(".conversation-navigator__list");
  expect(await list.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
  const middle = directory.locator(".conversation-navigator__entry").nth(16);
  await expect(middle).toHaveAttribute("title", "问题 17：请介绍样本资料，并完整保留查询主体、时间范围、数量及来源信息。");
  await middle.click();
  await expect(middle).toHaveAttribute("aria-current", "location");
  await expect(directory.locator(".conversation-navigator__footer")).toContainText("当前阅读 17 / 32");
  await page.keyboard.press("Escape");
  await expect(directory).toHaveCount(0);
  await expect(page.locator(".directory-toggle")).toBeFocused();
  await page.locator(".directory-toggle").click();
  await expect(directory).toBeVisible();
  await page.setViewportSize({ width: 390, height: 900 });
  const mobile = await directory.boundingBox();
  expect(mobile!.x).toBeGreaterThanOrEqual(0);
  expect(mobile!.x + mobile!.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const close = directory.getByRole("button", { name: "收起对话目录" });
  const closeBounds = await close.boundingBox();
  expect(closeBounds!.width).toBeGreaterThanOrEqual(44);
  expect(closeBounds!.height).toBeGreaterThanOrEqual(44);
  await close.click();
  await expect(page.locator(".directory-toggle")).toBeFocused();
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
      return { contentEdges, narrativeEdges, messages, listWidth: list.width,
        composerEdges: [Math.abs(list.left - composer.left), Math.abs(list.right - composer.right)],
        overflow: document.documentElement.scrollWidth - innerWidth };
    });
    expect(geometry.contentEdges).toHaveLength(5);
    expect(geometry.narrativeEdges).toHaveLength(2);
    for (const delta of [...geometry.contentEdges, ...geometry.narrativeEdges, ...geometry.composerEdges]) expect(delta, JSON.stringify({ width, ...geometry })).toBeLessThan(1);
    expect(Math.abs(geometry.messages[0] - geometry.messages[1])).toBeLessThan(1);
    expect(geometry.listWidth).toBeLessThanOrEqual(1080);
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
  await page.route("**/api/chat/attachments**", async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/capability")) return route.fulfill({ json: { mode: "sync_v1" } });
    if (url.pathname.endsWith("/content")) return denyContent
      ? route.fulfill({ status: 403, json: { detail: "Attachment unavailable" } })
      : route.fulfill({ contentType: "image/png", body: images.get(url.pathname.split("/").at(-2)!)! });
    if (route.request().method() === "POST") {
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
  await page.addInitScript(() => {
    const state = { stopped: 0, mode: "success", resolve: null as null | ((stream: MediaStream) => void), stream: null as MediaStream | null };
    Object.assign(window, { screenshotTest: state });
    navigator.mediaDevices.getDisplayMedia = async () => {
      if (state.mode === "cancel") throw new DOMException("Cancelled", "NotAllowedError");
      const canvas = document.createElement("canvas"); canvas.width = 640; canvas.height = 360;
      const context = canvas.getContext("2d")!; context.fillStyle = "#e7f2ed"; context.fillRect(0, 0, 640, 360);
      context.fillStyle = "#285b49"; context.font = "28px sans-serif"; context.fillText("Screenshot UI test", 48, 80);
      const stream = canvas.captureStream(1); state.stream = stream;
      for (const track of stream.getTracks()) { const stop = track.stop.bind(track); track.stop = () => { state.stopped++; stop(); }; }
      return state.mode === "pending" ? new Promise<MediaStream>(resolve => { state.resolve = resolve; }) : stream;
    };
  });
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/dialogue");
  await page.getByText("会话 A", { exact: true }).first().click();
  const input = page.getByLabel("输入对话问题", { exact: true });
  await page.getByRole("button", { name: "截图", exact: true }).click();
  await expect(page.locator(".attachment-thumbnail")).toHaveCount(1);
  expect(await page.evaluate(() => (window as unknown as { screenshotTest: { stopped: number } }).screenshotTest.stopped)).toBe(1);
  const pasteImage = () => input.evaluate(async element => {
    const canvas = document.createElement("canvas"); canvas.width = 160; canvas.height = 100;
    const context = canvas.getContext("2d")!; context.fillStyle = "#e5eaf3"; context.fillRect(0, 0, 160, 100);
    context.fillStyle = "#46566e"; context.font = "14px sans-serif"; context.fillText("Pasted screenshot", 12, 52);
    const blob = await new Promise<Blob>(resolve => canvas.toBlob(blob => resolve(blob!), "image/png"));
    const clipboard = new DataTransfer(); clipboard.items.add(new File([blob], "系统截图.png", { type: "image/png" }));
    element.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: clipboard }));
  });
  await pasteImage();
  await expect(page.locator(".attachment-thumbnail")).toHaveCount(2);
  await pasteImage();
  await expect(page.locator(".attachment-thumbnail")).toHaveCount(3);
  await page.getByRole("button", { name: "移除附件 截图-3.png", exact: true }).click();
  await expect(page.locator(".attachment-thumbnail")).toHaveCount(2);
  await expect(page.locator(".attachment-card.is-ready")).toHaveCount(2);
  await input.fill("请查看这两张截图");
  await page.locator(".send-btn").click();
  const thumbnails = page.locator(".message--user .message-image img");
  await expect(thumbnails).toHaveCount(2);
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
  await expect(page.getByText("图片不可用", { exact: true })).toHaveCount(2);
  await expect(thumbnails).toHaveCount(0);
  await page.evaluate(() => { (window as unknown as { screenshotTest: { mode: string } }).screenshotTest.mode = "cancel"; });
  await page.getByRole("button", { name: "截图", exact: true }).click();
  expect(items).toHaveLength(3);
  await expect(page.locator(".attachment-thumbnail")).toHaveCount(0);
  await page.evaluate(() => { (window as unknown as { screenshotTest: { mode: string } }).screenshotTest.mode = "pending"; });
  await page.getByRole("button", { name: "截图", exact: true }).click();
  await page.getByText("会话 B", { exact: true }).first().click();
  await page.evaluate(() => {
    const state = (window as unknown as { screenshotTest: { resolve(stream: MediaStream): void; stream: MediaStream } }).screenshotTest;
    state.resolve(state.stream);
  });
  await expect(page.locator(".attachment-thumbnail,.message-image")).toHaveCount(0);
  expect(items).toHaveLength(3);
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
    const queuedBounds = await queued.boundingBox();
    const cardBounds = await card.boundingBox();
    expect(queuedBounds!.y + queuedBounds!.height).toBeLessThan(cardBounds!.y);
    await expect.poll(async () => {
      const [queuedRect, cardRect] = await Promise.all([queued.boundingBox(), card.boundingBox()]);
      return Math.abs(queuedRect!.x - cardRect!.x);
    }, { message: `queued composer alignment at ${width}px after resizing` }).toBeLessThan(1);
    expect(queuedBounds!.height).toBeLessThan(60);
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
  await expect(page.getByText("A 修改后的提问", { exact: true })).toHaveCount(0);
  await select("A");
  await expect(page.getByText("A 修改后的提问", { exact: true })).toBeVisible();
  await expect(queued).toHaveCount(0);
  await finish("A");
  await finish("B");
  await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(0);
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("knowledge-only HR users see personalized guidance without sales claims", async ({ page }) => {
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

  await expect(page.getByRole("heading", { name: "从人事部已授权知识开始" })).toBeVisible();
  await expect(page.getByText("人事部 · 已授权知识查询", { exact: true })).toBeVisible();
  await expect(page.getByLabel("输入对话问题")).toHaveAttribute(
    "placeholder",
    "输入想了解的知识问题，或上传资料开始...",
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
  await expect(page.getByTitle("新建业务对话")).toBeEnabled();
  const composer = page.locator(".dialogue-composer");
  const methodPicker = composer.locator(".answer-method-picker > summary");
  await expect(composer.locator(".paperclip-btn, .answer-method-picker, .send-btn")).toHaveCount(3);
  await expect(composer.locator(".attachment-actions")).toHaveCount(0);
  await expect(composer.getByRole("button", { name: "回答模型", exact: true })).toHaveText(/glm-5.1/);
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
    path: testInfo.outputPath('answer-method.png'),
    animations: "disabled",
  });
});

test("model menu searches, returns focus, and fits mobile without exposing administration", async ({ page }, testInfo) => {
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
  await page.setViewportSize({ width: 390, height: 844 });
  await picker.click();
  const menu = page.locator('.answer-model-menu');
  const bounds = await menu.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  await page.screenshot({ path: testInfo.outputPath('mobile-model-menu.png') });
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
  await expect(page.getByRole('menuitemradio')).toBeFocused();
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
