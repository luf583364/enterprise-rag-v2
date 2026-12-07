# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: chat.spec.ts >> dialogue entry restores history and creates a session only on explicit new
- Location: e2e\chat.spec.ts:456:1

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByText('已有会话应恢复', { exact: true })
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" with timeout 5000ms
  - waiting for getByText('已有会话应恢复', { exact: true })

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
  - button "新建对话": 新对话
  - button "历史记录":
    - img
    - text: 历史记录
  - button "选择配色，当前：原始配色": 配色
  - button "报告通知":
    - img
  - main:
    - heading "今天有什么需要一起完成？" [level=1]
    - text: 按 Enter 发送，Shift + Enter 换行；输入 / 查看可用技能。
    - combobox "输入对话问题" [disabled]
    - button "Choose File" [disabled]
    - button "上传图片或文件" [disabled]:
      - img
      - text: 附件
    - group:
      - img
      - text: 选择回答方式
    - button "回答模型" [disabled]:
      - text: 暂无可用模型
      - img
    - button "发送消息" [disabled]
    - alert:
      - text: 回答方式未能更新，草稿已保留，请重试。
      - button "重试"
    - status
```

# Test source

```ts
  373 |   });
  374 |   await page.locator('input[type="file"]').setInputFiles({ name: "screenshot.png", mimeType: "image/png", buffer: Buffer.from(png, "base64") });
  375 |   await expect(page.locator(".attachment-thumbnail")).toHaveCount(1);
  376 |   await expect(page.locator(".attachment-card.is-uploading")).toHaveCount(1);
  377 |   await expect(page.getByRole("button", { name: "发送消息", exact: true })).toBeDisabled();
  378 |   await page.locator(".composer-card").screenshot({ path: testInfo.outputPath("attachment-uploading.png") });
  379 |   releaseUpload();
  380 |   await expect(page.locator(".attachment-card.is-ready")).toHaveCount(1);
  381 |   const pasteImage = () => input.evaluate(async element => {
  382 |     const canvas = document.createElement("canvas"); canvas.width = 160; canvas.height = 100;
  383 |     const context = canvas.getContext("2d")!; context.fillStyle = "#e5eaf3"; context.fillRect(0, 0, 160, 100);
  384 |     context.fillStyle = "#46566e"; context.font = "14px sans-serif"; context.fillText("Pasted screenshot", 12, 52);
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
  457 |   await mockConcurrentDialogue(page);
  458 |   await page.setViewportSize({ width: 1440, height: 1000 });
  459 |   let creates = 0;
  460 |   await page.route("**/api/sessions", async route => {
  461 |     if (route.request().method() === "POST") creates += 1;
  462 |     await route.fallback();
  463 |   });
  464 |   await page.route("**/api/sessions/A/messages", route => route.fulfill({ json: [{
  465 |     message_id: "entry-history", session_id: "A", role: "user", content: "已有会话应恢复",
  466 |     citations: [], request_id: null, ordinal: 1, session_revision: 1,
  467 |     idempotent_replay: false, delivery_status: "complete", error_code: null,
  468 |     created_at: "2026-11-05T00:00:00Z",
  469 |   }] }));
  470 |   // The signed-in login entry uses the same default redirect as a successful sign-in.
  471 |   await page.goto("/login");
  472 |   await expect(page).toHaveURL(/\/dialogue$/);
> 473 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
      |                                                            ^ Error: expect(locator).toBeVisible() failed
  474 |   expect(creates).toBe(0);
  475 |   const input = page.getByLabel("输入对话问题", { exact: true });
  476 |   await input.fill("返回后保留的草稿");
  477 |   const navigation = page.getByRole("navigation", { name: "一级导航" });
  478 |   await navigation.getByRole("link", { name: "企业知识库", exact: true }).click();
  479 |   await expect(page).toHaveURL(/\/knowledge$/);
  480 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  481 |   await expect(input).toHaveValue("返回后保留的草稿");
  482 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  483 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  484 |   expect(creates).toBe(0);
  485 |   await page.reload();
  486 |   await expect(page.getByText("已有会话应恢复", { exact: true })).toBeVisible();
  487 |   expect(creates).toBe(0);
  488 |   await page.getByRole("button", { name: "新建对话", exact: true }).click();
  489 |   await expect.poll(() => creates).toBe(1);
  490 |   await expect(page.getByRole("heading", { name: "今天有什么需要一起完成？" })).toBeVisible();
  491 |   await navigation.getByRole("link", { name: "智能对话", exact: true }).click();
  492 |   await expect(input).toHaveValue("");
  493 |   expect(creates).toBe(1);
  494 | });
  495 | 
  496 | async function mockConcurrentDialogue(page: Page): Promise<void> {
  497 |   await mockAuthenticatedUser(page);
  498 |   await mockGovernedAnswerModelBinding(page, [
  499 |     { model_entry_id: "model-a", display_name: "测试模型", model_id: "test", is_default: true },
  500 |   ]);
  501 |   const session = (id: string) => ({ session_id: id, session_type: "dialogue", title: `会话 ${id}`,
  502 |     message_revision: 0, created_at: "2026-10-13T08:00:00Z", updated_at: "2026-10-13T08:00:00Z",
  503 |     network_binding: { session_id: id, actor_id: "user-e2e", workspace_id: "workspace-default",
  504 |       data_profile_version: "profile-e2e", answer_method: "cloud", revision: 1,
  505 |       answer_model_entry_id: "model-a", recipient_set_hash: "a".repeat(64), created_at: "2026-10-13T08:00:00Z" },
  506 |   });
  507 |   await page.route("**/api/sessions", route => route.fulfill({ json:
  508 |     route.request().method() === "GET" ? [session("A"), session("B")] : session("C"),
  509 |   }));
  510 |   await page.route("**/api/sessions/*/messages", route => route.fulfill({ json: [] }));
  511 |   await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
  512 |     session_id: new URL(route.request().url()).pathname.split("/")[3], enabled: true, mode: "primary",
  513 |     session_revision: 0, turn_state: "ready", client_history_required: false,
  514 |     client_message_writes_allowed: false, expected_revision_required: true,
  515 |   } }));
  516 |   // Real page/store/SSE parser; only the API boundary is simulated, with
  517 |   // independently controlled streams. This does not validate server/model concurrency.
  518 |   await page.addInitScript(() => {
  519 |     const originalFetch = window.fetch.bind(window);
  520 |     const streams = new Map<string, ReadableStreamDefaultController<Uint8Array>>();
  521 |     const requests: { session_id: string; message: string; expected_network_binding_revision: number }[] = [];
  522 |     const encoder = new TextEncoder();
  523 |     const emit = (id: string, event: { type: string; [key: string]: unknown }) =>
  524 |       streams.get(id)!.enqueue(encoder.encode(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`));
  525 |     Object.assign(window, { dialogueTestRequests: requests, emitDialogueTestEvent: emit,
  526 |       progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed") {
  527 |         emit(id, { type: "task_progress", progress: {
  528 |           schema_version: "execution-task-progress.v2", request_id: `request-${id}`, agent_run_id: `run-${id}`,
  529 |           sequence, plan_revision: 1, phase: "analysis", status,
  530 |           nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }],
  531 |         } });
  532 |       }, finishDialogueTestStream(id: string) {
  533 |       emit(id, { type: "answer_delta", content: `；${id} 完成` });
  534 |       emit(id, { type: "done", request_id: `request-${id}`, latency_ms: 100 });
  535 |       streams.get(id)!.close(); streams.delete(id);
  536 |     } });
  537 |     window.fetch = async (input, init) => {
  538 |       if (typeof input !== "string" || input !== "/api/chat") return originalFetch(input, init);
  539 |       const request = JSON.parse(String(init?.body));
  540 |       requests.push(request);
  541 |       const body = new ReadableStream<Uint8Array>({ start(controller) {
  542 |         streams.set(request.session_id, controller);
  543 |         emit(request.session_id, { type: "start", request_id: `request-${request.session_id}`,
  544 |           session_id: request.session_id, timestamp: new Date().toISOString() });
  545 |         emit(request.session_id, { type: "answer_delta", content: `${request.session_id} 正在回答` });
  546 |       } });
  547 |       return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
  548 |     };
  549 |   });
  550 | }
  551 | 
  552 | test("PC conversation controls stop the active response and preserve drafts and queued input", async ({ page }, testInfo) => {
  553 |   await mockConcurrentDialogue(page);
  554 |   const errors: string[] = [];
  555 |   page.on("pageerror", error => errors.push(error.message));
  556 |   await page.setViewportSize({ width: 1440, height: 1080 });
  557 |   await page.goto("/dialogue");
  558 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  559 |   await page.getByText("会话 A", { exact: true }).first().click();
  560 |   const editor = page.getByLabel("输入对话问题", { exact: true });
  561 |   await editor.fill("读取资料并归纳"); await editor.press("Enter");
  562 |   await expect(page.getByRole("button", { name: "停止回答", exact: true })).toBeVisible();
  563 |   await editor.fill("下一件事"); await page.getByRole("button", { name: "暂存提问", exact: true }).click();
  564 |   await editor.fill("保留这份草稿");
  565 |   await page.getByRole("button", { name: "停止回答", exact: true }).click();
  566 |   await expect(page.getByRole("button", { name: "停止回答", exact: true })).toHaveCount(0);
  567 |   await expect(editor).toHaveValue("保留这份草稿");
  568 |   await expect(page.locator(".queued-messages")).toContainText("下一件事");
  569 |   await expect(page.locator(".message__stopped-label")).toContainText("已停止");
  570 |   await expect(page.locator(".message__failure-help")).toHaveCount(0);
  571 |   await page.evaluate(() => (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream("A"));
  572 |   await expect(page.locator(".message--assistant")).not.toContainText("A 完成");
  573 |   expect(await page.evaluate(() => (window as unknown as { dialogueTestRequests: unknown[] }).dialogueTestRequests.length)).toBe(1);
```