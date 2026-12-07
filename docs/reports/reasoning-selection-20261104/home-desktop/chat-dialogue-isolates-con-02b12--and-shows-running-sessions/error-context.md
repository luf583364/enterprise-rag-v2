# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: chat.spec.ts >> dialogue isolates concurrent sessions, preserves drafts and shows running sessions
- Location: e2e\chat.spec.ts:693:1

# Error details

```
Error: expect(locator).toBeEnabled() failed

Locator: getByRole('button', { name: '暂存提问', exact: true })
Expected: enabled
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeEnabled" with timeout 5000ms
  - waiting for getByRole('button', { name: '暂存提问', exact: true })

```

```yaml
- complementary:
  - button "DHE 品牌标识":
    - img "DHE 品牌标识"
  - button "展开侧边栏":
    - img
  - navigation "一级导航":
    - region "工作区":
      - link "工作台":
        - /url: /
      - link "智能对话":
        - /url: /dialogue
    - region "知识与数据":
      - link "企业知识库":
        - /url: /knowledge
      - link "销售数据库":
        - /url: /sales-bi
      - link "物流数据库":
        - /url: /logistics-bi
    - region "报告中心":
      - link "报告导出":
        - /url: /admin/exports
      - link "报告通知":
        - /url: /admin/report-notifications
    - region "管理控制台":
      - button "运行与质量"
      - button "平台配置"
  - link "个人中心：测试用户":
    - /url: /admin/profile
- main:
  - button "新建对话":
    - img
    - text: 新对话
  - button "历史记录" [expanded]:
    - img
    - text: 历史记录
  - button "选择配色，当前：原始配色": 配色
  - button "报告通知":
    - img
  - region "会话列表":
    - strong: 对话记录
    - button "收起对话历史" [expanded]:
      - img
    - button "新建对话"
    - searchbox "搜索已加载的对话"
    - group "对话状态筛选":
      - button "全部" [pressed]
      - button "进行中"
      - button "未读"
    - heading "更早" [level=3]
    - article:
      - button "会话 A 10/13 进行中":
        - text: 会话 A
        - time: 10/13
        - text: 进行中
      - status "正在处理"
    - article:
      - button "会话 B 10/13":
        - text: 会话 B
        - time: 10/13
      - button "更多会话操作"
    - paragraph: 2 个对话 · 按时间分组
  - separator "调整对话历史栏宽度"
  - main:
    - strong: 会话 A
    - button "查看本会话附件": 本次附件
    - button "对话目录 1 个问题"
    - article "用户消息":
      - paragraph: A 的问题
      - status
      - time: 09:06
      - button "复制用户问题": 复制
    - article "助手回答":
      - text: DHE 助手
      - time: 09:06
      - text: 正在生成
      - button "正在思考 4 秒"
      - paragraph: A 正在回答
      - status
      - time: 09:06
    - text: 按 Enter 发送，Shift + Enter 换行；输入 / 查看可用技能。
    - combobox "输入对话问题": A 下一条草稿
    - button "Choose File" [disabled]
    - button "上传图片或文件" [disabled]:
      - img
      - text: 附件
    - group:
      - img
      - text: 云端 · 1 个服务
    - status: Enter 暂存提问，当前回答结束后自动发送
    - button "回答模型" [disabled]:
      - text: 测试模型
      - img
    - button "停止回答"
    - status
```

# Test source

