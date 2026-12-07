# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: chat.spec.ts >> dialogue entry restores history and creates a session only on explicit new
- Location: e2e\chat.spec.ts:456:1

# Error details

```
Error: expect(locator).toHaveValue(expected) failed

Locator: getByLabel('输入对话问题', { exact: true })
Expected: "返回后保留的草稿"
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toHaveValue" with timeout 5000ms
  - waiting for getByLabel('输入对话问题', { exact: true })

```

```yaml
- complementary:
  - button "DHE 品牌标识":
    - img "DHE 品牌标识"
  - strong: DHE 企业智能助手
  - text: 企业工作台
  - button "折叠侧边栏" [expanded]:
    - img
  - navigation "一级导航":
    - region "工作区":
      - heading "工作区" [level=2]
      - link "工作台":
        - /url: /
      - link "智能对话":
        - /url: /dialogue
    - region "知识与数据":
      - heading "知识与数据" [level=2]
      - link "企业知识库":
        - /url: /knowledge
      - link "销售数据库":
        - /url: /sales-bi
      - link "物流数据库":
        - /url: /logistics-bi
    - region "报告中心":
      - heading "报告中心" [level=2]
      - link "报告导出":
        - /url: /admin/exports
      - link "报告通知":
        - /url: /admin/report-notifications
    - region "管理控制台":
      - heading "管理控制台" [level=2]
      - button "运行与质量"
      - button "平台配置"
  - link "测试用户 IT":
    - /url: /admin/profile
    - strong: 测试用户
    - text: IT
  - button "退出登录":
    - img
- separator "调整一级侧边栏宽度"
- main:
  - button "选择配色，当前：原始配色": 配色
  - button "报告通知":
    - img
```

# Test source

```ts
  385 |     const blob = await new Promise<Blob>(resolve => canvas.toBlob(blob => resolve(blob!), "image/png"));
  386 |     const clipboard = new DataTransfer(); clipboard.items.add(new File([blob], "系统截图.png", { type: "image/png" }));
  387 |     element.dispatchEvent(new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: clipboard }));
  388 |   });
  389 |   await pasteImage();
  390 |   await expect(page.locator(".attachment-thumbnail")).toHaveCount(2);
  391 |   await pasteImage();
  392 |   await expect(page.locator(".attachment-thumbnail")).toHaveCount(3);
  393 |   await page.getByRole("button", { name: "移除附件 截图-3.png", exact: true }).click();
  394 |   await expect(page.locator(".attachment-thumbnail")).toHaveCount(2);
  395 |   await expect(page.locator(".attachment-card.is-ready")).toHaveCount(2);
  396 |   await input.fill("请查看这两张截图");
  397 |   for (const width of [1440]) {
  398 |     await page.setViewportSize({ width, height: 1000 });
  399 |     await expect.poll(async () => (await page.locator(".composer-card").boundingBox())!.width).toBeGreaterThan(220);
  400 |     const shelf = page.getByRole("group", { name: "已选择的附件", exact: true });
  401 |     const shelfBounds = await shelf.boundingBox(), editorBounds = await input.boundingBox();
  402 |     expect(shelfBounds!.y + shelfBounds!.height).toBeLessThanOrEqual(editorBounds!.y);
  403 |     const composerBounds = await page.locator(".composer-card").boundingBox();
  404 |     const sendBounds = await page.locator(".send-btn").boundingBox();
  405 |     expect(sendBounds!.x + sendBounds!.width).toBeLessThanOrEqual(composerBounds!.x + composerBounds!.width);
  406 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  407 |     await expect(input).toHaveValue("请查看这两张截图");
  408 |     await page.screenshot({ path: testInfo.outputPath(`attachments-above-editor-${width}.png`), animations: "disabled" });
  409 |   }
  410 |   await page.setViewportSize({ width: 1920, height: 1080 });
  411 |   await page.locator(".send-btn").click();
  412 |   const thumbnails = page.locator(".message--user .message-image img");
  413 |   await expect(thumbnails).toHaveCount(2);
  414 |   const imageBounds = await page.locator(".message--user .message-attachments").boundingBox();
  415 |   const bubbleBounds = await page.locator(".message--user .safe-markdown").boundingBox();
  416 |   expect(imageBounds!.y + imageBounds!.height).toBeLessThanOrEqual(bubbleBounds!.y);
  417 |   await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  418 |   await expect(page.locator(".message--assistant").last()).toContainText("A 完成");
  419 |   const refs = await page.evaluate(() => (window as unknown as { dialogueTestRequests: { attachment_refs: string[] }[] }).dialogueTestRequests[0].attachment_refs);
  420 |   expect(refs).toEqual(["att-image-1", "att-image-2"]);
  421 |   history = [{ message_id: "image-question", session_id: "A", role: "user", content: "请查看这两张截图", citations: [],
  422 |     structured_result: { version: "message-structured-result.v1", blocks: [{ kind: "attachments", payload: { attachment_refs: refs } }] },
  423 |     request_id: "request-A", delivery_status: "complete", created_at: "2026-10-16T00:00:00Z" }];
  424 |   await page.reload();
  425 |   await page.getByText("会话 A", { exact: true }).first().click();
  426 |   await expect(thumbnails).toHaveCount(2);
  427 |   await page.getByRole("button", { name: "预览图片 截图-1.png", exact: true }).click();
  428 |   await expect(page.getByRole("dialog", { name: "图片预览" })).toBeVisible();
  429 |   await page.keyboard.press("Escape");
  430 |   await expect(page.getByRole("dialog", { name: "图片预览" })).not.toBeVisible();
  431 |   await expect(page.getByRole("button", { name: "预览图片 截图-1.png", exact: true })).toBeFocused();
  432 |   await page.screenshot({ path: testInfo.outputPath("screenshots-restored.png") });
  433 |   denyContent = true;
  434 |   await page.reload();
  435 |   await page.getByText("会话 A", { exact: true }).first().click();
  436 |   await expect(page.getByText("图片不可用", { exact: true })).toHaveCount(2);
  437 |   await expect(thumbnails).toHaveCount(0);
  438 |   await page.getByText("会话 B", { exact: true }).first().click();
  439 |   await expect(page.locator(".attachment-thumbnail,.message-image")).toHaveCount(0);
  440 |   expect(items).toHaveLength(3);
  441 | });
  442 | 
  443 | test("unauthenticated users land on the secure workspace sign-in", async ({ page }) => {
  444 |   await page.goto("/");
  445 | 
  446 |   await expect(page).toHaveURL(/\/login\?redirect=(%2F|\/)$/);
  447 |   await expect(page.getByRole("heading", { name: "登录工作台" })).toBeVisible();
  448 |   await expect(page.getByLabel("账号", { exact: true })).toBeVisible();
  449 |   await expect(page.getByLabel("密码", { exact: true })).toBeVisible();
  450 |   await expect(page.getByRole("button", { name: "进入工作台" })).toBeDisabled();
  451 |   await expect(page.getByText("经营分析", { exact: true })).toBeVisible();
  452 |   await expect(page.getByText("知识检索", { exact: true })).toBeVisible();
  453 |   await expect(page.getByText("受控访问", { exact: true })).toBeVisible();
  454 | });
  455 | 
  456 | test("dialogue entry restores history and creates a session only on explicit new", async ({ page }) => {
  457 |   const errors: string[] = [];
  458 |   page.on("pageerror", error => errors.push(error.message));
  459 |   await mockConcurrentDialogue(page);
  460 |   await page.setViewportSize({ width: 1440, height: 1000 });
  461 |   let creates = 0;
  462 |   await page.route("**/api/sessions", async route => {
  463 |     if (route.request().method() === "POST") creates += 1;
  464 |     await route.fallback();
  465 |   });
  466 |   await page.route("**/api/sessions/A/messages", route => route.fulfill({ json: [{
  467 |     message_id: "entry-history", session_id: "A", role: "user", content: "已有会话应恢复",
  468 |     citations: [], request_id: null, ordinal: 1, session_revision: 1,
  469 |     idempotent_replay: false, delivery_status: "complete", error_code: null,
  470 |     created_at: "2026-11-05T00:00:00Z",
  471 |   }] }));
  472 |   // The signed-in login entry uses the same default redirect as a successful sign-in.
  473 |   await page.goto("/login");
  474 |   await expect(page).toHaveURL(/\/dialogue$/);
  475 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  476 |   expect(creates).toBe(0);
  477 |   const input = page.getByLabel("输入对话问题", { exact: true });
  478 |   await input.fill("返回后保留的草稿");
  479 |   const navigation = page.getByRole("navigation", { name: "一级导航" });
  480 |   await navigation.getByRole("link", { name: "企业知识库", exact: true }).click();
  481 |   await expect(page).toHaveURL(/\/knowledge$/);
  482 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  483 |   await expect(page).toHaveURL(/\/dialogue$/);
  484 |   expect(errors).toEqual([]);
> 485 |   await expect(input).toHaveValue("返回后保留的草稿");
      |                       ^ Error: expect(locator).toHaveValue(expected) failed
  486 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  487 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  488 |   expect(creates).toBe(0);
  489 |   await page.reload();
  490 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  491 |   expect(creates).toBe(0);
  492 |   await page.getByRole("button", { name: "新建对话", exact: true }).click();
  493 |   await expect.poll(() => creates).toBe(1);
  494 |   await expect(page.getByRole("heading", { name: "今天有什么需要一起完成？" })).toBeVisible();
  495 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  496 |   await expect(input).toHaveValue("");
  497 |   expect(creates).toBe(1);
  498 |   expect(errors).toEqual([]);
  499 | });
  500 | 
  501 | async function mockConcurrentDialogue(page: Page): Promise<void> {
  502 |   await mockAuthenticatedUser(page);
  503 |   await mockGovernedAnswerModelBinding(page, [
  504 |     { model_entry_id: "model-a", display_name: "测试模型", model_id: "test", is_default: true },
  505 |   ]);
  506 |   const session = (id: string) => ({ session_id: id, session_type: "dialogue", title: `会话 ${id}`,
  507 |     message_revision: 0, created_at: "2026-10-13T08:00:00Z", updated_at: "2026-10-13T08:00:00Z",
  508 |     network_binding: { session_id: id, actor_id: "user-e2e", workspace_id: "workspace-default",
  509 |       data_profile_version: "profile-e2e", answer_method: "cloud", revision: 1,
  510 |       answer_model_entry_id: "model-a", recipient_set_hash: "a".repeat(64), created_at: "2026-10-13T08:00:00Z" },
  511 |   });
  512 |   await page.route("**/api/sessions", route => route.fulfill({ json:
  513 |     route.request().method() === "GET" ? [session("A"), session("B")] : session("C"),
  514 |   }));
  515 |   await page.route("**/api/sessions/*/messages", route => route.fulfill({ json: [] }));
  516 |   await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
  517 |     session_id: new URL(route.request().url()).pathname.split("/")[3], enabled: true, mode: "primary",
  518 |     session_revision: 0, turn_state: "ready", client_history_required: false,
  519 |     client_message_writes_allowed: false, expected_revision_required: true,
  520 |   } }));
  521 |   // Real page/store/SSE parser; only the API boundary is simulated, with
  522 |   // independently controlled streams. This does not validate server/model concurrency.
  523 |   await page.addInitScript(() => {
  524 |     const originalFetch = window.fetch.bind(window);
  525 |     const streams = new Map<string, ReadableStreamDefaultController<Uint8Array>>();
  526 |     const requests: { session_id: string; message: string; expected_network_binding_revision: number }[] = [];
  527 |     const encoder = new TextEncoder();
  528 |     const emit = (id: string, event: { type: string; [key: string]: unknown }) =>
  529 |       streams.get(id)!.enqueue(encoder.encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
  530 |     Object.assign(window, { dialogueTestRequests: requests, emitDialogueTestEvent: emit,
  531 |       progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed") {
  532 |         emit(id, { type: "task_progress", progress: {
  533 |           schema_version: "execution-task-progress.v2", request_id: `request-${id}`, agent_run_id: `run-${id}`,
  534 |           sequence, plan_revision: 1, phase: "analysis", status,
  535 |           nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }],
  536 |         } });
  537 |       }, finishDialogueTestStream(id: string) {
  538 |       emit(id, { type: "answer_delta", content: `；${id} 完成` });
  539 |       emit(id, { type: "done", request_id: `request-${id}`, latency_ms: 100 });
  540 |       streams.get(id)!.close(); streams.delete(id);
  541 |     } });
  542 |     window.fetch = async (input, init) => {
  543 |       if (typeof input !== "string" || input !== "/api/chat") return originalFetch(input, init);
  544 |       const request = JSON.parse(String(init?.body));
  545 |       requests.push(request);
  546 |       const body = new ReadableStream<Uint8Array>({ start(controller) {
  547 |         streams.set(request.session_id, controller);
  548 |         emit(request.session_id, { type: "start", request_id: `request-${request.session_id}`,
  549 |           session_id: request.session_id, timestamp: new Date().toISOString() });
  550 |         emit(request.session_id, { type: "answer_delta", content: `${request.session_id} 正在回答` });
  551 |       } });
  552 |       return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
  553 |     };
  554 |   });
  555 | }
  556 | 
  557 | test("PC conversation controls stop the active response and preserve drafts and queued input", async ({ page }, testInfo) => {
  558 |   await mockConcurrentDialogue(page);
  559 |   const errors: string[] = [];
  560 |   page.on("pageerror", error => errors.push(error.message));
  561 |   await page.setViewportSize({ width: 1440, height: 1080 });
  562 |   await page.goto("/dialogue");
  563 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  564 |   await page.getByText("会话 A", { exact: true }).first().click();
  565 |   const editor = page.getByLabel("输入对话问题", { exact: true });
  566 |   await editor.fill("读取资料并归纳"); await editor.press("Enter");
  567 |   await expect(page.getByRole("button", { name: "停止回答", exact: true })).toBeVisible();
  568 |   await editor.fill("下一件事"); await page.getByRole("button", { name: "暂存提问", exact: true }).click();
  569 |   await editor.fill("保留这份草稿");
  570 |   await page.getByRole("button", { name: "停止回答", exact: true }).click();
  571 |   await expect(page.getByRole("button", { name: "停止回答", exact: true })).toHaveCount(0);
  572 |   await expect(editor).toHaveValue("保留这份草稿");
  573 |   await expect(page.locator(".queued-messages")).toContainText("下一件事");
  574 |   await expect(page.locator(".message__stopped-label")).toContainText("已停止");
  575 |   await expect(page.locator(".message__failure-help")).toHaveCount(0);
  576 |   await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  577 |   await expect(page.locator(".message--assistant")).not.toContainText("A 完成");
  578 |   expect(await page.evaluate(() => (window as unknown as { dialogueTestRequests: unknown[] }).dialogueTestRequests.length)).toBe(1);
  579 |   for (const width of [1440, 1920, 3840]) {
  580 |     await page.setViewportSize({ width, height: 1080 });
  581 |     expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  582 |     expect(await page.locator(".dialogue-page").evaluate(el => getComputedStyle(el).backgroundImage)).toBe("none");
  583 |     await page.screenshot({ path: testInfo.outputPath(`conversation-stopped-${width}.png`) });
  584 |   }
  585 |   expect(errors).toEqual([]);
```