```ts
  611 |   });
  612 |   await page.goto("/dialogue");
  613 |   await page.locator("#dialogue-header-start").getByRole("button").click();
  614 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  615 | 
  616 |   const textarea = page.getByLabel("输入对话问题", { exact: true });
  617 |   await textarea.fill("介绍一下东华能源");
  618 |   await textarea.press("Enter");
  619 |   await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
  620 |   expect(questions).toEqual([]);
  621 |   await page.evaluate(() => (window as unknown as {
  622 |     finishDialogueTestStream(id: string): void;
  623 |   }).finishDialogueTestStream("C"));
  624 |   const titles = page.getByLabel("会话列表", { exact: true }).locator(".session-title");
  625 |   await expect(titles.filter({ hasText: "东华能源概况" })).toHaveCount(1);
  626 |   expect(questions).toEqual(["介绍一下东华能源"]);
  627 |   await expect.poll(() => session.title).toBe("东华能源概况");
  628 |   await page.reload();
  629 |   await expect(titles.filter({ hasText: "东华能源概况" })).toHaveCount(1);
  630 |   expect(questions).toHaveLength(1);
  631 | });
  632 | 
  633 | test("thinking motion continues in the progress row and stops at a terminal outcome", async ({ page }, testInfo) => {
  634 |   await mockConcurrentDialogue(page);
  635 |   await page.setViewportSize({ width: 1440, height: 900 });
  636 |   await page.emulateMedia({ reducedMotion: "no-preference" });
  637 |   await page.goto("/dialogue");
  638 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  639 |   await page.getByText("会话 A", { exact: true }).first().click();
  640 |   const textarea = page.getByLabel("输入对话问题", { exact: true });
  641 |   await textarea.fill("介绍一下测试公司");
  642 |   await textarea.press("Enter");
  643 |   await expect(page.getByText("A 正在回答", { exact: true })).toBeVisible();
  644 |   await expect(page.locator(".message__processing .thinking-orb")).toBeVisible();
  645 |   await page.evaluate(() => (window as unknown as {
  646 |     progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed"): void;
  647 |   }).progressDialogueTestStream("A", 1, "running"));
  648 |   const orb = page.locator(".execution-progress .thinking-orb");
  649 |   await expect(orb).toHaveAttribute("data-orb-state", "solving");
  650 |   await expect(page.locator(".thinking-orb")).toHaveCount(1);
  651 |   const frame = () => orb.evaluate(el => (el as HTMLCanvasElement).toDataURL());
  652 |   const firstFrame = await frame();
  653 |   await expect.poll(frame).not.toBe(firstFrame);
  654 |   await expect(page.locator(".message--assistant .message__duration")).toContainText(/\d+ 秒/);
  655 |   for (const width of [1440]) {
  656 |     await page.setViewportSize({ width, height: 900 });
  657 |     await expect.poll(async () => (await page.locator(".message--assistant").boundingBox())!.width).toBeGreaterThan(200);
  658 |     await expect(orb).toBeInViewport();
  659 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  660 |     await page.screenshot({ path: testInfo.outputPath(`thinking-${width}.png`), animations: "disabled" });
  661 |   }
  662 |   await page.emulateMedia({ reducedMotion: "reduce" });
  663 |   await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(null)))));
  664 |   const stillFrame = await frame();
  665 |   await page.waitForTimeout(180);
  666 |   expect(await frame()).toBe(stillFrame);
  667 |   await page.evaluate(() => (window as unknown as {
  668 |     progressDialogueTestStream(id: string, sequence: number, status: "running" | "failed"): void;
  669 |   }).progressDialogueTestStream("A", 2, "failed"));
  670 |   await expect(page.locator(".thinking-orb")).toHaveCount(0);
  671 |   await expect(page.getByText("本次处理未完成", { exact: true })).toBeVisible();
  672 |   await expect(page.locator(".message__meta")).not.toContainText("正在生成");
  673 |   await expect(page.locator(".message__failure-help")).toContainText("详细说明尚未返回");
  674 |   const duration = page.locator(".message--assistant .message__duration");
  675 |   const frozenDuration = await duration.innerText();
  676 |   await page.waitForTimeout(1200);
  677 |   expect(await duration.innerText()).toBe(frozenDuration);
  678 |   await page.evaluate(() => {
  679 |     const emit = (window as unknown as { emitDialogueTestEvent(id: string, event: object): void }).emitDialogueTestEvent;
  680 |     emit("A", { type: "route", route: "clarify", reason: "GOVERNED_ANALYTICS_CONTRACT_INVALID", terminal_stage: "execution",
  681 |       flags: { route_plan_disposition: "reject", reason_codes: ["GOVERNED_ANALYTICS_CONTRACT_INVALID"] } });
  682 |     emit("A", { type: "answer_delta", content: "接口一致性校验未通过，请核对接口版本与授权绑定。" });
  683 |     emit("A", { type: "done", request_id: "request-A", latency_ms: 13000 });
  684 |   });
  685 |   await expect(page.locator(".message__failure-help")).toContainText("业务分析接口校验未通过");
  686 |   await expect(page.locator(".message__meta")).toContainText("处理失败");
  687 |   await expect(page.getByRole("button", { name: "停止回答", exact: true })).toHaveCount(0);
  688 |   await expect(page.locator(".message--assistant")).toContainText("接口一致性校验未通过");
  689 |   await page.setViewportSize({ width: 1440, height: 900 });
  690 |   await page.screenshot({ path: testInfo.outputPath("terminal-reason.png"), animations: "disabled" });
  691 | });
  692 | 
  693 | test("dialogue isolates concurrent sessions, preserves drafts and shows running sessions", async ({ page }, testInfo) => {
  694 |   await page.setViewportSize({ width: 1440, height: 900 });
  695 |   await mockConcurrentDialogue(page);
  696 |   const errors: string[] = [];
  697 |   page.on("pageerror", error => errors.push(error.message));
  698 |   await page.goto("/dialogue");
  699 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  700 |   const rail = page.getByLabel("会话列表", { exact: true });
  701 |   const item = (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` });
  702 |   const textarea = page.getByLabel("输入对话问题", { exact: true });
  703 |   const finish = (id: string) => page.evaluate(id =>
  704 |     (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream(id), id);
  705 |   await item("A").locator(".session-main").click();
  706 |   await textarea.fill("A 的问题");
  707 |   await page.getByRole("button", { name: "发送消息", exact: true }).click();
  708 |   await expect(item("A").getByLabel("正在处理", { exact: true })).toBeVisible();
  709 |   await expect(textarea).toBeEnabled();
  710 |   await textarea.fill("A 下一条草稿");
> 711 |   await expect(page.getByRole("button", { name: "暂存提问", exact: true })).toBeEnabled();
      |                                                                         ^ Error: expect(locator).toBeEnabled() failed
  712 |   await expect(page.getByLabel("回答方式", { exact: true })).toHaveAttribute("aria-disabled", "true");
  713 |   await item("B").locator(".session-main").click();
  714 |   await expect(textarea).toHaveValue("");
  715 |   await textarea.fill("B 的问题");
  716 |   await page.getByRole("button", { name: "发送消息", exact: true }).click();
  717 |   await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(2);
  718 |   await textarea.fill("B 下一条草稿");
  719 |   await expect(page.getByText("B 正在回答", { exact: true })).toBeVisible();
  720 |   await page.mouse.move(1200, 100);
  721 |   await page.screenshot({ path: testInfo.outputPath("two-running-sessions.png") });
  722 |   await finish("A");
  723 |   await expect(item("A").getByLabel("正在处理", { exact: true })).toHaveCount(0);
  724 |   await expect(item("A").getByLabel("有未读回答")).toBeVisible();
  725 |   await expect(item("B").getByLabel("正在处理", { exact: true })).toBeVisible();
  726 |   await expect(textarea).toHaveValue("B 下一条草稿");
  727 |   await expect(page.getByRole("button", { name: "暂存提问", exact: true })).toBeEnabled();
  728 |   await expect(page.locator("#dialogue-header-start").getByRole("button")).toBeEnabled();
  729 |   await page.locator("#dialogue-header-start").getByRole("button").click();
  730 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  731 | 
  732 |   await expect(textarea).toHaveValue("");
  733 |   await textarea.fill("C 的问题");
  734 |   await page.getByRole("button", { name: "发送消息", exact: true }).click();
  735 |   await expect(item("C").getByLabel("正在处理", { exact: true })).toBeVisible();
  736 |   await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
  737 |   await textarea.fill("C 下一条草稿");
  738 |   await item("A").locator(".session-main").click();
  739 |   await expect(textarea).toHaveValue("A 下一条草稿");
  740 |   await expect(page.getByText("A 正在回答；A 完成", { exact: true })).toBeVisible();
  741 |   await expect(page.getByText("B 正在回答", { exact: true })).toHaveCount(0);
  742 |   await expect(page.getByRole("button", { name: "发送消息", exact: true })).toBeEnabled();
  743 |   await finish("B");
  744 |   await expect(item("B").getByLabel("正在处理", { exact: true })).toHaveCount(0);
  745 |   await item("C").locator(".session-main").click();
  746 |   await expect(textarea).toHaveValue("C 下一条草稿");
  747 |   await expect(item("C")).toHaveClass(/active/);
  748 |   await expect(page.getByText("C 正在回答", { exact: true })).toBeVisible();
  749 |   await expect(item("C").getByLabel("正在处理", { exact: true })).toBeVisible();
  750 |   await page.mouse.move(1200, 100);
  751 |   await page.screenshot({ path: testInfo.outputPath("session-isolation.png") });
  752 |   await finish("C");
  753 |   await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(0);
  754 |   const requests = await page.evaluate(() =>
  755 |     (window as unknown as { dialogueTestRequests: { session_id: string; message: string; expected_network_binding_revision: number }[] }).dialogueTestRequests);
  756 |   expect(requests.map(request => [request.session_id, request.message, request.expected_network_binding_revision]))
  757 |     .toEqual([["A", "A 的问题", 1], ["B", "B 的问题", 1], ["C", "C 的问题", 1]]);
  758 |   expect(errors).toEqual([]);
  759 | });
  760 | 
  761 | test("dialogue buffers editable text and dispatches it in its original session", async ({ page }, testInfo) => {
  762 |   await mockConcurrentDialogue(page);
  763 |   await page.setViewportSize({ width: 1440, height: 900 });
  764 |   await page.goto("/dialogue");
  765 |   const textarea = page.getByLabel("输入对话问题", { exact: true });
  766 |   await page.getByRole('button', { name: '历史记录', exact: true }).click();
  767 |   const rail = page.getByLabel("会话列表", { exact: true });
  768 |   const select = (id: string) => rail.locator(".session-item").filter({ hasText: `会话 ${id}` }).locator(".session-main").click();
  769 |   const finish = (id: string) => page.evaluate(id =>
  770 |     (window as unknown as { finishDialogueTestStream(id: string): void }).finishDialogueTestStream(id), id);
  771 |   const requests = () => page.evaluate(() =>
  772 |     (window as unknown as { dialogueTestRequests: { session_id: string; message: string }[] }).dialogueTestRequests);
  773 |   await textarea.fill("A 当前提问");
  774 |   await textarea.press("Enter");
  775 |   await expect(rail.getByLabel("正在处理", { exact: true })).toHaveCount(1);
  776 |   const spinner = rail.getByLabel("正在处理", { exact: true }).locator("svg");
  777 |   await expect(rail.getByText("处理中", { exact: true })).toHaveCount(0);
  778 |   await page.emulateMedia({ reducedMotion: "reduce" });
  779 |   expect(await spinner.evaluate(element => getComputedStyle(element).animationName)).toBe("none");
  780 |   await page.emulateMedia({ reducedMotion: "no-preference" });
  781 |   await textarea.fill("A 待发送提问");
  782 |   await textarea.press("Enter");
  783 |   const queued = page.getByRole("region", { name: "待发送提问" });
  784 |   await expect(queued.getByText("A 待发送提问", { exact: true })).toBeVisible();
  785 |   await expect(textarea).toHaveValue("");
  786 |   expect((await requests()).length).toBe(1);
  787 |   await queued.getByRole("button", { name: "编辑待发送提问 1" }).click();
  788 |   await queued.getByRole("textbox", { name: "编辑待发送提问 1" }).fill("A 修改后的提问");
  789 |   await queued.getByRole("button", { name: "保存", exact: true }).click();
  790 |   await textarea.fill("要删除的提问");
  791 |   await textarea.press("Enter");
  792 |   await queued.getByRole("button", { name: "删除待发送提问 2" }).click();
  793 |   await expect(queued.getByText("要删除的提问", { exact: true })).toHaveCount(0);
  794 |   const card = page.locator(".composer-card");
  795 |   expect(await queued.evaluate(element => element.closest("form"))).toBeNull();
  796 |   for (const width of [1440, 1680, 1920]) {
  797 |     await page.setViewportSize({ width, height: 900 });
  798 |     await expect(async () => {
  799 |       const queuedBounds = await queued.boundingBox();
  800 |       const cardBounds = await card.boundingBox();
  801 |       expect(queuedBounds!.y + queuedBounds!.height).toBeLessThan(cardBounds!.y);
  802 |       expect(Math.abs(queuedBounds!.x - cardBounds!.x)).toBeLessThan(1);
  803 |       const rowBounds = await queued.locator(".queued-message").boundingBox();
  804 |       expect(rowBounds!.height).toBeLessThan(60);
  805 |       await expect(queued.locator(".queue-caption")).toBeVisible();
  806 |       expect(queuedBounds!.height).toBeLessThan(90);
  807 |     }).toPass();
  808 |     await expect(queued.getByRole("button", { name: "删除待发送提问 1" })).toBeInViewport();
  809 |   }
  810 |   await page.setViewportSize({ width: 1440, height: 900 });
  811 |   await page.mouse.move(1200, 100);
```